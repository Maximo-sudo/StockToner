"""Lo que hace la app por debajo de las ventanas: cantidades, mínimos, alertas, cámara y vigilancia.

Aquí no hay nada de ventanas, así se puede probar solo. La ventana está en app.pyw.
"""
import copy
import json
import os
import threading
import time
from collections import Counter, deque
from pathlib import Path

os.environ.setdefault("OPENCV_VIDEOIO_MSMF_ENABLE_HW_TRANSFORMS", "0")  # si no, tarda mucho en abrir la cámara
import cv2  # noqa: E402

import avisos
import camaras
import datos
import stock_toner
import vision
import zonas

AQUI = Path(__file__).resolve().parent
GIROS = {90: cv2.ROTATE_90_CLOCKWISE, 180: cv2.ROTATE_180, 270: cv2.ROTATE_90_COUNTERCLOCKWISE}


class Nucleo:
    """Configuración + base de datos. Se usa desde la ventana y desde el hilo que vigila (por eso el candado)."""

    def __init__(self, ruta_cfg=AQUI / "config.json"):
        self.ruta_cfg = Path(ruta_cfg)
        self.cfg = json.loads(self.ruta_cfg.read_text(encoding="utf-8"))
        self.candado = threading.RLock()
        self.conn = datos.abrir(self.ruta_cfg.parent / self.cfg.get("base_datos", "stock.db"), varios_hilos=True)
        datos.sincronizar(self.conn, self.cfg)
        self.vigilando = False
        self.pegatinas = set()   # tóneres cuya pegatina PEDIR se está viendo
        self.desde = {}          # cuándo empezó cada cosa que todavía no se ha avisado
        self.referencia = zonas.Referencia(self.ruta_cfg.parent / "referencia.npz")
        self.matriz = None       # cómo se ha movido la cámara desde que se configuró
        self.en_pausa = False    # mientras se está configurando no se cuenta
        self.sin_zona = 0        # cajas que se ven y no son de ningún hueco
        if self.cfg.get("version", 1) < 2:
            self.cambiar_cfg(lambda c: c.update(version=2, intervalo_segundos=5))

    # ------------------------------------------------------------ configuración
    def cambiar_cfg(self, cambio):
        """cambio(cfg) modifica una copia; se guarda en disco y luego sustituye a la actual."""
        with self.candado:
            nueva = copy.deepcopy(self.cfg)
            cambio(nueva)
            temporal = self.ruta_cfg.with_suffix(".tmp")
            temporal.write_text(json.dumps(nueva, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            os.replace(temporal, self.ruta_cfg)
            self.cfg = nueva
            datos.sincronizar(self.conn, nueva)

    def opcion(self, clave, defecto=None):
        return (self.cfg.get("app") or {}).get(clave, defecto)

    @property
    def espera(self):
        """Segundos que algo tiene que durar para avisar. A mano, nada; con la cámara, un rato: una caja apartada
        un momento o alguien parado delante no es que falte tóner."""
        return self.cfg.get("confirmar_segundos", 60) if self.vigilando else 0

    def _dura(self, que):
        """True si `que` lleva pasando al menos `espera` segundos."""
        return time.time() - self.desde.setdefault(que, time.time()) >= self.espera

    def poner_opcion(self, clave, valor):
        self.cambiar_cfg(lambda c: c.setdefault("app", {}).__setitem__(clave, valor))

    # ------------------------------------------------------------ tóneres
    def filas(self):
        """Un dict por tóner con lo que hay, lo que falta y su estado."""
        with self.candado:
            codigos = {v: k for k, v in datos.eans(self.conn).items()}
            crudas = datos.stock(self.conn)
            pegatinas = set(self.pegatinas)
        out = []
        for modelo, color, visto, apuntado, minimo, maximo in crudas:
            if self.vigilando and visto is not None:
                hay, origen = visto, "cámara"
            elif apuntado is not None:
                hay, origen = apuntado, "apuntado"
            else:
                hay, origen = visto, "cámara" if visto is not None else ""
            clave = f"{modelo} {color}"
            pegatina = clave in pegatinas
            if hay is None:
                estado = "sin_contar"
            elif pegatina or (minimo is not None and hay < minimo):
                estado = "falta"
            elif minimo and hay == minimo:
                estado = "justo"
            else:
                estado = "ok"
            pedir = max(1, max(minimo or 0, maximo or 0) - hay) if estado == "falta" else 0
            out.append(dict(modelo=modelo, color=color, clave=clave, hay=hay, origen=origen, visto=visto,
                            apuntado=apuntado, minimo=minimo, maximo=maximo, ean=codigos.get((modelo, color)),
                            estado=estado, pedir=pedir, pegatina=pegatina))
        orden = {c: i for i, c in enumerate(vision.COLORES)}
        return sorted(out, key=lambda f: (f["modelo"], orden.get(f["color"], 9)))

    def fila(self, clave):
        return next((f for f in self.filas() if f["clave"] == clave), None)

    def alta(self, modelo, color, minimo=None, maximo=None, ean=None, cantidad=None):
        """Añade un tóner nuevo. Devuelve su clave. ValueError si algo no vale."""
        texto = " ".join(modelo.upper().split())
        if not texto:
            raise ValueError("Escriba el modelo del tóner.")
        if color not in vision.COLORES:
            raise ValueError("Elija un color.")
        reconocido = vision.modelo_de_texto(texto, {})
        # «C-EXV55» y «C-EXV 55» son el mismo modelo, pero «C-EXV 55 XL» no se recorta.
        modelo = reconocido if reconocido and reconocido.replace(" ", "") == texto.replace(" ", "") else texto
        clave = f"{modelo} {color}"
        if self.fila(clave):
            raise ValueError(f"{clave} ya está en la lista.")

        def cambio(c):
            if c.get("catalogo") and modelo not in c["catalogo"]:
                c["catalogo"].append(modelo)
            if modelo != reconocido:  # para que la cámara también lo reconozca al leer la etiqueta
                c.setdefault("alias_texto", {})[modelo] = modelo
        self.cambiar_cfg(cambio)
        with self.candado:
            datos.producto(self.conn, modelo, color)
            self.conn.commit()
        self.poner_limites({clave: (minimo, maximo)}, revisar=False)
        if ean:
            self.poner_ean(clave, ean)
        if cantidad is not None:
            self.mover(clave, "ajuste", cantidad, "alta")
        return clave

    def poner_limites(self, limites, revisar=True):
        """{clave: (minimo, maximo)}. None = sin límite. revisar=False: quien llama revisa los avisos después."""
        def cambio(c):
            for clave, (minimo, _maximo) in limites.items():
                if minimo is None:
                    c.setdefault("minimos", {}).pop(clave, None)
                else:
                    c.setdefault("minimos", {})[clave] = minimo
            for h in c.get("huecos", []):  # el mínimo del hueco manda: tiene que decir lo mismo
                if f"{h['modelo']} {h['color']}" in limites:
                    h["minimo"], h["maximo"] = limites[f"{h['modelo']} {h['color']}"]
        with self.candado:
            self.cambiar_cfg(cambio)
            for clave, (minimo, maximo) in limites.items():
                modelo, color = clave.rsplit(" ", 1)
                self.conn.execute("UPDATE productos SET minimo = ?, maximo = ? WHERE id = ?",
                                  (minimo, maximo, datos.producto(self.conn, modelo, color)))
            self.conn.commit()
        if revisar:
            self.revisar_minimos()

    def poner_ean(self, clave, ean):
        with self.candado:
            datos.poner_ean(self.conn, *clave.rsplit(" ", 1), ean)

    def por_ean(self, ean):
        with self.candado:
            p = datos.eans(self.conn).get(ean)
        return f"{p[0]} {p[1]}" if p else None

    def borrar(self, clave):
        modelo, color = clave.rsplit(" ", 1)

        def cambio(c):
            c.get("minimos", {}).pop(clave, None)
            c["huecos"] = [h for h in c.get("huecos", []) if (h["modelo"], h["color"]) != (modelo, color)]
            if modelo in c.get("catalogo", []) and not quedan:
                c["catalogo"].remove(modelo)
                c.get("alias_texto", {}).pop(modelo, None)
        with self.candado:
            quedan = any(f["modelo"] == modelo and f["clave"] != clave for f in self.filas())
            self.cambiar_cfg(cambio)
            datos.borrar_producto(self.conn, modelo, color)

    def mover(self, clave, tipo, cantidad, nota=None, revisar=True):
        """Entrada, salida o ajuste. Una salida nunca deja el stock por debajo de 0. Devuelve lo que se ha movido."""
        modelo, color = clave.rsplit(" ", 1)
        with self.candado:
            f = self.fila(clave)
            hay = f["apuntado"]
            if hay is None and f["visto"] is not None and tipo != "ajuste":
                # Primer apunte de algo que la cámara ya había contado: se parte de lo que vio.
                datos.movimiento(self.conn, modelo, color, "ajuste", f["visto"], nota="contado por la cámara")
                hay = f["visto"]
            if tipo == "salida":
                cantidad = min(cantidad, max(0, hay or 0))
                if cantidad == 0:
                    return 0
            datos.movimiento(self.conn, modelo, color, tipo, cantidad, nota=nota)
        if revisar:
            self.revisar_minimos()
        return cantidad

    def pedido(self):
        """[(clave, cuántos)] de lo que hay que pedir."""
        return [(f["clave"], f["pedir"]) for f in self.filas() if f["estado"] == "falta"]

    # ------------------------------------------------------------ alertas
    def revisar_minimos(self):
        """Abre y cierra las alertas de «falta tóner». Solo avisa de los cambios, no se repite."""
        filas = {f["clave"]: f for f in self.filas()}
        with self.candado:
            for clave, f in filas.items():
                if f["estado"] != "falta":
                    self.desde.pop(("falta", clave), None)
                    continue
                self.desde.pop(("repuesto", clave), None)
                motivo = f"quedan {f['hay']}" + (f", mínimo {f['minimo']}" if f["minimo"] is not None else "")
                if f["pegatina"]:
                    motivo += " (se ve la pegatina PEDIR)"
                if self._dura(("falta", clave)) and datos.alerta_abrir(self.conn, "falta", clave, motivo):
                    avisos.notificar(self.cfg, "Falta tóner", f"{clave}: {motivo}", urgente=True, etiqueta="warning")
            for _t, clave, _m, _a in datos.alertas_abiertas(self.conn, "falta"):
                f = filas.get(clave)
                if f is None or (f["estado"] in ("ok", "justo") and self._dura(("repuesto", clave))):
                    datos.alerta_cerrar(self.conn, "falta", clave)
                    if f:
                        avisos.notificar(self.cfg, "Tóner repuesto", f"{clave}: ya hay {f['hay']}",
                                         etiqueta="white_check_mark")

    def _abrir_y_cerrar(self, tipo, titulo, actuales):
        """actuales: {clave: mensaje} de lo que pasa ahora mismo."""
        for que in [q for q in self.desde if q[0] == tipo and q[1] not in actuales]:
            del self.desde[que]
        for clave, mensaje in actuales.items():
            if self._dura((tipo, clave)) and datos.alerta_abrir(self.conn, tipo, clave, mensaje):
                avisos.notificar(self.cfg, titulo, mensaje, etiqueta="mag")
        for _t, clave, _m, _a in datos.alertas_abiertas(self.conn, tipo):
            if clave not in actuales:
                datos.alerta_cerrar(self.conn, tipo, clave)

    def guardar_lectura(self, cuenta, huecos, avisos_vision, fuente):
        """Guarda lo que ha contado la cámara y revisa todas las alertas."""
        cubiertos = stock_toner.cubiertos_de(huecos)
        with self.candado:
            datos.guardar_lectura(self.conn, cuenta, fuente, cubiertos)
            self.pegatinas = {f"{h['modelo']} {h['color']}" for h in huecos if h["pedir"]}
            self._abrir_y_cerrar("revisar", "Revisar estantería", {t: t for t in avisos_vision})
            mal = {}
            for f in self.filas():
                if f["apuntado"] is not None and f["visto"] is not None and f["apuntado"] != f["visto"]:
                    mal[f["clave"]] = f"{f['clave']}: apuntadas {f['apuntado']}, la cámara ve {f['visto']}"
            self._abrir_y_cerrar("no_cuadra", "No cuadra el stock", mal)
        self.revisar_minimos()

    def estanteria_perdida(self, perdida):
        """perdida: la cámara da imagen, pero no se parece a la estantería que se configuró."""
        with self.candado:
            self._abrir_y_cerrar("perdida", "Cámara tapada o movida", {"camara": (
                "La cámara no enfoca la estantería. Mientras tanto no se cuenta.")} if perdida else {})

    # ------------------------------------------------------------ configuración sola
    def conocidos(self):
        return {(f["modelo"], f["color"]) for f in self.filas()}

    def empezar_de_cero(self):
        self.cambiar_cfg(lambda c: c.update(huecos=[], ignorar=[]))
        self.referencia.quitar()
        self.matriz = None

    def _a_referencia(self, img, rect, puntos=()):
        """El rectángulo y los puntos vistos en `img`, en la posición de cuando se configuró la cámara."""
        if self.referencia.rasgos is None:
            self.referencia.poner(img)
        M, _movido = self.referencia.alinear(img)
        alto, ancho = img.shape[:2]
        if M is None:
            return rect, [[round(x, 4), round(y, 4)] for x, y in puntos]
        return zonas.pasar_rect(rect, M, ancho, alto), zonas.pasar_puntos(puntos, M, ancho, alto) if puntos else []

    def poner_hueco(self, img, clave, rect, profundidad=1, puntos=()):
        """El tóner `clave` está en la zona `rect` de la imagen `img`. puntos: dónde se ve cada caja ahora."""
        f = self.fila(clave)
        rect, puntos = self._a_referencia(img, rect, puntos)

        def cambio(c):
            usados = {h["codigo"] for h in c.setdefault("huecos", [])}
            codigo = next(x for x in (f"H{i:02d}" for i in range(1, 1000)) if x not in usados)
            c["huecos"].append(dict(codigo=codigo, modelo=f["modelo"], color=f["color"], rect=rect,
                                    minimo=f["minimo"], maximo=f["maximo"], profundidad=profundidad, puntos=puntos))
        self.cambiar_cfg(cambio)

    def ignorar(self, img, color, rect):
        rect, _p = self._a_referencia(img, rect)
        self.cambiar_cfg(lambda c: c.setdefault("ignorar", []).append(dict(color=color, rect=rect)))

    def cfg_de_ahora(self, img):
        """La configuración con los huecos puestos donde se ven en esta imagen."""
        return zonas.con_camara_movida(self.cfg, self.matriz, img.shape[1], img.shape[0])

    def proponer(self, img, progreso=lambda hecho, total: None, de_cero=False):
        """Qué hay en la imagen. de_cero: también donde ya hay huecos."""
        if de_cero:
            cfg = dict(self.cfg, huecos=[], ignorar=[])
        else:
            self.matriz, _movido = self.referencia.alinear(img)
            cfg = self.cfg_de_ahora(img)
        global SIN_OCR
        try:
            vision._motor_ocr()
        except Exception as e:  # en este equipo no arranca el lector: se pregunta todo
            SIN_OCR = str(e)
            avisos._apuntar(f"El lector de modelos no arranca en este equipo: {e}")
        return zonas.proponer(img, cfg, self.conocidos(), progreso, leer=SIN_OCR is None)

    def sin_imagen(self, minutos, fuente):
        with self.candado:
            if datos.alerta_abrir(self.conn, "camara", fuente, f"sin imagen desde hace {minutos} min"):
                avisos.notificar(self.cfg, "Cámara sin imagen", f"Lleva {minutos} min sin dar imagen. Mientras tanto "
                                 "no se vigila el stock.", urgente=True, etiqueta="no_entry")

    def con_imagen(self, fuente):
        with self.candado:
            if datos.alerta_cerrar(self.conn, "camara", fuente):
                avisos.notificar(self.cfg, "Cámara en marcha", "Vuelve a dar imagen.", etiqueta="white_check_mark")

    def alertas(self):
        with self.candado:
            return datos.alertas_abiertas(self.conn)

    def historial(self):
        with self.candado:
            return datos.ultimos_movimientos(self.conn), datos.ultimas_alertas(self.conn)

    def cerrar(self):
        with self.candado:
            self.conn.close()


# ---------------------------------------------------------------- cámara
def abrir_captura(numero, resolucion, sola=False):
    """Abre la cámara número `numero` de camaras.listar(), o None. sola=True: es la única que hay, y entonces se
    puede probar también con DirectShow, que las numera a su manera."""
    for modo in (cv2.CAP_MSMF, cv2.CAP_DSHOW) if sola else (cv2.CAP_MSMF,):
        cam = cv2.VideoCapture(numero, modo)
        if cam.isOpened():
            cam.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))  # sin esto, a 1080p van a 5 fotos/s
            cam.set(cv2.CAP_PROP_FRAME_WIDTH, resolucion[0])
            cam.set(cv2.CAP_PROP_FRAME_HEIGHT, resolucion[1])
            if cam.read()[0]:
                return cam
        cam.release()
    return None


class Camara(threading.Thread):
    """Lee la cámara sin parar en un hilo y guarda la última imagen. Si se desconecta, lo sigue intentando."""

    def __init__(self, nucleo, anterior=None):
        super().__init__(daemon=True)
        self.nucleo = nucleo
        self.anterior = anterior   # el hilo que tenía la cámara antes: hay que esperar a que la suelte
        self.parar = threading.Event()
        self.estado = "abriendo"   # abriendo | ok | sin_camara
        self.nombre = None         # la que se está usando
        self._foto, self._hora = None, 0.0

    @property
    def fuente(self):
        return "camara"  # siempre igual: si cambiara con la cámara, el stock de las dos se sumaría

    def foto(self):
        """Copia de la última imagen, o None si no hay ninguna de hace menos de 5 s."""
        if self._foto is None or time.time() - self._hora > 5:
            return None
        return self._foto.copy()

    def foto_limpia(self, cuantas=5):
        """Varias fotos seguidas promediadas: con poca luz cada una tiene mucho grano, y juntas casi nada. Tarda
        unas décimas de segundo. Si algo se mueve mientras tanto, devuelve una sola."""
        primera = self.foto()
        if primera is None:
            return None
        gris, suma, n, hora = zonas.pequena(primera), primera.astype("float32"), 1, self._hora
        fin = time.time() + 0.25 * cuantas
        while n < cuantas and time.time() < fin and not self.parar.is_set():
            self.parar.wait(0.02)
            if self._hora == hora:
                continue
            hora, otra = self._hora, self.foto()
            if otra is None or otra.shape != primera.shape or zonas.se_mueve(gris, zonas.pequena(otra)):
                return primera
            suma += otra
            n += 1
        return (suma / n + 0.5).astype("uint8")

    def foto_reciente(self):
        return self._foto is not None and time.time() - self._hora < 5

    def _abrir(self):
        """Busca la cámara por su nombre cada vez: enchufada aquí o traída por escritorio remoto, da igual."""
        lista = camaras.listar()
        c = camaras.elegir(lista, self.nucleo.cfg.get("camara_nombre"))
        cam = abrir_captura(c.numero, self.nucleo.cfg["resolucion"], len(lista) == 1) if c else None
        if cam is not None:
            self.nombre = c.nombre
            if not self.nucleo.cfg.get("camara_nombre"):
                self.nucleo.cambiar_cfg(lambda x: x.__setitem__("camara_nombre", c.nombre))
        return cam

    def run(self):
        if self.anterior is not None:
            self.anterior.join(15)
            self.anterior = None
        origen = self.nucleo.cfg["camara"]
        fija = None
        if isinstance(origen, str):  # una foto en lugar de la cámara: para hacer pruebas
            fija = cv2.imread(str(AQUI / origen))
        cam, fallos = None, 0
        while not self.parar.is_set():
            try:
                cam, fallos = self._paso(origen, fija, cam, fallos)
            except Exception as e:  # la cámara no puede dejar de intentarlo nunca
                avisos._apuntar(f"Fallo de la cámara, lo vuelvo a intentar: {e}")
                cam, fallos = None, 0
                self.parar.wait(3)
        if cam is not None:
            cam.release()

    def _paso(self, origen, fija, cam, fallos):
        """Lee una foto. Devuelve (cámara, fallos seguidos)."""
        if fija is not None:
            img = fija
        else:
            if cam is None:
                cam = None if isinstance(origen, str) else self._abrir()
                if cam is None:
                    self.estado, self.nombre = "sin_camara", None
                    self.parar.wait(3)
                    return cam, fallos
            ok, img = cam.read()
            if not ok or img is None:
                fallos += 1
                if fallos > 20:
                    cam.release()
                    cam, fallos = None, 0
                self.parar.wait(0.05)
                return cam, fallos
            fallos = 0
        giro = GIROS.get(self.nucleo.cfg.get("girar", 0))
        self._foto = cv2.rotate(img, giro) if giro is not None else img
        self._hora = time.time()
        self.estado = "ok"
        self.parar.wait(0.03)
        return cam, 0


class Vigilante(threading.Thread):
    """Cada `intervalo_segundos` cuenta las cajas, guarda el resultado y avisa. No se fía de cualquier imagen:
    espera si está a oscuras, si hay movimiento o si no reconoce la estantería."""

    def __init__(self, nucleo, camara, al_terminar=lambda resultado: None):
        super().__init__(daemon=True)
        self.nucleo, self.camara, self.al_terminar = nucleo, camara, al_terminar
        self.parar = threading.Event()
        self.mensaje = "Empezando…"
        self.bien = False             # False: ahora mismo no está contando (y el mensaje dice por qué)
        self.ultimas = deque(maxlen=max(1, nucleo.cfg.get("lecturas_para_suavizar", 3)))
        self.ultimo_ok = time.time()
        self.movimiento = None        # desde cuándo hay movimiento
        self.lector = None            # hilo que lee los textos de vez en cuando
        self.textos = {}              # avisos de cajas mal puestas de la última lectura de textos
        self.leido = (0.0, None)      # cuándo se leyeron los textos y con qué cuenta
        self.vista_ref = 0.0
        self.sitios = {}              # cajas que hay ahora en cada sitio: {codigo: cuántas}

    def run(self):
        while not self.parar.is_set():
            t = time.time()
            try:
                self._mirar()
            except Exception as e:  # un fallo en una lectura no para la vigilancia
                self.bien, self.mensaje = False, f"Fallo al leer la imagen, se reintenta: {e}"
                avisos._apuntar(self.mensaje)
            self.parar.wait(max(0.5, self.nucleo.cfg.get("intervalo_segundos", 5) - (time.time() - t)))
        self.nucleo.vigilando = False
        self.nucleo.pegatinas = set()

    def _espera(self, mensaje):
        self.bien, self.mensaje = False, mensaje

    def _mirar(self):
        n = self.nucleo
        if n.en_pausa:
            self._espera("Configurando. Recuento en espera")
            self.ultimas.clear()
            return
        img = self.camara.foto()
        if img is None:
            minutos = int((time.time() - self.ultimo_ok) / 60)
            self._espera("Sin imagen de la cámara, buscándola")
            if minutos >= (n.cfg.get("avisos") or {}).get("sin_lecturas_minutos", 10):
                n.sin_imagen(minutos, self.camara.fuente)
            return
        self.ultimo_ok = time.time()
        n.con_imagen(self.camara.fuente)
        gris = zonas.pequena(img)
        if zonas.a_oscuras(gris):
            self._espera("A oscuras. Recuento en espera; se mantienen las últimas cantidades")
            return
        self.parar.wait(0.4)
        otra = self.camara.foto()
        if otra is not None and zonas.se_mueve(gris, zonas.pequena(otra)):
            self.movimiento = self.movimiento or time.time()
            if time.time() - self.movimiento < 300:  # si no para en 5 minutos (un ventilador...), cuenta igual
                self._espera("Hay alguien delante. Recuento en espera")
                return
        else:
            self.movimiento = None

        img = self.camara.foto_limpia() if self.movimiento is None else img
        if img is None:
            return
        n.matriz, movido = n.referencia.alinear(img)
        n.estanteria_perdida(movido is None)
        if movido is None:
            self._espera("No se reconoce la estantería: cámara tapada o movida")
            return
        cfg = n.cfg_de_ahora(img)
        # Con huecos marcados basta el color (centésimas de segundo). Sin ellos hay que leer los textos.
        rapida = bool(cfg.get("huecos"))
        res = vision.analizar(img, cfg, etiquetas=[]) if rapida else analizar(img, cfg)
        if self.parar.is_set():
            return
        self.ultimas.append(res)
        cuenta, huecos, avisos_v = stock_toner.suavizar(self.ultimas)
        self.sitios = {h["codigo"]: h["visto"] for h in huecos}
        sueltas = sum(v for (m, _c), v in cuenta.items() if m == "SIN IDENTIFICAR")
        if len(self.ultimas) == self.ultimas.maxlen:  # hasta tener varias lecturas no se guarda ni se avisa
            n.vigilando = True
            if rapida:
                self._leer_textos(img, cfg, cuenta)
                avisos_v = {**avisos_v, **self.textos}
                # El negro se confunde con sombras: por unas manchas negras sueltas no se pregunta.
                n.sin_zona = sum(v for (m, c), v in cuenta.items() if m == "SIN IDENTIFICAR" and c != "negro")
            n.guardar_lectura(cuenta, huecos, avisos_v, self.camara.fuente)
            if movido < 0.002 and n.referencia.rasgos is not None and time.time() - self.vista_ref > 1800:
                if self.vista_ref:  # la referencia se pone al día poco a poco: cambian la luz y las cajas
                    n.referencia.poner(img)
                self.vista_ref = time.time()
        en_huecos = sum(cuenta.values()) - sueltas
        self.bien = True
        self.mensaje = (f"Vigilando. Último recuento a las {time.strftime('%H:%M:%S')}: {en_huecos} cajas"
                        + (". Cámara algo movida (corregido)" if movido > 0.015 else ""))
        self.al_terminar(res)

    def _leer_textos(self, img, cfg, cuenta):
        """Cuando cambian las cajas (como mucho cada 10 minutos) lee los textos aparte, para ver si hay alguna en
        el hueco de otro modelo. Tarda, y por eso no frena la cuenta."""
        cuando, antes = self.leido
        if SIN_OCR or not cfg.get("ocr", True) or cuenta == antes or time.time() - cuando < 600:
            return
        if self.lector is not None and self.lector.is_alive():
            return
        self.leido = (time.time(), cuenta)

        def leer():
            try:
                marcas = vision.buscar_marcas(img, cfg)
                res = vision.analizar(img, cfg, etiquetas=zonas.leer_a_fondo(img, marcas, cfg))
                self.textos = {t: v for t, v in res.avisos.items() if "que pone" in t}
            except Exception as e:
                avisos._apuntar(f"No he podido leer los textos: {e}")
        self.lector = threading.Thread(target=leer, daemon=True)
        self.lector.start()


SIN_OCR = None  # el motivo, si en este equipo no arranca la lectura de modelos


def analizar(img, cfg):
    """vision.analizar, pero si el lector de texto no arranca en este equipo sigue contando por color y huecos."""
    global SIN_OCR
    if cfg.get("ocr", True) and SIN_OCR is None:
        try:
            vision._motor_ocr()
        except Exception as e:
            SIN_OCR = str(e)
            avisos._apuntar(f"El lector de modelos no arranca en este equipo: {e}")
    return vision.analizar(img, dict(cfg, ocr=False) if SIN_OCR else cfg)


# ---------------------------------------------------------------- códigos de barras
class LectorCodigos:
    """Lee códigos EAN/UPC. Un código cuenta una vez; para contarlo otra vez tiene que salir de la imagen."""

    def __init__(self, segundos_fuera=1.2):
        self.detector = cv2.barcode.BarcodeDetector()
        self.fuera = segundos_fuera
        self.visto = {}

    def leer(self, img, ahora=None):
        """Códigos nuevos en esta imagen."""
        ahora = time.time() if ahora is None else ahora
        esc = 1280 / img.shape[1]
        if esc < 1:
            img = cv2.resize(img, None, fx=esc, fy=esc, interpolation=cv2.INTER_AREA)
        nuevos = []
        for giro in (None, cv2.ROTATE_90_CLOCKWISE):  # también con la caja de lado
            vista = img if giro is None else cv2.rotate(img, giro)
            ok, codigos, *_ = self.detector.detectAndDecodeMulti(vista)
            for codigo in (codigos if ok else ()):
                if codigo and codigo not in nuevos and ahora - self.visto.get(codigo, 0) > self.fuera:
                    nuevos.append(codigo)
                if codigo:
                    self.visto[codigo] = ahora
        return nuevos

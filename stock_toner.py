"""Stock de tóner con cámara: cuenta las cajas de la estantería y avisa si algo baja del mínimo.

Uso (más detalle en LEEME.md):
  python stock_toner.py --foto foto.jpg                 analiza una foto (no guarda nada)
  python stock_toner.py --carpeta fotos                 ronda de fotos del móvil: suma todas
  python stock_toner.py --camara [--ver]                vigila con la cámara, guarda y avisa
  python stock_toner.py --stock                         stock guardado y alertas abiertas
  python stock_toner.py --salida "C-EXV 55 cian" [1]    apunta que se saca tóner
  python stock_toner.py --entrada "C-EXV 55 cian" 5     apunta que entra tóner
  python stock_toner.py --ajuste "C-EXV 55 cian" 8      corrige lo apuntado a 8
  python stock_toner.py --marcadores                    hoja con los 4 marcadores para imprimir
  python stock_toner.py --definir-huecos foto.jpg       marca los huecos con el ratón
"""
import argparse
import datetime as dt
import json
import statistics
import time
from collections import Counter, deque
from pathlib import Path

import cv2

import avisos
import datos
import vision

AQUI = Path(__file__).resolve().parent
EXTENSIONES = {".jpg", ".jpeg", ".png", ".webp", ".bmp"}


# ---------------------------------------------------------------- utilidades
def cargar_config(ruta):
    return json.loads(Path(ruta).read_text(encoding="utf-8"))


def abrir_base(cfg):
    conn = datos.abrir(AQUI / cfg.get("base_datos", "stock.db"))
    datos.sincronizar(conn, cfg)
    return conn


def minimos_de(cfg):
    m = dict(cfg.get("minimos", {}))
    for h in cfg.get("huecos", []):
        if h.get("minimo") is not None:
            m[f"{h['modelo']} {h['color']}"] = h["minimo"]
    return m


def calcular_faltas(cuenta, huecos, minimos):
    """{"C-EXV 55 negro": "hay 1, mínimo 4: faltan 3"}"""
    out = {}
    for clave, minimo in minimos.items():
        modelo, color = clave.rsplit(" ", 1)
        hay = cuenta.get((modelo, color), 0)
        if hay < minimo:
            out[clave] = f"hay {hay}, mínimo {minimo}: faltan {minimo - hay}"
    for h in huecos:
        if h["pedir"]:
            clave = f"{h['modelo']} {h['color']}"
            base = out.get(clave, f"hay {cuenta.get((h['modelo'], h['color']), 0)}")
            out[clave] = f"{base} (se ve la pegatina PEDIR en {h['codigo']})"
    return out


def texto_aviso(texto, veces):
    return texto if veces == 1 else f"{texto} (x{veces})"


def escribir_informe(cuenta, huecos, avisos_vision, cfg, fuente, apuntado=None):
    apuntado = apuntado or {}
    minimos = minimos_de(cfg)
    faltas = calcular_faltas(cuenta, huecos, minimos)
    hueco_de = {}
    for h in huecos:
        hueco_de.setdefault((h["modelo"], h["color"]), []).append(h["codigo"])
    claves = set(cuenta) | {tuple(k.rsplit(" ", 1)) for k in minimos} | set(apuntado)
    lineas = [f"STOCK DE TONER - {dt.datetime.now():%d/%m/%Y %H:%M:%S}  (fuente: {fuente})", "",
              f"{'MODELO':<16}{'COLOR':<10}{'HUECO':<12}{'HAY':>4}{'APUNT':>7}{'MIN':>5}  ESTADO", "-" * 66]
    no_cuadra = []
    for modelo, color in sorted(claves):
        clave = f"{modelo} {color}"
        hay = cuenta.get((modelo, color), 0)
        apunt = apuntado.get((modelo, color))
        minimo = minimos.get(clave)
        if clave in faltas:
            estado = "FALTA"
        elif apunt is not None and apunt != hay:
            estado = "NO CUADRA"
        elif minimo is not None:
            estado = "OK"
        else:
            estado = ""
        if apunt is not None and apunt != hay:
            no_cuadra.append(f"  - {clave}: apuntadas {apunt}, se ven {hay}")
        lineas.append(f"{modelo:<16}{color:<10}{','.join(hueco_de.get((modelo, color), [])):<12}{hay:>4}"
                      f"{'' if apunt is None else apunt:>7}{'' if minimo is None else minimo:>5}  {estado}")
    lineas += ["-" * 66, f"TOTAL CAJAS VISTAS: {sum(cuenta.values())}", ""]
    if faltas:
        lineas.append("!!! FALTA:")
        lineas += [f"  - {c}: {m}" for c, m in sorted(faltas.items())]
    else:
        lineas.append("Todo por encima del minimo.")
    if no_cuadra:
        lineas += ["", "NO CUADRA lo apuntado con lo que se ve:"] + no_cuadra
    if avisos_vision:
        lineas += ["", "REVISAR:"] + [f"  - {texto_aviso(t, n)}" for t, n in avisos_vision.items()]
    ok = sorted(k for k in minimos if k not in faltas)
    if ok:
        lineas += ["", "No falta: " + ", ".join(ok)]
    texto = "\n".join(lineas)
    (AQUI / "stock.txt").write_text(texto + "\n", encoding="utf-8")
    return texto


def suavizar(resultados):
    """Mediana de las últimas lecturas: si alguien pasa por delante no salta una alerta falsa."""
    rs = list(resultados)
    claves = set().union(*(r.cuenta for r in rs))
    cuenta = Counter({k: int(statistics.median([r.cuenta.get(k, 0) for r in rs])) for k in claves})
    huecos = []
    for h in rs[-1].huecos:
        iguales = [x for r in rs for x in r.huecos if x["codigo"] == h["codigo"]]
        huecos.append(dict(h, visto=int(statistics.median([x["visto"] for x in iguales])),
                           pedir=sum(x["pedir"] for x in iguales) * 2 > len(iguales)))
    veces = Counter(t for r in rs for t in r.avisos)
    avisos_v = {t: rs[-1].avisos.get(t, 1) for t, n in veces.items() if n * 2 > len(rs)}
    return +cuenta, huecos, avisos_v


def revisar_alertas(conn, cfg, cuenta, huecos, avisos_vision, racha, cubiertos):
    """Abre y cierra alertas en la base y avisa solo de los cambios."""
    faltas = calcular_faltas(cuenta, huecos, minimos_de(cfg))
    for clave, motivo in faltas.items():
        if datos.alerta_abrir(conn, "falta", clave, motivo):
            avisos.notificar(cfg, "Falta toner", f"{clave}: {motivo}", urgente=True, etiqueta="warning")
    for _t, clave, _m, _a in datos.alertas_abiertas(conn, "falta"):
        if clave not in faltas:
            datos.alerta_cerrar(conn, "falta", clave)
            avisos.notificar(cfg, "Toner repuesto", f"{clave} ya está por encima del mínimo",
                             etiqueta="white_check_mark")

    for texto in avisos_vision:
        if datos.alerta_abrir(conn, "revisar", texto, texto):
            avisos.notificar(cfg, "Revisar estanteria", texto, etiqueta="mag")
    for _t, clave, _m, _a in datos.alertas_abiertas(conn, "revisar"):
        if clave not in avisos_vision:
            datos.alerta_cerrar(conn, "revisar", clave)

    # Apuntado frente a visto: solo avisa si no cuadra varias lecturas seguidas.
    seguidas = (cfg.get("avisos") or {}).get("no_cuadra_lecturas", 3)
    for (modelo, color), apunt in datos.apuntado(conn).items():
        if (modelo, color) not in cubiertos and (modelo, color) not in cuenta:
            continue  # esta cámara no vigila ese producto
        clave = f"{modelo} {color}"
        visto = cuenta.get((modelo, color), 0)
        if visto != apunt:
            racha[clave] += 1
            msg = f"{clave}: apuntadas {apunt}, se ven {visto}"
            if racha[clave] >= seguidas and datos.alerta_abrir(conn, "no_cuadra", clave, msg):
                avisos.notificar(cfg, "No cuadra el stock", msg, etiqueta="question")
        else:
            racha[clave] = 0
            datos.alerta_cerrar(conn, "no_cuadra", clave)
    return faltas


def cubiertos_de(huecos):
    return {(h["modelo"], h["color"]) for h in huecos}


# ---------------------------------------------------------------- foto y carpeta
def modo_fotos(rutas, cfg, guardar, usar_huecos):
    total, huecos, avisos_v, leidas, rechazadas = Counter(), [], Counter(), set(), 0
    varias = len(rutas) > 1
    if varias:
        (AQUI / "anotadas").mkdir(exist_ok=True)
    for ruta in rutas:
        img = cv2.imread(str(ruta))
        if img is None:
            print(f"No puedo abrir {ruta}, la salto")
            continue
        res = vision.analizar(img, cfg, usar_huecos=usar_huecos)
        total += res.cuenta
        huecos += res.huecos
        avisos_v.update(res.avisos)
        leidas |= {e[0] for e in res.etiquetas}
        rechazadas += res.rechazadas
        destino = AQUI / "anotadas" / f"{Path(ruta).stem}.jpg" if varias else AQUI / "anotada.jpg"
        cv2.imwrite(str(destino), res.anotada)
        if varias:
            print(f"{Path(ruta).name}: {sum(res.cuenta.values())} cajas")
    conn = abrir_base(cfg)
    fuente = "fotos" if varias else Path(rutas[0]).name
    print(escribir_informe(total, huecos, dict(avisos_v), cfg, fuente, datos.apuntado(conn)))
    print(f"\nModelos leidos por OCR: {', '.join(sorted(leidas)) or 'ninguno'}"
          + (f" ({rechazadas} textos descartados por no estar en el catalogo)" if rechazadas else ""))
    if guardar:
        datos.guardar_lectura(conn, total, "fotos", cubiertos_de(huecos))
        revisar_alertas(conn, cfg, total, huecos, dict(avisos_v), Counter(), cubiertos_de(huecos))
        print("Guardado en la base de datos.")
    print("Guardado: stock.txt y " + ("la carpeta anotadas" if varias else "anotada.jpg"))


# ---------------------------------------------------------------- cámara
def abrir_camara(cfg):
    cam = cv2.VideoCapture(cfg["camara"], cv2.CAP_DSHOW)
    if not cam.isOpened():
        cam.release()
        return None
    cam.set(cv2.CAP_PROP_FRAME_WIDTH, cfg["resolucion"][0])
    cam.set(cv2.CAP_PROP_FRAME_HEIGHT, cfg["resolucion"][1])
    for _ in range(15):  # deja que ajuste la exposición
        cam.read()
    return cam


def esperar(segundos, ver):
    """Espera; con ventana abierta, devuelve True si se pulsa q."""
    if ver:
        return cv2.waitKey(int(segundos * 1000)) & 0xFF == ord("q")
    time.sleep(segundos)
    return False


def modo_camara(cfg, ver):
    conn = abrir_base(cfg)
    fuente = f"camara {cfg['camara']}"
    intervalo = cfg.get("intervalo_segundos", 60)
    limite_min = (cfg.get("avisos") or {}).get("sin_lecturas_minutos", 10)
    ultimas = deque(maxlen=max(1, cfg.get("lecturas_para_suavizar", 3)))
    racha = Counter()
    cam, ultimo_ok, avisado_sin_camara = None, time.time(), False
    print(f"Vigilando con la camara {cfg['camara']} cada {intervalo} s. Ctrl+C para parar.")
    try:
        while True:
            img = None
            if cam is None:
                cam = abrir_camara(cfg)
                if cam is None and not avisado_sin_camara:
                    print(f"No se abre la camara {cfg['camara']}. Si hay varias, prueba \"camara\": 1 "
                          "en config.json. Sigo intentandolo...")
                    avisado_sin_camara = True
            if cam is not None:
                for _ in range(5):  # descarta fotos viejas del buffer
                    cam.grab()
                ok, img = cam.read()
                if not ok:
                    img = None
                    cam.release()
                    cam = None
            if img is None:
                sin_imagen = (time.time() - ultimo_ok) / 60
                if sin_imagen >= limite_min and datos.alerta_abrir(
                        conn, "camara", fuente, f"sin imagen desde hace {int(sin_imagen)} min"):
                    avisos.notificar(cfg, "Camara sin imagen",
                                     f"La {fuente} no da imagen desde hace {int(sin_imagen)} min. "
                                     "Mientras tanto no se vigila el stock.", urgente=True, etiqueta="no_entry")
                if esperar(min(30, intervalo), ver):
                    break
                continue
            ultimo_ok, avisado_sin_camara = time.time(), False
            if datos.alerta_cerrar(conn, "camara", fuente):
                avisos.notificar(cfg, "Camara de nuevo en marcha", f"La {fuente} vuelve a dar imagen",
                                 etiqueta="white_check_mark")

            res = vision.analizar(img, cfg)
            ultimas.append(res)
            cuenta, huecos, avisos_v = suavizar(ultimas)
            cv2.imwrite(str(AQUI / "anotada.jpg"), res.anotada)  # se sobrescribe: no se guardan fotos
            cubiertos = cubiertos_de(huecos)
            datos.guardar_lectura(conn, cuenta, fuente, cubiertos)
            faltas = revisar_alertas(conn, cfg, cuenta, huecos, avisos_v, racha, cubiertos)
            escribir_informe(cuenta, huecos, avisos_v, cfg, fuente, datos.apuntado(conn))
            print(f"[{dt.datetime.now():%H:%M:%S}] {sum(cuenta.values())} cajas vistas; "
                  f"{len(faltas)} por debajo del minimo")
            if ver:
                esc = 900 / res.anotada.shape[1]
                cv2.imshow("stock (q para salir)", cv2.resize(res.anotada, None, fx=esc, fy=esc))
            if esperar(intervalo, ver):
                break
    except KeyboardInterrupt:
        pass
    finally:
        if cam is not None:
            cam.release()
        cv2.destroyAllWindows()
        print("Parado. Ultimo stock en stock.txt")


# ---------------------------------------------------------------- stock y movimientos
def modo_stock(cfg):
    conn = abrir_base(cfg)
    print(f"Ultima lectura: {datos.ultima_lectura(conn) or 'ninguna'}\n")
    print(f"{'MODELO':<16}{'COLOR':<10}{'VISTO':>6}{'APUNT':>7}{'MIN':>5}{'MAX':>5}  ESTADO")
    print("-" * 60)
    con_falta = {clave for _t, clave, _m, _a in datos.alertas_abiertas(conn, "falta")}
    for modelo, color, visto, apunt, minimo, maximo in datos.stock(conn):
        ref = visto if visto is not None else apunt
        if f"{modelo} {color}" in con_falta or (minimo is not None and ref is not None and ref < minimo):
            estado = "FALTA"
        elif visto is not None and apunt is not None and visto != apunt:
            estado = "NO CUADRA"
        else:
            estado = "OK" if minimo is not None and ref is not None else ""
        print(f"{modelo:<16}{color:<10}{'' if visto is None else visto:>6}{'' if apunt is None else apunt:>7}"
              f"{'' if minimo is None else minimo:>5}{'' if maximo is None else maximo:>5}  {estado}")
    abiertas = datos.alertas_abiertas(conn)
    print(f"\nAlertas abiertas: {len(abiertas)}")
    for tipo, clave, mensaje, abierta in abiertas:
        texto = mensaje if clave == mensaje else f"{clave}: {mensaje}"
        print(f"  - [{tipo}] {texto} (desde {abierta})")


def leer_producto(texto, cfg):
    partes = texto.strip().rsplit(" ", 1)
    if len(partes) != 2 or partes[1].lower() not in vision.COLORES:
        raise SystemExit(f'Escribe el modelo y el color, por ejemplo "C-EXV 55 cian". '
                         f"Colores: {', '.join(vision.COLORES)}")
    modelo = vision.modelo_de_texto(partes[0], {}) or partes[0].upper()
    catalogo = cfg.get("catalogo") or []
    if catalogo and modelo not in catalogo:
        raise SystemExit(f"{modelo} no esta en el catalogo de config.json. Anadelo a \"catalogo\" si es nuevo.")
    return modelo, partes[1].lower()


def modo_movimiento(tipo, args, cfg, usuario, nota):
    if tipo == "ajuste" and len(args) < 2:
        raise SystemExit('Para un ajuste di cuantas hay: --ajuste "C-EXV 55 cian" 8')
    modelo, color = leer_producto(args[0], cfg)
    cantidad = int(args[1]) if len(args) > 1 else 1
    conn = abrir_base(cfg)
    queda = datos.movimiento(conn, modelo, color, tipo, cantidad, usuario, nota)
    print(f"Apuntado: {tipo} de {modelo} {color}. Stock apuntado ahora: {queda}")


# ---------------------------------------------------------------- marcadores y huecos
def modo_marcadores(cfg):
    destino = AQUI / "marcadores_aruco.png"
    cv2.imwrite(str(destino), vision.hoja_marcadores(cfg.get("aruco", {})))
    print(f"Hoja guardada en {destino}.")
    print("Imprimela en A4 al 100 %, recorta los 4 marcadores dejando el borde blanco y pegalos en las "
          "esquinas de la zona que vigila la camara: 0 arriba-izquierda, 1 arriba-derecha, "
          "2 abajo-derecha, 3 abajo-izquierda. Luego pon \"activo\": true en \"aruco\" (config.json).")


def modo_definir_huecos(origen, cfg, ruta_cfg):
    if origen == "camara":
        cam = abrir_camara(cfg)
        ok, img = (cam.read() if cam is not None else (False, None))
        if cam is not None:
            cam.release()
        if not ok:
            raise SystemExit("No llega imagen de la camara")
    else:
        img = cv2.imread(origen)
        if img is None:
            raise SystemExit(f"No puedo abrir {origen}")
    ar = cfg.get("aruco", {})
    if ar.get("activo"):
        img, _vistos, ok = vision.enderezar(img, ar)
        if not ok:
            print("Aviso: no se ven los 4 marcadores; marco los huecos sobre la imagen sin enderezar.")
    alto, ancho = img.shape[:2]
    esc = min(1.0, 1400 / ancho, 850 / alto)
    vista = cv2.resize(img, None, fx=esc, fy=esc)
    print("Dibuja un rectangulo por hueco con el raton y pulsa ENTER o ESPACIO tras cada uno. "
          "Cuando acabes, pulsa ESC.")
    rois = cv2.selectROIs("Huecos: ENTER tras cada uno, ESC para terminar", vista, showCrosshair=False)
    cv2.destroyAllWindows()
    if len(rois) == 0:
        print("No se ha marcado ningun hueco.")
        return
    vw, vh = vista.shape[1], vista.shape[0]
    nuevos = []
    for i, (x, y, w, h) in enumerate(rois, 1):
        print(f"\nHueco {i} de {len(rois)}:")
        codigo = input("  Codigo (p. ej. E1-B2-H03): ").strip()
        modelo, color = leer_producto(input('  Modelo y color (p. ej. "C-EXV 55 cian"): '), cfg)
        minimo = input("  Minimo (vacio = sin minimo): ").strip()
        maximo = input("  Maximo (vacio = sin maximo): ").strip()
        prof = input("  Cajas en profundidad (vacio = 1): ").strip()
        nuevos.append({"codigo": codigo, "modelo": modelo, "color": color,
                       "rect": [round(x / vw, 4), round(y / vh, 4), round((x + w) / vw, 4), round((y + h) / vh, 4)],
                       "minimo": int(minimo) if minimo else None, "maximo": int(maximo) if maximo else None,
                       "profundidad": int(prof) if prof else 1})
    codigos = {n["codigo"] for n in nuevos}
    cfg["huecos"] = [h for h in cfg.get("huecos", []) if h["codigo"] not in codigos] + nuevos
    Path(ruta_cfg).write_text(json.dumps(cfg, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"\n{len(nuevos)} huecos guardados en config.json.")


# ---------------------------------------------------------------- arranque
def main():
    ap = argparse.ArgumentParser(description="Stock de toner con camara")
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--foto", help="analiza una foto")
    g.add_argument("--carpeta", help="analiza todas las fotos de una carpeta y las suma (ronda con el movil)")
    g.add_argument("--camara", action="store_true", help="vigila con la camara, guarda y avisa")
    g.add_argument("--stock", action="store_true", help="ensena el stock guardado y las alertas abiertas")
    g.add_argument("--entrada", nargs="+", metavar="PRODUCTO", help='"C-EXV 55 cian" 5')
    g.add_argument("--salida", nargs="+", metavar="PRODUCTO", help='"C-EXV 55 cian" [1]')
    g.add_argument("--ajuste", nargs="+", metavar="PRODUCTO", help='"C-EXV 55 cian" 8')
    g.add_argument("--marcadores", action="store_true", help="hoja con los 4 marcadores ArUco para imprimir")
    g.add_argument("--definir-huecos", metavar="FOTO", help='marca los huecos con el raton ("camara" = foto nueva)')
    ap.add_argument("--ver", action="store_true", help="con --camara, ensena la imagen marcada")
    ap.add_argument("--guardar", action="store_true", help="con --foto o --carpeta, guarda la lectura y avisa")
    ap.add_argument("--usuario", help="quien apunta el movimiento")
    ap.add_argument("--nota", help="nota del movimiento (cliente, impresora...)")
    ap.add_argument("--config", default=str(AQUI / "config.json"))
    a = ap.parse_args()
    cfg = cargar_config(a.config)

    if a.foto:
        modo_fotos([a.foto], cfg, a.guardar, usar_huecos=True)
    elif a.carpeta:
        rutas = sorted(p for p in Path(a.carpeta).iterdir() if p.suffix.lower() in EXTENSIONES)
        if not rutas:
            raise SystemExit(f"No hay fotos en {a.carpeta}")
        modo_fotos(rutas, cfg, a.guardar, usar_huecos=False)
    elif a.camara:
        modo_camara(cfg, a.ver)
    elif a.stock:
        modo_stock(cfg)
    elif a.entrada or a.salida or a.ajuste:
        tipo = "entrada" if a.entrada else "salida" if a.salida else "ajuste"
        modo_movimiento(tipo, a.entrada or a.salida or a.ajuste, cfg, a.usuario, a.nota)
    elif a.marcadores:
        modo_marcadores(cfg)
    else:
        modo_definir_huecos(a.definir_huecos, cfg, a.config)


if __name__ == "__main__":
    main()

"""Visión: marcas de color, OCR del modelo, huecos fijos, pegatina PEDIR y marcadores ArUco.

analizar(img, cfg) devuelve un Resultado con lo que se ve en UNA imagen. No guarda nada.
"""
import re
import statistics
from collections import Counter
from dataclasses import dataclass, field

import cv2
import numpy as np

COLORES = ("cian", "magenta", "amarillo", "negro")
DIBUJO = {"cian": (255, 200, 0), "magenta": (200, 0, 255), "amarillo": (0, 220, 255), "negro": (0, 255, 0)}
ESQUINAS_ARUCO = ("arriba-izquierda", "arriba-derecha", "abajo-derecha", "abajo-izquierda")


@dataclass
class Resultado:
    cuenta: Counter                                 # (modelo, color) -> cajas vistas
    huecos: list = field(default_factory=list)      # estado de cada hueco fijo
    avisos: dict = field(default_factory=dict)      # texto -> veces: cajas fuera de sitio, marcadores...
    etiquetas: list = field(default_factory=list)   # textos de modelo leídos por OCR
    rechazadas: int = 0                             # textos de modelo que no están en el catálogo
    anotada: np.ndarray = None                      # imagen con lo detectado dibujado
    enderezada: bool = False                        # True si se enderezó con los marcadores


# ---------------------------------------------------------------- marcas de color
def _componentes(mascara, cfg_marca, area_img):
    """(x, y, w, h, area) de cada mancha con forma de marca."""
    n, _, stats, _ = cv2.connectedComponentsWithStats(mascara, connectivity=8)
    area_max = cfg_marca["area_max_fraccion"] * area_img
    out = []
    for i in range(1, n):
        x, y, w, h, a = stats[i]
        if a < cfg_marca["area_min_px"] or a > area_max:
            continue
        if max(w, h) / max(1, min(w, h)) > cfg_marca["alargamiento_max"]:
            continue
        if a / float(w * h) < cfg_marca["relleno_min"]:
            continue
        out.append((int(x), int(y), int(w), int(h), int(a)))
    return out


def _rect_girado(trozo):
    """Área del rectángulo más pequeño, aunque esté girado, que cabe alrededor de la mancha."""
    _c, (a, b), _g = cv2.minAreaRect(cv2.findNonZero(trozo))
    return (a + 1) * (b + 1)


def _fondo(S, V, x, y, w, h):
    """Saturación y brillo (medianas) del borde que rodea la marca."""
    mg = max(3, int(max(w, h) * 0.6))
    x0, y0 = max(0, x - mg), max(0, y - mg)
    x1, y1 = min(S.shape[1], x + w + mg), min(S.shape[0], y + h + mg)
    s = S[y0:y1, x0:x1].astype(float)
    v = V[y0:y1, x0:x1].astype(float)
    s[y - y0:y - y0 + h, x - x0:x - x0 + w] = np.nan
    v[y - y0:y - y0 + h, x - x0:x - x0 + w] = np.nan
    return np.nanmedian(s), np.nanmedian(v)


def _mascara_color(H, S, V, r):
    m = np.zeros(H.shape, np.uint8)
    for hmin, hmax in r["h"]:
        m |= ((H >= hmin) & (H <= hmax)).astype(np.uint8)
    m &= ((S >= r["s_min"]) & (V >= r["v_min"])).astype(np.uint8)
    return cv2.morphologyEx(m * 255, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))


def igualar_luz(img):
    """La imagen como si la luz fuera blanca y pareja: así valen los mismos colores con poca luz o luz amarilla.

    Toma como blanco lo más claro y menos colorido (las cajas y la pared) y corrige también las zonas en sombra.
    """
    mini = cv2.resize(img, (320, max(1, round(320 * img.shape[0] / img.shape[1]))), interpolation=cv2.INTER_AREA)
    claro, vivo = mini.max(axis=2).astype(np.float32), mini.max(axis=2) - mini.min(axis=2).astype(np.float32)
    blanco = (vivo < 0.45 * claro) & (claro > 25)
    if blanco.mean() < 0.03:
        return img
    corte = np.percentile(claro[blanco], 70)
    if corte < 45:  # casi negro: no hay de dónde sacar
        return img
    tono = np.median(mini[blanco & (claro >= corte)].astype(np.float32), axis=0)
    # Sombras: el blanco de cada parte de la imagen, sin alejarse mucho del general.
    f, c = 5, 8
    local = np.full((f, c), corte, np.float32)
    for i, fila in enumerate(np.array_split(np.arange(mini.shape[0]), f)):
        for j, col in enumerate(np.array_split(np.arange(mini.shape[1]), c)):
            v = claro[np.ix_(fila, col)][blanco[np.ix_(fila, col)]]
            if v.size > 0.15 * len(fila) * len(col):
                local[i, j] = np.percentile(v, 75)
    local = np.clip(cv2.GaussianBlur(local, (3, 3), 0), 0.6 * corte, 1.3 * corte)
    local = cv2.resize(local, (img.shape[1], img.shape[0]), interpolation=cv2.INTER_LINEAR)
    k = np.float32(tono.max() / np.maximum(tono, 1))
    return np.clip(img * (215.0 / local[..., None]) * k, 0, 255).astype(np.uint8)


def buscar_marcas(img, cfg):
    """[(color, x, y, w, h, area)]: una marca = una caja."""
    img = igualar_luz(img)
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    H, S, V = cv2.split(hsv)
    area_img = img.shape[0] * img.shape[1]
    fondo = cfg["fondo"]
    marcas = []

    # Cian, magenta, amarillo: manchas de ese color con forma de marca y fondo blanco (la caja).
    # El fondo blanco descarta vigas naranjas, cartón, ropa, la transpaleta...
    for color, r in cfg["colores"].items():
        for x, y, w, h, a in _componentes(_mascara_color(H, S, V, r), cfg["marca"], area_img):
            fs, fv = _fondo(S, V, x, y, w, h)
            if fs <= fondo["s_max"] and fv >= fondo["v_min"]:
                marcas.append((color, x, y, w, h, a))

    # (+10: al igualar la luz, el negro impreso sube un poco.)
    # Negro: manchas oscuras compactas rodeadas de blanco, del tamaño de las otras marcas.
    areas = [m[5] for m in marcas]
    k = np.ones((3, 3), np.uint8)
    oscuro = cv2.morphologyEx(((V <= cfg["negro"]["v_max"] + 10).astype(np.uint8)) * 255, cv2.MORPH_OPEN, k)
    for x, y, w, h, a in _componentes(oscuro, cfg["marca"], area_img):
        if a < 0.7 * w * h and a < 0.78 * _rect_girado(oscuro[y:y + h, x:x + w]):
            continue  # las sombras y las letras no son un rectángulo macizo; una franja torcida sí
        if areas:
            med = statistics.median(areas)
            if not (0.35 * med <= a <= 2.5 * med):
                continue
        fs, fv = _fondo(S, V, x, y, w, h)
        if fs <= fondo["s_max"] and fv >= cfg["negro"]["fondo_v_min"]:
            marcas.append(("negro", x, y, w, h, a))
    return _sin_costados(marcas)


def _es_tapa(m, v):
    """True si m es la marca de la tapa de arriba de la caja cuya marca de frente es v: está pegada justo encima
    y aplastada. La de otra caja nunca queda tan cerca, porque hay dos bordes de cartón en medio."""
    _c, x, y, w, h, a = m
    _c, vx, vy, vw, vh, va = v
    largo = max(vw, vh)
    aire = (vy - y - h - 1) / largo  # un píxel de margen: con marcas pequeñas se nota
    return (w > h and vh > 1.3 * vw and -0.15 <= aire and (aire < 0.13 and a < 1.3 * va or aire < 0.21 and a < 0.9 * va)
            and abs(x + w / 2 - vx - vw / 2) < 2 * largo)


def _es_trozo(m, v):
    """True si m es un trocito de la franja v, que se ha partido por los puntos blancos que lleva dibujados."""
    _c, x, y, w, h, a = m
    _c, vx, vy, vw, vh, va = v
    dx, dy = max(vx - x - w, x - vx - vw), max(vy - y - h, y - vy - vh)
    return a < 0.35 * va and max(dx, dy) < 0.3 * min(vw, vh) and min(dx, dy) < -0.5 * min(vw, vh, w, h)


def _sin_costados(marcas):
    """Las cajas llevan la marca también en el costado: si asoma, se ve mucho más pequeña que las de su montón."""
    marcas = [m for m in marcas if not any(_es_tapa(m, v) for v in marcas if v is not m and v[0] == m[0])]
    largos = [max(m[3], m[4]) for m in marcas]
    if len(largos) >= 8:  # algo del mismo color pero mucho más grande que las marcas no es una caja
        tope = 2 * statistics.median(largos)
        marcas = [m for m in marcas if max(m[3], m[4]) <= tope]
    marcas = [m for m in marcas if not any(_es_trozo(m, v) for v in marcas if v is not m and v[0] == m[0])]
    out = []
    for m in marcas:
        cx, cy, alcance = m[1] + m[3] / 2, m[2] + m[4] / 2, 6 * max(m[3], m[4])
        vecinas = [v[5] for v in marcas if v is not m and v[0] == m[0]
                   and abs(v[1] + v[3] / 2 - cx) < alcance and abs(v[2] + v[4] / 2 - cy) < alcance]
        if len(vecinas) < 3 or m[5] >= 0.5 * statistics.median(vecinas):
            out.append(m)
    return out


# ---------------------------------------------------------------- OCR del modelo
_OCR = None


def _motor_ocr():
    global _OCR
    if _OCR is None:
        from rapidocr_onnxruntime import RapidOCR
        _OCR = RapidOCR()
    return _OCR


def modelo_de_texto(txt, alias):
    t = txt.upper().replace(" ", "").replace("_", "-")
    for clave, modelo in alias.items():
        if clave.upper().replace(" ", "") in t:
            return modelo
    # C-EXV 55, C-EXV51L, C-EXVSIL (S->5, I->1), C-XV49 (sin E), C-EXV 1007...
    m = re.search(r"C-?E?[XK][VY]-?([0-9SIOTBZ]+)(L?)", t)
    if m:
        crudo, cambio = m.group(1), str.maketrans("SIOTBZ", "510182")
        num = crudo[:2].translate(cambio)
        for ch in crudo[2:4]:  # 3.º y 4.º carácter solo si son números de verdad
            if not ch.isdigit():
                break
            num += ch
        resto = t[m.start(1) + len(num):]
        if len(num) == 3 and num[2] in "12":  # no hay modelos de tres cifras: es la L de «51L»
            num, resto = num[:2], "L"
        if num.isdigit() and num[0] != "0" and len(num) != 3:
            return f"C-EXV {num}" + ("L" if resto.startswith("L") else "")
    m = re.search(r"(?:^|[^A-Z0-9])T([O01][0-9OI])(L?)(?:$|[^A-Z0-9])", txt.upper())
    if m:
        return f"T{m.group(1).translate(str.maketrans('OI', '01'))}{m.group(2)}"
    return None


_CIFRA = str.maketrans("SITOQDZBGA!|", "511000286411")


def modelo_de_etiqueta(txt, alias):
    """(modelo, claro). Para un texto que ya se sabe que está donde va el modelo: perdona que se lea mal el
    «C-EXV» («COXVS1L», «CIXV5I») y las cifras que parecen letras. claro=False si ha habido que suponer algo."""
    limpio = re.sub(r"[^A-Z0-9!|]", "", txt.upper())
    m = re.fullmatch(r"[A-Z0-9]{0,4}?(EX|EK|X|K|OX|IX|DX|LX|EO|O|D|E)[VYW]([A-Z0-9!|]{2,4})", limpio)
    if m:
        crudo = m.group(2)
        num = crudo[0].translate(_CIFRA)
        if crudo[1] in "HU" and num == "5":   # la «1L» pegada parece una H o una U
            return "C-EXV 51L", False
        num += "1" if crudo[1] == "L" else crudo[1].translate(_CIFRA)
        resto = crudo[2:]
        if num.isdigit() and num[0] != "0":
            if num == "10" and resto[:1] in ("0", "O"):  # el único de cuatro cifras
                return "C-EXV 1007", len(resto) == 2
            if len(resto) == 2 and (num + resto).isdigit():
                return f"C-EXV {num}{resto}", False
            larga = resto[:1] == "L" or (num == "51" and resto[:1] in tuple("1I!|TU"))
            return f"C-EXV {num}" + ("L" if larga else ""), limpio.startswith("CEXV") and len(resto) <= 1
    modelo = modelo_de_texto(txt, alias)
    if modelo and re.fullmatch(r"C-EXV \dL?", modelo):  # una cifra sola: casi siempre falta la otra
        return modelo, False
    return modelo, True


def leer_etiquetas(img, cfg):
    """([(modelo, cx, cy, texto)], rechazadas). Con catálogo, un modelo que no está en él se descarta:
    así un error del OCR nunca inventa un tóner."""
    esc = cfg.get("ocr_escala", 1.0)
    catalogo = set(cfg.get("catalogo") or [])
    grande = cv2.resize(img, None, fx=esc, fy=esc, interpolation=cv2.INTER_CUBIC) if esc != 1 else img
    alto = grande.shape[0]
    pasadas = [(grande, False)]
    if cfg.get("ocr_girado", True):  # también las etiquetas en vertical (cajas de pie)
        pasadas.append((cv2.rotate(grande, cv2.ROTATE_90_CLOCKWISE), True))
    etiquetas, rechazadas = [], 0
    for imagen, girada in pasadas:
        res, _ = _motor_ocr()(imagen)
        for caja, texto, _conf in res or []:
            modelo = modelo_de_texto(texto, cfg.get("alias_texto", {}))
            if not modelo:
                continue
            if catalogo and modelo not in catalogo:
                rechazadas += 1
                continue
            p = np.array(caja, dtype=float)
            if girada:  # deshace el giro: (x', y') -> (y', alto-1-x')
                p = np.stack([p[:, 1], alto - 1 - p[:, 0]], axis=1)
            p /= esc
            etiquetas.append((modelo, float(p[:, 0].mean()), float(p[:, 1].mean()), texto))
    return etiquetas, rechazadas


def asignar_modelos(marcas, etiquetas, factor):
    """(modelos, directos): el modelo de cada marca (o None) y si salió de leer SU etiqueta.

    1) Cada etiqueta leída se empareja con UNA marca, la más cercana (por orden de distancia).
    2) Una marca sin etiqueta copia el modelo de la marca del MISMO color más cercana que ya
       lo tenga: en la estantería las cajas iguales van juntas. Así una marca magenta nunca
       se queda con la etiqueta de una caja negra vecina.
    """
    centros = [(x + w / 2, y + h / 2, max(w, h)) for _c, x, y, w, h, _a in marcas]
    modelos = [None] * len(marcas)
    directos = [False] * len(marcas)

    pares = []
    for i, (cx, cy, lado) in enumerate(centros):
        for j, (_mod, ex, ey, _t) in enumerate(etiquetas):
            d = ((ex - cx) ** 2 + (ey - cy) ** 2) ** 0.5
            if d < factor * lado:
                pares.append((d, i, j))
    usadas = set()
    for _d, i, j in sorted(pares):
        if modelos[i] is None and j not in usadas:
            modelos[i] = etiquetas[j][0]
            directos[i] = True
            usadas.add(j)

    for _vuelta in range(5):
        cambio = False
        for i, (cx, cy, lado) in enumerate(centros):
            if modelos[i] is not None:
                continue
            mejor, d_mejor = None, 2 * factor * lado
            for k, (kx, ky, _l) in enumerate(centros):
                if modelos[k] is not None and marcas[k][0] == marcas[i][0]:
                    d = ((kx - cx) ** 2 + (ky - cy) ** 2) ** 0.5
                    if d < d_mejor:
                        mejor, d_mejor = modelos[k], d
            if mejor:
                modelos[i] = mejor
                cambio = True
        if not cambio:
            break
    return modelos, directos


# ---------------------------------------------------------------- marcadores ArUco
def _detector_aruco(cfg_aruco):
    nombre = cfg_aruco.get("diccionario", "DICT_4X4_50")
    dic = cv2.aruco.getPredefinedDictionary(getattr(cv2.aruco, nombre))
    return dic, cv2.aruco.ArucoDetector(dic, cv2.aruco.DetectorParameters())


def enderezar(img, cfg_aruco):
    """Busca los marcadores 0-3 en las esquinas de la zona y endereza la imagen a un rectángulo fijo.

    Devuelve (imagen, ids_vistos, enderezada). Si faltan marcadores, la imagen es la original. En los
    dos casos los marcadores se tapan de blanco para que no se cuenten como marcas negras.
    """
    _dic, det = _detector_aruco(cfg_aruco)
    esquinas, ids, _ = det.detectMarkers(img)
    vistos = {} if ids is None else {int(i): c.reshape(4, 2) for i, c in zip(ids.flatten(), esquinas)}
    limpia = img.copy()
    for c in vistos.values():
        cv2.fillConvexPoly(limpia, _agrandar(c, 1.25).astype(np.int32), (255, 255, 255))
    if not all(k in vistos for k in range(4)):
        return limpia, sorted(vistos), False
    # La esquina de fuera de cada marcador: la 0 del marcador 0 (arriba-izquierda), la 1 del 1...
    origen = np.float32([vistos[k][k] for k in range(4)])
    W, H = cfg_aruco.get("salida", [1600, 1000])
    destino = np.float32([[0, 0], [W - 1, 0], [W - 1, H - 1], [0, H - 1]])
    M = cv2.getPerspectiveTransform(origen, destino)
    return cv2.warpPerspective(limpia, M, (W, H), borderValue=(255, 255, 255)), sorted(vistos), True


def _agrandar(poligono, factor):
    centro = poligono.mean(axis=0)
    return centro + (poligono - centro) * factor


def hoja_marcadores(cfg_aruco):
    """Imagen A4 (150 ppp) con los marcadores 0-3 para imprimir y recortar."""
    dic, _det = _detector_aruco(cfg_aruco)
    hoja = np.full((1754, 1240), 255, np.uint8)
    lado = 470  # ~8 cm a 150 ppp
    for i in range(4):
        fila, col = divmod(i, 2)
        x, y = 90 + col * 590, 150 + fila * 800
        hoja[y:y + lado, x:x + lado] = cv2.aruco.generateImageMarker(dic, i, lado)
        texto = f"{i}  {ESQUINAS_ARUCO[i].upper()}"
        cv2.putText(hoja, texto, (x, y + lado + 60), cv2.FONT_HERSHEY_SIMPLEX, 1.1, 0, 2)
    cv2.putText(hoja, "Marcadores para la zona de la camara (no cortar el borde blanco)", (90, 90),
                cv2.FONT_HERSHEY_SIMPLEX, 0.9, 0, 2)
    return hoja


# ---------------------------------------------------------------- huecos fijos
def _rect_px(rect, ancho, alto):
    x0, y0, x1, y1 = rect
    return int(x0 * ancho), int(y0 * alto), int(x1 * ancho), int(y1 * alto)


def pegatina_visible(hsv, rect_px, cfg_p):
    """True si en el hueco se ve la pegatina PEDIR (un color que las cajas no tienen)."""
    x0, y0, x1, y1 = rect_px
    trozo = hsv[y0:y1, x0:x1]
    if trozo.size == 0:
        return False
    H, S, V = cv2.split(trozo)
    return float(_mascara_color(H, S, V, cfg_p).mean()) / 255 >= cfg_p["fraccion_visible"]


def modelo_por_zona(cx, cy, ancho, alto, zonas):
    for z in zonas:
        x0, y0, x1, y1 = _rect_px(z["rect"], ancho, alto)
        if x0 <= cx <= x1 and y0 <= cy <= y1:
            return z["modelo"]
    return None


def quitar_ignoradas(marcas, cfg, ancho, alto):
    """Sin las manchas que la persona ha dicho que no son tóner (cfg["ignorar"]: color y zona)."""
    zonas = [(z["color"], _rect_px(z["rect"], ancho, alto)) for z in cfg.get("ignorar", [])]
    return [m for m in marcas if not any(
        m[0] == c and r[0] <= m[1] + m[3] / 2 <= r[2] and r[1] <= m[2] + m[4] / 2 <= r[3] for c, r in zonas)]


def buscador_de_huecos(huecos, ancho, alto, marcas):
    """Función (x, y, color) -> (hueco o None, es_de_su_color).

    Una caja va al hueco de su color que la contiene o, si no hay, al de su color que esté pegado: al apilar más
    cajas se salen un poco. Solo si no hay ninguno de su color cuenta como caja en el hueco de otro.
    """
    lados = [max(m[3], m[4]) for m in marcas]
    lado = statistics.median(lados) if lados else 0
    alcance, borde = 5 * lado, 1.4 * lado
    rects = [(h, _rect_px(h["rect"], ancho, alto)) for h in huecos]

    def buscar(cx, cy, color):
        mejor, d_mejor, ajeno, tam = None, alcance, None, 0
        for h, (x0, y0, x1, y1) in rects:
            d = max(x0 - cx, cx - x1, 0) + max(y0 - cy, cy - y1, 0)
            if h["color"] == color:
                if d > d_mejor or (mejor is None and d >= alcance):
                    continue
                # Dos sitios del mismo color que se pisan: manda el que tenía una caja más cerca de aquí.
                sitio = min((abs(px * ancho - cx) + abs(py * alto - cy) for px, py in h.get("puntos") or ()),
                            default=(x1 - x0 + y1 - y0) / 2)
                if mejor is None or d < d_mejor or sitio < tam:
                    mejor, d_mejor, tam = h, d, sitio
            elif ajeno is None and x0 + borde < cx < x1 - borde and y0 + borde < cy < y1 - borde:
                ajeno = h
        return (mejor, True) if mejor is not None else (ajeno, False)
    return buscar


# ---------------------------------------------------------------- análisis de una imagen
def analizar(img, cfg, usar_huecos=True, etiquetas=None):
    """etiquetas: los textos ya leídos de ESTA imagen, para no leerlos otra vez."""
    avisos = Counter()
    enderezada = False
    ar = cfg.get("aruco", {})
    if ar.get("activo"):
        img, vistos, enderezada = enderezar(img, ar)
        if not enderezada:
            faltan = [ESQUINAS_ARUCO[i] for i in range(4) if i not in vistos]
            avisos[f"No veo los marcadores de: {', '.join(faltan)}. Uso la imagen sin enderezar "
                   "(los huecos pueden no cuadrar)"] += 1

    alto, ancho = img.shape[:2]
    marcas = quitar_ignoradas(buscar_marcas(img, cfg), cfg, ancho, alto)
    if etiquetas is not None:
        catalogo = set(cfg.get("catalogo") or [])
        etiquetas, rechazadas = [e for e in etiquetas if not catalogo or e[0] in catalogo], 0
    else:
        etiquetas, rechazadas = leer_etiquetas(img, cfg) if cfg.get("ocr", True) else ([], 0)
    modelos, directos = asignar_modelos(marcas, etiquetas, cfg["marca"]["distancia_etiqueta"])

    huecos_cfg = cfg.get("huecos", []) if usar_huecos else []
    huecos = [{"codigo": h["codigo"], "modelo": h["modelo"], "color": h["color"],
               "minimo": h.get("minimo"), "maximo": h.get("maximo"), "profundidad": h.get("profundidad", 1),
               "rect_px": _rect_px(h["rect"], ancho, alto), "marcas": 0, "visto": 0, "pedir": False}
              for h in huecos_cfg]

    por_codigo = {h["codigo"]: h for h in huecos}
    buscar = buscador_de_huecos(huecos_cfg, ancho, alto, marcas)

    cuenta = Counter()
    anotada = img.copy()
    for (color, x, y, w, h, _a), modelo, directo in zip(marcas, modelos, directos):
        cx, cy = x + w / 2, y + h / 2
        cual, _suyo = buscar(cx, cy, color)
        hu = por_codigo[cual["codigo"]] if cual else None
        if hu is not None:
            if directo and color == hu["color"] and modelo.removesuffix("L") != hu["modelo"].removesuffix("L"):  # la L se pierde al leer
                avisos[f"En el sitio de {hu['modelo']} {hu['color']} hay una caja que pone {modelo}"] += 1
            if color == hu["color"]:
                hu["marcas"] += 1
            elif color == "negro":
                pass  # el negro es la marca menos fiable (sombras, bordes): en un hueco de color no cuenta
            else:
                avisos[f"Hay una caja de {color} en el sitio de {hu['modelo']} {hu['color']}"] += 1
                cuenta[(modelo or hu["modelo"], color)] += 1
        else:
            modelo = modelo or modelo_por_zona(cx, cy, ancho, alto, cfg.get("zonas", [])) or "SIN IDENTIFICAR"
            cuenta[(modelo, color)] += 1
        cv2.rectangle(anotada, (x - 2, y - 2), (x + w + 2, y + h + 2), DIBUJO[color], 2)

    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV) if huecos else None
    cfg_p = cfg.get("pegatina_pedir", {})
    for hu in huecos:
        hu["visto"] = hu["marcas"] * hu["profundidad"]
        cuenta[(hu["modelo"], hu["color"])] += hu["visto"]
        hu["pedir"] = bool(cfg_p.get("activa")) and pegatina_visible(hsv, hu["rect_px"], cfg_p)
        mal = hu["pedir"] or (hu["minimo"] is not None and hu["visto"] < hu["minimo"])
        x0, y0, x1, y1 = hu["rect_px"]
        tono = (0, 0, 255) if mal else (0, 170, 0)
        cv2.rectangle(anotada, (x0, y0), (x1, y1), tono, 2)
        rotulo = f"{hu['codigo']} {hu['visto']}" + (" PEDIR" if hu["pedir"] else "")
        cv2.putText(anotada, rotulo, (x0 + 4, y0 + 18), cv2.FONT_HERSHEY_SIMPLEX, 0.55, tono, 2)
    for mod, ex, ey, _t in etiquetas:
        cv2.putText(anotada, mod, (int(ex) - 30, int(ey)), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 0, 255), 2)
    for z in cfg.get("zonas", []):
        x0, y0, x1, y1 = _rect_px(z["rect"], ancho, alto)
        if x1 > x0 and y1 > y0:
            cv2.rectangle(anotada, (x0, y0), (x1, y1), (0, 128, 255), 2)
            cv2.putText(anotada, z["modelo"], (x0 + 5, y0 + 20), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 128, 255), 2)

    return Resultado(cuenta=+cuenta, huecos=huecos, avisos=dict(avisos), etiquetas=etiquetas,
                     rechazadas=rechazadas, anotada=anotada, enderezada=enderezada)

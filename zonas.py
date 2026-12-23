"""La app se configura sola: lee las cajas, las agrupa y propone qué tóner hay en cada sitio.

También sabe si la cámara se ha movido (y lo corrige), si está a oscuras y si hay alguien delante.
"""
import statistics
from collections import Counter

import cv2
import numpy as np

import vision


# ---------------------------------------------------------------- lectura caja por caja
LARGO = 96            # a cuántos píxeles se amplía el lado largo de cada marca
CELDA = (384, 156)    # el trozo de cada caja: la marca en el centro y sitio para su etiqueta a cada lado
COLUMNAS, FILAS = 3, 8


def _recortes(marcas):
    """[(marca, largo, girada)]: qué trozos hay que leer. En estas cajas el texto va siempre atravesado a la franja
    de color, así que la franja dice si la caja está derecha o tumbada. Un punto redondo no lo dice: las dos."""
    franjas = [max(m[3], m[4]) for m in marcas if max(m[3], m[4]) > 1.5 * min(m[3], m[4])]
    medio = statistics.median(franjas) if franjas else None
    out = []
    for i, (_c, _x, _y, w, h, _a) in enumerate(marcas):
        lado = max(w, h)
        if lado < 1.35 * min(w, h):  # redonda o cortada
            largo = 2.6 * lado if medio is None or lado < 0.6 * medio else medio
            out += [(i, largo, False), (i, largo, True)]
        else:
            out.append((i, min(max(lado, 0.8 * medio), 1.35 * medio), w > h))
    return out


def _leer_lamina(img, marcas, recortes, largo_px, alias):
    """Junta los trozos en una lámina, la lee del derecho y del revés y da [(marca, modelo, seguridad, texto)]."""
    k = largo_px / LARGO
    an, al = round(CELDA[0] * k), round(CELDA[1] * k)
    filas = -(-len(recortes) // COLUMNAS)
    lamina = np.full((filas * (al + 8), COLUMNAS * (an + 8), 3), 255, np.uint8)
    for n, (i, largo, girada) in enumerate(recortes):
        _c, x, y, w, h, _a = marcas[i]
        e = largo_px / largo
        cx, cy = x + w / 2, y + h / 2
        if girada:  # un cuarto de vuelta, para que el texto quede tumbado
            M = np.float32([[0, e, an / 2 - e * cy], [-e, 0, al / 2 + e * cx]])
        else:
            M = np.float32([[e, 0, an / 2 - e * cx], [0, e, al / 2 - e * cy]])
        f, c = divmod(n, COLUMNAS)
        trozo = cv2.warpAffine(img, M, (an, al), flags=cv2.INTER_CUBIC if e > 0.8 else cv2.INTER_AREA,
                               borderMode=cv2.BORDER_REPLICATE)
        lamina[f * (al + 8):f * (al + 8) + al, c * (an + 8):c * (an + 8) + an] = trozo
    # De cada caja solo interesa una línea, la del modelo: se buscan todas y se leen las que están en su sitio.
    motor = vision._motor_ocr()
    lineas, _ = motor.auto_text_det(lamina)
    trozos, de_quien = [], []
    for p in [] if lineas is None else lineas:
        cx, cy = p.mean(axis=0)
        c, f = int(cx // (an + 8)), int(cy // (al + 8))
        n = f * COLUMNAS + c
        if c >= COLUMNAS or n >= len(recortes):
            continue
        lejos = abs(cx - c * (an + 8) - an / 2) / largo_px
        baja = (cy - f * (al + 8) - al / 2) / largo_px
        if not 0.35 < lejos < 1.5 or abs(baja) > 0.62 or np.linalg.norm(p[3] - p[0]) < 0.12 * largo_px:
            continue
        # El modelo va un poco por debajo del centro de la franja. Si sale por encima, la caja está del revés.
        recorte = motor.get_crop_img_list(lamina, [p.astype(np.float32)])[0]
        for reves in (False, True):
            if (-baja if reves else baja) > -0.12:
                trozos.append(cv2.rotate(recorte, cv2.ROTATE_180) if reves else recorte)
                de_quien.append((n, lejos, -cx if reves else cx, -cy if reves else cy, reves, recorte.shape[1]))
    if not trozos:
        return []
    leidas, _ = motor.text_rec(trozos)
    lineas = [(*q, r[0], float(r[1])) for q, r in zip(de_quien, leidas)]
    out = []
    for n, lejos, cx, cy, reves, largo, texto, seg in lineas:
        if texto.upper().rstrip(" -").endswith(("EXV", "EXY")):  # «C-EXV» y «51L» en dos trozos
            sigue = [q for q in lineas if q[0] == n and q[4] == reves and 0 < q[2] - cx < 1.3 * largo_px
                     and abs(q[3] - cy) < 0.12 * largo_px]
            if sigue:
                q = min(sigue, key=lambda q: q[2])
                texto, seg = texto + " " + q[6], min(seg, q[7])
        modelo, claro = vision.modelo_de_etiqueta(texto, alias)
        if modelo:
            seg *= 1 if claro else 0.8
            # La etiqueta de esta caja está a ~0,95 veces el largo de la franja; la de la vecina, más lejos.
            out.append((recortes[n][0], modelo, seg - 0.6 * max(0, lejos - 1.2), texto))
    return out


def leer_cajas(img, marcas, cfg, progreso=lambda hecho, total: None):
    """{marca: (modelo, seguridad 0-1, texto)}. Lee caja por caja, y otra vez con otro tamaño las que no salen o
    salen dudosas. Tarda 5-40 s según el equipo: no es para cada lectura."""
    img = vision.igualar_luz(img)
    alias = cfg.get("alias_texto", {})
    todos = _recortes(marcas)
    votos = {}
    por_lamina = COLUMNAS * FILAS
    pasadas = [(LARGO, 0.0), (int(LARGO * 0.7), 0.9), (int(LARGO * 1.35), 0.9)]
    total = 2 * -(-len(todos) // por_lamina)
    hecho = 0
    for largo_px, minima in pasadas:
        faltan = [r for r in todos if largo_px == LARGO or _mejor(votos.get(r[0]))[1] < minima]
        for k in range(0, len(faltan), por_lamina):
            progreso(min(hecho, total - 1), total)
            for i, modelo, seg, texto in _leer_lamina(img, marcas, faltan[k:k + por_lamina], largo_px, alias):
                votos.setdefault(i, []).append((modelo, seg, texto))
            hecho += 1
    return {i: _mejor(v) for i, v in votos.items()}


def _mejor(votos):
    """(modelo, seguridad, texto) de lo leído en una caja. Si las lecturas no coinciden, baja la seguridad."""
    if not votos:
        return None, 0.0, ""
    suma = Counter()
    for modelo, seg, _t in votos:
        suma[modelo] += max(0.0, seg)
    modelo = max(suma, key=suma.get)
    seg = max(s for m, s, _t in votos if m == modelo)
    corto = sum(v for m, v in suma.items() if m != modelo and _incompleto(m, modelo))  # no contradice, solo es menos
    return modelo, seg * suma[modelo] / max(1e-6, sum(suma.values()) - corto), next(t for m, _s, t in votos if m == modelo)


def _incompleto(a, b):
    """True si `a` es `b` a medio leer: «C-EXV 5» de «C-EXV 55», o «C-EXV 51» de «C-EXV 51L»."""
    return a != b and b.startswith(a.removesuffix("L") if len(a.removesuffix("L")) == 7 else a)


def leer_a_fondo(img, marcas, cfg, progreso=lambda hecho, total: None):
    """[(modelo, x, y, texto)] con la posición de la marca de su caja. Solo lo leído con seguridad."""
    return [(mod, marcas[i][1] + marcas[i][3] / 2, marcas[i][2] + marcas[i][4] / 2, texto)
            for i, (mod, seg, texto) in leer_cajas(img, marcas, cfg, progreso).items() if seg >= SEGURO]


# ---------------------------------------------------------------- propuestas
SEGURO = 0.75         # a partir de aquí una lectura vale por sí sola


def _grupos(puntos, distancia):
    """Índices de los puntos agrupados: dos van juntos si están a menos de `distancia` (o unidos por otros)."""
    sin, out = set(range(len(puntos))), []
    while sin:
        grupo, frente = [], [sin.pop()]
        while frente:
            i = frente.pop()
            grupo.append(i)
            cerca = {j for j in sin if np.hypot(puntos[i][0] - puntos[j][0], puntos[i][1] - puntos[j][1]) < distancia}
            sin -= cerca
            frente += cerca
        out.append(sorted(grupo))
    return out


def _votar(votos, color, conocidos):
    """El modelo más leído. Si se confunden «51» y «51L», gana el que exista en ese color; si no, el de la L,
    porque la L se pierde al leer pero no se inventa."""
    if not votos:
        return None
    modelo = votos.most_common(1)[0][0]
    corto, largo = modelo.removesuffix("L"), modelo.removesuffix("L") + "L"
    if (corto, color) in conocidos and (largo, color) not in conocidos:
        return corto
    if (largo, color) in conocidos and (corto, color) not in conocidos:
        return largo
    if votos[largo] and votos[largo] >= 0.34 * (votos[corto] + votos[largo]):
        return largo
    return modelo


def _parecidos(a, b):
    """True si un modelo puede ser el otro mal leído: cambia una sola cifra o letra."""
    a, b = a.removesuffix("L"), b.removesuffix("L")
    return a == b or (len(a) == len(b) and sum(x != y for x, y in zip(a, b)) == 1)


def _repartir(ids, centros, leido, caja, conocidos, solo_cerca=False):
    """{modelo sin L o None: marcas} de un grupo de cajas del mismo color que se tocan."""
    base = {i: leido[i][0].removesuffix("L") for i in ids if i in leido}
    peso = {i: leido[i][1] for i in base}

    def dist(i, j):  # las cajas iguales se apilan: la de arriba dice más que la de al lado
        return np.hypot(1.5 * (centros[i][0] - centros[j][0]), centros[i][1] - centros[j][1])
    # Una lectura rara rodeada de cajas que dicen otra cosa parecida es un error del lector.
    for _vuelta in range(2):
        nueva = {}
        for i in base:
            votos = Counter()
            for j in base:
                if j != i and dist(i, j) < 3 * caja:
                    votos[base[j]] += peso[j]
            for otro, fuerza in votos.most_common(2):
                if otro != base[i] and (_incompleto(base[i], otro) or (
                        _parecidos(otro, base[i]) and fuerza > (1.8 if votos[base[i]] < 0.5 else 2.5) * (peso[i] + votos[base[i]]))):
                    nueva[i] = otro
                    break
        base.update(nueva)
    # Lo dudoso, si nadie más lo confirma, no vale: es mejor preguntar que equivocarse.
    suma, mejor = Counter(), Counter()
    for i, m in base.items():
        suma[m] += peso[i]
        mejor[m] = max(mejor[m], peso[i])
    vale = {m for m in suma if (mejor[m] >= SEGURO or suma[m] >= 1.5) and (len(m) > 7 or m[:5] != "C-EXV" or m in conocidos)}
    veces = Counter(base.values())
    # Varias cajas que dicen lo mismo a medias («C-EXV 5») no son del modelo de al lado: se preguntan aparte.
    base = {i: m if m in vale else None for i, m in base.items()
            if m in vale or (veces[m] >= 2 and suma[m] >= 1)}
    partes = {}
    for i in ids:
        j = min(base, default=None, key=lambda j: dist(i, j))
        if solo_cerca and i not in base and j is not None and dist(i, j) > 1.4 * caja:
            j = None  # el negro se confunde con sombras: sin leer y lejos de las leídas, no se da por bueno
        partes.setdefault(base[j] if j is not None else None, []).append(i)
    return partes


def fuera_de_zona(marcas, cfg, ancho, alto):
    """Las marcas que no son de ningún hueco ni están en un sitio que se dijo que no es tóner."""
    buscar = vision.buscador_de_huecos(cfg.get("huecos", []), ancho, alto, marcas)
    return [m for m in marcas if buscar(m[1] + m[3] / 2, m[2] + m[4] / 2, m[0])[0] is None]


def _separar(props):
    """Dos sitios del mismo color pegados: cada uno llega hasta la mitad del hueco que hay entre sus cajas."""
    for n, a in enumerate(props):
        for b in props[n + 1:]:
            if a["color"] != b["color"]:
                continue
            ra, rb = a["rect"], b["rect"]
            if min(ra[2], rb[2]) <= max(ra[0], rb[0]) or min(ra[3], rb[3]) <= max(ra[1], rb[1]):
                continue
            opciones = []
            for eje in (0, 1):
                for p, q in ((a, b), (b, a)):
                    fin, ini = max(v[eje] for v in p["puntos"]), min(v[eje] for v in q["puntos"])
                    if ini > fin:
                        opciones.append((ini - fin, eje, p, q, (ini + fin) / 2))
            if opciones:
                _d, eje, p, q, medio = max(opciones, key=lambda o: o[0])
                p["rect"][eje + 2] = round(min(p["rect"][eje + 2], medio), 4)
                q["rect"][eje] = round(max(q["rect"][eje], medio), 4)


def proponer(img, cfg, conocidos=(), progreso=lambda hecho, total: None, leer=True):
    """[dict(modelo, color, rect, puntos, leidas, caja)] con lo que hay en la imagen y no está ya en un hueco.

    modelo es None si no se ha podido leer: entonces hay que preguntarlo. caja: lo que mide una caja en píxeles.
    """
    alto, ancho = img.shape[:2]
    marcas = vision.quitar_ignoradas(vision.buscar_marcas(img, cfg), cfg, ancho, alto)
    marcas = fuera_de_zona(marcas, cfg, ancho, alto)
    if not marcas:
        return []
    leido = leer_cajas(img, marcas, cfg, progreso) if leer else {}
    centros = [(m[1] + m[3] / 2, m[2] + m[4] / 2) for m in marcas]
    # Cada caja mide unas 2,2 veces el largo de su franja (y 5,7 veces su punto, si la marca es redonda).
    cajas = [2.2 * max(m[3], m[4]) if max(m[3], m[4]) > 1.35 * min(m[3], m[4]) else 0 for m in marcas]
    caja = statistics.median([c for c in cajas if c] or [5.7 * max(m[3], m[4]) for m in marcas])

    out = []
    for color in vision.COLORES:
        suyas = [i for i, m in enumerate(marcas) if m[0] == color]
        for g in _grupos([centros[i] for i in suyas], caja * 2.1):
            for modelo, ids in _repartir([suyas[k] for k in g], centros, leido, caja,
                                          {m for m, _c in conocidos}, color == "negro").items():
                for g2 in _grupos([centros[i] for i in ids], caja * 2.1):
                    trozo = [ids[k] for k in g2]
                    votos = Counter(leido[i][0] for i in trozo
                                    if modelo and i in leido and leido[i][0].removesuffix("L") == modelo)
                    if sum(votos.values()) < (2 if len(trozo) > 3 else 1) or sum(votos.values()) < 0.25 * len(trozo):
                        votos = Counter()  # leer una de muchas cajas no es de fiar: se pregunta
                    if not votos and len(trozo) < (2 if color != "negro" else 5) and not any(i in leido for i in trozo):
                        continue  # manchas sueltas sin nada escrito al lado: no son cajas
                    xs, ys = [centros[i][0] for i in trozo], [centros[i][1] for i in trozo]
                    aire = caja * 0.75
                    rect = [max(0, min(xs) - aire) / ancho, max(0, min(ys) - aire) / alto,
                            min(ancho, max(xs) + aire) / ancho, min(alto, max(ys) + aire) / alto]
                    out.append(dict(modelo=_votar(votos, color, set(conocidos)), color=color,
                                    rect=[round(v, 4) for v in rect], leidas=sum(votos.values()), caja=caja,
                                    puntos=[(centros[i][0] / ancho, centros[i][1] / alto) for i in trozo]))
    _separar(out)
    # Primero lo leído, de arriba abajo; al final, lo que hay que preguntar.
    return sorted(out, key=lambda p: (p["modelo"] is None, round(p["rect"][1], 1), p["rect"][0]))


# ---------------------------------------------------------------- ¿se puede fiar de la imagen?
def pequena(img):
    return cv2.GaussianBlur(cv2.resize(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), (320, 180),
                                       interpolation=cv2.INTER_AREA), (5, 5), 0)


def a_oscuras(gris):
    return float(np.percentile(gris, 90)) < 60


def se_mueve(antes, ahora):
    """True si ha cambiado más del 2 % de la imagen entre dos fotos seguidas: alguien pasa o está trabajando."""
    dif = cv2.absdiff(antes, ahora).astype(np.int16) - int(abs(float(np.median(antes)) - float(np.median(ahora))))
    return float((dif > 22).mean()) > 0.02


class Referencia:
    """Cómo se veía la estantería al configurarla. No guarda la foto, solo puntos sueltos que no se pueden mirar."""
    ANCHO = 960

    def __init__(self, ruta):
        self.ruta = ruta
        self.puntos = self.rasgos = self.forma = None
        self.orb = cv2.ORB_create(1500)
        try:
            with np.load(ruta) as z:
                self.puntos, self.rasgos, self.forma = z["puntos"], z["rasgos"], tuple(z["forma"])
        except (OSError, KeyError, ValueError):
            pass

    def _mirar(self, img):
        gris = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        esc = self.ANCHO / gris.shape[1]
        gris = cv2.resize(gris, None, fx=esc, fy=esc, interpolation=cv2.INTER_AREA)
        kp, rasgos = self.orb.detectAndCompute(gris, None)
        return np.float32([k.pt for k in kp]).reshape(-1, 2) / esc, rasgos

    def poner(self, img):
        puntos, rasgos = self._mirar(img)
        if rasgos is None or len(puntos) < 40:
            self.quitar()
            return
        self.puntos, self.rasgos, self.forma = puntos, rasgos, img.shape[:2]
        np.savez_compressed(self.ruta, puntos=puntos, rasgos=rasgos, forma=np.array(self.forma))

    def quitar(self):
        self.puntos = self.rasgos = self.forma = None
        self.ruta.unlink(missing_ok=True)

    def alinear(self, img):
        """(matriz, movimiento). La matriz pasa de la imagen de ahora a la de referencia (None = no hace falta).
        movimiento: 0 a 1 respecto al ancho, o None si no reconoce la estantería."""
        if self.rasgos is None or img.shape[:2] != self.forma:
            return None, 0.0
        puntos, rasgos = self._mirar(img)
        if rasgos is None or len(puntos) < 10:
            return None, None
        pares = [p for p in cv2.BFMatcher(cv2.NORM_HAMMING).knnMatch(rasgos, self.rasgos, k=2) if len(p) == 2]
        # En una estantería todo se repite: además de parecerse, el punto tiene que ser claramente el mejor.
        buenos = [a for a, b in pares if a.distance < 0.8 * b.distance]
        if len(buenos) < 12:
            return None, None
        ahora = np.float32([puntos[m.queryIdx] for m in buenos])
        antes = np.float32([self.puntos[m.trainIdx] for m in buenos])
        M, dentro = cv2.estimateAffinePartial2D(ahora, antes, method=cv2.RANSAC,
                                                ransacReprojThreshold=img.shape[1] / 400)
        if M is None or int(dentro.sum()) < 12:
            return None, None
        alto, ancho = img.shape[:2]
        esquinas = np.float32([[0, 0], [ancho, 0], [ancho, alto], [0, alto]])
        movido = float(np.abs(esquinas @ M[:, :2].T + M[:, 2] - esquinas).max()) / ancho
        if movido > 0.35 or not 0.8 < float(np.hypot(M[0, 0], M[1, 0])) < 1.25:
            return None, None
        return (M, movido) if movido >= 0.004 else (None, movido)


def pasar_rect(rect, M, ancho, alto):
    """El rectángulo (en fracciones) después de moverlo con la matriz M."""
    x0, y0, x1, y1 = rect
    p = np.float64([[x0, y0], [x1, y0], [x1, y1], [x0, y1]]) * (ancho, alto) @ M[:, :2].T + M[:, 2]
    # Con un giro pequeño, la caja que lo envuelve crece; se usa el punto medio de cada lado para que no.
    xs, ys = np.sort(p[:, 0]), np.sort(p[:, 1])
    r = (xs[:2].mean() / ancho, ys[:2].mean() / alto, xs[2:].mean() / ancho, ys[2:].mean() / alto)
    return [round(float(min(1, max(0, v))), 4) for v in r]


def pasar_puntos(puntos, M, ancho, alto):
    """Los puntos (en fracciones) después de moverlos con la matriz M."""
    p = np.float64(puntos) * (ancho, alto) @ M[:, :2].T + M[:, 2]
    return [[round(float(x / ancho), 4), round(float(y / alto), 4)] for x, y in p]


def con_camara_movida(cfg, M, ancho, alto):
    """La configuración con los huecos puestos donde están en la imagen de ahora."""
    if M is None:
        return cfg
    inversa = cv2.invertAffineTransform(M)

    def pasar(h):
        nuevo = dict(h, rect=pasar_rect(h["rect"], inversa, ancho, alto))
        if h.get("puntos"):
            nuevo["puntos"] = pasar_puntos(h["puntos"], inversa, ancho, alto)
        return nuevo
    return dict(cfg, **{k: [pasar(h) for h in cfg.get(k, [])] for k in ("huecos", "ignorar")})

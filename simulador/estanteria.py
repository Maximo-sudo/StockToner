"""Dibuja estanterías inventadas, con cajas y textos conocidos, para medir si la app acierta.

escena(semilla, nivel) -> (imagen, montones, marcas). Con la misma semilla sale siempre la misma imagen.
"""
import functools
import random

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

BGR = {"cian": (215, 170, 20), "magenta": (110, 25, 200), "amarillo": (20, 200, 245), "negro": (38, 34, 34)}
NOMBRE = {"cian": "Cyan", "magenta": "Magenta", "amarillo": "Yellow", "negro": "Black"}
MODELOS = ["C-EXV 28", "C-EXV 29", "C-EXV 34", "C-EXV 47", "C-EXV 48", "C-EXV 49", "C-EXV 51", "C-EXV 51L", "C-EXV 52",
           "C-EXV 53", "C-EXV 54", "C-EXV 55", "C-EXV 58", "C-EXV 58L", "C-EXV 59", "C-EXV 60", "C-EXV 63", "C-EXV 64",
           "C-EXV 64L", "C-EXV 65", "C-EXV 67", "C-EXV 8", "T01", "T10L"]
NIVELES = {  # caja: lado en píxeles; el resto, lo mala que es la foto
    "cerca": dict(caja=(85, 115), borroso=(0, .7), ruido=(1, 4), giro=1, inclina=.02, luz=(.9, 1.1), tono=.04, jpg=(85, 95)),
    "normal": dict(caja=(62, 85), borroso=(.3, 1.0), ruido=(2, 6), giro=2, inclina=.04, luz=(.75, 1.15), tono=.08, jpg=(75, 95)),
    "lejos": dict(caja=(44, 62), borroso=(.3, .9), ruido=(2, 6), giro=2, inclina=.04, luz=(.75, 1.15), tono=.08, jpg=(75, 95)),
    "mala_luz": dict(caja=(70, 100), borroso=(.3, 1.0), ruido=(5, 12), giro=2, inclina=.04, luz=(.42, .62), tono=.18, jpg=(70, 90)),
    "torcida": dict(caja=(70, 100), borroso=(.3, .9), ruido=(2, 6), giro=6, inclina=.12, luz=(.8, 1.1), tono=.06, jpg=(80, 95)),
}


@functools.lru_cache(None)
def letra(nombre, tam):
    return ImageFont.truetype(f"C:/Windows/Fonts/{nombre}.ttf", tam)


@functools.lru_cache(None)
def cara(modelo, color, variante):
    """La cara de una caja, a 400 px, y el centro de su marca."""
    oscura = variante == "oscura"
    im = Image.new("RGB", (400, 400), (70, 70, 74) if oscura else (238, 238, 240))
    d = ImageDraw.Draw(im)
    rgb = BGR[color][::-1]
    d.rectangle((0, 0, 399, 399), outline=(150, 150, 155), width=4)
    if oscura:  # como las C-EXV 1007: arriba clara, el resto negro, y un punto de color
        d.rectangle((0, 0, 399, 110), fill=(225, 225, 228))
        d.text((90, 30), "Canon", (20, 20, 20), letra("timesbd", 62))
        d.ellipse((285, 28, 355, 98), fill=rgb)
        d.text((40, 130), modelo, (225, 225, 225), letra("arial", 50))
        for i in range(6):
            d.line((0, 200 + i * 14, 399, 200 + i * 14), fill=(30, 30, 32), width=5)
        return cv2.cvtColor(np.array(im), cv2.COLOR_RGB2BGR), (320, 63)
    x = 40 if variante == "izquierda" else 290
    tx = 135 if variante == "izquierda" else 35
    d.rectangle((x, 12, x + 72, 187), fill=rgb)
    for px, py in ((36, 125), (28, 140), (44, 140), (20, 155), (36, 155), (52, 155)):
        d.ellipse((x + px - 4, 12 + py - 4, x + px + 4, 12 + py + 4), fill=(245, 245, 245))
    d.text((tx, 48), "Canon", (25, 25, 25), letra("timesbd", 56))
    tam = 58
    while letra("arial", tam).getlength(modelo) > 235:
        tam -= 1
    d.text((tx - 5, 150), modelo, (30, 30, 30), letra("arial", tam), anchor="lm")
    d.text((tx, 178), f"Toner {NOMBRE[color]}", (50, 50, 50), letra("arialbd", 24))
    d.text((tx, 215), "For Pour Für Para Per", (60, 60, 60), letra("arialbd", 18))
    for i, t in enumerate(("iR-ADV C5535 / C5540 / C5550", "C5560 / C5735 / C5740 / C5750", "C5760 / 6000")):
        d.text((tx, 240 + i * 24), t, (60, 60, 60), letra("arialbd", 19))
    d.rectangle((tx, 335, tx + 28, 375), outline=(80, 80, 80), width=3)
    d.text((tx + 40, 345), "WC: 0481C002(AA)", (80, 80, 80), letra("arial", 16))
    return cv2.cvtColor(np.array(im), cv2.COLOR_RGB2BGR), (x + 36, 100)


def _pegar(lienzo, dibujo, destino):
    """Pega `dibujo` en el cuadrilátero `destino` sin dientes de sierra."""
    h, w = dibujo.shape[:2]
    x0, y0 = np.floor(destino.min(0)).astype(int) - 1
    x1, y1 = np.ceil(destino.max(0)).astype(int) + 2
    x0, y0, x1, y1 = max(0, x0), max(0, y0), min(lienzo.shape[1], x1), min(lienzo.shape[0], y1)
    if x1 <= x0 or y1 <= y0:
        return None
    k = 3
    M = cv2.getPerspectiveTransform(np.float32([[0, 0], [w, 0], [w, h], [0, h]]), np.float32((destino - (x0, y0)) * k))
    tam = ((x1 - x0) * k, (y1 - y0) * k)
    capa = cv2.warpPerspective(cv2.GaussianBlur(dibujo, (3, 3), 0), M, tam, flags=cv2.INTER_LINEAR).astype(np.float32)
    masc = cv2.warpPerspective(np.ones((h, w), np.float32), M, tam)
    capa = cv2.resize(capa * masc[..., None], (x1 - x0, y1 - y0), interpolation=cv2.INTER_AREA)
    masc = cv2.resize(masc, (x1 - x0, y1 - y0), interpolation=cv2.INTER_AREA)[..., None]
    z = lienzo[y0:y1, x0:x1]
    z[:] = z * (1 - masc) + capa
    M[:2] /= k
    return M, (x0, y0)


def _fondo(r, ancho, alto):
    im = np.full((alto, ancho, 3), (185, 200, 205), np.float32)
    im += cv2.resize(np.random.RandomState(r.randrange(9999)).normal(0, 9, (9, 16, 1)).repeat(3, 2).astype(np.float32), (ancho, alto),
                     interpolation=cv2.INTER_CUBIC)
    for x in (0, ancho - 45):
        cv2.rectangle(im, (x, 0), (x + 45, alto), (95, 60, 35), -1)
        for y in range(10, alto, 60):
            cv2.rectangle(im, (x + 15, y), (x + 30, y + 28), (30, 25, 25), -1)
    return im


def escena(semilla, nivel="normal", ancho=1920, alto=1080, vacia=False, fotos=1, quitar=None):
    r, n = random.Random(f"{nivel}{semilla}"), NIVELES[nivel]
    q_ = random.Random(quitar)  # quitar: otra semilla, para ver la misma estantería con menos cajas
    im = _fondo(r, ancho, alto)
    lado = r.uniform(*n["caja"])
    montones, marcas = [], []
    y = r.uniform(.1, .5) * lado
    while y + 3 * lado < alto:  # baldas
        filas = r.randint(3, 5)
        base = y + filas * lado + lado * .6
        if base > alto - 30:
            base = alto - 30
            filas = int((base - y) / lado)
        x = 60 + r.uniform(0, lado)
        while x < ancho - 60 - lado and not vacia:
            modelo, color = r.choice(MODELOS), r.choice(list(BGR))
            previo = montones[-1] if montones else None
            if previo and r.random() < .25:  # el mismo color al lado, de otro modelo: el caso difícil
                color = previo["color"]
            oscura = r.random() < .07 and color != "negro"
            if oscura:
                modelo = "C-EXV 1007"
            cols = r.randint(1, 3)
            if previo and (previo["modelo"], previo["color"]) == (modelo, color):
                continue
            m = dict(modelo=modelo, color=color, n=0, oscura=oscura, puntos=[])
            variante = "oscura" if oscura else r.choice(("derecha", "derecha", "izquierda"))
            for c in range(cols):
                cx = x + c * lado * 1.03
                if cx + lado > ancho - 50:
                    break
                n_filas = r.randint(max(1, filas - 2), filas)
                quedan = n_filas if quitar is None else q_.randint(0, n_filas)
                for f in range(n_filas):
                    dx, dy = r.uniform(-.04, .04) * lado, r.uniform(-.01, .01) * lado
                    x0, y1 = cx + dx, base - f * lado * 1.0 + dy
                    q = np.float32([[x0, y1 - lado], [x0 + lado, y1 - lado], [x0 + lado, y1], [x0, y1]])
                    dib, (mx, my) = cara(modelo, color, variante)
                    sale = f == n_filas - 1 and r.random() < .5  # la de arriba enseña la tapa, a veces con marca
                    vueltas = r.choices((0, 1, 2, 3), (70, 10, 10, 10))[0]
                    if sale:
                        fuga = r.uniform(.25, .9) * lado
                        t = np.float32([[x0 + fuga * .5, y1 - lado - fuga], [x0 + lado + fuga * .5, y1 - lado - fuga],
                                        [x0 + lado, y1 - lado], [x0, y1 - lado]])
                        tapa = np.full((400, 400, 3), (205, 203, 200) if not oscura else (80, 76, 74), np.uint8)
                        for i in range(4):
                            cv2.line(tapa, (60, 60 + i * 25), (220, 60 + i * 25), (130, 130, 130), 4)
                        if not oscura and not vueltas and r.random() < .5:
                            cv2.rectangle(tapa, (270, 300), (375, 385), BGR[color], -1)
                        if f < quedan:
                            _pegar(im, tapa, t)
                    qq = np.roll(q, -vueltas, axis=0)
                    dib = np.clip(dib.astype(np.float32) * r.uniform(.93, 1.03), 0, 255)
                    if f >= quedan:
                        continue
                    hecho = _pegar(im, dib, qq)
                    if hecho is None:
                        continue
                    M, (ox, oy) = hecho
                    p = M @ (mx, my, 1)
                    p = (p[0] / p[2] + ox, p[1] / p[2] + oy)
                    m["puntos"].append(p)
                    cv2.line(im, (int(x0), int(y1)), (int(x0 + lado), int(y1)), (95, 95, 100), 1)
            if m["puntos"] or quitar is not None:
                montones.append(m)
            x += cols * lado * 1.03 + r.choice((0.05, .3, 1.0)) * lado
        cv2.rectangle(im, (0, int(base)), (ancho, int(base + lado * .45)), (35, 70, 215), -1)
        y = base + lado * .45 + r.uniform(.2, .8) * lado
    # Cosas que no son tóner: cartón, un bidón azul, un chaleco amarillo, un papel rosa.
    for tono in r.sample([(110, 150, 185), (180, 90, 30), (30, 220, 235), (170, 120, 240), (40, 40, 40)], 3):
        x, yy = r.randint(60, ancho - 200), r.randint(int(min(y, alto - 60)), alto - 30)
        cv2.rectangle(im, (x, yy), (x + r.randint(30, 160), alto), tono, -1)

    # La cámara: giro, inclinación, luz desigual, tono, desenfoque, ruido y compresión.
    g = np.deg2rad(r.uniform(-n["giro"], n["giro"]))
    e = np.float32([[0, 0], [ancho, 0], [ancho, alto], [0, alto]])
    c = np.float32([ancho / 2, alto / 2])
    d = (e - c) @ np.float32([[np.cos(g), np.sin(g)], [-np.sin(g), np.cos(g)]]) + c
    d += np.float32([[r.uniform(-1, 1) * n["inclina"] * ancho * .5, r.uniform(-1, 1) * n["inclina"] * alto * .5]
                     for _ in range(4)])
    H = cv2.getPerspectiveTransform(e, np.float32(d))
    im = cv2.warpPerspective(im, H, (ancho, alto), flags=cv2.INTER_LINEAR, borderValue=(120, 130, 135))
    luz = cv2.resize(np.float32([[r.uniform(.85, 1.1) for _ in range(4)] for _ in range(3)]), (ancho, alto),
                     interpolation=cv2.INTER_CUBIC)[..., None] * r.uniform(*n["luz"])
    t = r.uniform(-n["tono"], n["tono"])
    im = im * luz * np.float32([1 - t, 1, 1 + t])
    s = r.uniform(*n["borroso"])
    if s > .2:
        im = cv2.GaussianBlur(im, (0, 0), s)
    im += np.random.RandomState(semilla).normal(0, r.uniform(*n["ruido"]) / fotos ** .5, im.shape)
    im = cv2.imdecode(cv2.imencode(".jpg", np.clip(im, 0, 255).astype(np.uint8),
                                   [cv2.IMWRITE_JPEG_QUALITY, r.randint(*n["jpg"])])[1], 1)
    for m in montones:
        p = cv2.perspectiveTransform(np.float32(m["puntos"]).reshape(-1, 1, 2), H).reshape(-1, 2)
        m["puntos"] = [(float(a), float(b)) for a, b in p if 0 <= a < ancho and 0 <= b < alto]
        m["n"] = len(m["puntos"])
        marcas += [(m["color"], a, b, m["oscura"]) for a, b in m["puntos"]]
    return im, [m for m in montones if m["n"]], marcas, lado

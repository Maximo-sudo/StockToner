"""Lo mismo que medir.py, pero con la foto de verdad de la estantería estropeada de muchas maneras.  python real.py [codigo]"""
import json
import sys
import time
from collections import Counter
from concurrent.futures import ProcessPoolExecutor

from medir import AQUI, preparar

# Contado a mano en prueba2.jpg: zona (x0, y0, x1, y1), modelo, color, cajas. Lo cortado por el borde no se mira.
VERDAD = [((0, 0, 200, 360), "C-EXV 55", "cian", 8), ((200, 0, 358, 370), "C-EXV 55", "magenta", 8),
          ((358, 0, 515, 375), "C-EXV 55", "amarillo", 8), ((515, 280, 590, 375), "C-EXV 55", "negro", 1),
          ((95, 660, 273, 1060), "C-EXV 51", "negro", 9), ((276, 800, 412, 1065), "C-EXV 51L", "magenta", 8),
          ((412, 740, 545, 1065), "C-EXV 51L", "cian", 5), ((540, 660, 690, 1075), "C-EXV 51L", "amarillo", 9)]
CASOS = {"tal cual": {}, "oscura": dict(luz=.5), "muy oscura": dict(luz=.33, ruido=5), "clara": dict(luz=1.25),
         "luz amarilla": dict(tono=.18), "luz azul": dict(tono=-.15), "sombra": dict(sombra=.5), "borrosa": dict(borroso=1.2),
         "ruido": dict(ruido=12), "más lejos 80%": dict(escala=.8), "más lejos 65%": dict(escala=.65),
         "más cerca 130%": dict(escala=1.3), "girada 4": dict(giro=4), "oscura y amarilla": dict(luz=.5, tono=.15, ruido=5),
         "comprimida": dict(jpg=45), "contraluz": dict(sombra=.35, luz=.9)}


# El ruido se divide porque la app promedia 8 fotos al configurar.
def estropear(img, luz=1, tono=0, sombra=1, borroso=0, ruido=0, escala=1, giro=0, jpg=0):
    import cv2
    import numpy as np
    if escala != 1:
        img = cv2.resize(img, None, fx=escala, fy=escala, interpolation=cv2.INTER_AREA if escala < 1 else cv2.INTER_CUBIC)
    alto, ancho = img.shape[:2]
    M = cv2.getRotationMatrix2D((ancho / 2, alto / 2), giro, 1)
    im = cv2.warpAffine(img, M, (ancho, alto), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE).astype(np.float32)
    im *= np.linspace(1, sombra, ancho)[None, :, None] * luz * np.float32([1 - tono, 1, 1 + tono])
    if borroso:
        im = cv2.GaussianBlur(im, (0, 0), borroso)
    im = np.clip(im + np.random.RandomState(1).normal(0, max(ruido / 8 ** .5, .01), im.shape), 0, 255).astype(np.uint8)
    if jpg:
        im = cv2.imdecode(cv2.imencode(".jpg", im, [cv2.IMWRITE_JPEG_QUALITY, jpg])[1], 1)
    return im, cv2.invertAffineTransform(M), escala


def caso(nombre):
    import cv2
    import zonas
    cfg = json.loads((AQUI.parent / "config.json").read_text("utf8"))
    cfg["catalogo"] = []
    img, M, esc = estropear(cv2.imread(str(AQUI.parent / "prueba2.jpg")), **CASOS[nombre])
    alto, ancho = img.shape[:2]
    t, pts = time.time(), []
    for p in zonas.proponer(img, cfg, ()):
        for x, y in p["puntos"]:
            x, y = M @ (x * ancho, y * alto, 1) / esc
            pts.append((p["modelo"], p["color"], x, y))
    mal, bien = [], 0
    for (x0, y0, x1, y1), modelo, color, n in VERDAD:
        c = Counter(m for m, k, x, y in pts if k == color and x0 <= x < x1 and y0 <= y < y1)
        if c == {modelo: n}:
            bien += 1
        else:
            mal.append(f"{modelo} {color} ({n}): {dict(c)}")
    return nombre, bien, mal, time.time() - t


if __name__ == "__main__":
    t, total = time.time(), 0
    with ProcessPoolExecutor(6, initializer=preparar, initargs=(sys.argv[1] if len(sys.argv) > 1 else str(AQUI.parent),)) as ex:
        for nombre, bien, mal, seg in ex.map(caso, CASOS):
            total += bien
            print(f"{nombre:18} {bien}/{len(VERDAD)} clavados  {seg:3.0f} s  {' | '.join(mal)}")
    print(f"TOTAL {total}/{len(CASOS) * len(VERDAD)} en {time.time() - t:.0f} s")

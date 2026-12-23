"""La imagen del README: una estantería inventada con lo que propone la app al configurarse (zonas.proponer).

python simulador/imagen.py docs/demo.webp [nivel] [semilla]      (la del README: cerca 2)
Cada recuadro es un montón con su modelo y sus cajas; «¿Modelo?» es lo que la app preguntaría.
"""
import json
import sys
from collections import Counter
from pathlib import Path

salida = sys.argv[1]
nivel, semilla = (sys.argv[2:] + ["cerca", "2"][len(sys.argv[2:]):])[:2]
codigo = str(Path(__file__).resolve().parent.parent)
sys.path[:0] = [codigo, str(Path(codigo) / "simulador")]

import cv2  # noqa: E402
import numpy as np  # noqa: E402
from PIL import Image, ImageDraw, ImageFont  # noqa: E402

import zonas  # noqa: E402
from estanteria import escena  # noqa: E402

cfg = json.loads((Path(codigo) / "config.json").read_text("utf8"))
cfg["catalogo"] = []
RGB = {"cian": (0, 170, 220), "magenta": (210, 30, 120), "amarillo": (235, 190, 0), "negro": (40, 40, 40)}
letra = ImageFont.truetype("C:/Windows/Fonts/segoeuib.ttf", 22)

for s in [semilla]:
    img, montones, marcas, lado = escena(int(s), nivel, fotos=8)  # al configurarse, la app junta 8 fotos
    props = zonas.proponer(img, cfg, ())
    alto, ancho = img.shape[:2]

    # Lo mismo que cuenta medir.py: cada montón de verdad con la propuesta que más cajas suyas tiene
    r = Counter(montones=len([m for m in montones if not m["oscura"]]), propuestas=len(props))
    for m in montones:
        if m["oscura"]:
            continue
        def suyas(p):
            pts = [(x * ancho, y * alto) for x, y in p["puntos"]]
            return sum(any((vx - x) ** 2 + (vy - y) ** 2 < (lado * .3) ** 2 for x, y in pts) for vx, vy in m["puntos"])
        mejor = max(props, key=suyas, default=None)
        if mejor is None or suyas(mejor) < max(1, m["n"] / 2):
            r["no visto"] += 1
        elif mejor["modelo"] == m["modelo"]:
            r["leido"] += 1
        elif mejor["modelo"] is None:
            r["pregunta"] += 1
        else:
            r["MAL"] += 1

    lienzo = Image.fromarray(cv2.cvtColor(np.clip(img, 0, 255).astype(np.uint8), cv2.COLOR_BGR2RGB))
    d = ImageDraw.Draw(lienzo)
    for p in props:
        x0, y0, x1, y1 = p["rect"][0] * ancho, p["rect"][1] * alto, p["rect"][2] * ancho, p["rect"][3] * alto
        tono = RGB[p["color"]]
        d.rectangle((x0, y0, x1, y1), outline=tono, width=4)
        for x, y in p["puntos"]:
            d.ellipse((x * ancho - 6, y * alto - 6, x * ancho + 6, y * alto + 6), fill=tono, outline="white", width=2)
        texto = f"{p['modelo']} · {len(p['puntos'])}" if p["modelo"] else f"¿Modelo? · {len(p['puntos'])}"
        caja = d.textbbox((0, 0), texto, font=letra)
        w, h = caja[2] - caja[0] + 16, caja[3] - caja[1] + 12
        ty = y0 - h if y0 - h > 0 else y0
        d.rectangle((x0, ty, x0 + w, ty + h), fill=tono if p["modelo"] else (200, 30, 30))
        d.text((x0 + 8, ty + 4 - caja[1]), texto, font=letra, fill="white" if p["color"] != "amarillo" else "black")
    lienzo = lienzo.resize((1600, 900), Image.LANCZOS)
    Path(salida).parent.mkdir(parents=True, exist_ok=True)
    lienzo.save(salida, quality=85, method=6)
    print(nivel, s, dict(r), salida, flush=True)

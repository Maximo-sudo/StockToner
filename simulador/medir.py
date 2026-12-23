"""Mide la app contra estanterías inventadas.  python medir.py cuenta|ocr|dia [desde hasta] [--codigo carpeta] [--procesos n]

cuenta: ¿encuentra las cajas y no se inventa otras?      ocr: ¿propone los montones con su modelo?
"""
import argparse
import json
import sys
import time
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

AQUI = Path(__file__).resolve().parent


def preparar(codigo):
    sys.path[:0] = [codigo, str(AQUI)]
    import cv2
    cv2.setNumThreads(2)
    import vision
    from rapidocr_onnxruntime import RapidOCR
    vision._OCR = RapidOCR(intra_op_num_threads=2)


def cotejar(verdad, vistas, dist):
    """(falladas, inventadas) emparejando cada caja con la marca de su color más cercana."""
    pares = sorted((((a - x) ** 2 + (b - y) ** 2) ** .5, i, j) for i, (c, a, b, *_o) in enumerate(verdad)
                   for j, (k, x, y) in enumerate(vistas) if c == k and abs(a - x) < dist and abs(b - y) < dist)
    vi, vj = set(), set()
    for d, i, j in pares:
        if d < dist and i not in vi and j not in vj:
            vi.add(i), vj.add(j)
    return [v for i, v in enumerate(verdad) if i not in vi], [v for j, v in enumerate(vistas) if j not in vj]


def una(tarea):
    que, nivel, s = tarea
    import vision
    import zonas
    from estanteria import escena
    cfg = json.loads((AQUI.parent / "config.json").read_text("utf8"))
    cfg["catalogo"] = []
    img, montones, marcas, lado = escena(s, nivel, fotos=1 if que == "cuenta" else 8)  # al configurar, la app junta 8 fotos
    r = Counter(cajas=len(marcas))
    det = []
    if que == "cuenta":
        t = time.time()
        v = [(m[0], m[1] + m[3] / 2, m[2] + m[4] / 2) for m in vision.buscar_marcas(img, cfg)]
        r["ms"] = int(1000 * (time.time() - t))
        mal, inv = cotejar(marcas, v, lado * .3)
        for c, *_a, osc in mal:
            r["falta " + ("1007" if osc else c)] += 1
        for c, *_ in inv:
            r["inventa " + c] += 1
        r["falladas"], r["inventadas"] = len(mal), len(inv)
        return nivel, r, []
    if que == "dia":
        return dia(nivel, s, cfg, img, marcas, lado)
    t = time.time()
    props = zonas.proponer(img, cfg, ())
    r["seg"] = round(time.time() - t)
    alto, ancho = img.shape[:2]
    libres = [dict(p, pts=[(p["color"], x * ancho, y * alto) for x, y in p["puntos"]]) for p in props]
    for m in montones:
        r["montones"] += 1
        suyos = [(m["color"], *p) for p in m["puntos"]]
        n, p = max(((len(suyos) - len(cotejar(suyos, p["pts"], lado * .3)[0]), i) for i, p in enumerate(libres)),
                   default=(0, None))
        if m["oscura"]:
            r["oscuros"] += 1
            r["oscuros mal"] += bool(n and libres[p]["modelo"] not in (None, m["modelo"]))
            continue
        if n < max(1, m["n"] / 2):
            r["no visto"] += 1
            det.append(f"{nivel} {s}: {m['modelo']} {m['color']} x{m['n']} NO VISTO ({n})")
            continue
        p = libres[p]
        if p["modelo"] == m["modelo"]:
            r["leido"] += 1
        elif p["modelo"] is None:
            r["pregunta"] += 1
            det.append(f"{nivel} {s}: {m['modelo']} {m['color']} x{m['n']} sin leer")
        else:
            r["MAL LEIDO"] += 1
            det.append(f"{nivel} {s}: {m['modelo']} {m['color']} x{m['n']} -> {p['modelo']} ({p['leidas']} leidas de {len(p['pts'])})")
        r["cantidad exacta"] += len(p["pts"]) == m["n"]
    r["montones de mas"] = max(0, len(props) - len(montones))
    return nivel, r, det


def h_rect(cfg, i):
    return cfg["huecos"][i]["rect"]


def dia(nivel, s, cfg, img, marcas, lado):
    """Se configura con la estantería llena y se van quitando cajas: ¿cuenta bien cada sitio?"""
    import vision
    import zonas
    from estanteria import escena
    r, det = Counter(), []
    alto, ancho = img.shape[:2]
    props = zonas.proponer(img, cfg, ())
    cfg["huecos"] = [dict(codigo=f"H{i}", modelo=p["modelo"] or f"M{i}", color=p["color"], rect=p["rect"], puntos=p["puntos"])
                     for i, p in enumerate(props)]
    de = {}  # cada caja de verdad -> su sitio
    for i, p in enumerate(props):
        for x, y in p["puntos"]:
            c = min((m for m in marcas if m[0] == p["color"]), default=None,
                    key=lambda m: abs(m[1] - x * ancho) + abs(m[2] - y * alto))
            if c and abs(c[1] - x * ancho) + abs(c[2] - y * alto) < lado * .4:
                de[c[:3]] = i
    for q in range(10):
        img2, _m, quedan, _l = escena(s, nivel, fotos=5, quitar=q)
        res = vision.analizar(img2, cfg, etiquetas=[])
        bien = Counter()
        for c, x, y, _o in quedan:
            k = next((v for (c2, x2, y2), v in de.items() if c2 == c and abs(x - x2) + abs(y - y2) < lado * .3), None)
            bien[k] += 1
        for i, h in enumerate(res.huecos):
            r["cuentas"] += 1
            d = h["marcas"] - bien[i]
            if d and q < 2:
                det.append(f"{nivel} {s} q{q}: {h['modelo']} {h['color']} rect {[round(v, 3) for v in h_rect(cfg, i)]} ve {h['marcas']} hay {bien[i]}")
            r["clavadas" if d == 0 else "por una" if abs(d) == 1 else "MAL"] += 1
        r["aviso caja ajena"] += sum("Caja" in t for t in res.avisos)
    return nivel, r, det


if __name__ == "__main__":
    a = argparse.ArgumentParser()
    a.add_argument("que"), a.add_argument("desde", type=int), a.add_argument("hasta", type=int)
    a.add_argument("--codigo", default=str(AQUI.parent)), a.add_argument("--procesos", type=int, default=6)
    a.add_argument("--niveles", default="cerca,normal,lejos,mala_luz,torcida"), a.add_argument("--detalle", action="store_true")
    a = a.parse_args()
    tareas = [(a.que, n, s) for s in range(a.desde, a.hasta) for n in a.niveles.split(",")]
    total, detalle, t = {}, [], time.time()
    with ProcessPoolExecutor(a.procesos, initializer=preparar, initargs=(a.codigo,)) as ex:
        for nivel, r, det in ex.map(una, tareas):
            total.setdefault(nivel, Counter()).update(r)
            detalle += det
    for nivel, r in total.items():
        print(f"{nivel:9}", " ".join(f"{k}={v}" for k, v in r.items() if v))
    if a.detalle:
        print("\n".join(detalle))
    print(f"{len(tareas)} estanterias en {time.time() - t:.0f} s")

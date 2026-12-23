"""Hace StockToner-para-el-portatil.zip: la app con su propio Python, para un PC que no tiene nada instalado.

    .\\.venv\\Scripts\\python empaquetar.py

No se hace un .exe propio a propósito: Windows (Control inteligente de aplicaciones) bloquea los que no van
firmados. Se lleva el Python oficial, que sí está firmado.
"""
import importlib.machinery
import importlib.util
import json
import shutil
import sys
import zipfile
from pathlib import Path

AQUI = Path(__file__).resolve().parent
BASE = Path(sys.base_prefix)
ZIP = AQUI / "StockToner-para-el-portatil.zip"
APP = ["app.pyw", "nucleo.py", "datos.py", "avisos.py", "camaras.py", "vision.py", "zonas.py", "stock_toner.py", "instalar.py",
       "marcadores_aruco.png"]
SOBRA_LIB = {"site-packages", "test", "idlelib", "ensurepip", "lib2to3", "turtledemo", "venv", "__pycache__"}
SOBRA_PAQ = {"pip", "__pycache__"}
INSTALAR = """@echo off
pushd "%~dp0"
if not exist "StockToner\\python\\python.exe" (
  echo Primero hay que extraer el zip: clic derecho en el zip, "Extraer todo", y abrir INSTALAR desde ahi.
  pause
  exit /b 1
)
"StockToner\\python\\python.exe" "StockToner\\instalar.py" %*
if "%~1"=="" pause
"""
LEEME = """STOCK DE TONER

1. Extraiga el zip (clic derecho > Extraer todo).
2. Doble clic en INSTALAR. Se copia en C:\\StockToner y pone el acceso directo en el escritorio.
3. Con la camara enchufada y mirando a la estanteria, la app lee las cajas y pregunta que es cada monton.
   Al terminar se queda vigilando sola, tambien cada vez que se encienda el ordenador.

No hace falta instalar nada mas. Para actualizar, repita los pasos 1 y 2: no se pierden ni el stock ni los ajustes.
El stock esta en C:\\StockToner\\stock.db y los ajustes en C:\\StockToner\\config.json.
"""


def ficheros(raiz, sobra):
    """Ficheros de raiz sin las carpetas que sobran (en el primer nivel) ni restos de compilación."""
    for p in raiz.rglob("*"):
        partes = p.relative_to(raiz).parts
        if p.is_file() and partes[0] not in sobra and "__pycache__" not in partes and p.suffix not in {".pdb", ".lib"}:
            if not p.name.startswith("opencv_videoio_ffmpeg"):  # solo sirve para ficheros de vídeo
                yield p, "/".join(partes)


def main():
    cargador = importlib.machinery.SourceFileLoader("app", str(AQUI / "app.pyw"))
    app = importlib.util.module_from_spec(importlib.util.spec_from_loader("app", cargador))
    cargador.exec_module(app)
    app.icono().resize((256, 256)).save(AQUI / "stock.ico", sizes=[(16, 16), (32, 32), (48, 48), (256, 256)])

    cfg = json.loads((AQUI / "config.json").read_text(encoding="utf-8"))
    cfg["avisos"]["ntfy_url"] = ""   # la dirección de los avisos es secreta: no viaja en el zip
    cfg["huecos"] = []               # dependen de dónde se ponga la cámara
    cfg["camara"] = 0
    cfg["ignorar"] = []
    cfg.pop("app", None)
    cfg.pop("camara_nombre", None)   # la elige sola en el otro PC

    py = "StockToner/python"
    with zipfile.ZipFile(ZIP, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        z.writestr("INSTALAR.cmd", INSTALAR.replace("\n", "\r\n"))
        z.writestr("LEEME.txt", LEEME.replace("\n", "\r\n"))
        for n in [*APP, "stock.ico"]:
            z.write(AQUI / n, f"StockToner/{n}")
        z.writestr("StockToner/config.json", json.dumps(cfg, indent=2, ensure_ascii=False) + "\n")
        for n in ("python.exe", "pythonw.exe", "python3.dll", "python312.dll", "vcruntime140.dll",
                  "vcruntime140_1.dll", "LICENSE.txt"):
            z.write(BASE / n, f"{py}/{n}")
        for n in ("msvcp140.dll", "msvcp140_1.dll"):  # las usan OpenCV y el OCR; un PC recién instalado no las trae
            z.write(Path("C:/Windows/System32") / n, f"{py}/{n}")
        z.writestr(f"{py}/python312._pth", "Lib\nDLLs\nLib\\site-packages\n")  # que no mire nada de fuera
        for carpeta, sobra in (("DLLs", ()), ("tcl", ()), ("Lib", SOBRA_LIB)):
            for p, rel in ficheros(BASE / carpeta, sobra):
                if not p.name.startswith(("_test", "_ctypes_test")):
                    z.write(p, f"{py}/{carpeta}/{rel}")
        for p, rel in ficheros(AQUI / ".venv/Lib/site-packages", SOBRA_PAQ):
            z.write(p, f"{py}/Lib/site-packages/{rel}")
    print(f"{ZIP.name}: {ZIP.stat().st_size / 1e6:.0f} MB")


if __name__ == "__main__":
    shutil.rmtree(AQUI / "__pycache__", ignore_errors=True)
    main()

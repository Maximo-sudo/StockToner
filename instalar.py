"""Instala la app en C:\\StockToner y pone el acceso directo en el escritorio. Lo lanza INSTALAR.cmd.

Si ya estaba instalada, la actualiza y no toca ni la configuración ni el stock.
Para probar: instalar.py <carpeta de destino> <carpeta del acceso directo>
"""
import ctypes
import os
import shutil
import subprocess
import sys
import time
import uuid
from ctypes import wintypes
from pathlib import Path

AQUI = Path(__file__).resolve().parent
DATOS = {"config.json", "stock.db", "referencia.npz"}


def guid(texto):
    return (ctypes.c_byte * 16).from_buffer_copy(uuid.UUID(texto).bytes_le)


def metodo(obj, indice, *tipos):
    """Función número `indice` de la tabla de un objeto COM."""
    tabla = ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    return ctypes.WINFUNCTYPE(ctypes.HRESULT, ctypes.c_void_p, *tipos)(tabla[indice])


def acceso_directo(ruta, programa, argumentos, carpeta, icono):
    ole = ctypes.OleDLL("ole32")
    ole.CoInitialize(None)
    enlace, fichero = ctypes.c_void_p(), ctypes.c_void_p()
    ole.CoCreateInstance(guid("00021401-0000-0000-C000-000000000046"), None, 1,
                         guid("000214F9-0000-0000-C000-000000000046"), ctypes.byref(enlace))
    texto = wintypes.LPCWSTR
    metodo(enlace, 20, texto)(enlace, str(programa))                    # SetPath
    metodo(enlace, 11, texto)(enlace, argumentos)                       # SetArguments
    metodo(enlace, 9, texto)(enlace, str(carpeta))                      # SetWorkingDirectory
    metodo(enlace, 17, texto, ctypes.c_int)(enlace, str(icono), 0)      # SetIconLocation
    metodo(enlace, 0, ctypes.c_void_p, ctypes.c_void_p)(
        enlace, guid("0000010B-0000-0000-C000-000000000046"), ctypes.byref(fichero))  # IPersistFile
    metodo(fichero, 6, texto, wintypes.BOOL)(fichero, str(ruta), True)  # Save


def escritorio():
    buf = ctypes.create_unicode_buffer(260)
    ctypes.windll.shell32.SHGetFolderPathW(None, 0x10, None, 0, buf)
    return Path(buf.value)


def abierta(k32):
    h = k32.OpenMutexW(0x00100000, False, "StockTonerApp")
    if h:
        k32.CloseHandle(h)
    return bool(h)


def main():
    destino = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("C:/StockToner")
    donde = Path(sys.argv[2]) if len(sys.argv) > 2 else escritorio()
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    if abierta(k32):  # se le pide que se cierre; al terminar se vuelve a abrir
        print("Cerrando la app para actualizarla...")
        evento = k32.OpenEventW(0x0002, False, "StockTonerCerrar")
        if evento:
            k32.SetEvent(evento)
            for _ in range(40):
                time.sleep(0.5)
                if not abierta(k32):
                    break
        if abierta(k32):
            raise SystemExit("La app esta abierta. Cierrela y vuelva a ejecutar INSTALAR.")
        time.sleep(2)
    print(f"Copiando en {destino}... (tarda un minuto)")

    def saltar(carpeta, nombres):
        if Path(carpeta) != AQUI:
            return []
        return [n for n in nombres if n in DATOS and (destino / n).exists()]
    if destino.resolve() != AQUI:
        shutil.copytree(AQUI, destino, dirs_exist_ok=True, ignore=saltar)
    exe = destino / "python" / "pythonw.exe"
    acceso_directo(donde / "Stock de tóner.lnk", exe, f'"{destino / "app.pyw"}"', destino, destino / "stock.ico")
    print('Listo. Tiene el acceso directo "Stock de toner" en el escritorio.')
    if len(sys.argv) < 2:
        subprocess.Popen([str(exe), str(destino / "app.pyw")], cwd=destino)


if __name__ == "__main__":
    try:
        main()
    except (OSError, shutil.Error) as e:
        raise SystemExit(f"No se ha podido instalar: {e}")

"""Cámaras de Windows por su nombre, y cuál elegir sola.

El número de una cámara cambia al enchufar otra o al conectarse por escritorio remoto; el nombre no. La lista sale
de Media Foundation, en el mismo orden que usa OpenCV con CAP_MSMF.
"""
import ctypes
import uuid
from dataclasses import dataclass


@dataclass
class Camara:
    numero: int
    nombre: str
    enlace: str

    @property
    def virtual(self):
        """Cámaras que no son un aparato enchufado: el móvil como webcam, OBS..."""
        return "vcamdevapi" in self.enlace.lower() or "virtual" in self.nombre.lower()


def _guid(texto):
    return (ctypes.c_byte * 16).from_buffer_copy(uuid.UUID(texto).bytes_le)


TIPO = _guid("c60ac5fe-252a-478f-a0ef-bc8fa5f7cad3")
TIPO_VIDEO = _guid("8ac3587a-4ae7-42d8-99e0-0a6013eef90f")
NOMBRE = _guid("60d0e559-52f8-4fa2-bbce-acdb34a8ec01")
ENLACE = _guid("58f0aad8-22bf-4f8a-bb3d-d2c4978c6e2f")


def _metodo(obj, indice, *tipos):
    tabla = ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    return lambda *a: ctypes.WINFUNCTYPE(ctypes.HRESULT, ctypes.c_void_p, *tipos)(tabla[indice])(obj, *a)


def _texto(obj, clave):
    p, n = ctypes.c_void_p(), ctypes.c_uint32()
    try:
        _metodo(obj, 13, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p)(clave, ctypes.byref(p), ctypes.byref(n))
    except OSError:
        return ""
    texto = ctypes.wstring_at(p.value, n.value)
    ctypes.windll.ole32.CoTaskMemFree(p)
    return texto


def listar():
    """[Camara] de las que ve Windows ahora mismo. No las abre."""
    ctypes.windll.ole32.CoInitializeEx(None, 0)
    mfplat, mf = ctypes.OleDLL("mfplat"), ctypes.OleDLL("mf")
    mfplat.MFStartup(0x00020070, 1)
    try:
        atributos, lista, n = ctypes.c_void_p(), ctypes.POINTER(ctypes.c_void_p)(), ctypes.c_uint32()
        mfplat.MFCreateAttributes(ctypes.byref(atributos), 1)
        _metodo(atributos, 24, ctypes.c_void_p, ctypes.c_void_p)(TIPO, TIPO_VIDEO)
        mf.MFEnumDeviceSources(atributos, ctypes.byref(lista), ctypes.byref(n))
        out = []
        for i in range(n.value):
            obj = ctypes.c_void_p(lista[i])
            out.append(Camara(i, _texto(obj, NOMBRE) or f"Cámara {i + 1}", _texto(obj, ENLACE)))
            ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(
                ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents[2])(obj)  # Release
        if n.value:
            ctypes.windll.ole32.CoTaskMemFree(lista)
        return out
    finally:
        mfplat.MFShutdown()


def por_escritorio_remoto():
    """True si esta sesión se está viendo desde otro ordenador (mstsc)."""
    return bool(ctypes.windll.user32.GetSystemMetrics(0x1000))


def elegir(lista, nombre=None):
    """La cámara que hay que usar, o None. Con nombre guardado, esa y ninguna otra; sin él, la primera de verdad."""
    if nombre:
        return next((c for c in lista if c.nombre == nombre), None)
    return next((c for c in lista if not c.virtual), None)

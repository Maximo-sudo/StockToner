"""Avisos: por pantalla, en alertas.log y, si está configurado, al móvil con ntfy.

ntfy es una app gratuita de notificaciones (Android e iPhone). Se instala en el móvil, se suscribe
a un "tema" con un nombre difícil de adivinar y en config.json se pone:
    "avisos": {"ntfy_url": "https://ntfy.sh/<tu-tema-secreto>"}
"""
import datetime as dt
import threading
import unicodedata
import urllib.request
from pathlib import Path

AQUI = Path(__file__).resolve().parent


def _ascii(texto):
    # Las cabeceras HTTP (el título) no admiten tildes; el mensaje sí.
    return unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode()


OYENTES = []            # la app se apunta aquí para enseñar cada aviso en pantalla
EN_SEGUNDO_PLANO = False  # la app lo pone a True para que la ventana no espere a internet


def enviar(url, titulo, mensaje, urgente=False, etiqueta="package"):
    """Manda un aviso a ntfy. Devuelve None si ha ido bien o el texto del error."""
    try:
        peticion = urllib.request.Request(url, data=mensaje.encode("utf-8"), method="POST", headers={
            "Title": _ascii(titulo),
            "Priority": "high" if urgente else "default",
            "Tags": etiqueta,
        })
        with urllib.request.urlopen(peticion, timeout=10) as r:
            r.read()
        return None
    except Exception as e:  # sin internet, dirección mal escrita o ntfy caído: que no pare el programa
        return str(e)


def _enviar_y_apuntar(*args, **kw):
    error = enviar(*args, **kw)
    if error:
        _apuntar(f"  (no se pudo enviar el aviso al móvil: {error})")


def _apuntar(linea):
    print(linea)
    with (AQUI / "alertas.log").open("a", encoding="utf-8") as fh:
        fh.write(linea + "\n")


def notificar(cfg, titulo, mensaje, urgente=False, etiqueta="package"):
    _apuntar(f"{dt.datetime.now():%d/%m/%Y %H:%M:%S} {titulo}: {mensaje}")
    for oyente in OYENTES:
        oyente(titulo, mensaje, urgente)
    url = (cfg.get("avisos") or {}).get("ntfy_url")
    if not url:
        return
    if EN_SEGUNDO_PLANO:
        threading.Thread(target=_enviar_y_apuntar, args=(url, titulo, mensaje, urgente, etiqueta), daemon=True).start()
    else:
        _enviar_y_apuntar(url, titulo, mensaje, urgente, etiqueta)

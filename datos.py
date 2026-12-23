"""Base de datos SQLite del stock (un solo fichero, sin servidor).

- productos y ubicaciones: el catálogo y los huecos (se copian de config.json al arrancar).
- lecturas: lo que ve cada cámara. Solo se guarda una fila cuando la cantidad CAMBIA.
- movimientos: entradas, salidas y ajustes apuntados a mano (luego, desde la app del móvil).
- alertas: abiertas y cerradas. Una alerta abierta no se vuelve a avisar.
"""
import datetime as dt
import json
import sqlite3

ESQUEMA = """
CREATE TABLE IF NOT EXISTS productos (
    id INTEGER PRIMARY KEY,
    modelo TEXT NOT NULL,
    color TEXT NOT NULL,
    ean TEXT,
    minimo INTEGER,
    maximo INTEGER,
    impresoras TEXT,
    UNIQUE (modelo, color)
);
CREATE TABLE IF NOT EXISTS ubicaciones (
    codigo TEXT PRIMARY KEY,
    producto_id INTEGER NOT NULL REFERENCES productos(id),
    rect TEXT,
    profundidad INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS lecturas (
    id INTEGER PRIMARY KEY,
    fecha TEXT NOT NULL,
    fuente TEXT NOT NULL,
    producto_id INTEGER NOT NULL REFERENCES productos(id),
    cantidad INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS lecturas_producto ON lecturas (producto_id, fuente, id);
CREATE TABLE IF NOT EXISTS movimientos (
    id INTEGER PRIMARY KEY,
    fecha TEXT NOT NULL,
    producto_id INTEGER NOT NULL REFERENCES productos(id),
    tipo TEXT NOT NULL CHECK (tipo IN ('entrada', 'salida', 'ajuste')),
    cantidad INTEGER NOT NULL,
    usuario TEXT,
    nota TEXT
);
CREATE TABLE IF NOT EXISTS alertas (
    id INTEGER PRIMARY KEY,
    abierta TEXT NOT NULL,
    cerrada TEXT,
    tipo TEXT NOT NULL,
    clave TEXT NOT NULL,
    mensaje TEXT
);
CREATE TABLE IF NOT EXISTS estado (
    clave TEXT PRIMARY KEY,
    valor TEXT
);
"""


def ahora():
    return dt.datetime.now().isoformat(timespec="seconds")


def abrir(ruta, varios_hilos=False):
    """varios_hilos=True: la app comparte la conexión entre hilos y se encarga de los turnos."""
    conn = sqlite3.connect(str(ruta), timeout=15, check_same_thread=not varios_hilos)
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(ESQUEMA)
    return conn


def producto(conn, modelo, color, crear=True):
    fila = conn.execute("SELECT id FROM productos WHERE modelo = ? AND color = ?", (modelo, color)).fetchone()
    if fila:
        return fila[0]
    if not crear:
        return None
    return conn.execute("INSERT INTO productos (modelo, color) VALUES (?, ?)", (modelo, color)).lastrowid


def sincronizar(conn, cfg):
    """Copia a la base los mínimos y los huecos de config.json."""
    for clave, minimo in cfg.get("minimos", {}).items():
        modelo, color = clave.rsplit(" ", 1)
        pid = producto(conn, modelo, color)
        conn.execute("UPDATE productos SET minimo = ? WHERE id = ?", (minimo, pid))
    conn.execute("DELETE FROM ubicaciones")  # los huecos borrados de config.json no se quedan aquí
    for h in cfg.get("huecos", []):
        pid = producto(conn, h["modelo"], h["color"])
        if h.get("minimo") is not None:
            conn.execute("UPDATE productos SET minimo = ? WHERE id = ?", (h["minimo"], pid))
        if h.get("maximo") is not None:
            conn.execute("UPDATE productos SET maximo = ? WHERE id = ?", (h["maximo"], pid))
        conn.execute("INSERT INTO ubicaciones (codigo, producto_id, rect, profundidad) VALUES (?, ?, ?, ?) "
                     "ON CONFLICT (codigo) DO UPDATE SET producto_id = excluded.producto_id, "
                     "rect = excluded.rect, profundidad = excluded.profundidad",
                     (h["codigo"], pid, json.dumps(h["rect"]), h.get("profundidad", 1)))
    conn.commit()


def _ultimas(conn, fuente=None):
    """{producto_id: cantidad} de la última lectura de cada producto en esa fuente (o sumando todas)."""
    filas = conn.execute(
        "SELECT l.producto_id, l.fuente, l.cantidad FROM lecturas l "
        "JOIN (SELECT producto_id, fuente, MAX(id) AS id FROM lecturas GROUP BY producto_id, fuente) u "
        "ON u.id = l.id").fetchall()
    out = {}
    for pid, f, cantidad in filas:
        if fuente is None or f == fuente:
            out[pid] = out.get(pid, 0) + cantidad
    return out


def guardar_lectura(conn, cuenta, fuente, cubiertos=()):
    """Guarda lo que ve una fuente (cámara o ronda de fotos). Solo escribe lo que ha cambiado.

    Un producto que esta fuente veía antes y ahora no ve pasa a 0. Los de otras fuentes no se tocan.
    """
    fecha = ahora()
    antes = _ultimas(conn, fuente)
    nuevas = {}
    for (modelo, color), n in cuenta.items():
        if modelo == "SIN IDENTIFICAR":
            continue
        nuevas[producto(conn, modelo, color)] = n
    for modelo, color in cubiertos:
        nuevas.setdefault(producto(conn, modelo, color), 0)
    for pid in antes:
        nuevas.setdefault(pid, 0)
    cambios = 0
    for pid, n in nuevas.items():
        if antes.get(pid) != n:
            conn.execute("INSERT INTO lecturas (fecha, fuente, producto_id, cantidad) VALUES (?, ?, ?, ?)",
                         (fecha, fuente, pid, n))
            cambios += 1
    if not cambios and (ultima_lectura(conn) or "") > (dt.datetime.now() - dt.timedelta(minutes=1)).isoformat():
        return 0  # nada nuevo: no hace falta escribir en el disco cada 5 segundos
    conn.execute("INSERT INTO estado (clave, valor) VALUES ('ultima_lectura', ?) "
                 "ON CONFLICT (clave) DO UPDATE SET valor = excluded.valor", (fecha,))
    conn.commit()
    return cambios


def stock(conn):
    """[(modelo, color, visto, apuntado, minimo, maximo)] de todos los productos.

    visto = suma de la última lectura de cada fuente (None si ninguna cámara lo ha visto).
    apuntado = suma de los movimientos (None si nunca se ha apuntado nada de ese producto).
    """
    visto = _ultimas(conn)
    apuntado = dict(conn.execute("SELECT producto_id, SUM(cantidad) FROM movimientos GROUP BY producto_id"))
    out = []
    for pid, modelo, color, minimo, maximo in conn.execute(
            "SELECT id, modelo, color, minimo, maximo FROM productos ORDER BY modelo, color"):
        out.append((modelo, color, visto.get(pid), apuntado.get(pid), minimo, maximo))
    return out


def apuntado(conn):
    """{(modelo, color): cantidad} de los productos con algún movimiento."""
    filas = conn.execute("SELECT p.modelo, p.color, SUM(m.cantidad) FROM movimientos m "
                         "JOIN productos p ON p.id = m.producto_id GROUP BY m.producto_id")
    return {(m, c): n for m, c, n in filas}


def movimiento(conn, modelo, color, tipo, cantidad, usuario=None, nota=None):
    """Apunta una entrada (+), una salida (-) o un ajuste (deja el stock apuntado en `cantidad`).
    Devuelve el stock apuntado después del movimiento."""
    pid = producto(conn, modelo, color)
    actual = conn.execute("SELECT COALESCE(SUM(cantidad), 0) FROM movimientos WHERE producto_id = ?",
                          (pid,)).fetchone()[0]
    if tipo == "entrada":
        delta = abs(cantidad)
    elif tipo == "salida":
        delta = -abs(cantidad)
    else:
        delta = cantidad - actual
    conn.execute("INSERT INTO movimientos (fecha, producto_id, tipo, cantidad, usuario, nota) "
                 "VALUES (?, ?, ?, ?, ?, ?)", (ahora(), pid, tipo, delta, usuario, nota))
    conn.commit()
    return actual + delta


def alerta_abrir(conn, tipo, clave, mensaje):
    """True si la alerta es nueva (hay que avisar). Si ya estaba abierta, solo actualiza el texto."""
    fila = conn.execute("SELECT id FROM alertas WHERE tipo = ? AND clave = ? AND cerrada IS NULL",
                        (tipo, clave)).fetchone()
    if fila:
        conn.execute("UPDATE alertas SET mensaje = ? WHERE id = ?", (mensaje, fila[0]))
        conn.commit()
        return False
    conn.execute("INSERT INTO alertas (abierta, tipo, clave, mensaje) VALUES (?, ?, ?, ?)",
                 (ahora(), tipo, clave, mensaje))
    conn.commit()
    return True


def alerta_cerrar(conn, tipo, clave):
    """True si había una alerta abierta y se ha cerrado."""
    cur = conn.execute("UPDATE alertas SET cerrada = ? WHERE tipo = ? AND clave = ? AND cerrada IS NULL",
                       (ahora(), tipo, clave))
    conn.commit()
    return cur.rowcount > 0


def alertas_abiertas(conn, tipo=None):
    """[(tipo, clave, mensaje, abierta)]"""
    sql = "SELECT tipo, clave, mensaje, abierta FROM alertas WHERE cerrada IS NULL"
    if tipo:
        return conn.execute(sql + " AND tipo = ? ORDER BY id", (tipo,)).fetchall()
    return conn.execute(sql + " ORDER BY id").fetchall()


def ultima_lectura(conn):
    fila = conn.execute("SELECT valor FROM estado WHERE clave = 'ultima_lectura'").fetchone()
    return fila[0] if fila else None


def borrar_producto(conn, modelo, color):
    """Quita un tóner y todo su historial."""
    pid = producto(conn, modelo, color, crear=False)
    if pid is None:
        return
    for tabla in ("movimientos", "lecturas", "ubicaciones"):
        conn.execute(f"DELETE FROM {tabla} WHERE producto_id = ?", (pid,))
    conn.execute("DELETE FROM alertas WHERE clave = ?", (f"{modelo} {color}",))
    conn.execute("DELETE FROM productos WHERE id = ?", (pid,))
    conn.commit()


def poner_ean(conn, modelo, color, ean):
    """Asocia un código de barras a un tóner. Un código solo puede ser de uno."""
    if ean:
        conn.execute("UPDATE productos SET ean = NULL WHERE ean = ?", (ean,))
    conn.execute("UPDATE productos SET ean = ? WHERE id = ?", (ean or None, producto(conn, modelo, color)))
    conn.commit()


def eans(conn):
    """{codigo de barras: (modelo, color)}"""
    return {e: (m, c) for e, m, c in conn.execute("SELECT ean, modelo, color FROM productos WHERE ean IS NOT NULL")}


def ultimos_movimientos(conn, cuantos=200):
    """[(fecha, modelo, color, tipo, cantidad, nota)], el más nuevo primero."""
    return conn.execute("SELECT m.fecha, p.modelo, p.color, m.tipo, m.cantidad, m.nota FROM movimientos m "
                        "JOIN productos p ON p.id = m.producto_id ORDER BY m.id DESC LIMIT ?", (cuantos,)).fetchall()


def ultimas_alertas(conn, cuantas=200):
    """[(abierta, cerrada, tipo, clave, mensaje)], la más nueva primero."""
    return conn.execute("SELECT abierta, cerrada, tipo, clave, mensaje FROM alertas ORDER BY id DESC LIMIT ?",
                        (cuantas,)).fetchall()

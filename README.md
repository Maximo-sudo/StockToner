# StockToner

Una webcam mira la estantería del tóner y lleva el stock sola. Cuenta las cajas por su franja de color (cian,
magenta, amarillo y negro), lee el modelo con OCR (C-EXV 55, C-EXV 51L…) y avisa cuando algo baja del mínimo: en
pantalla, en un registro y, si se quiere, en el móvil.

> Proyecto personal. App de escritorio para Windows, en Python. Funciona sin internet y **no guarda fotos**: solo
> cantidades.

![Una estantería inventada por el simulador, con los montones que encuentra la app](docs/demo.webp)

*Una estantería inventada por el simulador (no es una real), con lo que propone la app al configurarse. Cada
recuadro es un montón, con el modelo leído y cuántas cajas tiene. En el de «¿Modelo?» no tiene pruebas suficientes y
pregunta: los modelos de una sola cifra, como el C-EXV 8, los pregunta siempre la primera vez.*

## Qué hace

- **Se configura sola.** La primera vez lee las cajas y pregunta montón a montón («8 cajas de cian. Compruebe el
  modelo.»). Después se queda vigilando y se abre sola al iniciar sesión.
- **Cuenta y avisa.** Cada tóner tiene su mínimo. Lo que falta sale en rojo, y «Ver pedido» saca la lista de lo que
  hay que pedir.
- **Pregunta en vez de suponer.** Si no tiene pruebas suficientes para saber el modelo de un montón, lo pregunta.
- **Entradas y salidas** con el código de barras de la caja (EAN/UPC), por la cámara o con un lector USB.
- **Aguanta una cámara movida.** Con marcadores ArUco o con puntos de referencia, recoloca los huecos si la cámara se
  mueve un poco.
- **Avisos al móvil** con [ntfy](https://ntfy.sh/), opcionales.
- **Se instala en otro PC** con un zip que lleva su propio Python. No hace falta instalar nada más.

## Cómo lee la estantería

1. Junta 8 fotos seguidas para quitar el grano e iguala la luz, así que sirve con poca luz, sombras o luz amarilla.
2. Busca la franja de color de cada caja y descarta la de la tapa y la del costado, los trozos sueltos y las sombras.
3. Por la franja sabe si la caja está derecha, tumbada o del revés. Recorta su etiqueta, la amplía y lee solo la línea
   del modelo, hasta tres veces con distinto tamaño si duda.
4. Vota por montón: el modelo que más se ha leído en sus cajas. Si no hay votos suficientes, pregunta.

## Lo medido

`simulador/` dibuja estanterías inventadas, con cajas y textos conocidos, y las estropea a propósito (lejos, con poca
luz, torcidas). Así se mide si la app acierta sin depender de una foto concreta. Estos son los resultados de
`simulador/nueva.txt`:

| Escena | Montones | Modelo leído | Cantidad exacta | Pregunta | Mal leído |
|---|---:|---:|---:|---:|---:|
| Cerca | 55 | 51 | 52 | 2 | 0 |
| Normal | 91 | 89 | 89 | 1 | 0 |
| Con poca luz | 104 | 69 | 73 | 28 | 2 |
| Torcida | 104 | 90 | 91 | 5 | 1 |

Con poca luz lee menos, pero en vez de equivocarse **pregunta**: de 354 montones, solo leyó mal 3.

La imagen de arriba sale de `simulador/imagen.py` (`python simulador/imagen.py docs/demo.webp cerca 2`).

## Con qué está hecha

| | |
|---|---|
| Lenguaje | Python 3.12 |
| Visión | OpenCV y NumPy (color en HSV, contornos, transformaciones afines, ArUco) |
| OCR | RapidOCR sobre ONNX Runtime, sin internet |
| Datos | SQLite, en un solo fichero |
| Ventana | Tkinter |
| Avisos | ntfy |

## Arrancarlo

En PowerShell, en una carpeta con una ruta corta (como `C:\stock-toner`), porque con rutas largas el OCR no arranca:

```powershell
py -3.12 -m venv .venv
```
```powershell
.\.venv\Scripts\python -m pip install -r requirements.txt
```

Después, doble clic en `ABRIR-APP.cmd`. Para probar sin cámara: `.\.venv\Scripts\python stock_toner.py --foto
<una foto>`.

## Ficheros

| Fichero | Qué es |
|---|---|
| `app.pyw`, `nucleo.py` | La app: la ventana y lo que hace por debajo |
| `vision.py` | Detecta las marcas de color, lee los modelos, los huecos, la pegatina PEDIR y los marcadores |
| `zonas.py`, `camaras.py` | Configurarse sola y la cámara movida; elegir la cámara por su nombre |
| `datos.py` | La base de datos (SQLite) |
| `avisos.py` | Avisos en pantalla, en `alertas.log` y en el móvil |
| `stock_toner.py` | La versión por línea de comandos |
| `config.json` | La configuración: mínimos, colores, cámara… |
| `empaquetar.py`, `instalar.py` | Hacen el zip para otro PC y lo instalan allí |
| `simulador/` | Las estanterías inventadas y la medida de aciertos |
| `marcadores_aruco.png` | Los 4 marcadores, para imprimir |

El manual completo, con todas las opciones, está en [LEEME.md](LEEME.md).

## Estado

Funciona y está medida con el simulador. Falta probarla con la webcam definitiva en su sitio y con los avisos de
ntfy de verdad.

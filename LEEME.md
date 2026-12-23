# Stock de tóner con cámara

Una webcam mira la estantería. El programa cuenta las cajas de tóner por su **marca de color** (cian, magenta,
amarillo, negro) y lee el **modelo** con OCR (C-EXV 55, C-EXV 51L…). Si algo baja del mínimo, avisa: en pantalla,
en `alertas.log` y, si quieres, en el móvil.

Todo está en `C:\stock-toner`. No guarda fotos: solo cantidades.

## La app (sin cmd)

En este PC: doble clic en `ABRIR-APP.cmd`. En otro PC: ver «Pasarla a otro portátil». La app y los comandos de más
abajo usan el mismo stock y la misma configuración; no los use a la vez con la cámara.

| Ficha | Para qué |
|---|---|
| **Stock** | Cuántas hay de cada tóner (`−`, `+` o pulsar en el número), el **mínimo** de cada uno y, en rojo, lo que falta. «Ver pedido» saca la lista para copiarla |
| **Cámara** | Elegir la cámara, marcar los huecos con el ratón, contar para probar y empezar a vigilar |
| **Historial** | Avisos y entradas/salidas |
| **Ajustes** | Avisos en pantalla, sonido y móvil (ntfy); cada cuánto cuenta; abrir y vigilar al encender el PC |

- **Falta** = hay menos que el mínimo. En el mínimo justo sale en amarillo y no avisa. Un tóner «sin contar» no avisa.
- «Pedir hasta tener» (botón Editar) es cuánto pedir: con mínimo 4 y 10 ahí, si quedan 3 pide 7. Vacío = hasta el mínimo.
- **Entrada o salida**: se enseña el código de barras de la caja y suma o resta 1. La primera vez pregunta
  de qué tóner es. También vale un lector USB o escribir el código. Lee códigos EAN/UPC, no QR.
- Al tocar cantidades a mano, el aviso sale a los 4 segundos de la última pulsación.
- Con la cámara vigilando, la cantidad que manda es la que ve la cámara (los botones + y − se quitan); al lado sale lo apuntado si no coincide.
- Si la app se cierra, no se vigila. Minimizada sí.

### Pasarla a otro portátil

1. `.\.venv\Scripts\python empaquetar.py` hace `StockToner-para-el-portatil.zip` (lleva su propio Python).
2. En el otro portátil (Windows 10/11 de 64 bits): extraer el zip y doble clic en `INSTALAR`. Se copia en
   `C:\StockToner` y crea el acceso directo. No necesita internet.
3. Para actualizar, lo mismo: conserva `config.json` y `stock.db`.

No se hace un `.exe` propio porque Windows (Control inteligente de aplicaciones) bloquea los que no van firmados.

### Poner la cámara

La cámara se guarda por su **nombre** y la app la elige sola (las virtuales, como el móvil, solo si se eligen a mano).
Dos formas:

- **Normal**: enchufada en el PC donde está la app. Es la buena para vigilar siempre.
- **Redirigida**: enchufada en el portátil desde el que se entra por escritorio remoto. En `mstsc`: Mostrar opciones →
  Recursos locales → Más → Dispositivos de captura de vídeo → marcarla y conectar. Al cerrar la conexión se deja de
  ver, así que sirve para configurar y probar, no para vigilar siempre.

Con la cámara enchufada, de frente a la estantería, a ~1 m y con luz, la primera vez **se configura sola**: lee las
cajas y pregunta montón a montón («8 cajas de cian. Compruebe el modelo.»). Al acabar se queda
vigilando, y se abre sola al iniciar sesión. Para repetirlo: ficha Cámara → **Detectar cajas**. «Marcar a mano» sigue
estando para lo que no reconozca.

### Cómo lee las cajas

1. Junta 8 fotos seguidas (quita el grano) e iguala la luz: sirve con poca luz, sombras o luz amarilla.
2. Busca la franja de color de cada caja. Descarta la de la tapa y la del costado, trozos sueltos y sombras.
3. Con la franja sabe si la caja está derecha, tumbada o del revés; recorta su etiqueta, la amplía y lee solo la línea
   del modelo, hasta tres veces con distinto tamaño si duda.
4. Vota por montón. Si no hay pruebas suficientes, **pregunta** en vez de suponer. Los modelos de una sola cifra
   (C-EXV 8) siempre los pregunta la primera vez.

### Cómo vigila

- Cuenta cada **5 s** (Ajustes) por el color de la marca; el número cambia tras 2 lecturas iguales (~10 s).
- Un aviso sale cuando el problema dura **60 s** (`confirmar_segundos` en `config.json`).
- No cuenta, y conserva lo último, si está a oscuras, si hay movimiento delante o si no reconoce la estantería (tapada
  o movida mucho; si dura, avisa).
- Si la cámara se mueve un poco, coloca los huecos en su nuevo sitio (`referencia.npz`: puntos sueltos, no una foto).
- Los textos se vuelven a leer aparte, como mucho cada 10 min y solo si cambian las cajas.
- Si hay cajas que no son de ningún sitio, lo dice en Stock y pregunta qué son.
- La X minimiza. Si se cae, un proceso guardián la reabre. Vigilando, el PC no se suspende solo.

**Límites:** cuenta lo que se ve de frente (lo de detrás, con «Cajas en fondo»). La C-EXV 1007 (caja negra) casi nunca
la lee. Cada caja debe medir unos 65 píxeles o más en la imagen (~1 m con la webcam de 90°); por debajo cuenta colores,
pero lee pocos modelos, y la app avisa de que está lejos. Con la cámara torcida más de 3-4° empeora la cuenta.

## Ficheros

| Fichero | Qué es |
|---|---|
| `stock_toner.py` | El programa (lo que se ejecuta) |
| `app.pyw`, `nucleo.py` | La app: la ventana y lo que hace por debajo |
| `zonas.py`, `camaras.py` | Configurarse sola y cámara movida; elegir la cámara por su nombre |
| `simulador/` | Estanterías inventadas para medir aciertos (`medir.py cuenta\|ocr\|dia desde hasta`) y la foto real estropeada (`real.py`) |
| `respaldo-app-v2/` | La app antes de leer caja por caja |
| `respaldo-app-v1/` | La app antes de configurarse sola |
| `empaquetar.py`, `instalar.py` | Hacen el zip para otro PC y lo instalan allí |
| `prueba-app/` | Pruebas: `t1.py` (sin ventana) y `t2.py` (con ventana y capturas) |
| `respaldo-antes-de-la-app/` | El programa como estaba antes de la app |
| `vision.py` | Detecta marcas de color, lee los modelos, huecos, pegatina PEDIR y marcadores |
| `datos.py` | La base de datos `stock.db` (SQLite, un solo fichero) |
| `avisos.py` | Avisos por pantalla, `alertas.log` y móvil (ntfy) |
| `config.json` | Toda la configuración: mínimos, huecos, colores, cámara… |
| `vigilar.bat` | Doble clic = vigilar con la cámara |
| `stock.txt` | El último informe (se reescribe en cada lectura) |
| `anotada.jpg` | La última imagen con lo detectado dibujado (se sobrescribe) |
| `marcadores_aruco.png` | Hoja con los 4 marcadores para imprimir |

## Instalar (solo la primera vez)

Desde PowerShell. Usa siempre `python -m pip`, porque Windows bloquea `pip.exe`:

```powershell
cd C:\stock-toner
```
```powershell
py -3.12 -m venv .venv
```
```powershell
.\.venv\Scripts\python -m pip install -r requirements.txt
```

La carpeta tiene que tener una ruta corta (como `C:\stock-toner`). Con rutas largas, el OCR (onnxruntime) no arranca.

## Uso

Todos los comandos se lanzan dentro de `C:\stock-toner`:

| Para… | Comando |
|---|---|
| Probar con una foto (no guarda nada) | `.\.venv\Scripts\python stock_toner.py --foto prueba2.jpg` |
| Ronda de fotos del móvil (suma todas) | `.\.venv\Scripts\python stock_toner.py --carpeta fotos` |
| …y guardarla en la base y avisar | añade `--guardar` |
| Vigilar con la cámara | `.\.venv\Scripts\python stock_toner.py --camara` (o doble clic en `vigilar.bat`) |
| Vigilar viendo lo que detecta | `.\.venv\Scripts\python stock_toner.py --camara --ver` (q para salir) |
| Ver el stock guardado y las alertas | `.\.venv\Scripts\python stock_toner.py --stock` |
| Apuntar que sacas 1 caja | `.\.venv\Scripts\python stock_toner.py --salida "C-EXV 55 cian"` |
| Apuntar que entran 5 | `.\.venv\Scripts\python stock_toner.py --entrada "C-EXV 55 cian" 5 --usuario maximo` |
| Corregir lo apuntado a 8 | `.\.venv\Scripts\python stock_toner.py --ajuste "C-EXV 55 cian" 8` |
| Imprimir los marcadores | `.\.venv\Scripts\python stock_toner.py --marcadores` |
| Marcar los huecos con el ratón | `.\.venv\Scripts\python stock_toner.py --definir-huecos camara` (o una foto) |

## Qué avisa

| Aviso | Cuándo |
|---|---|
| **Falta tóner** | Un producto está por debajo de su mínimo, o se ve la pegatina PEDIR de su hueco |
| **Tóner repuesto** | Vuelve a estar por encima del mínimo |
| **Revisar estantería** | Hay una caja de otro color en un hueco, o el OCR lee otro modelo en un hueco |
| **No cuadra el stock** | Lo apuntado con `--entrada`/`--salida` no coincide con lo que ve la cámara (3 lecturas seguidas) |
| **Cámara sin imagen** | La cámara lleva 10 minutos sin dar imagen (mientras tanto no se vigila nada) |

Cada aviso se manda **una sola vez**, al empezar, y otra cuando se arregla. Para no avisar por alguien que pasa por
delante, se usa la mediana de las 3 últimas lecturas (una por minuto).

## Configuración (`config.json`)

| Clave | Qué hace |
|---|---|
| `camara_nombre` | La cámara que usa la app, por su nombre |
| `camara` | Solo para los comandos: número de la cámara (0 la primera; si no se abre, prueba 1) |
| `resolucion` | `[1920, 1080]` para la Pretify 1080p |
| `intervalo_segundos` | Cada cuánto mira (60 = una vez por minuto) |
| `catalogo` | Modelos que existen. Un texto del OCR que no esté aquí se descarta, para que un error de lectura nunca invente un tóner. Vacío = acepta cualquiera |
| `minimos` | `"C-EXV 55 cian": 4`: mínimo por modelo y color (para lo que no tiene hueco) |
| `huecos` | Los sitios fijos de la estantería (ver abajo). Su mínimo manda sobre `minimos` |
| `pegatina_pedir` | El color de la pegatina PEDIR (verde fluorescente) |
| `aruco` | Los marcadores de las esquinas (`"activo": true` cuando estén pegados) |
| `avisos` | `ntfy_url` para el móvil, minutos sin imagen antes de avisar y lecturas seguidas para "no cuadra" |
| `alias_texto` | Si una caja pone otra cosa, p. ej. `"CANON 069": "CRG 069"` (y añade `CRG 069` al `catalogo`) |
| `colores`, `fondo`, `negro`, `marca` | Ajuste fino de la detección: no tocar sin probar con `--foto` |

### Huecos

Un hueco es un sitio fijo para un solo producto (código tipo `E1-B2-H03`: estantería 1, balda 2, hueco 3):

```json
{"codigo": "E1-B1-H01", "modelo": "C-EXV 55", "color": "cian",
 "rect": [0.02, 0.01, 0.48, 0.21], "minimo": 4, "maximo": 10, "profundidad": 1}
```

- `rect` es la zona en la imagen, en fracciones (0 a 1): izquierda, arriba, derecha, abajo. No hace falta escribirlo
  a mano: `--definir-huecos camara` saca una foto, los dibujas con el ratón y responde a las preguntas.
- `profundidad`: si detrás de cada caja que se ve hay otra, pon 2 (cuenta el doble).
- Dentro de un hueco se cuentan las marcas de su color. Una caja de otro color avisa "Revisar".

### Pegatina PEDIR

Una pegatina **verde fluorescente** pegada en el fondo del hueco, a la altura del mínimo. Mientras haya cajas, la
tapan; cuando se ve, avisa "Falta" aunque el recuento diga otra cosa. El verde se eligió porque no está en las cajas
ni en la estantería (las vigas son naranjas). Para quitarla: `"activa": false`.

### Marcadores (ArUco)

Si la cámara se mueve un poco, los huecos dejan de cuadrar. Con los 4 marcadores pegados en las esquinas de la zona,
el programa endereza la imagen antes de contar y los huecos siempre caen en su sitio:

1. Ejecuta `--marcadores` e imprime `marcadores_aruco.png` en A4 al 100 %.
2. Recorta los 4 dejando el borde blanco y pégalos: 0 arriba-izquierda, 1 arriba-derecha, 2 abajo-derecha,
   3 abajo-izquierda.
3. Pon `"activo": true` en `aruco` y **vuelve a marcar los huecos** con `--definir-huecos camara`.

Si falta un marcador (tapado, caído), cuenta igual pero avisa "Revisar".

### Avisos al móvil (ntfy)

1. Instala la app **ntfy** (gratis, Android e iPhone).
2. En la app, suscríbete a un tema con un nombre difícil de adivinar, p. ej. `toner-almacen-x7k29q`. Cualquiera que
   sepa el nombre lo puede leer.
3. En `config.json`: `"ntfy_url": "https://ntfy.sh/toner-almacen-x7k29q"`.

## Base de datos (`stock.db`)

| Tabla | Qué guarda |
|---|---|
| `productos` | Cada modelo y color, con mínimo, máximo y EAN (para la app del móvil) |
| `ubicaciones` | Los huecos de `config.json` |
| `lecturas` | Lo que ve cada cámara. Solo se guarda cuando la cantidad **cambia** |
| `movimientos` | Entradas, salidas y ajustes apuntados a mano |
| `alertas` | Avisos abiertos y cerrados, con fecha |

`--stock` lo enseña todo. Se puede abrir con [DB Browser for SQLite](https://sqlitebrowser.org/) para hacer
consultas o exportar a Excel.

Si usas `--carpeta … --guardar` y la cámara a la vez, que sea para **zonas distintas**: si no, se suman dos veces.

## Para que lea bien

- La cámara a ~1 m de la balda, de frente. A más distancia cuenta los colores, pero el OCR no lee los modelos.
- Todas las cajas con la marca de color y la etiqueta del modelo hacia la cámara.
- Buena luz y sin reflejos (una tira LED encima de la balda ayuda mucho).
- Las cajas negras con letras blancas (C350, C-EXV 1007) el OCR no las lee: van a `SIN IDENTIFICAR`. Para ellas,
  pon un hueco o un `alias_texto`.
- Las marcas negras son las menos fiables. En los huecos de color no se cuentan.
- Comprueba siempre con `--ver` o mirando `anotada.jpg`: cada recuadro de color es una caja contada.

## Arrancar solo al encender el PC

Programador de tareas → Crear tarea básica → "Al iniciar sesión" → Iniciar un programa →
`C:\stock-toner\vigilar.bat`.

## Privacidad

Encuadra solo la estantería, sin pasillos ni puestos de trabajo. El programa no guarda fotos (`anotada.jpg` se
sobrescribe cada minuto). Si en la zona trabaja gente, hay que informarles (LOPDGDD, art. 89).

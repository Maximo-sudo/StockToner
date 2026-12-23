"""Stock de tóner: la ventana. Doble clic para abrirla. Lo que hace por debajo está en nucleo.py."""
import ctypes
import gc
import os
import queue
import secrets
import subprocess
import sys
import threading
import time
import tkinter as tk
import traceback
import winreg
from pathlib import Path
from tkinter import messagebox, ttk

AQUI = Path(__file__).resolve().parent
os.chdir(AQUI)
sys.path.insert(0, str(AQUI))
if sys.stdout is None:  # con pythonw no hay consola
    sys.stdout = sys.stderr = open(os.devnull, "w", encoding="utf-8")



def guardian():
    """Abre la app en otro proceso y, si se cae sola, la vuelve a abrir. Termina cuando se cierra a propósito."""
    caidas = []
    while True:
        cod = subprocess.call([sys.executable, str(AQUI / "app.pyw"), "--ventana", *sys.argv[1:]], cwd=AQUI)
        if cod == 0:
            return
        caidas = [t for t in caidas if time.time() - t < 600] + [time.time()]
        with (AQUI / "errores.log").open("a", encoding="utf-8") as fh:
            fh.write(time.strftime("%d/%m/%Y %H:%M:%S") + f" La app se ha caído (código {cod}). La abro otra vez.\n")
        if len(caidas) > 5:  # algo va mal de verdad: insistir no lo arregla
            ctypes.windll.user32.MessageBoxW(None, "La app se cierra sola una y otra vez. El detalle está en "
                                             "errores.log.", "Stock de tóner", 0x10)
            return
        time.sleep(3)


if __name__ == "__main__" and "--ventana" not in sys.argv:
    guardian()
    sys.exit()

import cv2  # noqa: E402
from PIL import Image, ImageDraw, ImageTk  # noqa: E402

import avisos  # noqa: E402
import camaras  # noqa: E402
import nucleo as nuc  # noqa: E402
import vision  # noqa: E402
import zonas  # noqa: E402

TITULO = "Stock de tóner"
FONDO = TARJETA = "#FFFFFF"
LINEA, TINTA, SUAVE, NEGRO_V = "#D5D5D5", "#1B1B1B", "#666666", "#202020"
ROJO, ROJO_F, AMBAR, AMBAR_F, VERDE = "#B3131B", "#FBE6E4", "#7A5200", "#FFF4D1", "#2B6A33"
TONOS = {"cian": "#00A0E3", "magenta": "#D9207A", "amarillo": "#FFD900", "negro": "#222222"}
CLAVE_RUN = r"Software\Microsoft\Windows\CurrentVersion\Run"
NOMBRES_ALERTA = {"falta": "Falta tóner", "revisar": "Revisar", "no_cuadra": "No cuadra", "camara": "Cámara",
                  "perdida": "Cámara"}


def entero(texto, que, minimo=0, vacio=None):
    """Número entero de un campo. Vacío = `vacio`. ValueError con un texto que se puede enseñar."""
    texto = str(texto).strip()
    if not texto:
        return vacio
    if not texto.isdecimal() or not minimo <= int(texto) <= 9999:
        raise ValueError(f"{que}: escriba un número entero a partir de {minimo}.")
    return int(texto)


def arranque_con_windows(poner=None):
    """Sin argumento dice si está puesto; con True o False lo pone o lo quita."""
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, CLAVE_RUN) as k:
        if poner is None:
            try:
                return str(AQUI) in winreg.QueryValueEx(k, "StockToner")[0]
            except OSError:
                return False
        if poner:
            exe = Path(sys.executable).with_name("pythonw.exe")
            winreg.SetValueEx(k, "StockToner", 0, winreg.REG_SZ, f'"{exe}" "{AQUI / "app.pyw"}" --minimizada')
        else:
            try:
                winreg.DeleteValue(k, "StockToner")
            except OSError:
                pass
    return poner


def icono():
    """Una caja blanca con las cuatro franjas de color de los tóneres."""
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rectangle((3, 9, 60, 55), fill="white", outline="#1B1B1B", width=4)
    for i, c in enumerate(vision.COLORES):
        d.rectangle((12 + i * 11, 18, 18 + i * 11, 46), fill=TONOS[c])
    return img


class Desplazable(tk.Frame):
    """Marco con barra vertical. Lo que se mete va en .dentro"""

    def __init__(self, padre):
        super().__init__(padre, bg=FONDO)
        self.lienzo = tk.Canvas(self, bg=FONDO, highlightthickness=0)
        barra = ttk.Scrollbar(self, command=self.lienzo.yview)

        def poner(a, b):  # la barra solo sale si hace falta
            if float(a) <= 0 and float(b) >= 1:
                barra.pack_forget()
            elif not barra.winfo_ismapped():
                barra.pack(side="right", fill="y", before=self.lienzo)
            barra.set(a, b)
        self.lienzo.configure(yscrollcommand=poner)
        self.lienzo.pack(side="left", fill="both", expand=True)
        self.dentro = tk.Frame(self.lienzo, bg=FONDO)
        ventana = self.lienzo.create_window(0, 0, window=self.dentro, anchor="nw")
        self.dentro.bind("<Configure>", lambda _e: self.lienzo.configure(scrollregion=self.lienzo.bbox("all")))
        self.lienzo.bind("<Configure>", lambda e: self.lienzo.itemconfigure(ventana, width=e.width))
        self.bind("<Enter>", lambda _e: self.bind_all("<MouseWheel>", self._rueda))
        self.bind("<Leave>", lambda _e: self.unbind_all("<MouseWheel>"))

    def _rueda(self, e):
        if self.dentro.winfo_height() > self.lienzo.winfo_height():
            self.lienzo.yview_scroll(-1 if e.delta > 0 else 1, "units")


class Dialogo(tk.Toplevel):
    """Ventana pequeña encima de la principal."""

    def __init__(self, app, titulo):
        super().__init__(app.raiz, bg=TARJETA)
        self.app = app
        self.withdraw()
        self.title(titulo)
        self.resizable(False, False)
        self.transient(app.raiz)
        self.cuerpo = tk.Frame(self, bg=TARJETA, padx=app.px(20), pady=app.px(16))
        self.cuerpo.pack(fill="both", expand=True)
        self.bind("<Escape>", lambda _e: self.destroy())

    def mostrar(self, foco=None):
        self.update_idletasks()
        r = self.app.raiz
        x = r.winfo_rootx() + (r.winfo_width() - self.winfo_reqwidth()) // 2
        y = r.winfo_rooty() + max(0, (r.winfo_height() - self.winfo_reqheight()) // 3)
        self.geometry(f"+{max(0, x)}+{max(0, y)}")
        self.deiconify()
        self.grab_set()
        (foco or self).focus_set()

    def campo(self, fila, texto, valor="", ayuda=None, ancho=12, valores=None):
        tk.Label(self.cuerpo, text=texto, bg=TARJETA, fg=TINTA).grid(row=fila, column=0, sticky="w", pady=5)
        if valores is None:
            w = ttk.Entry(self.cuerpo, width=ancho)
            w.insert(0, "" if valor is None else str(valor))
        else:
            w = ttk.Combobox(self.cuerpo, values=valores, width=ancho, state="readonly")
            if valor:
                w.set(valor)
        w.grid(row=fila, column=1, sticky="w", padx=(self.app.px(14), 0))
        if ayuda:
            tk.Label(self.cuerpo, text=ayuda, bg=TARJETA, fg=SUAVE, font=self.app.f_peq).grid(
                row=fila, column=2, sticky="w", padx=8)
        return w

    def botones(self, fila, aceptar, texto="Guardar", borrar=None):
        self.error = tk.Label(self.cuerpo, bg=TARJETA, fg=ROJO, justify="left", wraplength=self.app.px(380))
        self.error.grid(row=fila, column=0, columnspan=3, sticky="w")

        def probar(_e=None):
            try:
                aceptar()
            except ValueError as e:
                self.error.configure(text=str(e))
                return
            self.destroy()
            self.app.refrescar()
        m = tk.Frame(self.cuerpo, bg=TARJETA)
        m.grid(row=fila + 1, column=0, columnspan=3, sticky="ew", pady=(self.app.px(10), 0))
        ttk.Button(m, text=texto, default="active", command=probar).pack(side="right")
        ttk.Button(m, text="Cancelar", command=self.destroy).pack(side="right", padx=8)
        if borrar:
            ttk.Button(m, text="Borrar", command=borrar).pack(side="left")
        self.bind("<Return>", probar)


class App:
    def __init__(self, raiz, nucleo):
        self.raiz, self.n = raiz, nucleo
        self.escala = raiz.winfo_fpixels("1i") / 96
        self.cola = queue.Queue()
        self.camara = self.vigilante = self.escaner = self.congelada = None
        self.filas_w, self.claves, self.avisos_v = {}, None, []
        self.arrastre = self.tarea_revisar = self.asistente = None
        self.leyendo = ""            # qué está leyendo el asistente, o vacío
        self.ofrecido = False        # la configuración sola se ofrece una vez cada vez que se abre
        self.limpieza = time.time()
        self.visto_camara = 0.0      # desde cuándo se ve imagen
        self.pedir_cierre = ctypes.windll.kernel32.CreateEventW(None, True, False, "StockTonerCerrar")
        avisos.EN_SEGUNDO_PLANO = True
        avisos.OYENTES.append(lambda t, m, u: self.cola.put(("aviso", t, m, u)))
        self._estilo()
        raiz.title(TITULO)
        raiz.iconphoto(True, ImageTk.PhotoImage(icono()))
        ancho = min(self.px(860), raiz.winfo_screenwidth() - 40)
        alto = min(self.px(640), raiz.winfo_screenheight() - 100)
        raiz.geometry(f"{ancho}x{alto}")
        raiz.minsize(min(ancho, self.px(780)), min(alto, self.px(520)))
        raiz.protocol("WM_DELETE_WINDOW", self.aspa)
        raiz.report_callback_exception = self._fallo

        self.pie = tk.Label(raiz, bg="#F0F0F0", fg=TINTA, anchor="w", padx=self.px(12), pady=self.px(5), font=self.f_peq)
        self.pie.pack(side="bottom", fill="x")
        tk.Frame(raiz, bg=LINEA, height=1).pack(side="bottom", fill="x")
        self.fichas = ttk.Notebook(raiz)
        self.fichas.pack(fill="both", expand=True)
        for nombre, hacer in (("Stock", self._ficha_stock), ("Cámara", self._ficha_camara),
                              ("Historial", self._ficha_historial), ("Ajustes", self._ficha_ajustes)):
            marco = tk.Frame(self.fichas, bg=FONDO, padx=self.px(14), pady=self.px(12))
            self.fichas.add(marco, text=nombre)
            if nombre == "Ajustes":  # en pantallas pequeñas no cabe entera
                caja = Desplazable(marco)
                caja.pack(fill="both", expand=True)
                marco = tk.Frame(caja.dentro, bg=FONDO)
                marco.pack(anchor="nw")
                tk.Frame(marco, bg=FONDO, width=self.px(640)).pack()  # no más ancho, aunque la ventana sea grande
            hacer(marco)
        self.fichas.bind("<<NotebookTabChanged>>", lambda _e: self._cambio_ficha())
        self.refrescar()
        self._pulso()
        self._pulso_video()
        if self.n.opcion("vigilar_al_abrir"):
            self.vigilar(True)
        elif not self.n.cfg.get("huecos"):
            self.fichas.select(1)    # la primera vez: a la cámara, y en cuanto se vea, a configurarse sola

    def px(self, n):
        return int(n * self.escala)

    def _fallo(self, *exc):
        texto = "".join(traceback.format_exception(*exc))
        with (AQUI / "errores.log").open("a", encoding="utf-8") as fh:
            fh.write(time.strftime("%d/%m/%Y %H:%M:%S\n") + texto + "\n")
        messagebox.showerror(TITULO, f"Algo ha fallado: {exc[1]}\n\nEl detalle está en errores.log.")

    def _estilo(self):
        """Los controles son los de Windows; aquí solo se ajustan fondos y márgenes."""
        self.f, self.f_peq = ("Segoe UI", 10), ("Segoe UI", 9)
        self.f_neg, self.f_num = ("Segoe UI Semibold", 10), ("Segoe UI Semibold", 13)
        self.raiz.configure(bg="#F0F0F0")
        self.raiz.option_add("*Font", "{Segoe UI} 10")
        s = ttk.Style()
        if "vista" in s.theme_names():
            s.theme_use("vista")
        s.configure(".", font=self.f)
        s.configure("TNotebook.Tab", padding=(self.px(12), self.px(3)))
        s.configure("TButton", background=FONDO, padding=(self.px(6), self.px(1)))
        s.configure("Mini.TButton", padding=0, width=2)
        for w in ("TCheckbutton", "TRadiobutton", "Toolbutton"):
            s.configure(w, background=FONDO)
        s.configure("Toolbutton", padding=(self.px(8), self.px(2)), foreground=SUAVE)
        for nombre, fondo in (("falta", ROJO_F), ("justo", AMBAR_F)):
            s.configure(f"{nombre}.Toolbutton", background=fondo, foreground=TINTA)
        s.configure("TSpinbox", padding=(self.px(3), self.px(2), 0, 0))
        s.configure("Treeview", rowheight=self.px(23))
        s.configure("Treeview.Heading", font=self.f_peq)

    def seccion(self, padre, titulo, **pack):
        m = tk.Frame(padre, bg=FONDO)
        m.pack(**(pack or dict(fill="x", pady=(0, self.px(18)))))
        tk.Label(m, text=titulo, bg=FONDO, fg=TINTA, font=self.f_neg).pack(anchor="w", pady=(0, self.px(4)))
        return m

    # ------------------------------------------------------------ ficha Stock
    COLUMNAS = (12, 118, 88, 30, 52, 30, 100, 170, 70)  # franja, modelo, color, −, hay, +, mínimo, situación, editar

    def _columnas(self, marco):
        for i, an in enumerate(self.COLUMNAS):
            marco.grid_columnconfigure(i, minsize=self.px(an), weight=1 if i == 7 else 0)

    def _ficha_stock(self, m):
        arriba = tk.Frame(m, bg=FONDO)
        arriba.pack(fill="x", pady=(0, self.px(10)))
        self.banda_txt = tk.Label(arriba, font=self.f_num, anchor="w", bg=FONDO)
        self.banda_txt.pack(side="left")
        self.banda_btn = ttk.Button(arriba, text="Ver pedido", command=self.ver_pedido)
        ttk.Button(arriba, text="Añadir tóner…", command=lambda: self.editar(None)).pack(side="right")
        ttk.Button(arriba, text="Entrada o salida…", command=self.abrir_escaner).pack(side="right", padx=self.px(6))
        self.nuevas = tk.Frame(m, bg=AMBAR_F, padx=self.px(8), pady=self.px(4))
        self.nuevas_txt = tk.Label(self.nuevas, bg=AMBAR_F, fg=TINTA, anchor="w")
        self.nuevas_txt.pack(side="left", fill="x", expand=True)
        ttk.Button(self.nuevas, text="Identificar…", command=lambda: self.configurar_sola(False)).pack(side="right")
        cabecera = tk.Frame(m, bg=FONDO)
        cabecera.pack(fill="x")
        self._columnas(cabecera)
        for i, texto in ((1, "Modelo"), (2, "Color"), (4, "Hay"), (6, "Mínimo"), (7, "Situación")):
            tk.Label(cabecera, text=texto, bg=FONDO, fg=SUAVE, font=self.f_peq).grid(
                row=0, column=i, sticky="" if i == 4 else "w", padx=({1: self.px(8), 6: self.px(18), 7: self.px(18)}.get(i, 0), 0))
        self.lista = Desplazable(m)
        self.lista.pack(fill="both", expand=True, pady=(self.px(2), 0))

    def refrescar(self):
        filas = self.n.filas()
        claves = [f["clave"] for f in filas]
        if claves != self.claves:
            self._montar_lista(filas)
            self.claves = claves
        for f in filas:
            self._pintar_fila(f)
        faltan = [f for f in filas if f["estado"] == "falta"]
        sin = sum(f["estado"] == "sin_contar" for f in filas)
        if faltan:
            tinta, texto = ROJO, "Falta 1 tóner" if len(faltan) == 1 else f"Faltan {len(faltan)} tóneres"
            self.banda_btn.pack(side="left", padx=self.px(12))
        else:
            self.banda_btn.pack_forget()
            tinta, texto = TINTA, "No falta ningún tóner"
        if not filas:
            texto = "La lista está vacía"
        elif sin and not faltan:
            texto = f"{sin} sin contar"
        self.banda_txt.configure(text=texto, fg=tinta)
        if self.vigilante and self.n.sin_zona >= 2:
            self.nuevas_txt.configure(text=f"Hay {self.n.sin_zona} cajas a la vista sin identificar.")
            self.nuevas.pack(fill="x", pady=(0, self.px(8)), after=self.banda_txt.master)
        else:
            self.nuevas.pack_forget()
        self.raiz.title(f"({len(faltan)}) {TITULO}" if faltan else TITULO)

    def _montar_lista(self, filas):
        for w in self.lista.dentro.winfo_children():
            w.destroy()
        self.filas_w = {}
        modelo = None
        for f in filas:
            nuevo = f["modelo"] != modelo
            if nuevo:
                modelo = f["modelo"]
                tk.Frame(self.lista.dentro, bg=LINEA, height=1).pack(fill="x")
            self.filas_w[f["clave"]] = self._montar_fila(self.lista.dentro, f, nuevo)

    def _montar_fila(self, padre, f, con_modelo):
        clave = f["clave"]
        marco = tk.Frame(padre, bg=FONDO)
        marco.pack(fill="x")
        self._columnas(marco)
        w = {"marco": marco}
        # La misma franja de color que lleva la caja.
        tk.Frame(marco, bg=TONOS[f["color"]], width=self.px(6)).grid(row=0, column=0, sticky="nsw", pady=1)
        w["modelo"] = tk.Label(marco, text=f["modelo"] if con_modelo else "", anchor="w", font=self.f_neg, fg=TINTA)
        w["modelo"].grid(row=0, column=1, sticky="w", padx=(self.px(8), 0), pady=self.px(5))
        w["nombre"] = tk.Label(marco, text=f["color"].capitalize(), anchor="w", fg=TINTA)
        w["nombre"].grid(row=0, column=2, sticky="w")
        w["menos"] = ttk.Button(marco, text="−", style="Mini.TButton", command=lambda: self.sumar(clave, -1))
        w["menos"].grid(row=0, column=3)
        w["hay"] = tk.Label(marco, font=self.f_num, cursor="hand2")
        w["hay"].bind("<Button-1>", lambda _e: self.contar(clave))
        w["hay"].grid(row=0, column=4, sticky="ew")
        w["mas"] = ttk.Button(marco, text="+", style="Mini.TButton", command=lambda: self.sumar(clave, 1))
        w["mas"].grid(row=0, column=5)
        w["min"] = tk.StringVar()
        caja = w["caja"] = ttk.Spinbox(marco, from_=0, to=999, width=4, textvariable=w["min"],
                                       command=lambda: self._guardar_minimo(clave))
        caja.bind("<Return>", lambda _e: self._guardar_minimo(clave))
        caja.bind("<FocusOut>", lambda _e: self._guardar_minimo(clave))
        caja.bind("<MouseWheel>", self._rueda_en_fila)
        caja.grid(row=0, column=6, sticky="w", padx=(self.px(18), 0))
        w["estado"] = tk.Label(marco, anchor="w")
        w["estado"].grid(row=0, column=7, sticky="w", padx=(self.px(18), 0))
        w["editar"] = ttk.Button(marco, text="Editar", style="Toolbutton", command=lambda: self.editar(clave))
        w["editar"].grid(row=0, column=8, padx=self.px(6))
        return w

    def _rueda_en_fila(self, e):
        """La rueda baja por la lista. Si no, cambiaría el mínimo sin querer al pasar por encima."""
        self.lista._rueda(e)
        return "break"

    def _pintar_fila(self, f):
        w = self.filas_w[f["clave"]]
        fondo, tinta, texto = {
            "falta": (ROJO_F, ROJO, f"Pedir {f['pedir']}" + (" (pegatina)" if f["pegatina"] else "")),
            "justo": (AMBAR_F, AMBAR, "En el mínimo"),
            "ok": (FONDO, SUAVE, ""),
            "sin_contar": (FONDO, SUAVE, "Sin contar"),
        }[f["estado"]]
        cuenta_camara = bool(self.vigilante) and f["origen"] == "cámara"
        if f["origen"] == "cámara" and f["apuntado"] is not None and f["apuntado"] != f["hay"]:
            texto += (", a" if texto else "A") + f"puntadas {f['apuntado']}"
        for k in ("marco", "modelo", "nombre", "hay", "estado"):
            w[k].configure(bg=fondo)
        w["hay"].configure(text="?" if f["hay"] is None else f["hay"], fg=ROJO if f["estado"] == "falta" else TINTA)
        w["estado"].configure(text=texto, fg=tinta)
        w["editar"].configure(style=f"{f['estado']}.Toolbutton" if fondo != FONDO else "Toolbutton")
        for k in ("menos", "mas"):  # si la está contando la cámara, a mano no se cambia
            if cuenta_camara:
                w[k].grid_remove()
            else:
                w[k].grid()
        if self.raiz.focus_get() is not w["caja"]:
            w["min"].set("" if f["minimo"] is None else f["minimo"])

    def _guardar_minimo(self, clave):
        f = self.n.fila(clave)
        if not f or clave not in self.filas_w:
            return
        var = self.filas_w[clave]["min"]
        try:
            nuevo = entero(var.get(), "Mínimo")
        except ValueError:
            var.set("" if f["minimo"] is None else f["minimo"])
            return
        if nuevo != f["minimo"]:
            maximo = f["maximo"]
            if maximo is not None and nuevo is not None and maximo < nuevo:
                maximo = nuevo
            self.n.poner_limites({clave: (nuevo, maximo)}, revisar=False)
            self.revisar_luego()
            self.refrescar()

    def revisar_luego(self):
        """Los avisos esperan 4 s sin tocar nada: así, al ir pulsando +, no llega un aviso por cada pulsación."""
        if self.tarea_revisar:
            self.raiz.after_cancel(self.tarea_revisar)
        self.tarea_revisar = self.raiz.after(4000, self._revisar_ya)

    def _revisar_ya(self):
        self.tarea_revisar = None
        self.n.revisar_minimos()
        self.refrescar()

    def sumar(self, clave, cuanto):
        self.n.mover(clave, "entrada" if cuanto > 0 else "salida", abs(cuanto), revisar=False)
        self.revisar_luego()
        self.refrescar()

    def contar(self, clave):
        f = self.n.fila(clave)
        d = Dialogo(self, clave)
        c = d.campo(0, "¿Cuántas cajas hay?", f["apuntado"] if f["apuntado"] is not None else f["hay"])
        c.select_range(0, "end")

        def guardar():
            cuantas = entero(c.get(), "Cajas")
            if cuantas is None:
                raise ValueError("Escriba cuántas hay.")
            self.n.mover(clave, "ajuste", cuantas, "recuento", revisar=False)
            self.revisar_luego()
        d.botones(1, guardar)
        d.mostrar(c)

    def editar(self, clave, ean=""):
        """Ficha de un tóner. clave=None: uno nuevo."""
        f = self.n.fila(clave) if clave else dict(minimo=4, maximo=None, ean=ean, hay=None)
        d = Dialogo(self, clave or "Añadir tóner")
        modelo = color = cantidad = None
        if not clave:
            modelo = d.campo(0, "Modelo", ayuda="por ejemplo C-EXV 55", ancho=18)
            color = d.campo(1, "Color", valores=list(vision.COLORES), ancho=16)
            cantidad = d.campo(2, "Cajas que hay ahora", ayuda="vacío = sin contar")
        minimo = d.campo(3, "Mínimo", f["minimo"], "por debajo se marca en rojo y avisa")
        maximo = d.campo(4, "Pedir hasta tener", f["maximo"], "vacío = pedir hasta el mínimo")
        codigo = d.campo(5, "Código de barras", f["ean"], "opcional, para meterlo con la cámara", ancho=18)

        def guardar():
            mi, ma = entero(minimo.get(), "Mínimo"), entero(maximo.get(), "Pedir hasta")
            if mi is not None and ma is not None and ma < mi:
                raise ValueError("«Pedir hasta tener» no puede ser menor que el mínimo.")
            barras = codigo.get().strip()
            otro = self.n.por_ean(barras) if barras else None
            if otro and otro != clave:
                raise ValueError(f"Ese código ya es de {otro}.")
            if clave:
                self.n.poner_limites({clave: (mi, ma)}, revisar=False)
                self.n.poner_ean(clave, barras)
            else:
                self.n.alta(modelo.get(), color.get(), mi, ma, barras, entero(cantidad.get(), "Cajas"))
            self.revisar_luego()

        def borrar():
            if messagebox.askyesno(TITULO, f"¿Borrar {clave} con todo su historial? No se puede deshacer.",
                                   icon="warning", default="no", parent=d):
                self.n.borrar(clave)
                d.destroy()
                self.refrescar()
                self._pintar_huecos()
        d.botones(6, guardar, borrar=borrar if clave else None)
        d.mostrar(modelo or minimo)

    def ver_pedido(self):
        lineas = "\n".join(f"{n} x {clave}" for clave, n in self.n.pedido())
        d = Dialogo(self, "Pedido")
        tk.Label(d.cuerpo, text="Tóner que falta:", bg=TARJETA, fg=TINTA).pack(anchor="w")
        t = tk.Text(d.cuerpo, width=36, height=min(14, lineas.count("\n") + 2), relief="solid", bd=1, padx=8, pady=6)
        t.insert("1.0", lineas)
        t.configure(state="disabled")
        t.pack(pady=10)

        def copiar():
            self.raiz.clipboard_clear()
            self.raiz.clipboard_append("Pedido de tóner:\n" + lineas)
            b.configure(text="Copiado")
        b = ttk.Button(d.cuerpo, text="Copiar", default="active", command=copiar)
        b.pack(side="right")
        ttk.Button(d.cuerpo, text="Cerrar", command=d.destroy).pack(side="right", padx=8)
        d.mostrar()

    # ------------------------------------------------------------ meter y sacar con el código de barras
    def abrir_escaner(self):
        if self.escaner:
            return
        d = self.escaner = Dialogo(self, "Entrada o salida de cajas")
        d.modo = tk.StringVar(value="entrada")
        fila = tk.Frame(d.cuerpo, bg=TARJETA)
        fila.pack(fill="x")
        for texto, valor in (("Entrada (+1)", "entrada"), ("Salida (−1)", "salida")):
            ttk.Radiobutton(fila, text=texto, value=valor, variable=d.modo).pack(side="left", padx=(0, self.px(16)))
        caja = tk.Frame(d.cuerpo, width=self.px(520), height=self.px(293), bg=NEGRO_V)
        caja.pack_propagate(False)
        caja.pack(pady=self.px(10))
        d.video = tk.Label(caja, bg=NEGRO_V, fg="white", text="Abriendo la cámara…")
        d.video.pack(fill="both", expand=True)
        d.resultado = tk.Label(d.cuerpo, bg=TARJETA, fg=TINTA, font=self.f_neg, anchor="w",
                               text="Ponga el código de barras de la caja delante de la cámara.")
        d.resultado.pack(fill="x")
        abajo = tk.Frame(d.cuerpo, bg=TARJETA)
        abajo.pack(fill="x", pady=(self.px(8), 0))
        tk.Label(abajo, text="Código a mano:", bg=TARJETA, fg=SUAVE).pack(side="left")
        campo = ttk.Entry(abajo, width=18)
        campo.pack(side="left", padx=8)

        def a_mano(_e):
            if campo.get().strip():
                self._codigo(campo.get().strip())
            campo.delete(0, "end")
        campo.bind("<Return>", a_mano)
        ttk.Button(abajo, text="Terminar", command=d.destroy).pack(side="right")
        fin = threading.Event()

        def cerrar(e):
            if e.widget is d:
                fin.set()
                self.escaner = None
                self._ajustar_camara()
        d.bind("<Destroy>", cerrar)

        def leer():
            lector = nuc.LectorCodigos()
            while not fin.wait(0.08):
                cam = self.camara
                foto = cam.foto() if cam else None
                if foto is None:
                    continue
                try:
                    for c in lector.leer(foto):
                        self.cola.put(("codigo", c))
                except cv2.error:
                    pass  # una imagen rara no para el lector
        threading.Thread(target=leer, daemon=True).start()
        self._ajustar_camara()
        d.mostrar(campo)

    def _codigo(self, codigo):
        d = self.escaner
        if not d or getattr(d, "preguntando", False):
            return
        clave = self.n.por_ean(codigo)
        if clave is None:
            self._asociar(codigo)
            return
        meter = d.modo.get() == "entrada"
        hecho = self.n.mover(clave, d.modo.get(), 1, "código de barras", revisar=False)
        self.revisar_luego()
        self.refrescar()
        hay = self.n.fila(clave)["apuntado"] or 0
        if hecho:
            self.raiz.bell()
            d.resultado.configure(text=f"{'+1' if meter else '−1'}  {clave}: ahora {hay}", fg=VERDE)
        else:
            d.resultado.configure(text=f"{clave}: no se puede sacar, no hay ninguna apuntada", fg=ROJO)

    def _asociar(self, codigo):
        padre = self.escaner
        padre.preguntando = True
        d = Dialogo(self, "Código nuevo")
        tk.Label(d.cuerpo, text=f"El código {codigo} no está asociado a ningún tóner.", bg=TARJETA,
                 fg=TINTA).grid(row=0, column=0, columnspan=3, sticky="w")
        nuevo = "Uno que no está en la lista…"
        cual = d.campo(1, "¿Qué tóner es?", valores=[f["clave"] for f in self.n.filas()] + [nuevo], ancho=28)
        otro = []

        def guardar():
            if not cual.get():
                raise ValueError("Elija el tóner.")
            if cual.get() == nuevo:
                otro.append(True)
            else:
                self.n.poner_ean(cual.get(), codigo)

        def cerrar(e):
            if e.widget is not d:
                return
            padre.preguntando = False
            if otro:
                padre.destroy()
                self.raiz.after(50, lambda: self.editar(None, codigo))
            elif self.escaner is padre:
                padre.grab_set()
                if self.n.por_ean(codigo):
                    self._codigo(codigo)
        d.bind("<Destroy>", cerrar)
        d.botones(2, guardar, "Aceptar")
        d.mostrar(cual)

    # ------------------------------------------------------------ ficha Cámara
    def _ficha_camara(self, m):
        lado = tk.Frame(m, bg=FONDO, width=self.px(270))
        lado.pack(side="right", fill="y", padx=(self.px(12), 0))
        lado.pack_propagate(False)
        self.b_vigilar = ttk.Button(lado, text="Empezar a vigilar", command=lambda: self.vigilar(self.vigilante is None))
        self.b_vigilar.pack(side="bottom", fill="x", ipady=self.px(3))
        self.b_probar = ttk.Button(lado, text="Probar el recuento", command=self._probar)
        self.b_probar.pack(side="bottom", fill="x", pady=self.px(6))

        t = self.seccion(lado, "Cámara")
        self.c_cam = ttk.Combobox(t, state="readonly")
        self.c_cam.pack(fill="x")
        self.c_cam.bind("<<ComboboxSelected>>", lambda _e: self._elegir_camara())
        f = tk.Frame(t, bg=FONDO)
        f.pack(fill="x", pady=(self.px(6), 0))
        ttk.Button(f, text="Buscar", width=8, command=self._buscar).pack(side="left", fill="x", expand=True)
        ttk.Button(f, text="Girar", width=8, command=self._girar).pack(side="left", fill="x", expand=True,
                                                                      padx=(self.px(6), 0))
        self._listar_camaras()

        t = self.seccion(lado, "Sitios de la estantería", fill="both", expand=True)
        self.b_sola = ttk.Button(t, text="Detectar cajas", default="active", command=self._pedir_configurar)
        self.b_sola.pack(fill="x")
        self.b_marcar = ttk.Button(t, text="Marcar a mano", command=self._marcar)
        self.b_marcar.pack(fill="x", pady=(self.px(6), 0))
        ttk.Button(t, text="Quitar de la lista", command=self._quitar_hueco).pack(side="bottom", fill="x")
        self.l_huecos = tk.Listbox(t, height=3, relief="flat", bd=2, font=self.f, exportselection=False, fg=TINTA,
                                   highlightthickness=1, highlightbackground=LINEA, highlightcolor=LINEA,
                                   selectbackground="#0078D7", selectforeground="white", activestyle="none")
        self.l_huecos.pack(fill="both", expand=True, pady=self.px(6))

        self.ayuda_cam = tk.Label(m, bg=FONDO, fg=SUAVE, anchor="w", justify="left", wraplength=self.px(520))
        self.ayuda_cam.pack(side="bottom", fill="x", pady=(6, 0))
        self.video = tk.Canvas(m, bg=NEGRO_V, highlightthickness=0)
        self.video.pack(fill="both", expand=True)
        self.video.bind("<Button-1>", self._raton_abajo)
        self.video.bind("<B1-Motion>", self._raton_mueve)
        self.video.bind("<ButtonRelease-1>", self._raton_arriba)
        self.modo_video = "directo"   # directo | marcar | resultado
        self._modo_directo()
        self._pintar_huecos()

    def _listar_camaras(self):
        """Rellena la lista. Devuelve las cámaras que hay."""
        try:
            lista = camaras.listar()
        except OSError as e:
            avisos._apuntar(f"Windows no da la lista de cámaras: {e}")
            lista = []
        self.nombres = [c.nombre for c in lista]
        self.c_cam.configure(values=self.nombres)
        if isinstance(self.n.cfg["camara"], str):
            self.c_cam.set("Foto de prueba")
        else:
            self.c_cam.set(self.n.cfg.get("camara_nombre") or "Ninguna elegida")
        return lista

    def _buscar(self):
        """Elige sola la cámara: si la guardada ya no está, coge otra que sea de verdad."""
        lista = self._listar_camaras()
        if camaras.elegir(lista, self.n.cfg.get("camara_nombre")):
            return
        nueva = camaras.elegir(lista)
        if nueva:
            self._usar_camara(nueva.nombre)
        else:
            messagebox.showinfo(TITULO, self._por_que_no_hay(lista))

    def _por_que_no_hay(self, lista):
        texto = "No hay ninguna cámara enchufada."
        if lista:
            texto += (f" Solo está «{lista[0].nombre}», que no es una cámara enchufada. Si es la que quiere usar, "
                      "elíjala en la lista.")
        if camaras.por_escritorio_remoto():
            return texto + ("\n\nEstá usando este ordenador por escritorio remoto. Si la cámara está en el otro:\n"
                            "1. Cierre la conexión y abra «Conexión a Escritorio remoto».\n"
                            "2. Mostrar opciones > Recursos locales > Más.\n"
                            "3. Marque la cámara en «Dispositivos de captura de vídeo» y vuelva a conectar.")
        return texto + ("\n\nCompruebe que está enchufada y que Windows deja usarla: Configuración > Privacidad y "
                        "seguridad > Cámara.")

    def _usar_camara(self, nombre):
        def cambio(c):
            c["camara_nombre"] = nombre
            c["camara"] = 0
        self.n.cambiar_cfg(cambio)
        self.c_cam.set(nombre)
        self._reabrir_camara()

    def _elegir_camara(self):
        nombre = self.nombres[self.c_cam.current()]
        if nombre != self.n.cfg.get("camara_nombre"):
            self._usar_camara(nombre)

    def _girar(self):
        self.n.cambiar_cfg(lambda c: c.__setitem__("girar", (c.get("girar", 0) + 90) % 360))
        self.n.referencia.quitar()
        self.n.matriz = None
        self._modo_directo()
        if self.n.cfg.get("huecos"):
            messagebox.showinfo(TITULO, "Al girar la imagen, los sitios ya marcados dejan de coincidir. "
                                "Pulse «Detectar cajas» para empezar de cero.")

    def _hace_falta_camara(self):
        return bool(self.vigilante or self.escaner or self.fichas.index("current") == 1)

    def _ajustar_camara(self):
        """Enciende la cámara cuando algo la necesita y la apaga cuando no."""
        if self._hace_falta_camara():
            if self.camara is None or self.camara.parar.is_set():
                self.camara = nuc.Camara(self.n, self.camara)
                self.camara.start()
                if self.vigilante:
                    self.vigilante.camara = self.camara
        elif self.camara:
            self.camara.parar.set()

    def _reabrir_camara(self):
        if self.camara:
            self.camara.parar.set()
        self._modo_directo()
        self._ajustar_camara()

    def _modo_directo(self):
        self.modo_video, self.congelada, self.arrastre = "directo", None, None
        self.b_marcar.configure(text="Marcar a mano")
        self.ayuda_cam.configure(text="El número de cada recuadro son las cajas que hay. En rojo, los que están por debajo del mínimo.")

    def _marcar(self):
        if self.modo_video == "marcar":
            self._modo_directo()
            return
        foto = self.camara.foto() if self.camara else None
        if foto is None:
            messagebox.showinfo(TITULO, "Primero tiene que verse la imagen de la cámara.")
            return
        ar = self.n.cfg.get("aruco", {})
        self.n.matriz, _movido = self.n.referencia.alinear(foto)
        if ar.get("activo"):
            foto, _vistos, bien = vision.enderezar(foto, ar)
            if not bien:
                messagebox.showwarning(TITULO, "No se ven los 4 marcadores de las esquinas. Colóquelos bien o "
                                       "desactívelos en Ajustes antes de marcar los sitios.")
                return
        self.modo_video, self.congelada = "marcar", foto
        self.b_marcar.configure(text="Terminar de marcar")
        self.ayuda_cam.configure(text="Dibuje con el ratón un recuadro alrededor de las cajas de un mismo tóner. "
                                      "Repita con cada uno.")

    def _raton_abajo(self, e):
        if self.modo_video == "marcar":
            self.arrastre = [e.x, e.y, e.x, e.y]
        elif self.modo_video == "resultado":
            self._modo_directo()

    def _raton_mueve(self, e):
        if self.arrastre:
            self.arrastre[2:] = e.x, e.y

    def _raton_arriba(self, _e):
        if not self.arrastre or not getattr(self, "marco_img", None):
            return
        x0, y0, x1, y1 = self.arrastre
        self.arrastre = None
        ox, oy, an, al = self.marco_img
        xs = sorted(min(1, max(0, (x - ox) / an)) for x in (x0, x1))
        ys = sorted(min(1, max(0, (y - oy) / al)) for y in (y0, y1))
        if xs[1] - xs[0] < 0.02 or ys[1] - ys[0] < 0.02:
            return
        rect = [round(v, 4) for v in (xs[0], ys[0], xs[1], ys[1])]
        foto = self.congelada
        d = Dialogo(self, "Sitio nuevo")
        cual = d.campo(0, "¿Qué tóner va aquí?", valores=[f["clave"] for f in self.n.filas()], ancho=22)
        fondo = d.campo(1, "Cajas en fondo", 1, "2 si detrás de cada una hay otra")

        def guardar():
            f = self.n.fila(cual.get())
            if not f:
                raise ValueError("Elija el tóner. Si no está, añádalo antes en la ficha Stock.")
            profundidad = entero(fondo.get(), "Cajas en fondo", 1, 1)
            self.n.poner_hueco(foto, cual.get(), rect, profundidad)
            self._pintar_huecos()
        d.botones(2, guardar)
        d.mostrar(cual)

    def _pintar_huecos(self):
        self.l_huecos.delete(0, "end")
        for h in self.n.cfg.get("huecos", []):
            self.l_huecos.insert("end", f" {h['modelo']} {h['color']}")

    def _quitar_hueco(self):
        sel = self.l_huecos.curselection()
        if sel:
            codigo = self.n.cfg["huecos"][sel[0]]["codigo"]
            self.n.cambiar_cfg(lambda c: c.__setitem__("huecos", [h for h in c["huecos"] if h["codigo"] != codigo]))
            self._pintar_huecos()

    # ------------------------------------------------------------ configurarse sola
    def _pedir_configurar(self):
        nada = not self.n.cfg.get("huecos") and not self.n.cfg.get("ignorar")
        if nada:
            self.configurar_sola(True)
            return
        r = messagebox.askyesnocancel(TITULO, "Ya hay sitios configurados.\n\nSí: olvidarlos y empezar de cero "
                                      "(hágalo si ha movido la cámara).\nNo: solo añadir las cajas nuevas.")
        if r is not None:
            self.configurar_sola(r)

    def configurar_sola(self, de_cero):
        """Lee las cajas que se ven y va preguntando qué es cada montón."""
        if self.leyendo or self.asistente:
            return
        foto = self.camara.foto() if self.camara else None
        if foto is None:
            messagebox.showinfo(TITULO, "Primero tiene que verse la imagen de la cámara.")
            return
        self.ofrecido = True
        self.fichas.select(1)
        if zonas.a_oscuras(zonas.pequena(foto)):
            messagebox.showinfo(TITULO, "Está muy oscuro. Encienda la luz y pulse «Detectar cajas».")
            return
        self.leyendo = "Leyendo las cajas…"
        self.n.en_pausa = True
        for b in (self.b_sola, self.b_marcar, self.b_probar):
            b.configure(state="disabled")
        self._modo_directo()
        self.modo_video, self.congelada, primera = "leyendo", foto, foto

        def hacer():
            def progreso(hecho, total):
                self.leyendo = f"Leyendo las cajas… {100 * hecho // total} %"
            try:
                limpia = self.camara.foto_limpia(8) if self.camara else None
                foto = limpia if limpia is not None else primera
                self.cola.put(("propuestas", de_cero, foto, self.n.proponer(foto, progreso, de_cero)))
            except Exception as e:
                avisos._apuntar(f"No he podido leer las cajas: {e}")
                self.cola.put(("propuestas", de_cero, primera, e))
        threading.Thread(target=hacer, daemon=True).start()

    def _propuestas(self, de_cero, foto, lista):
        self.leyendo = ""
        self.n.en_pausa = False
        for b in (self.b_sola, self.b_marcar, self.b_probar):
            b.configure(state="normal")
        self._modo_directo()
        if isinstance(lista, Exception):
            messagebox.showerror(TITULO, f"No he podido leer las cajas: {lista}")
        elif not lista:
            messagebox.showinfo(TITULO, "No hay cajas nuevas de tóner a la vista.\n\nPonga la cámara de frente a la estantería, a "
                                "un metro más o menos, con las marcas de color de las cajas a la vista y buena luz. "
                                "Luego pulse «Detectar cajas».")
        else:
            self.raiz.deiconify()
            sin_leer = sum(p["modelo"] is None for p in lista)
            if lista[0]["caja"] < 62 and sin_leer > len(lista) / 2 and not messagebox.askyesno(
                    TITULO, f"La cámara está lejos: no se lee el modelo en {sin_leer} de {len(lista)} montones.\n\n"
                            "Es mejor acercarla y pulsar otra vez «Detectar cajas».\n\n¿Seguir y escribir los modelos a mano?"):
                return
            Asistente(self, foto, lista, de_cero)

    def _probar(self):
        foto = self.camara.foto() if self.camara else None
        if foto is None:
            messagebox.showinfo(TITULO, "Primero tiene que verse la imagen de la cámara.")
            return
        self.b_probar.configure(state="disabled", text="Contando…")

        def hacer():
            try:
                self.cola.put(("prueba", self._contar_foto(foto)))
            except Exception as e:
                self.cola.put(("prueba", e))
        threading.Thread(target=hacer, daemon=True).start()

    def _contar_foto(self, foto):
        self.n.matriz, _movido = self.n.referencia.alinear(foto)
        cfg = self.n.cfg_de_ahora(foto)
        return vision.analizar(foto, cfg, etiquetas=[]) if cfg.get("huecos") else nuc.analizar(foto, cfg)

    def _resultado_prueba(self, res):
        self.b_probar.configure(state="normal", text="Probar el recuento")
        if isinstance(res, Exception):
            messagebox.showerror(TITULO, f"No se ha podido leer la imagen: {res}")
            return
        self.b_marcar.configure(text="Marcar a mano")
        self.modo_video, self.congelada = "resultado", res.anotada
        partes = [f"{m} {c}: {n}" for (m, c), n in sorted(res.cuenta.items())]
        texto = "Recuento de prueba, no se guarda. " + (", ".join(partes) if partes else "0 cajas") + "."
        if nuc.SIN_OCR:
            texto += " En este equipo no arranca la lectura de modelos: marque los sitios a mano."
        for aviso in list(res.avisos)[:2]:
            texto += f"\nRevisar: {aviso}."
        self.ayuda_cam.configure(text=texto + "\nPulse en la imagen para volver al directo.")

    def vigilar(self, poner):
        if poner:
            self.vigilante = nuc.Vigilante(self.n, None, lambda _r: self.cola.put(("lectura",)))
            self._ajustar_camara()
            self.vigilante.camara = self.camara
            self.vigilante.start()
        elif self.vigilante:
            self.vigilante.parar.set()
            self.n.vigilando = False
            self.vigilante = None
            self._ajustar_camara()
        self.b_vigilar.configure(text="Parar de vigilar" if poner else "Empezar a vigilar")
        self.refrescar()

    def dejar_vigilando(self, hechos):
        """Último paso: ponerse a vigilar ya y cada vez que se encienda el ordenador."""
        nuevo = not (self.vigilante and arranque_con_windows())
        self.vigilar(False)
        self.vigilar(True)
        self.fichas.select(0)
        if not nuevo:
            return
        self.n.poner_opcion("vigilar_al_abrir", True)
        arranque_con_windows(True)
        self.v_vigilar.set(True)
        self.v_arranque.set(True)
        messagebox.showinfo(TITULO, f"{hechos} sitios guardados. La vigilancia está en marcha.\n\n"
                            "La app se abrirá al iniciar sesión en Windows y el ordenador no se suspenderá. Déjelo "
                            "enchufado y con la tapa abierta. Se puede cambiar en Ajustes.")

    # ------------------------------------------------------------ ficha Historial
    def _ficha_historial(self, m):
        def tabla(titulo, columnas):
            t = self.seccion(m, titulo, fill="both", expand=True, pady=(0, self.px(10)))
            barra = ttk.Scrollbar(t)
            barra.pack(side="right", fill="y")
            tv = ttk.Treeview(t, columns=[c for c, _ in columnas], show="headings", height=5, yscrollcommand=barra.set)
            barra.configure(command=tv.yview)
            for c, an in columnas:
                tv.heading(c, text=c, anchor="w")
                tv.column(c, width=self.px(an), anchor="w", stretch=an > 200)
            tv.pack(fill="both", expand=True)
            return tv
        self.t_avisos = tabla("Avisos", (("Cuándo", 110), ("Qué", 95), ("Detalle", 340), ("Estado", 150)))
        self.t_avisos.tag_configure("abierta", foreground=ROJO)
        self.t_mov = tabla("Entradas y salidas", (("Cuándo", 110), ("Tóner", 160), ("Cambio", 70), ("Nota", 300)))

    def _pintar_historial(self):
        def fecha(s):
            return f"{s[8:10]}/{s[5:7]} {s[11:16]}" if s else ""
        movs, alertas = self.n.historial()
        self.t_avisos.delete(*self.t_avisos.get_children())
        for abierta, cerrada, tipo, clave, mensaje in alertas:
            detalle = mensaje if not mensaje or clave in mensaje or tipo == "camara" else f"{clave}: {mensaje}"
            self.t_avisos.insert("", "end", tags=() if cerrada else ("abierta",), values=(
                fecha(abierta), NOMBRES_ALERTA.get(tipo, tipo), detalle,
                f"Resuelto {fecha(cerrada)}" if cerrada else "Pendiente"))
        self.t_mov.delete(*self.t_mov.get_children())
        for cuando, modelo, color, tipo, cantidad, nota in movs:
            self.t_mov.insert("", "end", values=(fecha(cuando), f"{modelo} {color}", f"{cantidad:+d}",
                                                 ", ".join(x for x in (tipo.capitalize(), nota) if x)))

    # ------------------------------------------------------------ ficha Ajustes
    def _ficha_ajustes(self, m):
        def casilla(padre, texto, valor, al_cambiar):
            v = tk.BooleanVar(value=bool(valor))
            ttk.Checkbutton(padre, text=texto, variable=v, command=lambda: al_cambiar(v.get())).pack(anchor="w", pady=2)
            return v

        t = self.seccion(m, "Avisos en este ordenador")
        casilla(t, "Mostrar un aviso en la esquina de la pantalla", self.n.opcion("aviso_pantalla", True),
                lambda v: self.n.poner_opcion("aviso_pantalla", v))
        casilla(t, "Con sonido", self.n.opcion("sonido", True), lambda v: self.n.poner_opcion("sonido", v))

        t = self.seccion(m, "Avisos en el móvil (app gratuita ntfy)")
        tk.Label(t, bg=TARJETA, fg=SUAVE, justify="left", wraplength=self.px(620), font=self.f_peq,
                 text="Instale la app ntfy en el móvil, pulse «Crear dirección» y suscríbase en la app al nombre que "
                      "sale después de ntfy.sh/. Quien sepa ese nombre puede leer los avisos.").pack(anchor="w")
        f = tk.Frame(t, bg=TARJETA)
        f.pack(fill="x", pady=(6, 0))
        self.e_ntfy = ttk.Entry(f)
        self.e_ntfy.insert(0, (self.n.cfg.get("avisos") or {}).get("ntfy_url", ""))
        ttk.Button(f, text="Enviar prueba", command=self._probar_ntfy).pack(side="right")
        ttk.Button(f, text="Guardar", command=self._guardar_ntfy).pack(side="right", padx=8)
        ttk.Button(f, text="Crear dirección", command=self._crear_ntfy).pack(side="right")
        self.e_ntfy.pack(side="left", fill="x", expand=True, padx=(0, 8))
        self.r_ntfy = tk.Label(t, bg=TARJETA, fg=SUAVE, anchor="w", font=self.f_peq)
        self.r_ntfy.pack(fill="x", pady=(4, 0))

        t = self.seccion(m, "Vigilancia con la cámara")
        f = tk.Frame(t, bg=TARJETA)
        f.pack(anchor="w", pady=(0, 2))
        tk.Label(f, text="Contar las cajas cada", bg=TARJETA, fg=TINTA).pack(side="left")
        opciones = {"5 segundos": 5, "10 segundos": 10, "30 segundos": 30, "1 minuto": 60, "5 minutos": 300, "15 minutos": 900, "1 hora": 3600}
        c = ttk.Combobox(f, values=list(opciones), state="readonly", width=12)
        actual = self.n.cfg.get("intervalo_segundos", 5)
        c.set(next((k for k, v in opciones.items() if v == actual), f"{actual} segundos"))
        c.bind("<<ComboboxSelected>>", lambda _e: self.n.cambiar_cfg(
            lambda x: x.__setitem__("intervalo_segundos", opciones[c.get()])))
        c.pack(side="left", padx=8)
        self.v_vigilar = casilla(t, "Empezar a vigilar al abrir la app", self.n.opcion("vigilar_al_abrir"),
                                 lambda v: self.n.poner_opcion("vigilar_al_abrir", v))
        self.v_arranque = casilla(t, "Abrir la app al encender el ordenador", arranque_con_windows(),
                                  arranque_con_windows)
        casilla(t, "Avisar también si se ve la pegatina verde PEDIR en un sitio",
                self.n.cfg.get("pegatina_pedir", {}).get("activa"),
                lambda v: self.n.cambiar_cfg(lambda x: x.setdefault("pegatina_pedir", {}).__setitem__("activa", v)))
        casilla(t, "Usar los 4 marcadores de las esquinas (obliga a marcar los sitios otra vez)",
                self.n.cfg.get("aruco", {}).get("activo"),
                lambda v: self.n.cambiar_cfg(lambda x: x.setdefault("aruco", {}).__setitem__("activo", v)))
        f = tk.Frame(t, bg=TARJETA)
        f.pack(fill="x", pady=(6, 0))
        ttk.Button(f, text="Imprimir marcadores…",
                   command=lambda: os.startfile(AQUI / "marcadores_aruco.png")).pack(side="left")
        ttk.Button(f, text="Cerrar la app", command=self.preguntar_y_cerrar).pack(side="right")

    def _crear_ntfy(self):
        if self.e_ntfy.get().strip() and not messagebox.askyesno(
                TITULO, "Ya hay una dirección. Si la cambia, tendrá que suscribirse otra vez en el móvil. ¿Cambiarla?"):
            return
        self.e_ntfy.delete(0, "end")
        self.e_ntfy.insert(0, f"https://ntfy.sh/toner-{secrets.token_hex(8)}")
        self._guardar_ntfy()

    def _guardar_ntfy(self):
        url = self.e_ntfy.get().strip()
        if url and (not url.startswith(("https://", "http://")) or url.count("/") < 3 or url.endswith("/")
                    or " " in url):
            self.r_ntfy.configure(text="Escriba la dirección completa, por ejemplo https://ntfy.sh/mi-nombre-secreto",
                                  fg=ROJO)
            return False
        self.n.cambiar_cfg(lambda c: c.setdefault("avisos", {}).__setitem__("ntfy_url", url))
        self.r_ntfy.configure(text="Guardado." if url else "Guardado: sin avisos en el móvil.", fg=VERDE)
        return True

    def _probar_ntfy(self):
        url = self.e_ntfy.get().strip()
        if not url:
            self.r_ntfy.configure(text="Primero escriba una dirección o pulse «Crear dirección».", fg=ROJO)
        elif self._guardar_ntfy():
            self.r_ntfy.configure(text="Enviando…", fg=SUAVE)
            threading.Thread(daemon=True, target=lambda: self.cola.put(
                ("ntfy", avisos.enviar(url, "Prueba", "Los avisos del stock de tóner funcionan.")))).start()

    # ------------------------------------------------------------ avisos en pantalla
    def _aviso_pantalla(self, lista):
        urgente = any(u for _t, _m, u in lista)
        if self.n.opcion("sonido", True):
            ctypes.windll.user32.MessageBeep(0x30 if urgente else 0x40)
        if not self.n.opcion("aviso_pantalla", True):
            return
        for v in self.avisos_v:
            v.destroy()
        color = ROJO if urgente else TINTA
        v = tk.Toplevel(self.raiz, bg="#8A8A8A")
        self.avisos_v = [v]
        v.overrideredirect(True)
        v.attributes("-topmost", True)
        dentro = tk.Frame(v, bg=TARJETA, padx=self.px(16), pady=self.px(12))
        dentro.pack(padx=1, pady=1)
        titulo = lista[0][0] if len({t for t, _m, _u in lista}) == 1 else f"{len(lista)} avisos"
        tk.Label(dentro, text=titulo, bg=TARJETA, fg=color, font=self.f_neg).pack(anchor="w")
        texto = "\n".join(m for _t, m, _u in lista[:6]) + (f"\ny {len(lista) - 6} más" if len(lista) > 6 else "")
        tk.Label(dentro, text=texto, bg=TARJETA, fg=TINTA, justify="left", wraplength=self.px(320)).pack(anchor="w")
        ttk.Button(dentro, text="Cerrar", command=v.destroy).pack(anchor="e", pady=(8, 0))
        v.update_idletasks()
        v.geometry(f"+{v.winfo_screenwidth() - v.winfo_reqwidth() - 20}"
                   f"+{v.winfo_screenheight() - v.winfo_reqheight() - self.px(70)}")
        v.after(60000 if urgente else 12000, v.destroy)

    # ------------------------------------------------------------ latidos
    def _cambio_ficha(self):
        if self.fichas.index("current") == 2:
            self._pintar_historial()
        if self.fichas.index("current") != 1:
            self._modo_directo()
        self._ajustar_camara()

    def _pulso(self):
        lista = []
        try:
            while True:
                que, *datos = self.cola.get_nowait()
                if que == "aviso":
                    lista.append(datos)
                elif que == "codigo":
                    self._codigo(datos[0])
                elif que == "propuestas":
                    self._propuestas(*datos)
                elif que == "prueba":
                    self._resultado_prueba(datos[0])
                elif que == "ntfy":
                    self.r_ntfy.configure(text=f"No ha salido: {datos[0]}" if datos[0] else "Enviado. Mire el móvil.",
                                          fg=ROJO if datos[0] else VERDE)
                elif que == "lectura":
                    self.refrescar()
        except queue.Empty:
            pass
        finally:
            self.t_pulso = self.raiz.after(200, self._pulso)
        if lista:
            self._aviso_pantalla(lista)
            self.refrescar()
            if self.fichas.index("current") == 2:
                self._pintar_historial()
        self._cuidar()
        if time.time() - self.limpieza > 20:  # ver main(): la limpieza de memoria, solo en este hilo
            self.limpieza = time.time()
            gc.collect()
        if self.leyendo:
            self.ayuda_cam.configure(text=self.leyendo + "\nPuede tardar un minuto. Después hay que confirmar cada montón.")
        self.pie.configure(bg="#F0F0F0" if not self.vigilante or self.vigilante.bien else AMBAR_F)
        self.pie.configure(text=self.vigilante.mensaje if self.vigilante else
                           "La cámara no está vigilando. Se muestran las últimas cantidades.")

    def _cuidar(self):
        """Cinco veces por segundo: que nada se quede parado."""
        k32 = ctypes.windll.kernel32
        if k32.WaitForSingleObject(self.pedir_cierre, 0) == 0:  # INSTALAR pide paso para actualizar la app
            ctypes.windll.kernel32.ResetEvent(self.pedir_cierre)
            self.raiz.after_idle(self.cerrar)
            return
        # Con la vigilancia puesta, el ordenador no se suspende (la pantalla sí se puede apagar).
        k32.SetThreadExecutionState(0x80000001 if self.vigilante else 0x80000000)
        if self.vigilante and not self.vigilante.is_alive():
            avisos._apuntar("La vigilancia se había parado: la arranco otra vez")
            self.vigilar(True)
        cam = self.camara
        if cam and cam.estado == "ok" and time.time() - cam._hora > 30 and not cam.parar.is_set():
            avisos._apuntar("La cámara se ha quedado congelada: la abro otra vez")
            self._reabrir_camara()
        ahora = time.time()
        if not (cam and cam.foto_reciente()):
            self.visto_camara = ahora
        elif (not self.ofrecido and not self.n.cfg.get("huecos") and ahora - self.visto_camara > 3
              and self.modo_video == "directo" and not self.raiz.grab_current()):
            self.configurar_sola(True)  # la primera vez no hace falta tocar nada

    def _texto_camara(self):
        if not self.camara or self.camara.estado != "sin_camara":
            return "Abriendo la cámara…"
        nombre = self.n.cfg.get("camara_nombre")
        texto = f"No llega imagen de «{nombre}»." if nombre else "No hay ninguna cámara enchufada."
        if camaras.por_escritorio_remoto():
            texto += "\nSi está en el otro ordenador, pulse Buscar para ver cómo traerla."
        return texto

    def _a_tk(self, img, ancho, alto):
        esc = min(ancho / img.shape[1], alto / img.shape[0])
        tam = max(1, int(img.shape[1] * esc)), max(1, int(img.shape[0] * esc))
        img = cv2.resize(img, tam, interpolation=cv2.INTER_AREA if esc < 1 else cv2.INTER_LINEAR)
        return ImageTk.PhotoImage(Image.fromarray(cv2.cvtColor(img, cv2.COLOR_BGR2RGB))), *tam

    def _pulso_video(self):
        try:
            foto = self.camara.foto() if self.camara and self.raiz.state() != "iconic" and (self.escaner or self.modo_video == "directo") else None
            if self.escaner:
                v = self.escaner.video
                if foto is None:
                    v.configure(image="", text=self._texto_camara())
                else:
                    v.foto, *_ = self._a_tk(foto, max(50, v.winfo_width()), max(50, v.winfo_height()))
                    v.configure(image=v.foto)
            elif self.raiz.state() != "iconic" and self.fichas.index("current") == 1:
                nombre = self.camara.nombre if self.camara else None
                if nombre and self.c_cam.get() != nombre:  # la ha elegido sola
                    self._listar_camaras()
                self._pintar_video(self.congelada if self.modo_video != "directo" else foto)
        finally:
            self.t_video = self.raiz.after(66, self._pulso_video)

    def _pintar_video(self, img):
        v = self.video
        v.delete("all")
        an, al = max(50, v.winfo_width()), max(50, v.winfo_height())
        self.marco_img = None
        if img is None:
            v.create_text(an // 2, al // 2, text=self._texto_camara(), fill="white", font=self.f_neg,
                          width=an - 40, justify="center")
            return
        self.foto_tk, w, h = self._a_tk(img, an, al)
        ox, oy = (an - w) // 2, (al - h) // 2
        self.marco_img = ox, oy, w, h
        v.create_image(ox, oy, image=self.foto_tk, anchor="nw")
        recto = self.modo_video == "directo" and self.n.cfg.get("aruco", {}).get("activo")
        if self.modo_video not in ("resultado", "leyendo") and not recto:  # con marcadores, los huecos van sobre la imagen enderezada
            huecos = self.n.cfg.get("huecos") or []
            filas = self.n.filas() if huecos else []
            estados, cuantas = {f["clave"]: f["estado"] for f in filas}, {f["clave"]: f["hay"] for f in filas}
            sel = self.l_huecos.curselection()
            marcado = huecos[sel[0]]["codigo"] if sel and sel[0] < len(huecos) else None
            sitios = self.vigilante.sitios if self.vigilante else {}
            veces = [f"{h['modelo']} {h['color']}" for h in huecos]
            # El elegido se pinta el último, para que no lo tape otro.
            for hu in sorted(self.n.cfg_de_ahora(img).get("huecos", []), key=lambda h: h["codigo"] == marcado):
                x0, y0, x1, y1 = hu["rect"]
                clave = f"{hu['modelo']} {hu['color']}"
                falta, elegido = estados.get(clave) == "falta", hu["codigo"] == marcado
                caja = ox + x0 * w, oy + y0 * h, ox + x1 * w, oy + y1 * h
                if elegido:
                    v.create_rectangle(*caja, outline="black", width=5)
                v.create_rectangle(*caja, outline="#FF3B30" if falta else "white", width=3 if elegido else 2)
                hay = sitios.get(hu["codigo"], cuantas.get(clave) if veces.count(clave) == 1 else None)
                texto = clave if elegido else hu["modelo"].removeprefix("C-EXV ")
                r = v.create_text(caja[0] + self.px(9), caja[1] + 2, text=texto + ("" if hay is None else f": {hay}"),
                                  anchor="nw", fill=ROJO if falta else TINTA, font=self.f_peq)
                bx = v.bbox(r)
                v.tag_lower(v.create_rectangle(caja[0], caja[1], bx[2] + 3, bx[3] + 1, fill="white", outline=""), r)
                v.create_rectangle(caja[0], caja[1], caja[0] + self.px(5), bx[3] + 1, fill=TONOS[hu["color"]], outline="")
        if self.arrastre:
            v.create_rectangle(*self.arrastre, outline="#FFD900", width=2, dash=(4, 3))

    def aspa(self):
        """La X: vigilando solo minimiza, para que no se pare sin querer."""
        if not self.vigilante:
            self.cerrar()
            return
        self.raiz.iconify()
        if not self.n.opcion("explicado"):
            self.n.poner_opcion("explicado", True)
            self._aviso_pantalla([("Sigue vigilando", "La app queda minimizada. Para cerrarla: Ajustes > "
                                   "Cerrar la app.", False)])

    def preguntar_y_cerrar(self):
        if not self.vigilante or messagebox.askyesno(
                TITULO, "Si cierra la app, la cámara deja de vigilar y no habrá avisos.\n\n¿Cerrar de todas formas?",
                default="no"):
            self.cerrar()

    def cerrar(self):
        if self.tarea_revisar:  # un aviso que estaba esperando no se pierde
            avisos.EN_SEGUNDO_PLANO = False
            self.n.revisar_minimos()
        for hilo in (self.vigilante, self.camara):
            if hilo:
                hilo.parar.set()
        if self.camara:
            self.camara.join(3)
        for t in (self.t_pulso, self.t_video):
            self.raiz.after_cancel(t)
        self.raiz.destroy()


class Asistente(Dialogo):
    """Enseña cada montón de cajas y pregunta: «¿es esto un C-EXV 55 cian?»"""

    def __init__(self, app, foto, lista, de_cero):
        super().__init__(app, "Confirmar las cajas detectadas")
        self.foto, self.lista, self.de_cero, self.i, self.hechos = foto, lista, de_cero, 0, 0
        app.asistente = self
        app.n.en_pausa = True
        if de_cero:
            app.n.empezar_de_cero()
            app._pintar_huecos()
        self.bind("<Destroy>", self._fin)
        c = self.cuerpo
        self.paso = tk.Label(c, bg=TARJETA, fg=SUAVE, font=app.f_peq)
        self.paso.grid(row=0, column=0, columnspan=3, sticky="w")
        self.dibujo = tk.Label(c, bg=NEGRO_V, width=app.px(520), height=app.px(300))
        self.dibujo.grid(row=1, column=0, columnspan=3, pady=app.px(8))
        self.hueco_img = ImageTk.PhotoImage(Image.new("RGB", (app.px(520), app.px(300)), NEGRO_V))
        self.dibujo.configure(image=self.hueco_img)
        self.pregunta = tk.Label(c, bg=TARJETA, fg=TINTA, font=app.f_neg, justify="left", wraplength=app.px(520))
        self.pregunta.grid(row=2, column=0, columnspan=3, sticky="w")
        self.modelo = self.campo(3, "Modelo", valores=[], ancho=20)
        self.modelo.configure(state="normal")  # también se puede escribir uno nuevo
        self.modelo.bind("<<ComboboxSelected>>", lambda _e: self._poner_minimo())
        self.minimo = self.campo(4, "Mínimo", ayuda="avisa por debajo de esta cantidad")
        self.fondo = self.campo(5, "Cajas en fondo", ayuda="2 si detrás de cada una hay otra")
        self.error = tk.Label(c, bg=TARJETA, fg=ROJO, justify="left", wraplength=app.px(520))
        self.error.grid(row=6, column=0, columnspan=3, sticky="w")
        m = tk.Frame(c, bg=TARJETA)
        m.grid(row=7, column=0, columnspan=3, sticky="ew", pady=(app.px(8), 0))
        ttk.Button(m, text="Confirmar", default="active", command=self._si).pack(side="right")
        ttk.Button(m, text="Saltar", command=self._siguiente).pack(side="right", padx=8)
        ttk.Button(m, text="No es tóner", command=self._no).pack(side="left")
        self.bind("<Return>", lambda _e: self._si())
        self._ensenar()
        self.mostrar(self.modelo)

    def _ensenar(self):
        p, app = self.lista[self.i], self.app
        n = len(p["puntos"])
        self.paso.configure(text=f"Montón {self.i + 1} de {len(self.lista)}")
        cajas = "1 caja" if n == 1 else f"{n} cajas"
        if p["modelo"]:
            texto = f"{cajas} de {p['color']}. Compruebe el modelo."
        else:
            texto = f"{cajas} de {p['color']}. No se lee el modelo: escríbalo."
        self.pregunta.configure(text=texto)
        self.error.configure(text="")
        modelos = sorted({f["modelo"] for f in app.n.filas()} | set(app.n.cfg.get("catalogo", []))
                         | ({p["modelo"]} if p["modelo"] else set()))
        self.modelo.configure(values=modelos)
        self.modelo.set(p["modelo"] or "")
        self.fondo.delete(0, "end")
        self.fondo.insert(0, "1")
        self._poner_minimo()
        self._dibujar(p)

    def _poner_minimo(self):
        f = self.app.n.fila(f"{self.modelo.get()} {self.lista[self.i]['color']}")
        self.minimo.delete(0, "end")
        self.minimo.insert(0, "" if f and f["minimo"] is None else str(f["minimo"] if f else 4))

    def _dibujar(self, p):
        """El montón ampliado, con un círculo en cada caja contada."""
        alto, ancho = self.foto.shape[:2]
        an, al = self.app.px(520), self.app.px(300)
        x0, y0, x1, y1 = vision._rect_px(p["rect"], ancho, alto)
        v = self.foto.copy()
        for x, y in p["puntos"]:
            centro = int(x * ancho), int(y * alto)
            cv2.circle(v, centro, max(8, ancho // 90), (255, 255, 255), 4)
            cv2.circle(v, centro, max(8, ancho // 90), (30, 20, 180), 2)
        w, h = (x1 - x0) * 1.3, (y1 - y0) * 1.3
        w, h = max(w, h * an / al, ancho * 0.15), max(h, w * al / an, ancho * 0.15 * al / an)
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        a, b = max(0, int(cx - w / 2)), max(0, int(cy - h / 2))
        self.hueco_img = self.app._a_tk(v[b:int(cy + h / 2) + 1, a:int(cx + w / 2) + 1], an, al)[0]
        self.dibujo.configure(image=self.hueco_img)

    def _si(self):
        p, n = self.lista[self.i], self.app.n
        try:
            minimo = entero(self.minimo.get(), "Mínimo")
            fondo = entero(self.fondo.get(), "Cajas en fondo", 1, 1)
            clave = f"{' '.join(self.modelo.get().upper().split())} {p['color']}"
            if n.fila(clave) is None:
                clave = n.alta(self.modelo.get(), p["color"], minimo)
        except ValueError as e:
            self.error.configure(text=str(e))
            return
        f = n.fila(clave)
        if f["minimo"] != minimo:
            maximo = None if f["maximo"] is not None and minimo is not None and f["maximo"] < minimo else f["maximo"]
            n.poner_limites({clave: (minimo, maximo)}, revisar=False)
        n.poner_hueco(self.foto, clave, p["rect"], fondo, p["puntos"])
        self.hechos += 1
        self._siguiente()

    def _no(self):
        p = self.lista[self.i]
        self.app.n.ignorar(self.foto, p["color"], p["rect"])
        self._siguiente()

    def _siguiente(self):
        self.app._pintar_huecos()
        self.app.refrescar()
        self.i += 1
        if self.i < len(self.lista):
            self._ensenar()
        else:
            self.destroy()

    def _fin(self, e):
        if e.widget is not self:
            return
        app = self.app
        app.asistente = None
        app.n.en_pausa = False
        app.n.sin_zona = 0
        if self.hechos:
            app.raiz.after(100, lambda: app.dejar_vigilando(self.hechos))


def main():
    gc.disable()  # si Python borra cosas de la ventana desde el hilo de la cámara, la app se cae: se limpia en _pulso
    ctypes.windll.shcore.SetProcessDpiAwareness(1)
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("canontel.stocktoner")
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    main.cerrojo = k32.CreateMutexW(None, False, "StockTonerApp")
    raiz = tk.Tk()
    if ctypes.get_last_error() == 183:  # ya hay una abierta: dos a la vez se quitarían la cámara
        raiz.withdraw()
        messagebox.showinfo(TITULO, "La app ya está abierta. Búsquela en la barra de tareas.")
        return
    try:
        app = App(raiz, nuc.Nucleo())
    except Exception as e:
        (AQUI / "errores.log").open("a", encoding="utf-8").write(traceback.format_exc() + "\n")
        messagebox.showerror(TITULO, f"No se puede abrir: {e}\n\nEl detalle está en errores.log.")
        return
    raiz.app = app
    if "--minimizada" in sys.argv and app.vigilante:
        raiz.iconify()
    raiz.mainloop()


if __name__ == "__main__":
    main()

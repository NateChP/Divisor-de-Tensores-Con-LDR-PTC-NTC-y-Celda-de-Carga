import csv
import queue
import threading
import time
import tkinter as tk
from collections import deque
from tkinter import ttk, messagebox, filedialog

import serial
import serial.tools.list_ports
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
from matplotlib.figure import Figure

MAX_PUNTOS = 120
CAMPOS = [
    "ldr_adc", "ldr_v", "r_ldr", "lux", "p_ldr",
    "ntc_adc", "ntc_v", "r_ntc", "t_ntc", "p_ntc",
    "ptc_adc", "ptc_v", "r_ptc", "t_ptc", "p_ptc",
    "led",
]


def nivel_luz(lux):
    if lux < 10:
        return "Oscuro"
    if lux < 200:
        return "Penumbra"
    if lux < 1000:
        return "Interior"
    return "Brillante"


class LectorSerial(threading.Thread):
    """Lee el puerto serial en un hilo para no bloquear la interfaz."""

    def __init__(self, puerto, baudrate, cola):
        super().__init__(daemon=True)
        self.puerto, self.baudrate, self.cola = puerto, baudrate, cola
        self._parar = threading.Event()
        self.ser = None

    def run(self):
        try:
            self.ser = serial.Serial()
            self.ser.port = self.puerto
            self.ser.baudrate = self.baudrate
            self.ser.timeout = 1
            self.ser.dtr = False   # evita reiniciar el ESP32 o dejarlo en modo descarga
            self.ser.rts = False
            self.ser.open()
        except Exception as e:
            self.cola.put(("error", str(e)))
            return
        while not self._parar.is_set():
            try:
                linea = self.ser.readline().decode("utf-8", errors="ignore").strip()
                if linea:
                    self.cola.put(("dato", linea))
            except Exception as e:
                self.cola.put(("error", str(e)))
                break

    def detener(self):
        self._parar.set()
        if self.ser and self.ser.is_open:
            self.ser.close()


class Dashboard(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Dashboard de Sensores - LDR / NTC / PTC")
        self.geometry("1150x820")

        self.cola = queue.Queue()
        self.hilo = None
        self.registro = []          # todas las muestras para exportar
        self.hist = {k: deque(maxlen=MAX_PUNTOS) for k in
                     ["t_ntc", "t_ptc", "lux", "p_ldr", "p_ntc", "p_ptc",
                      "ldr_v", "ntc_v", "ptc_v"]}

        self._barra_conexion()
        self._paneles()
        self._graficas()
        self.after(100, self._procesar_cola)

    # ---------------- Interfaz ----------------
    def _barra_conexion(self):
        m = ttk.Frame(self, padding=8)
        m.pack(fill="x")
        ttk.Label(m, text="Puerto:").pack(side="left")
        self.combo = ttk.Combobox(m, width=14, state="readonly")
        self.combo.pack(side="left", padx=5)
        self._refrescar_puertos()
        ttk.Button(m, text="Refrescar", command=self._refrescar_puertos).pack(side="left")
        ttk.Label(m, text="Baudrate:").pack(side="left", padx=(15, 0))
        self.baud = ttk.Combobox(m, width=9, state="readonly", values=["9600", "115200"])
        self.baud.set("115200")
        self.baud.pack(side="left", padx=5)
        self.btn = ttk.Button(m, text="Conectar", command=self._alternar)
        self.btn.pack(side="left", padx=12)
        ttk.Button(m, text="Exportar CSV", command=self._exportar).pack(side="left")
        ttk.Button(m, text="Limpiar gráficas", command=self._limpiar).pack(side="left", padx=8)
        self.estado = ttk.Label(m, text="Desconectado", foreground="red")
        self.estado.pack(side="left", padx=10)
        self.diag = ttk.Label(m, text="", foreground="gray")
        self.diag.pack(side="left", padx=10)

    def _paneles(self):
        marco = ttk.Frame(self, padding=(10, 0))
        marco.pack(fill="x")
        self.vals = {}
        self.lbls = {}
        grupos = [
            ("Temperatura", [("NTC", "t_ntc"), ("PTC", "t_ptc"), ("Diferencia PTC-NTC", "dt")]),
            ("Luminosidad", [("Iluminancia", "lux"), ("Nivel", "nivel"), ("R del LDR", "r_ldr")]),
            ("Potencia disipada", [("LDR", "p_ldr"), ("NTC", "p_ntc"), ("PTC", "p_ptc"), ("Total", "p_tot")]),
            ("Voltaje en el nodo ADC", [("LDR", "ldr_v"), ("NTC", "ntc_v"), ("PTC", "ptc_v")]),
            ("Resistencia", [("NTC", "r_ntc"), ("PTC", "r_ptc"), ("LED indicador", "led")]),
        ]
        for c, (titulo, filas) in enumerate(grupos):
            f = ttk.LabelFrame(marco, text=titulo, padding=8)
            f.grid(row=0, column=c, padx=5, pady=5, sticky="nsew")
            marco.grid_columnconfigure(c, weight=1)
            for r, (nombre, clave) in enumerate(filas):
                ttk.Label(f, text=nombre).grid(row=r, column=0, sticky="w")
                v = tk.StringVar(value="--")
                self.vals[clave] = v
                lb = ttk.Label(f, textvariable=v, font=("Consolas", 12, "bold"))
                lb.grid(row=r, column=1, sticky="e", padx=(12, 0))
                self.lbls[clave] = lb

    def _graficas(self):
        marco = ttk.Frame(self, padding=8)
        marco.pack(fill="both", expand=True)
        self.fig = Figure(figsize=(10, 6), dpi=90)
        self.ax_t = self.fig.add_subplot(2, 2, 1)
        self.ax_l = self.fig.add_subplot(2, 2, 2)
        self.ax_p = self.fig.add_subplot(2, 2, 3)
        self.ax_v = self.fig.add_subplot(2, 2, 4)

        self.ax_t.set_title("Temperatura (°C)")
        self.ax_l.set_title("Luminosidad (lux)")
        self.ax_p.set_title("Potencia disipada (mW)")
        self.ax_v.set_title("Voltaje del nodo (V)")

        self.lineas = {
            "t_ntc": self.ax_t.plot([], [], color="tab:red", label="NTC")[0],
            "t_ptc": self.ax_t.plot([], [], color="tab:blue", label="PTC")[0],
            "lux": self.ax_l.plot([], [], color="tab:orange", label="LDR")[0],
            "p_ldr": self.ax_p.plot([], [], color="tab:orange", label="LDR")[0],
            "p_ntc": self.ax_p.plot([], [], color="tab:red", label="NTC")[0],
            "p_ptc": self.ax_p.plot([], [], color="tab:blue", label="PTC")[0],
            "ldr_v": self.ax_v.plot([], [], color="tab:orange", label="LDR")[0],
            "ntc_v": self.ax_v.plot([], [], color="tab:red", label="NTC")[0],
            "ptc_v": self.ax_v.plot([], [], color="tab:blue", label="PTC")[0],
        }
        for ax in (self.ax_t, self.ax_l, self.ax_p, self.ax_v):
            ax.set_xlabel("muestras")
            ax.grid(True, alpha=0.3)
        for ax in (self.ax_t, self.ax_p, self.ax_v):
            ax.legend(loc="upper left", fontsize=8)
        self.fig.tight_layout()

        self.canvas = FigureCanvasTkAgg(self.fig, master=marco)
        self.canvas.get_tk_widget().pack(fill="both", expand=True)

    # ---------------- Conexión ----------------
    def _refrescar_puertos(self):
        puertos = [p.device for p in serial.tools.list_ports.comports()]
        self.combo["values"] = puertos
        if puertos:
            self.combo.set(puertos[0])

    def _alternar(self):
        if self.hilo is None:
            puerto = self.combo.get()
            if not puerto:
                messagebox.showwarning("Aviso", "Selecciona un puerto serial")
                return
            self.hilo = LectorSerial(puerto, int(self.baud.get()), self.cola)
            self.hilo.start()
            self.btn.config(text="Desconectar")
            self.estado.config(text=f"Conectado a {puerto}", foreground="green")
        else:
            self.hilo.detener()
            self.hilo = None
            self.btn.config(text="Conectar")
            self.estado.config(text="Desconectado", foreground="red")

    # ---------------- Datos ----------------
    def _procesar_cola(self):
        try:
            while True:
                tipo, contenido = self.cola.get_nowait()
                if tipo == "dato":
                    self._actualizar(contenido)
                else:
                    messagebox.showerror("Error de conexión", contenido)
                    if self.hilo:
                        self._alternar()
        except queue.Empty:
            pass
        self.after(100, self._procesar_cola)

    def _actualizar(self, linea):
        partes = linea.split(",")
        if len(partes) != len(CAMPOS):
            if len(partes) > 1:
                self.diag.config(text=f"Llegan {len(partes)} campos, se esperan {len(CAMPOS)}: "
                                      "¿firmware antiguo en el ESP32?", foreground="red")
            return  # mensaje de texto o línea corrupta
        try:
            d = dict(zip(CAMPOS, [float(x) for x in partes]))
        except ValueError:
            return
        self.diag.config(text="Datos OK", foreground="green")

        dt = d["t_ptc"] - d["t_ntc"]
        p_tot = d["p_ldr"] + d["p_ntc"] + d["p_ptc"]

        self.vals["t_ntc"].set(f"{d['t_ntc']:.2f} °C")
        self.vals["t_ptc"].set(f"{d['t_ptc']:.2f} °C")
        self.vals["dt"].set(f"{dt:+.2f} °C")
        self.vals["lux"].set(f"{d['lux']:.0f} lux")
        self.vals["nivel"].set(nivel_luz(d["lux"]))
        self.vals["r_ldr"].set(f"{d['r_ldr']:.0f} Ω")
        self.vals["p_ldr"].set(f"{d['p_ldr']:.3f} mW")
        self.vals["p_ntc"].set(f"{d['p_ntc']:.3f} mW")
        self.vals["p_ptc"].set(f"{d['p_ptc']:.3f} mW")
        self.vals["p_tot"].set(f"{p_tot:.3f} mW")
        self.vals["ldr_v"].set(f"{d['ldr_v']:.3f} V")
        self.vals["ntc_v"].set(f"{d['ntc_v']:.3f} V")
        self.vals["ptc_v"].set(f"{d['ptc_v']:.3f} V")
        self.vals["r_ntc"].set(f"{d['r_ntc']:.0f} Ω")
        self.vals["r_ptc"].set(f"{d['r_ptc']:.0f} Ω")
        if d["led"] >= 1:
            self.vals["led"].set("ENCENDIDO")
            self.lbls["led"].config(foreground="green")
        else:
            self.vals["led"].set("APAGADO")
            self.lbls["led"].config(foreground="gray")

        for k in self.hist:
            self.hist[k].append(d[k])
        self.registro.append([time.strftime("%H:%M:%S")] + [d[k] for k in CAMPOS])
        self._redibujar()

    def _redibujar(self):
        for k, linea in self.lineas.items():
            y = list(self.hist[k])
            linea.set_data(range(len(y)), y)
        for ax in (self.ax_t, self.ax_l, self.ax_p, self.ax_v):
            ax.relim()
            ax.autoscale_view()
        self.canvas.draw_idle()

    def _limpiar(self):
        for h in self.hist.values():
            h.clear()
        self._redibujar()

    def _exportar(self):
        if not self.registro:
            messagebox.showinfo("Sin datos", "Todavía no hay datos para exportar.")
            return
        ruta = filedialog.asksaveasfilename(defaultextension=".csv",
                                            filetypes=[("CSV", "*.csv")],
                                            initialfile="datos_sensores.csv")
        if not ruta:
            return
        with open(ruta, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["hora"] + CAMPOS)
            w.writerows(self.registro)
        messagebox.showinfo("Exportado", f"{len(self.registro)} muestras guardadas en:\n{ruta}")

    def on_close(self):
        if self.hilo:
            self.hilo.detener()
        self.destroy()


if __name__ == "__main__":
    app = Dashboard()
    app.protocol("WM_DELETE_WINDOW", app.on_close)
    app.mainloop()
"""Visor local ThinkGear: onda, pausa y CSV. Python 3 con Tk y pyserial."""
import csv
import json
import queue
import threading
import time
from collections import deque
from datetime import datetime, timezone
from pathlib import Path

from capturar_eeg import Parser, BANDS, FIELDS
from eeg_bandas import BANDS as FILTERS, N as FILTER_N, analyze

HZ = 512
WINDOW = 5
MAX_POINTS = HZ * WINDOW
HERE = Path(__file__).resolve().parent


def collect(open_serial, port, baud, folder, control, updates):
    parser = Parser()
    samples = summaries = segment = 0
    segment_index = 0
    paused = False
    quality = None
    quality_at = None
    last_raw_at = None
    clean_count = 0
    stop_requested = False
    start = None
    problem = None
    display = deque(maxlen=MAX_POINTS)

    def publish(force=False):
        nonlocal last_publish
        now = time.monotonic()
        if force or now - last_publish >= .05:
            update = ("data", (list(display), samples, summaries, quality, parser.bad_checksum,
                               quality_at, last_raw_at, clean_count))
            try:
                updates.put_nowait(update)
            except queue.Full:
                # The UI can drop a redundant redraw, never CSV samples.
                return
            display.clear()
            last_publish = now

    last_publish = time.monotonic()
    try:
        with open_serial(port, baud, timeout=.1) as serial:
            serial.reset_input_buffer()
            if not control.empty() and control.get_nowait() == "stop":
                return
            folder.mkdir(parents=True, exist_ok=False)
            start = time.monotonic()
            with (folder / "eeg_crudo.csv").open("w", newline="", encoding="utf-8") as f, \
                 (folder / "resumen_eeg.csv").open("w", newline="", encoding="utf-8") as g:
                raw = csv.writer(f)
                raw.writerow(("indice_recibido", "segmento", "t_nominal_segmento_s",
                              "t_recepcion_s", "raw_adc", "ultimo_poor_signal"))
                summary = csv.DictWriter(g, ("segmento", "t_recepcion_s", *FIELDS.values(), *BANDS))
                summary.writeheader()
                updates.put(("state", "live"))
                f.flush()
                g.flush()
                last_flush = start
                while not stop_requested:
                    try:
                        while True:
                            action = control.get_nowait()
                            if action == "stop":
                                stop_requested = True
                                break
                            if action == "pause" and not paused:
                                publish(True)
                                paused = True
                                f.flush()
                                g.flush()
                                updates.put(("state", "paused"))
                            elif action == "resume" and paused:
                                paused = False
                                segment += 1
                                segment_index = 0
                                display.clear()
                                clean_count = 0
                                last_raw_at = None
                                updates.put(("state", "live"))
                    except queue.Empty:
                        pass
                    if stop_requested:
                        break
                    data = serial.read(min(max(serial.in_waiting, 1), 8192))
                    now = time.monotonic()
                    bad_before = parser.bad_checksum + parser.bad_payload
                    for values, row in parser.feed(data):
                        if "poor_signal" in row:
                            quality = row["poor_signal"]
                            quality_at = now
                            if quality != 0:
                                clean_count = 0
                        if paused:
                            continue
                        t = f"{now-start:.6f}"
                        if row:
                            summary.writerow(dict(segmento=segment, t_recepcion_s=t, **row))
                            summaries += 1
                        if values:
                            if last_raw_at is not None and now - last_raw_at > .30:
                                clean_count = 0
                            last_raw_at = now
                            if quality == 0 and quality_at is not None and now - quality_at <= 2.5:
                                clean_count += len(values)
                            else:
                                clean_count = 0
                        for value in values:
                            raw.writerow((samples, segment, f"{segment_index/HZ:.6f}", t, value, quality))
                            samples += 1
                            segment_index += 1
                            display.append(value)
                    if parser.bad_checksum + parser.bad_payload != bad_before:
                        clean_count = 0
                    if not paused:
                        publish()
                    if now - last_flush >= 1:
                        f.flush()
                        g.flush()
                        last_flush = now
                publish(True)
    except (OSError, ValueError) as exc:
        problem = str(exc)
    finally:
        if start is not None:
            metadata = dict(puerto=port, baud=baud, hz_nominal=HZ,
                            muestras_raw=samples, filas_resumen=summaries,
                            errores_checksum=parser.bad_checksum,
                            segmentos=segment + 1, error=problem,
                            nota="Tiempo nominal dentro del segmento. Durante la pausa no se guardan filas.")
            try:
                (folder / "sesion.json").write_text(json.dumps(metadata, indent=2), encoding="utf-8")
            except OSError as exc:
                problem = f"{problem}; {exc}" if problem else str(exc)
        updates.put(("done", (problem, folder if start is not None else None, samples)))


def launch():
    import tkinter as tk
    from tkinter import ttk, messagebox
    try:
        import serial
        from serial.tools import list_ports
    except ImportError:
        root = tk.Tk()
        root.withdraw()
        messagebox.showerror("Falta pyserial", "Instala pyserial con el mismo Python que abre el visor:\npython -m pip install pyserial")
        root.destroy()
        return

    root = tk.Tk()
    root.title("NeuroRadar | EEG en vivo")
    root.geometry("960x560")
    root.minsize(680, 400)
    root.configure(bg="#111820")
    root.columnconfigure(0, weight=1)
    root.rowconfigure(2, weight=1)

    toolbar = ttk.Frame(root, padding=12)
    toolbar.grid(row=0, column=0, sticky="ew")
    ttk.Label(toolbar, text="Puerto").pack(side="left")
    selected = tk.StringVar(value="COM3")
    ports = ttk.Combobox(toolbar, textvariable=selected, width=10)
    ports.pack(side="left", padx=(6, 5))
    def refresh():
        ports["values"] = [item.device for item in list_ports.comports()]
    ttk.Button(toolbar, text="Actualizar puertos", command=refresh).pack(side="left", padx=(0, 12))
    ttk.Label(toolbar, text="Baud").pack(side="left")
    baud = ttk.Combobox(toolbar, values=("57600", "9600", "115200"), width=8)
    baud.set("57600")
    baud.pack(side="left", padx=(6, 16))
    start_btn = ttk.Button(toolbar, text="Iniciar")
    pause_btn = ttk.Button(toolbar, text="Pausar", state="disabled")
    stop_btn = ttk.Button(toolbar, text="Detener", state="disabled")
    for button in (start_btn, pause_btn, stop_btn):
        button.pack(side="left", padx=3)
    ttk.Button(toolbar, text="Salir", command=lambda: close()).pack(side="right", padx=3)
    info = ttk.Frame(root, padding=(12, 4))
    info.grid(row=1, column=0, sticky="ew")
    status = tk.StringVar(value="Listo para iniciar")
    stats = tk.StringVar(value="0 muestras")
    ttk.Label(info, textvariable=status).pack(side="left")
    ttk.Label(info, textvariable=stats).pack(side="right")
    tabs = ttk.Notebook(root)
    tabs.grid(row=2, column=0, sticky="nsew", padx=10, pady=8)
    raw_tab, bands_tab = ttk.Frame(tabs), ttk.Frame(tabs, padding=8)
    tabs.add(raw_tab, text="Onda cruda")
    tabs.add(bands_tab, text="Bandas y feedback")
    raw_tools = ttk.Frame(raw_tab, padding=(8, 4))
    raw_tools.pack(fill="x")
    ttk.Label(raw_tools, text="Esta vista muestra una sola señal, sin separar por bandas.").pack(side="left")
    ttk.Button(raw_tools, text="Elegir ondas por banda", command=lambda: tabs.select(bands_tab)).pack(side="right")
    canvas = tk.Canvas(raw_tab, bg="#101820", highlightthickness=0)
    canvas.pack(fill="both", expand=True)
    def back_to_raw(event=None):
        if tabs.select() == str(bands_tab):
            tabs.select(raw_tab)
            return "break"
    header = ttk.Frame(bands_tab)
    header.pack(fill="x", pady=(0, 5))
    ttk.Button(header, text="Volver a onda cruda", command=back_to_raw).pack(side="left")
    ttk.Label(header, text="Esc · vuelve sin detener la captura").pack(side="left", padx=8)
    root.bind("<Escape>", back_to_raw)
    controls = ttk.Frame(bands_tab)
    controls.pack(fill="x")
    ttk.Label(controls, text="Banda objetivo").pack(side="left")
    target = tk.StringVar(value="Alfa")
    ttk.Combobox(controls, textvariable=target, values=[k for k, *_ in FILTERS],
                 state="readonly", width=8).pack(side="left", padx=4)
    ttk.Label(controls, text="Umbral %").pack(side="left", padx=(10,4))
    goal = tk.StringVar(value="30")
    ttk.Spinbox(controls, from_=0, to=100, textvariable=goal, width=5).pack(side="left")
    notch = tk.BooleanVar(value=True)
    ttk.Checkbutton(controls, text="Excluir 49–51 Hz", variable=notch).pack(side="right")
    meter_text = tk.StringVar(value="Esperando 4 s de señal con buen contacto")
    ttk.Label(bands_tab, textvariable=meter_text).pack(anchor="w", pady=(6, 0))
    meter = ttk.Progressbar(bands_tab, maximum=100)
    meter.pack(fill="x", pady=(3,6))
    checklist = ttk.LabelFrame(bands_tab, text="Mostrar ondas", padding=(6, 3))
    checklist.pack(fill="x", pady=(0, 5))
    visible_bands = {}
    for name, _, _, color in FILTERS:
        cell = ttk.Frame(checklist)
        cell.pack(side="left", padx=(0, 5))
        swatch = tk.Canvas(cell, width=10, height=10, highlightthickness=0, bg=color)
        swatch.pack(side="left", padx=(0, 3))
        selected_band = tk.BooleanVar(value=True)
        visible_bands[name] = selected_band
        ttk.Checkbutton(cell, text=name, variable=selected_band, command=lambda: draw_bands()).pack(side="left")

    def show_all(enabled):
        for selected_band in visible_bands.values():
            selected_band.set(enabled)
        draw_bands()

    ttk.Button(checklist, text="Todas", width=6, command=lambda: show_all(True)).pack(side="left", padx=3)
    ttk.Button(checklist, text="Ninguna", width=8, command=lambda: show_all(False)).pack(side="left", padx=3)
    band_canvas = tk.Canvas(bands_tab, bg="#101820", highlightthickness=0, height=210)
    band_canvas.pack(fill="both", expand=True)
    ttk.Label(bands_tab, text="Delta nominal 0,5–4 Hz: aquí solo 3–4 Hz (TGAM1). "
              "Onda: segundo central, autoescala por banda.",
              wraplength=650).pack(anchor="w", pady=(4,0))
    ttk.Label(bands_tab, text="El porcentaje es potencia relativa, no un estado mental ni un indicador clínico.").pack(anchor="w")
    band_frame = None
    latest_quality_at = latest_raw_at = None
    latest_quality = None
    valid_raw = 0
    last_band_update = 0.0

    def draw_bands(event=None):
        w, h = band_canvas.winfo_width(), band_canvas.winfo_height()
        band_canvas.delete("filter")
        if w < 240 or h < 90:
            return
        chosen = [band for band in FILTERS if visible_bands[band[0]].get()]
        if not chosen:
            band_canvas.create_text(w/2, h/2, text="Marca una banda para mostrarla",
                                    fill="#c6d7e3", tags="filter")
            return
        height = h / len(chosen)
        for i, (name, low, high, color) in enumerate(chosen):
            mid = (i+.5)*height
            left = 150
            band_canvas.create_line(left,mid,w-10,mid,fill="#38505c",tags="filter")
            hz = f"{max(low,3):g}–{high:g} Hz"
            band_canvas.create_text(10,mid-8,text=f"{name}  {hz}",fill=color,
                                    anchor="w",tags="filter")
            pct = "—"
            if band_frame is not None:
                powers, ratios, waves = band_frame
                pct = f"{ratios[name]:.1f}%  •  {powers[name]:.1f} ADC²"
                values = waves[name]
                if max(abs(v) for v in values) > 1e-5:
                    amp = max(abs(v) for v in values)
                    coords = [v for j,x in enumerate(values)
                              for v in (left+(w-10-left)*j/(len(values)-1), mid-x/amp*height*.38)]
                    band_canvas.create_line(*coords,fill=color,width=1,tags="filter")
            band_canvas.create_text(10,mid+8,text=pct,fill="#a9bfcd",
                                    anchor="w",tags="filter")

    def refresh_bands(now):
        nonlocal band_frame
        if state != "live":
            if state == "paused":
                meter_text.set("En pausa. La última ventana válida queda congelada.")
            elif state in ("idle", "opening", "resuming"):
                band_frame = None
                meter["value"] = 0
                meter_text.set("Esperando 4 s de señal con buen contacto")
        elif (latest_raw_at is None or now-latest_raw_at > .5 or
              latest_quality_at is None or now-latest_quality_at > 2.5 or
              valid_raw < FILTER_N or len(waveform) < FILTER_N):
            band_frame = None
            meter["value"] = 0
            if latest_quality == 200 and latest_quality_at is not None and now-latest_quality_at <= 2.5:
                meter_text.set("Sin contacto (poorSignal = 200). Ajusta la pinza y el electrodo frontal.")
            elif latest_quality not in (None, 0) and latest_quality_at is not None and now-latest_quality_at <= 2.5:
                meter_text.set(f"Señal deficiente (poorSignal = {latest_quality}). Ajusta los contactos.")
            elif latest_raw_at is None or now-latest_raw_at > .5:
                meter_text.set("Esperando muestras crudas del cintillo")
            else:
                meter_text.set(f"Acumulando señal válida: {min(valid_raw / HZ, 4.0):.1f} de 4 s")
        else:
            band_frame = analyze(list(waveform)[-FILTER_N:], notch.get())
            if band_frame is None:
                meter["value"] = 0
                meter_text.set("Sin potencia útil en esta ventana")
            else:
                pct = band_frame[1][target.get()]
                meter["value"] = pct
                try:
                    threshold = float(goal.get().replace(",", "."))
                    if not 0 <= threshold <= 100:
                        raise ValueError
                    label = "sobre el umbral" if pct >= threshold else "bajo el umbral"
                except ValueError:
                    label = "indica un umbral de 0 a 100"
                meter_text.set(f"{target.get()}: {pct:.1f}% de potencia relativa  |  {label}")
        draw_bands()

    band_canvas.bind("<Configure>", draw_bands)
    output = tk.StringVar(value=f"Las capturas se guardan en: {HERE / 'capturas_eeg'}")
    ttk.Label(root, textvariable=output, padding=(12, 4)).grid(row=3, column=0, sticky="w")
    waveform = deque(maxlen=MAX_POINTS)
    state = "idle"
    updates, control = queue.Queue(100), queue.Queue()
    closing = False
    scale = 1.0

    def draw(event=None):
        nonlocal scale
        w, h = canvas.winfo_width(), canvas.winfo_height()
        if w < 130 or h < 100:
            return
        canvas.delete("plot")
        x0, y0, x1, y1 = 70, 20, w-18, h-42
        mid = (y0+y1)/2
        values = list(waveform)
        if values:
            target = max(10, max(abs(min(values)), abs(max(values)))) * 1.12
            if target > scale or state != "paused":
                scale = max(target, scale * .98)
        def ypos(v):
            return mid - (v/scale)*(y1-y0)/2
        for i in range(5):
            v = scale*(1-i/2)
            y = ypos(v)
            canvas.create_line(x0,y,x1,y,fill="#324552" if i==2 else "#24343f", tags="plot")
            canvas.create_text(x0-7,y,text=f"{v:+.0f}", anchor="e", fill="#b2c6d4",tags="plot")
        for i in range(WINDOW+1):
            x = x0+(x1-x0)*i/WINDOW
            canvas.create_line(x,y0,x,y1,fill="#24343f",tags="plot")
            canvas.create_text(x,y1+14,text=f"{i-WINDOW} s",fill="#b2c6d4",tags="plot")
        canvas.create_text(x0,y1+32,text="Cuentas ADC  •  tiempo nominal (512 Hz)  •  escala automática",
                           anchor="w",fill="#9bb3c3",tags="plot")
        if len(values) >= 2:
            span = (x1-x0)/(MAX_POINTS-1)
            left = x1-(len(values)-1)*span
            coords = [c for i,v in enumerate(values) for c in (left+i*span,ypos(v))]
            canvas.create_line(*coords,fill="#61f3ae",width=1.4,tags="plot")
        else:
            canvas.create_text((x0+x1)/2,mid-19,text="Esperando onda cruda (RAW)",
                               fill="#c6d7e3",tags="plot")

    def set_state(new):
        nonlocal state
        state = new
        start_btn.configure(state="normal" if new=="idle" else "disabled")
        stop_btn.configure(state="normal" if new in ("opening","live","paused","pausing","resuming") else "disabled")
        pause_btn.configure(state="normal" if new in ("live","paused") else "disabled",
                            text="Reanudar" if new=="paused" else "Pausar")
        for field in (ports,baud):
            field.configure(state="normal" if new=="idle" else "disabled")
        status.set(dict(idle="Listo para iniciar", opening="Abriendo puerto…",
                        live="En vivo • guardando CSV", paused="En pausa • no guarda muestras",
                        pausing="Pausando…", resuming="Reanudando…", stopping="Cerrando puerto…")[new])

    def start():
        nonlocal scale, latest_quality, latest_quality_at, latest_raw_at, valid_raw
        latest_quality = latest_quality_at = latest_raw_at = None
        valid_raw = 0
        port = selected.get().strip()
        try:
            speed = int(baud.get())
            if not port or speed <= 0:
                raise ValueError
        except ValueError:
            messagebox.showerror("Configuración", "Indica un puerto COM y un baud válido.")
            return
        waveform.clear()
        scale = 1.0
        draw()
        stats.set("0 muestras")
        stamp = datetime.now(timezone.utc).strftime("sesion_%Y%m%dT%H%M%S_%fZ")
        folder = HERE/"capturas_eeg"/stamp
        output.set(str(folder))
        set_state("opening")
        threading.Thread(target=collect, args=(serial.Serial,port,speed,folder,control,updates),daemon=True).start()

    def pause():
        if state == "live":
            set_state("pausing")
            control.put("pause")
        elif state == "paused":
            waveform.clear()
            draw()
            set_state("resuming")
            control.put("resume")

    def stop():
        set_state("stopping")
        control.put("stop")

    opening_at = None
    def poll():
        nonlocal opening_at, latest_quality, latest_quality_at, latest_raw_at, valid_raw, last_band_update
        redraw = False
        for _ in range(30):
            try:
                kind, payload = updates.get_nowait()
            except queue.Empty:
                break
            if kind == "data":
                points, n, m, q, bad, latest_quality_at, latest_raw_at, valid_raw = payload
                waveform.extend(points)
                latest_quality = q
                quality = "—" if q is None else str(q)
                stats.set(f"{n:,} RAW  |  {m} resúmenes  |  poorSignal: {quality}  |  checksum: {bad}")
                redraw |= bool(points)
            elif kind == "state" and state != "stopping":
                if state == "resuming":
                    waveform.clear()
                set_state(payload)
            elif kind == "done":
                error, folder, n = payload
                while not control.empty():
                    control.get_nowait()
                set_state("idle")
                if folder is not None:
                    output.set(f"Guardado local: {folder}")
                if error:
                    status.set(f"No se pudo leer {selected.get()}")
                    if not closing:
                        messagebox.showerror("Error de captura", error)
                elif folder is not None:
                    status.set(f"Detenido • {n:,} muestras guardadas")
        if redraw:
            draw()
        if state in ("opening", "stopping"):
            if opening_at is None:
                opening_at = time.monotonic()
            if time.monotonic()-opening_at > 5:
                status.set("Windows no responde al abrir/cerrar el puerto. Revisa el adaptador.")
        else:
            opening_at = None
        now = time.monotonic()
        if now-last_band_update >= .5:
            refresh_bands(now)
            last_band_update = now
        if closing and state == "idle":
            root.destroy()
        else:
            root.after(35,poll)

    def close():
        nonlocal closing
        if state == "idle":
            root.destroy()
        elif state in ("opening","stopping"):
            if messagebox.askyesno("Salir", "¿Cerrar la ventana? Si el puerto se bloqueó, la sesión puede quedar incompleta."):
                root.destroy()
        else:
            closing = True
            stop()

    start_btn.configure(command=start)
    pause_btn.configure(command=pause)
    stop_btn.configure(command=stop)
    canvas.bind("<Configure>",draw)
    root.protocol("WM_DELETE_WINDOW",close)
    refresh()
    root.after(35,poll)
    root.mainloop()


if __name__ == "__main__":
    launch()




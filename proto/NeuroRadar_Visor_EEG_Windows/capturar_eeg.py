"""Captura local ThinkGear para NeuroRadar. No requiere Jupyter."""
import argparse
import csv
import json
import math
import time
from datetime import datetime, timezone
from pathlib import Path

SYNC = b"\xaa\xaa"
BANDS = ("delta", "theta", "low_alpha", "high_alpha", "low_beta",
         "high_beta", "low_gamma", "mid_gamma")
FIELDS = {2: "poor_signal", 4: "attention", 5: "meditation"}

class Parser:
    def __init__(self):
        self.buffer = bytearray()
        self.packets = self.bad_checksum = self.bad_payload = self.discarded = 0

    def feed(self, chunk):
        self.buffer.extend(chunk)
        while self.buffer:
            i = self.buffer.find(SYNC)
            if i < 0:
                keep = int(self.buffer.endswith(b"\xaa"))
                self.discarded += len(self.buffer) - keep
                self.buffer[:] = self.buffer[-1:] if keep else b""
                return
            self.discarded += i
            del self.buffer[:i]
            if len(self.buffer) < 3:
                return
            size = self.buffer[2]
            if size > 169:
                del self.buffer[0]
                self.discarded += 1
                continue
            end = size + 4
            if len(self.buffer) < end:
                return
            payload = self.buffer[3:end-1]
            if (sum(payload) + self.buffer[end-1]) & 255 != 255:
                self.bad_checksum += 1
                del self.buffer[0]
                continue
            del self.buffer[:end]
            self.packets += 1
            try:
                yield decode(payload)
            except ValueError:
                self.bad_payload += 1

def decode(payload):
    i = 0
    raw, summary = [], {}
    while i < len(payload):
        level = 0
        while i < len(payload) and payload[i] == 0x55:
            i += 1
            level += 1
        if i == len(payload):
            raise ValueError("DataRow incompleta")
        code = payload[i]
        i += 1
        size = 1
        if code >= 0x80:
            if i == len(payload):
                raise ValueError("Falta longitud")
            size = payload[i]
            i += 1
        if i + size > len(payload):
            raise ValueError("DataRow truncada")
        value = payload[i:i+size]
        i += size
        if level:
            continue
        if code in FIELDS:
            summary[FIELDS[code]] = value[0]
        elif code == 0x80:
            if size != 2:
                raise ValueError("RAW no tiene 2 bytes")
            raw.append(int.from_bytes(value, "big", signed=True))
        elif code == 0x83:
            if size != 24:
                raise ValueError("Bandas no tienen 24 bytes")
            summary.update((band, int.from_bytes(value[j*3:j*3+3], "big"))
                           for j, band in enumerate(BANDS))
    return raw, summary

def capture(port, seconds, folder, config):
    parser = Parser()
    count = summaries = 0
    latest_quality = None
    started = datetime.now(timezone.utc)
    start = time.monotonic()
    deadline = start + seconds
    status, error = "completa", None
    with (folder / "eeg_crudo.csv").open("w", newline="", encoding="utf-8") as f, \
         (folder / "resumen_eeg.csv").open("w", newline="", encoding="utf-8") as g:
        raw_csv = csv.writer(f)
        raw_csv.writerow(("indice_recibido", "t_nominal_s", "t_recepcion_s",
                          "raw_adc", "ultimo_poor_signal"))
        summary_csv = csv.DictWriter(g, ("t_recepcion_s", *FIELDS.values(), *BANDS))
        summary_csv.writeheader()
        try:
            while time.monotonic() < deadline:
                chunk = port.read(min(max(port.in_waiting, 1), 8192))
                if not chunk:
                    continue
                t = time.monotonic() - start
                for raw, summary in parser.feed(chunk):
                    latest_quality = summary.get("poor_signal", latest_quality)
                    if summary:
                        summary_csv.writerow(dict(t_recepcion_s=f"{t:.6f}", **summary))
                        summaries += 1
                    for value in raw:
                        raw_csv.writerow((count, f"{count/512:.6f}", f"{t:.6f}",
                                          value, latest_quality))
                        count += 1
        except KeyboardInterrupt:
            status = "interrumpida"
        except OSError as exc:
            status, error = "error_serial", str(exc)

    elapsed = time.monotonic() - start
    report = dict(**config, inicio_utc=started.isoformat(), estado=status,
                  error=error, segundos_solicitados=seconds, segundos_transcurridos=elapsed,
                  muestras_raw=count, muestras_raw_por_segundo=count / elapsed if elapsed else 0,
                  hz_nominal=512, filas_resumen=summaries, paquetes_validos_checksum=parser.packets,
                  errores_checksum=parser.bad_checksum, payloads_invalidos=parser.bad_payload,
                  bytes_descartados=parser.discarded, bytes_pendientes=len(parser.buffer),
                  notas=["t_nominal_s supone 512 Hz sin perdidas; no es reloj del sensor.",
                         "t_recepcion_s es del PC; muestras del mismo bloque pueden compartirlo.",
                         "raw_adc son cuentas del sensor, no microvoltios.",
                         "ultimo_poor_signal queda vacio hasta recibir un dato real.",
                         "Las tramas no contienen numero de secuencia para medir todas las perdidas."])
    (folder / "sesion.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report

def frame(payload):
    return SYNC + bytes([len(payload)]) + payload + bytes([(~sum(payload)) & 255])

def self_test():
    import tempfile
    raw = frame(b"\x80\x02\xff\x9c")
    summary = frame(bytes([2, 0, 4, 63, 5, 38, 0x83, 24]) + bytes(range(24)))
    p = Parser()
    broken = raw[:-1] + bytes([raw[-1] ^ 1])
    inp = b"\x00" + broken + raw + summary
    result = [packet for x in inp for packet in p.feed(bytes([x]))]
    assert result[0] == ([-100], {})
    assert result[1][1]["attention"] == 63 and result[1][1]["delta"] == 258
    assert result[1][1]["mid_gamma"] == 0x151617
    assert p.bad_checksum == 1
    assert list(p.feed(frame(b"\x80\x02\x01"))) == [] and p.bad_payload == 1
    assert list(p.feed(frame(b"\x55\x04\x01") + frame(b"\x80\x02\x80\x00"))) == [
        ([], {}), ([-32768], {})]
    class SimulatedPort:
        payload = raw + summary + raw
        @property
        def in_waiting(self):
            return len(self.payload)
        def read(self, n):
            if not self.payload:
                time.sleep(0.001)
            result, self.payload = self.payload[:n], self.payload[n:]
            return result
    with tempfile.TemporaryDirectory() as path:
        folder = Path(path)
        r = capture(SimulatedPort(), 0.02, folder, {"puerto": "SIM"})
        assert r["muestras_raw"] == 2 and r["filas_resumen"] == 1
        with (folder / "eeg_crudo.csv").open() as f:
            rows = list(csv.DictReader(f))
        assert rows[0]["ultimo_poor_signal"] == "" and rows[1]["ultimo_poor_signal"] == "0"
        assert rows[1]["raw_adc"] == "-100"
        assert json.loads((folder / "sesion.json").read_text())["estado"] == "completa"
    print("OK: parser serial y exportacion probados con datos simulados.")

def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--port", help="Puerto Windows, por ejemplo COM5")
    cli.add_argument("--baud", type=int, default=57600)
    cli.add_argument("--seconds", type=float, default=10)
    cli.add_argument("--out", type=Path, default=Path("capturas_eeg"))
    cli.add_argument("--list", action="store_true", help="Lista puertos seriales")
    cli.add_argument("--self-test", action="store_true", help="Prueba sin hardware ni pyserial")
    args = cli.parse_args()
    if args.self_test:
        self_test()
        return 0
    if not args.list and not args.port:
        cli.error("indica --port COM5 o usa --list para ver los puertos")
    if not math.isfinite(args.seconds) or args.seconds <= 0 or args.baud <= 0:
        cli.error("duracion y baud deben ser positivos y finitos")
    try:
        import serial
        from serial.tools import list_ports
    except ImportError:
        cli.exit(1, "Falta pyserial. Ejecuta: py -m pip install pyserial\n")
    if args.list:
        ports = list(list_ports.comports())
        for p in ports:
            print(f"{p.device}: {p.description}")
        if not ports:
            print("No aparecen puertos seriales.")
        return 0
    try:
        with serial.Serial(args.port, args.baud, timeout=0.1) as port:
            port.reset_input_buffer()
            folder = args.out / datetime.now(timezone.utc).strftime("sesion_%Y%m%dT%H%M%S_%fZ")
            folder.mkdir(parents=True)
            print(f"Leyendo {args.port} a {args.baud} por {args.seconds:g} s...", flush=True)
            report = capture(port, args.seconds, folder, {"puerto": args.port, "baud": args.baud})
    except (OSError, ValueError) as exc:
        cli.exit(1, f"No se pudo iniciar o guardar la captura: {exc}\n")
    print(f"RAW: {report['muestras_raw']} | promedio: {report['muestras_raw_por_segundo']:.1f}/s"
          f" | resúmenes: {report['filas_resumen']} | errores checksum: {report['errores_checksum']}")
    print(f"Archivos en: {folder.resolve()}")
    if report["estado"] == "error_serial":
        print(f"Captura parcial: {report['error']}")
        return 1
    if not report["muestras_raw"]:
        print("No llego RAW. Revisa puerto/baud y modo RAW del dispositivo; "
              "si hay resumen, el puerto al menos entrego datos ThinkGear.")
        return 2
    return 0

if __name__ == "__main__":
    raise SystemExit(main())


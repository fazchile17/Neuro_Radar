"""Prueba de banco no clínica del visor NeuroRadar. No captura ni transmite EEG."""
import argparse
import csv
import hashlib
import json
import math
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "proto" / "NeuroRadar_Visor_EEG_Windows"))
from eeg_bandas import N, RATE, analyze

def check(session):
    csv_path = session / "eeg_crudo.csv"
    meta_path = session / "sesion.json"
    meta = json.loads(meta_path.read_text(encoding="utf-8-sig"))
    if meta.get("hz_nominal") != RATE:
        raise ValueError("El contrato del visor espera 512 Hz nominales")
    required = {"indice_recibido", "segmento", "t_nominal_segmento_s",
                "t_recepcion_s", "raw_adc", "ultimo_poor_signal"}
    segments = []
    expected = 0
    q_bad = 0
    last_t = None
    with csv_path.open(newline="", encoding="utf-8-sig") as stream:
        rows = csv.DictReader(stream)
        if not required.issubset(rows.fieldnames or []):
            raise ValueError("CSV no coincide con el formato de la captura de escritorio")
        for row in rows:
            if int(row["indice_recibido"]) != expected:
                raise ValueError("Índice discontinuo")
            expected += 1
            number = int(row["segmento"])
            t = float(row["t_recepcion_s"])
            value = int(row["raw_adc"])
            if not math.isfinite(t) or t < 0 or (last_t is not None and t < last_t):
                raise ValueError("Reloj de recepción no monótono")
            last_t = t
            if not (-32768 <= value <= 32767):
                raise ValueError("Muestra fuera de ADC signed 16-bit")
            if not segments or number != segments[-1]["id"]:
                if number != len(segments):
                    raise ValueError("Segmentos fuera de orden")
                segments.append(dict(id=number,n=0,first=t,last=t,good=0,run=[],window=None))
            s = segments[-1]
            if abs(float(row["t_nominal_segmento_s"]) - s["n"]/RATE) > 1e-6 or not math.isfinite(float(row["t_nominal_segmento_s"])):
                raise ValueError("Tiempo nominal no coincide con índice y tasa")
            clean = row["ultimo_poor_signal"] == "0"
            if t - s["last"] > .30 or not clean:
                s["run"].clear()
            s["n"] += 1
            s["last"] = t
            if clean:
                s["good"] += 1
                s["run"].append(value)
                if len(s["run"]) == N:
                    s["window"] = s["run"][:]
                    s["run"].clear()
            else:
                q_bad += 1
    if expected == 0 or expected != meta.get("muestras_raw"):
        raise ValueError("Sesión vacía, incompleta o no finalizada")
    output = []
    for s in segments:
        duration = s["last"] - s["first"]
        hz = (s["n"]-1)/duration if duration > 0 else 0
        bands = analyze(s["window"]) if s["window"] else None
        output.append({"segmento":s["id"],"muestras":s["n"],"duracion_recepcion_s":round(duration,3),
                       "tasa_rx_estimada_hz":round(hz,2),"fraccion_poor_signal_0":round(s["good"]/s["n"],4),
                       "potencia_relativa_pct": {k:round(v,3) for k,v in bands[1].items()} if bands else None,
                       "apto_tecnico_propuesto":duration>=29.5 and abs(hz-RATE)<=RATE*.05 and s["good"]/s["n"]>=.95 and bands is not None})
    with csv_path.open("rb") as f:
        digest = hashlib.file_digest(f,"sha256").hexdigest()
    error_count=meta.get("errores_checksum")
    return {"origen_declarado":"archivo de sesión del visor; identidad no incluida",
            "sha256_csv":digest,"muestras":expected,"muestras_sin_poor_signal_0":q_bad,
            "errores_checksum":error_count,"segmentos":output,
            "pasa_umbral_tecnico_propuesto":error_count==0 and not meta.get("error") and any(x["apto_tecnico_propuesto"] for x in output),
            "limites":["Tasa nominal; sin número de secuencia continuo ni calibración µV.",
                       "Contacto del sensor no descarta artefactos; no sustituye inspección.",
                       "Sin sincronización física Go/NoGo ni inferencia clínica.",
                       "Un archivo apto no acredita TRL 4. Requiere repetición y revisión."]}

def fixture(path, quality, freq, step=1/RATE):
    count=30*RATE
    with (path/"eeg_crudo.csv").open("w",newline="",encoding="utf-8") as stream:
        w=csv.writer(stream)
        w.writerow(("indice_recibido","segmento","t_nominal_segmento_s","t_recepcion_s","raw_adc","ultimo_poor_signal"))
        for i in range(count):
            w.writerow((i,0,f"{i/RATE:.6f}",f"{i*step:.6f}",round(1000*math.sin(2*math.pi*freq*i/RATE)),quality))
    (path/"sesion.json").write_text(json.dumps(dict(hz_nominal=RATE,muestras_raw=count,
                                                 errores_checksum=0,error=None)),encoding="utf-8")

def self_test():
    with tempfile.TemporaryDirectory() as tmp:
        path=Path(tmp)
        results = {}
        fixture(path,0,10)
        result=check(path)
        assert result["pasa_umbral_tecnico_propuesto"] and result["segmentos"][0]["potencia_relativa_pct"]["Alfa"]>99
        results["tono_10_hz"]="PASA: banda alfa >99%; tasa nominal reproducida"
        fixture(path,200,10)
        result=check(path)
        assert not result["pasa_umbral_tecnico_propuesto"] and result["segmentos"][0]["potencia_relativa_pct"] is None
        results["sin_contacto_200"]="PASA: se abstiene"
        fixture(path,0,10,step=1/420)
        assert not check(path)["pasa_umbral_tecnico_propuesto"]
        results["tasa_fuera_criterio"]="PASA: rechaza 420 muestras/s"
        p=path/"sesion.json"
        data=json.loads(p.read_text(encoding="utf-8"))
        data["muestras_raw"]-=1
        p.write_text(json.dumps(data),encoding="utf-8")
        try:
            check(path)
        except ValueError:
            results["conteo_inconsistente"]="PASA: rechaza archivo incoherente"
        else:
            raise AssertionError("Conteo incoherente no rechazado")
        return {"origen":"sintético exclusivo", "pruebas":results, "acredita_trl":False}

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--sesion",type=Path)
    p.add_argument("--autoprueba",action="store_true")
    args=p.parse_args()
    if args.autoprueba == bool(args.sesion):
        p.error("elige --sesion o --autoprueba")
    try:
        print(json.dumps(self_test() if args.autoprueba else check(args.sesion),
                         ensure_ascii=False,indent=2))
    except (OSError, ValueError, TypeError, KeyError) as e:
        p.exit(2, f"Entrada rechazada: {e}\n")

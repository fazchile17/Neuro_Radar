"""Exporta resultados reales de la demostración sintética.

No reentrena para mejorar una cifra: usa el artefacto ya guardado si existe
y, si se pide entrenar, lo hace una sola vez con la semilla indicada.
"""

from __future__ import annotations

import argparse
import base64
import json
from pathlib import Path

from neuroradar.chain import analizar
from neuroradar.config import load_config, project_root
from neuroradar.modeling.evaluate import cargar_modelo, entrenar_y_evaluar, filas_por_participante, guardar_modelo
from neuroradar.reports.figures import figura_png
from neuroradar.preprocessing.pipeline import procesar
from neuroradar.synthetic.generate import generar_dataset, manifiesto_sintetico, senal_sinusoidal
from neuroradar.synthetic.scenarios import ESCENARIOS, generar_escenario


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--salida", type=Path, required=True)
    parser.add_argument("--semilla", type=int, default=20261022)
    parser.add_argument("--entrenar", action="store_true")
    args = parser.parse_args()
    args.salida.mkdir(parents=True, exist_ok=True)
    cfg = load_config(project_root() / "config" / "default.json")
    ruta_modelo = project_root() / "modelos" / "sintetico_v1.json"
    if args.entrenar or not ruta_modelo.is_file():
        registros = generar_dataset(n_por_clase=5, semilla=args.semilla)
        artefacto = entrenar_y_evaluar(filas_por_participante(registros, cfg), cfg, semilla=args.semilla)
        if not artefacto.get("estimable"):
            print(artefacto.get("motivo"))
            return 1
        guardar_modelo(artefacto, ruta_modelo)
        (ruta_modelo.with_suffix(".manifiesto.json")).write_text(
            json.dumps(manifiesto_sintetico(registros, semilla=args.semilla), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    modelo = cargar_modelo(ruta_modelo)
    (args.salida / "metricas_modelo.json").write_text(
        json.dumps(
            {
                "accuracy_prueba": modelo["metricas_prueba"]["accuracy"],
                "accuracy_baseline_mayoria": modelo["metricas_baseline_mayoria"]["accuracy"],
                "n_prueba": modelo["metricas_prueba"]["n_participantes"],
                "matriz": modelo["metricas_prueba"]["matriz_confusion"],
                "intervalo": modelo["intervalo_prueba"],
                "advertencia": modelo["advertencia"],
                "participantes_prueba": modelo["participantes_prueba"],
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    resumenes = []
    for escenario in ("limpio", "artefactado", "dominio_incompatible"):
        resultado = analizar(generar_escenario(escenario, semilla=args.semilla), cfg, modelo)
        resultado.pop("figura_png_base64", None)
        resultado.pop("grafico", None)
        ruta = args.salida / f"escenario_{escenario}.json"
        ruta.write_text(json.dumps(resultado, ensure_ascii=False, indent=2), encoding="utf-8")
        resumenes.append(
            {
                "escenario": escenario,
                "estado": resultado["clasificacion"]["estado"],
                "prediccion": resultado["clasificacion"]["prediccion"],
                "hash_registro": resultado["hash_registro"],
                "aviso": resultado["aviso"],
            }
        )
    (args.salida / "resumen_escenarios.json").write_text(
        json.dumps(resumenes, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    seno = senal_sinusoidal(frecuencia_hz=18, amplitud_v=10e-6, duracion_s=40, canal="F3")
    png = base64.b64decode(figura_png(seno, procesar(seno, cfg)))
    (args.salida / "senal_antes_despues.png").write_bytes(png)
    (project_root() / "salidas").mkdir(exist_ok=True)
    (project_root() / "salidas" / "senal_antes_despues.png").write_bytes(png)
    print(json.dumps(resumenes, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

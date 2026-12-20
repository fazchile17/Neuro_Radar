"""Punto de entrada: entorno, cadena, entrenamiento y servicio local."""

from __future__ import annotations

import argparse
import json
import socket
from pathlib import Path

import uvicorn

from neuroradar.api.app import crear_aplicacion
from neuroradar.config import load_config, project_root
from neuroradar.envcheck import main as comprobar_entorno
from neuroradar.modeling.evaluate import entrenar_y_evaluar, filas_por_participante, guardar_modelo
from neuroradar.synthetic.generate import generar_dataset, manifiesto_sintetico


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="NeuroRadar, demostración local con datos sintéticos.")
    parser.add_argument("comando", choices=["entorno", "servir", "entrenar", "cadena"])
    parser.add_argument("--semilla", type=int, default=20261022)
    parser.add_argument("--salida", type=Path, default=None)
    parser.add_argument("--escenario", default="limpio")
    args = parser.parse_args(argv)
    if args.comando == "entorno":
        return comprobar_entorno()
    if args.comando == "entrenar":
        return _entrenar(args.semilla, args.salida)
    if args.comando == "cadena":
        return _cadena(args.escenario, args.salida)
    return _servir()


def _entrenar(semilla: int, salida: Path | None) -> int:
    cfg = load_config(project_root() / "config" / "default.json")
    registros = generar_dataset(n_por_clase=5, semilla=semilla)
    filas = filas_por_participante(registros, cfg)
    artefacto = entrenar_y_evaluar(filas, cfg, semilla=semilla)
    destino = salida or (project_root() / "modelos" / "sintetico_v1.json")
    if not artefacto.get("estimable"):
        print(artefacto.get("motivo", "Evaluación no estimable."))
        return 1
    guardar_modelo(artefacto, destino)
    manifiesto = manifiesto_sintetico(registros, semilla=semilla)
    destino.with_suffix(".manifiesto.json").write_text(
        json.dumps(manifiesto, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(f"Modelo guardado en {destino}")
    print(f"Accuracy de prueba (patrones artificiales): {artefacto['metricas_prueba']['accuracy']}")
    print(f"Accuracy del baseline de mayoría: {artefacto['metricas_baseline_mayoria']['accuracy']}")
    return 0


def _cadena(escenario: str, salida: Path | None) -> int:
    from neuroradar.chain import analizar
    from neuroradar.modeling.evaluate import cargar_modelo
    from neuroradar.synthetic.scenarios import generar_escenario

    cfg = load_config(project_root() / "config" / "default.json")
    modelo = None
    ruta = project_root() / "modelos" / "sintetico_v1.json"
    if ruta.is_file():
        modelo = cargar_modelo(ruta)
    resultado = analizar(generar_escenario(escenario), cfg, modelo)
    destino = salida or (project_root() / "salidas" / f"{escenario}.json")
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_text(json.dumps(resultado, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    print(f"Resultado en {destino}")
    print(resultado["clasificacion"]["estado"])
    return 0


def _servir() -> int:
    host = "127.0.0.1"
    preferido = int(__import__("os").environ.get("NEURORADAR_PORT", "8090"))
    puerto = _puerto_libre(host, preferido)
    if puerto is None:
        print(
            "No hay un puerto libre entre "
            f"{preferido} y {preferido + 10}. No se detuvo ningún proceso ajeno."
        )
        return 1
    url = f"http://{host}:{puerto}/"
    print(f"NeuroRadar en {url}")
    print("DEMOSTRACIÓN CON DATOS SINTÉTICOS. No permite conclusiones clínicas.")
    ruta_url = project_root() / "salidas" / "url_demo.txt"
    ruta_url.parent.mkdir(parents=True, exist_ok=True)
    ruta_url.write_text(url, encoding="utf-8")
    uvicorn.run(crear_aplicacion(), host=host, port=puerto)
    return 0


def _puerto_libre(host: str, preferido: int) -> int | None:
    for puerto in range(preferido, preferido + 11):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as cliente:
            cliente.settimeout(0.2)
            if cliente.connect_ex((host, puerto)) != 0:
                return puerto
    return None


if __name__ == "__main__":
    raise SystemExit(main())

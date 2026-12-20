"""Comprobación del entorno local. No modifica el sistema ni otros proyectos."""

from __future__ import annotations

import importlib
import platform
import sys


def main() -> int:
    requeridos = [
        "numpy",
        "scipy",
        "sklearn",
        "matplotlib",
        "fastapi",
        "pydantic",
        "mne",
    ]
    print(f"python {sys.version.split()[0]}")
    print(f"plataforma {platform.platform()}")
    faltan = []
    for nombre in requeridos:
        try:
            modulo = importlib.import_module(nombre)
        except Exception as exc:
            faltan.append(f"{nombre}: {exc}")
            print(f"FALTA {nombre}")
            continue
        version = getattr(modulo, "__version__", "sin_version")
        print(f"ok {nombre} {version}")
    if faltan:
        print("El entorno no está completo. No se arrancó la demostración.")
        return 1
    print("Entorno utilizable para la demostración local.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

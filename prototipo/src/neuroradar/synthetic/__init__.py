"""Generador y escenarios sintéticos."""

from neuroradar.synthetic.generate import generar_dataset, generar_registro, manifiesto_sintetico
from neuroradar.synthetic.scenarios import ESCENARIOS, generar_escenario

__all__ = [
    "ESCENARIOS",
    "generar_dataset",
    "generar_escenario",
    "generar_registro",
    "manifiesto_sintetico",
]

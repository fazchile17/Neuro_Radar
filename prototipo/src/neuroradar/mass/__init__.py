"""Carga masiva y análisis exploratorio de CSV tipo dispositivo (NeuroSky/ThinkGear).

No diagnostica. Los índices attention/meditation son propietarios.
Las bandas son métricas del dispositivo, no densidades espectrales físicas.
"""

from neuroradar.mass.analyze import analizar_registro
from neuroradar.mass.compare import comparar_registros
from neuroradar.mass.export import exportar_registro, exportar_comparacion
from neuroradar.mass.schema import EEG_COLUMNS, ALGORITMO_VERSION
from neuroradar.mass.store import AlmacenMasivo
from neuroradar.mass.validate import validar_csv_bytes

__all__ = [
    "ALGORITMO_VERSION",
    "AlmacenMasivo",
    "EEG_COLUMNS",
    "analizar_registro",
    "comparar_registros",
    "exportar_comparacion",
    "exportar_registro",
    "validar_csv_bytes",
]

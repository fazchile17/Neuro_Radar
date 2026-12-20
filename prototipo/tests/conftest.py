import numpy as np
import pytest

from neuroradar.config import AppConfig
from neuroradar.modeling.evaluate import (
    ProtocoloCongelado,
    clasificar,
    dividir_participantes,
    entrenar_y_evaluar,
    exigir_particiones_disjuntas,
    filas_por_participante,
    metricas_multiclase,
)
from neuroradar.synthetic.generate import generar_dataset


@pytest.fixture(scope="session")
def cfg():
    return AppConfig()


@pytest.fixture(scope="session")
def artefacto(cfg):
    registros = generar_dataset(n_por_clase=4, semilla=20261022)
    filas = filas_por_participante(registros, cfg)
    modelo = entrenar_y_evaluar(filas, cfg, semilla=20261022)
    assert modelo["estimable"] is True
    return modelo, filas

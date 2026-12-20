import json

import numpy as np
import pytest

from neuroradar.config import AppConfig
from neuroradar.errors import ModeloIncompatible, ProtocoloEvaluacion
from neuroradar.modeling.evaluate import (
    ProtocoloCongelado,
    _matriz,
    cargar_modelo,
    clasificar,
    dividir_participantes,
    exigir_particiones_disjuntas,
    metricas_multiclase,
    predecir,
)
from neuroradar.preprocessing.pipeline import procesar
from neuroradar.features.extract import extraer
from neuroradar.synthetic.scenarios import generar_escenario


def test_metricas_de_una_matriz_conocida():
    metricas = metricas_multiclase(["A", "A", "B", "C"], ["A", "B", "B", "C"], ["A", "B", "C"])
    assert metricas["accuracy"] == 0.75
    assert metricas["por_clase"]["A"]["valor_predictivo_positivo"] == 1
    assert metricas["por_clase"]["A"]["sensibilidad"] == 0.5
    assert metricas["por_clase"]["A"]["especificidad"] == 1
    assert metricas["por_clase"]["B"]["sensibilidad"] == 1
    assert metricas["por_clase"]["C"]["soporte"] == 1
    assert "accuracy" in metricas["definiciones"]
    assert "TP / (TP + FP)" in metricas["definiciones"]["valor_predictivo_positivo"]


def test_participante_repetido_entre_particiones():
    with pytest.raises(ProtocoloEvaluacion, match="repetidos"):
        exigir_particiones_disjuntas(["P0001", "P0002"], ["P0003"], ["P0001"])


def test_clase_con_pocos_sujetos_no_se_estima():
    filas = [
        {"participante": "P0001", "patron": "A"},
        {"participante": "P0002", "patron": "A"},
        {"participante": "P0003", "patron": "B"},
        {"participante": "P0004", "patron": "B"},
        {"participante": "P0005", "patron": "C"},
        {"participante": "P0006", "patron": "C"},
    ]
    division = dividir_participantes(filas, AppConfig())
    assert division["estimable"] is False
    assert "ventanas" in division["motivo"]


def test_la_prueba_no_se_reutiliza():
    protocolo = ProtocoloCongelado(
        {"estimable": True, "entrenamiento": ["P0001"], "validacion": ["P0002"], "prueba": ["P0003"]}
    )
    protocolo.marcar_prueba()
    with pytest.raises(ProtocoloEvaluacion, match="ya se usó"):
        protocolo.marcar_prueba()


def test_escalador_usa_solo_entrenamiento_y_supera_la_mayoria(artefacto):
    modelo, filas = artefacto
    _, matriz, _, participantes, _ = _matriz(filas)
    indices = [participantes.index(item) for item in modelo["participantes_entrenamiento"]]
    assert np.allclose(modelo["media"], matriz[indices].mean(axis=0))
    assert set(modelo["participantes_entrenamiento"]).isdisjoint(modelo["participantes_prueba"])
    assert modelo["metricas_prueba"]["accuracy"] > modelo["metricas_baseline_mayoria"]["accuracy"]
    assert modelo["intervalo_prueba"]["estimable"] is False
    assert "TDAH" in modelo["advertencia"]


def test_modelo_sintetico_se_abstiene_en_origen_real(artefacto):
    modelo, _ = artefacto
    registro = generar_escenario("dominio_incompatible")
    procesado = procesar(registro, AppConfig())
    rasgos = extraer(registro, procesado, AppConfig())
    decision = clasificar(registro, procesado, rasgos, modelo, AppConfig())
    assert decision["estado"] == "dominio_no_validado"
    assert decision["prediccion"] is None
    assert decision["puntuaciones_no_calibradas"] is None


def test_predice_igual_que_el_artefacto_guardado(tmp_path, artefacto):
    modelo, filas = artefacto
    _, matriz, etiquetas, participantes, _ = _matriz(filas)
    indice = participantes.index(modelo["participantes_prueba"][0])
    salida = predecir(modelo, matriz[indice].tolist())
    assert salida["clase"] == etiquetas[indice]
    ruta = tmp_path / "modelo.json"
    ruta.write_text(json.dumps(modelo), encoding="utf-8")
    cargado = cargar_modelo(ruta)
    assert predecir(cargado, matriz[indice].tolist())["clase"] == etiquetas[indice]
    with pytest.raises(ModeloIncompatible):
        cargar_modelo(tmp_path / "modelo.pkl")

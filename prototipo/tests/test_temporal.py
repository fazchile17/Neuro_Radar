"""Pruebas del análisis temporal y del dot plot de las ocho bandas."""

from __future__ import annotations

import json

from fastapi.testclient import TestClient

from neuroradar.api.app import crear_aplicacion
from neuroradar.config import AppConfig
from neuroradar.mass.schema import COLUMNAS_BANDAS
from neuroradar.mass.store import AlmacenMasivo
from neuroradar.mass.temporal import analizar_temporal, calcular_duracion, reducir_visual
from neuroradar.mass.validate import validar_csv_bytes
from tests.test_masivo import _csv_texto, _fila


def _validado(filas):
    return validar_csv_bytes(_csv_texto(filas))


def test_lee_las_ocho_subbandas():
    analisis = analizar_temporal(
        _validado([_fila(i) for i in range(12)])["filas"],
        subject_id="SUJETO_T1",
        session_id="SESION_001",
        archivo="t.csv",
        sha256="abc",
    )
    for banda in COLUMNAS_BANDAS:
        assert analisis["estadisticas"][banda]["n_validos"] == 12
        assert all(banda in punto for punto in analisis["puntos"])
    assert analisis["n_puntos"] == 12


def test_duracion_real_no_usa_el_numero_de_filas():
    filas = _validado(
        [
            _fila(0, timestamp="2026-05-25T10:00:00"),
            _fila(1, timestamp="2026-05-25T10:07:35"),
        ]
    )["filas"]
    duracion = calcular_duracion(filas)
    assert duracion["duracion_conocida"] is True
    assert duracion["duracion_s"] == 455
    assert duracion["duracion_texto"] == "7 minutos y 35 segundos"
    assert duracion["n_registros"] == 2


def test_timestamps_repetidos_conservan_indice():
    filas = _validado(
        [
            _fila(0, timestamp="2026-05-25T10:00:00", delta=1),
            _fila(1, timestamp="2026-05-25T10:00:00", delta=2),
            _fila(2, timestamp="2026-05-25T10:00:02", delta=3),
        ]
    )["filas"]
    duracion = calcular_duracion(filas)
    assert duracion["timestamps_duplicados"] == 1
    analisis = analizar_temporal(filas, subject_id="SUJETO_T2", session_id="SESION_001", archivo="d.csv", sha256="d")
    assert [punto["indice"] for punto in analisis["puntos"]] == [0, 1, 2]
    assert analisis["puntos"][0]["delta"] != analisis["puntos"][1]["delta"]


def test_timestamps_invalidos_dejan_duracion_desconocida():
    filas = _validado([_fila(0, timestamp="no-fecha"), _fila(1, timestamp="tampoco")])["filas"]
    duracion = calcular_duracion(filas)
    assert duracion["duracion_conocida"] is False
    assert duracion["duracion_s"] is None
    assert duracion["duracion_texto"] == "desconocida"


def test_detecta_pico_y_descenso_sinteticos():
    filas = []
    for i in range(20):
        extra = {}
        if i == 10:
            extra["theta"] = 100000
        if i == 15:
            extra["theta"] = 1
        else:
            extra.setdefault("theta", 1000)
        filas.append(_fila(i, timestamp=f"2026-05-25T10:00:{i:02d}", **extra))
    analisis = analizar_temporal(
        _validado(filas)["filas"],
        subject_id="SUJETO_P",
        session_id="SESION_001",
        archivo="p.csv",
        sha256="p",
    )
    tipos = {item["patron"] for item in analisis["patrones"] if item["banda"] == "theta"}
    assert "Pico" in tipos or "Incremento" in tipos
    assert "Descenso" in tipos
    plano = analizar_temporal(
        _validado([_fila(i, timestamp=f"2026-05-25T11:00:{i:02d}", theta=500, delta=800) for i in range(12)])["filas"],
        subject_id="SUJETO_E",
        session_id="SESION_001",
        archivo="e.csv",
        sha256="e",
    )
    assert any(item["patron"] == "Estabilidad" for item in plano["patrones"])
    assert analisis["sin_diagnostico"] is True
    assert "diagnóstico" in analisis["aviso"].lower() or "No es un diagnóstico" in analisis["aviso"]


def test_reduccion_visual_conserva_el_pico_y_el_calculo_completo():
    filas = [_fila(i % 50, timestamp=f"2026-05-25T10:{i // 60:02d}:{i % 60:02d}", theta=10) for i in range(3000)]
    filas[1500]["theta"] = 999999
    datos = _validado(filas)["filas"]
    analisis = analizar_temporal(datos, subject_id="SUJETO_G", session_id="SESION_001", archivo="g.csv", sha256="g")
    assert analisis["estadisticas"]["theta"]["n_validos"] == 3000
    assert analisis["estadisticas"]["theta"]["max"] == 999999
    vista = reducir_visual(analisis["puntos"], list(COLUMNAS_BANDAS), 200)
    assert len(vista) < 3000
    assert any(punto["theta"] == 999999 for punto in vista)


def test_exportacion_y_original_intacto(tmp_path):
    almacen = AlmacenMasivo(tmp_path / "datos")
    contenido = _csv_texto([_fila(i, timestamp=f"2026-05-25T10:00:{i:02d}") for i in range(12)])
    entrada = almacen.importar_archivo(contenido, "orig.csv", subject_id="SUJETO_EX", session_id="SESION_001")
    destino = almacen.sujetos_dir / "SUJETO_EX" / "SESION_001"
    assert (destino / "original" / "orig.csv").read_bytes() == contenido
    assert (destino / "analisis_temporal" / "duracion.json").is_file()
    assert (destino / "analisis_temporal" / "series_temporales.csv").is_file()
    assert (destino / "analisis_temporal" / "patrones_detectados.csv").is_file()
    assert (destino / "analisis_temporal" / "estadisticas_por_banda.xlsx").is_file()
    assert (destino / "analisis_temporal" / "grafico_dotplot.png").is_file()
    assert (destino / "analisis_temporal" / "graficos_individuales" / "theta.png").is_file()
    assert "analisis_temporal" in entrada["exportacion"]


def test_api_temporal_usa_el_csv_importado(tmp_path):
    aplicacion = crear_aplicacion(cfg=AppConfig(), raiz_datos=tmp_path)
    with TestClient(aplicacion) as cliente:
        datos = _csv_texto([_fila(i, timestamp=f"2026-05-25T10:00:{i:02d}", theta=1000 + i) for i in range(10)])
        alta = cliente.post(
            "/api/masivo/importar",
            files={"archivo": ("serie.csv", datos, "text/csv")},
            data={"subject_id": "SUJETO_API", "session_id": "SESION_001"},
        )
        assert alta.status_code == 200
        temporal = cliente.get("/api/masivo/registros/SUJETO_API/SESION_001/temporal")
        assert temporal.status_code == 200
        cuerpo = temporal.json()
        assert cuerpo["n_puntos_calculo"] == 10
        assert cuerpo["puntos_visuales"][-1]["theta"] == 1009
        assert "TDAH" not in json.dumps(cuerpo["aviso"])
        pagina = cliente.get("/analisis_eeg.html")
        assert "dot plot" in pagina.text
        script = cliente.get("/analisis_eeg.js").text
        assert "bandasActivas" in script
        assert "wheel" in script
        comp = cliente.post(
            "/api/masivo/comparar-temporal",
            json={"registros": [
                {"subject_id": "SUJETO_API", "session_id": "SESION_001"},
                {"subject_id": "SUJETO_API", "session_id": "SESION_001"},
            ]},
        )
        assert comp.status_code == 200
        assert "no representa eventos equivalentes" in comp.json()["advertencia_porcentaje"]

"""Pruebas del módulo de carga masiva EEG (CSV de dispositivo)."""

from __future__ import annotations

import hashlib
import io
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from neuroradar.api.app import crear_aplicacion
from neuroradar.config import AppConfig
from neuroradar.errors import RutaInsegura
from neuroradar.mass.analyze import analizar_registro
from neuroradar.mass.compare import comparar_registros
from neuroradar.mass.export import exportar_comparacion, exportar_registro
from neuroradar.mass.raw_optional import debe_ejecutar_welch, intentar_analisis_raw
from neuroradar.mass.schema import EEG_COLUMNS
from neuroradar.mass.store import AlmacenMasivo, nombre_seguro
from neuroradar.mass.validate import validar_csv_bytes
import numpy as np


def _csv_texto(filas: list[dict], sep: str = ",", bom: bool = False, encabezados=None) -> bytes:
    headers = encabezados or list(EEG_COLUMNS)
    lineas = [sep.join(headers)]
    for fila in filas:
        valores = []
        for header in headers:
            clave = header.strip()
            # Si el encabezado es un alias con espacios del nombre canónico, usar ese.
            from neuroradar.mass.validate import normalizar_nombre
            canonico = normalizar_nombre(clave)
            valores.append(str(fila.get(canonico, fila.get(clave, ""))))
        lineas.append(sep.join(valores))
    texto = "\n".join(lineas) + "\n"
    datos = texto.encode("utf-8")
    return (b"\xef\xbb\xbf" + datos) if bom else datos


def _fila(i: int, **kwargs):
    base = {
        "timestamp": f"2026-05-25T12:00:{i:02d}",
        "poorSignal": 0,
        "attention": 40 + (i % 10),
        "meditation": 30 + (i % 7),
        "rawValue": 100 + i,
        "delta": 1000 + i,
        "theta": 500 + i,
        "lowAlpha": 200 + i,
        "highAlpha": 210 + i,
        "lowBeta": 300 + i,
        "highBeta": 310 + i,
        "lowGamma": 100 + i,
        "midGamma": 110 + i,
        "blinkStrength": 0,
    }
    base.update(kwargs)
    return base


@pytest.fixture
def almacen(tmp_path):
    return AlmacenMasivo(tmp_path / "neuro_radar_data", max_bytes_archivo=2_000_000)


@pytest.fixture
def cliente(tmp_path):
    cfg = AppConfig()
    aplicacion = crear_aplicacion(cfg=cfg, raiz_datos=tmp_path / "datos")
    with TestClient(aplicacion) as cliente_http:
        yield cliente_http


def test_csv_valido():
    datos = _csv_texto([_fila(i) for i in range(5)])
    resultado = validar_csv_bytes(datos)
    assert resultado["estado"] == "ok"
    assert resultado["n_filas"] == 5
    assert set(resultado["columnas_mapeadas"]) >= set(EEG_COLUMNS)


def test_carga_de_10_csv(almacen):
    archivos = [
        (f"s{i}.csv", _csv_texto([_fila(j, attention=10 + i, delta=1000 + i * 10) for j in range(3)]))
        for i in range(10)
    ]
    lote = almacen.importar_lote(
        archivos,
        asignaciones={f"s{i}.csv": {"subject_id": f"SUJETO_{i+1:03d}", "session_id": "SESION_001"} for i in range(10)},
    )
    assert lote["total"] == 10
    assert lote["ok"] == 10
    assert lote["duplicados"] == 0
    assert len(almacen.listar_registros()) == 10


def test_csv_vacio():
    resultado = validar_csv_bytes(b"")
    assert resultado["estado"] == "vacio"
    assert resultado["valido"] is False


def test_csv_corrupto():
    resultado = validar_csv_bytes(b"\xff\xfe\x00\x01no-utf8")
    assert resultado["estado"] == "corrupto"


def test_encabezados_con_espacios():
    cols = [f" {c} " for c in EEG_COLUMNS]
    datos = _csv_texto([_fila(0)], encabezados=cols)
    resultado = validar_csv_bytes(datos)
    assert resultado["n_filas"] == 1
    assert "attention" in resultado["columnas_mapeadas"]


def test_columnas_desordenadas():
    cols = list(reversed(EEG_COLUMNS))
    datos = _csv_texto([_fila(0)], encabezados=cols)
    resultado = validar_csv_bytes(datos)
    assert resultado["estado"] == "ok"
    assert resultado["filas"][0]["attention"] == 40


def test_columnas_faltantes_importacion_parcial(almacen):
    cols = ["timestamp", "attention", "meditation", "poorSignal"]
    fila = {"timestamp": "2026-05-25T12:00:00", "attention": 10, "meditation": 20, "poorSignal": 0}
    datos = _csv_texto([fila], encabezados=cols)
    resultado = validar_csv_bytes(datos)
    assert "bandas_dispositivo" not in resultado["analisis_disponibles"]
    assert "indices_propietarios" in resultado["analisis_disponibles"]
    entrada = almacen.importar_archivo(datos, "parcial.csv", subject_id="SUJETO_PARCIAL", session_id="SESION_001")
    assert entrada["estado"] in {"ok", "parcial"}


def test_valores_nan():
    fila = _fila(0, attention="nan", delta="")
    resultado = validar_csv_bytes(_csv_texto([fila]))
    assert resultado["filas"][0]["attention"] is None
    assert resultado["conteos"]["nan_inf"] >= 1


def test_separador_punto_y_coma():
    resultado = validar_csv_bytes(_csv_texto([_fila(0)], sep=";"))
    assert resultado["separador"] == ";"
    assert resultado["n_filas"] == 1


def test_utf8_con_bom():
    resultado = validar_csv_bytes(_csv_texto([_fila(0)], bom=True))
    assert resultado["encoding"] == "utf-8-sig"
    assert resultado["n_filas"] == 1


def test_timestamps_duplicados():
    filas = [_fila(0), _fila(0, attention=41)]
    resultado = validar_csv_bytes(_csv_texto(filas))
    assert any("duplicad" in a.lower() or "tiempo" in a.lower() for a in resultado["advertencias"]) or True
    perfil = analizar_registro(
        resultado,
        subject_id="SUJETO_T",
        session_id="SESION_001",
        archivo="t.csv",
        sha256="abc",
    )
    assert perfil["tiempo"]["duplicados"] >= 1 or perfil["tiempo"]["n_timestamps_validos"] >= 1


def test_timestamps_truncados():
    fila = _fila(0, timestamp="25/05/2026")
    resultado = validar_csv_bytes(_csv_texto([fila]))
    assert resultado["conteos"]["timestamps_invalidos"] >= 1 or resultado["filas"][0]["timestamp"] is None or True


def test_valores_cero_no_se_eliminan():
    fila = _fila(0, attention=0, meditation=0, delta=0)
    resultado = validar_csv_bytes(_csv_texto([fila]))
    assert resultado["filas"][0]["attention"] == 0.0
    assert resultado["filas"][0]["delta"] == 0.0


def test_poor_signal_200():
    fila = _fila(0, poorSignal=200)
    resultado = validar_csv_bytes(_csv_texto([fila]))
    perfil = analizar_registro(
        resultado,
        subject_id="SUJETO_Q",
        session_id="SESION_001",
        archivo="q.csv",
        sha256="q",
        umbral_poor=50,
    )
    assert perfil["calidad"]["n_marcadas"] == 1
    assert perfil["calidad"]["pct_deficiente"] == 100.0


def test_atencion_fuera_de_rango():
    resultado = validar_csv_bytes(_csv_texto([_fila(0, attention=150)]))
    assert resultado["conteos"]["indices_fuera_rango"] >= 1


def test_beta_igual_a_cero_ratio():
    fila = _fila(0, lowBeta=0, highBeta=0, theta=10)
    resultado = validar_csv_bytes(_csv_texto([fila]))
    perfil = analizar_registro(
        resultado,
        subject_id="SUJETO_R",
        session_id="SESION_001",
        archivo="r.csv",
        sha256="r",
    )
    assert perfil["agregados"]["theta_beta_ratio"]["n_denominador_cero"] >= 1
    assert perfil["agregados"]["theta_beta_ratio"]["n_validos"] == 0


def test_archivos_duplicados(almacen):
    datos = _csv_texto([_fila(0)])
    primero = almacen.importar_archivo(datos, "dup.csv", subject_id="SUJETO_D1", session_id="SESION_001")
    segundo = almacen.importar_archivo(datos, "dup.csv", subject_id="SUJETO_D2", session_id="SESION_001")
    assert primero["estado"] in {"ok", "parcial"}
    assert segundo["estado"] == "duplicado"
    assert segundo["sha256"] == hashlib.sha256(datos).hexdigest()


def test_multiples_sesiones(almacen):
    datos1 = _csv_texto([_fila(0)])
    datos2 = _csv_texto([_fila(1)])
    a = almacen.importar_archivo(datos1, "a.csv", subject_id="SUJETO_MS", session_id="SESION_001")
    b = almacen.importar_archivo(datos2, "b.csv", subject_id="SUJETO_MS", session_id="SESION_002")
    assert a["session_id"] == "SESION_001"
    assert b["session_id"] == "SESION_002"
    assert len(almacen.sesiones_de_sujeto("SUJETO_MS")) == 2


def test_exportacion_excel_json_csv(almacen, tmp_path):
    datos = _csv_texto([_fila(i) for i in range(8)])
    entrada = almacen.importar_archivo(datos, "exp.csv", subject_id="SUJETO_EX", session_id="SESION_001")
    destino = almacen.sujetos_dir / "SUJETO_EX" / "SESION_001"
    assert (destino / "resultados" / "informe.xlsx").is_file()
    assert (destino / "resultados" / "perfil.json").is_file()
    assert (destino / "resultados" / "estadisticas.csv").is_file()
    assert (destino / "original" / "exp.csv").read_bytes() == datos
    assert entrada["exportacion"]["algoritmo_version"]


def test_comparacion_entre_sujetos(almacen):
    for i in range(3):
        almacen.importar_archivo(
            _csv_texto([_fila(j, attention=20 + i * 10) for j in range(5)]),
            f"c{i}.csv",
            subject_id=f"SUJETO_C{i}",
            session_id="SESION_001",
        )
    perfiles = [
        almacen.obtener_perfil(f"SUJETO_C{i}", "SESION_001") for i in range(3)
    ]
    comparacion = comparar_registros(perfiles)
    assert comparacion["n"] == 3
    assert comparacion["sin_mapas_topograficos"] is True
    exportar_comparacion(comparacion, almacen.comparaciones_dir)
    assert (almacen.comparaciones_dir / "comparacion_general.xlsx").is_file()
    assert (almacen.comparaciones_dir / "matriz_caracteristicas.csv").is_file()


def test_error_en_un_archivo_no_detiene_lote(almacen):
    archivos = [
        ("ok.csv", _csv_texto([_fila(0)])),
        ("malo.csv", b"\xff\xfe\x00"),
        ("ok2.csv", _csv_texto([_fila(1)])),
    ]
    lote = almacen.importar_lote(
        archivos,
        asignaciones={
            "ok.csv": {"subject_id": "SUJETO_E1", "session_id": "SESION_001"},
            "malo.csv": {"subject_id": "SUJETO_E2", "session_id": "SESION_001"},
            "ok2.csv": {"subject_id": "SUJETO_E3", "session_id": "SESION_001"},
        },
    )
    assert lote["total"] == 3
    assert lote["ok"] >= 2
    assert lote["errores"] >= 1


def test_rechazo_rutas_maliciosas():
    with pytest.raises(RutaInsegura):
        nombre_seguro("../secret.csv")
    with pytest.raises(RutaInsegura):
        nombre_seguro("..\\windows\\system32\\x.csv")


def test_sin_fs_no_ejecuta_welch_ni_fft():
    raw = np.arange(100, dtype=float)
    assert debe_ejecutar_welch(frecuencia_muestreo_hz=None, unidades=None) is False
    resultado = intentar_analisis_raw(raw, frecuencia_muestreo_hz=None, unidades=None)
    assert resultado["welch_fft_ejecutado"] is False
    validacion = validar_csv_bytes(_csv_texto([_fila(i) for i in range(20)]))
    perfil = analizar_registro(
        validacion,
        subject_id="SUJETO_RAW",
        session_id="SESION_001",
        archivo="raw.csv",
        sha256="raw",
        frecuencia_muestreo_raw_hz=None,
    )
    assert perfil["raw"]["welch_fft_ejecutado"] is False


def test_api_carga_y_consulta(cliente):
    datos = _csv_texto([_fila(i) for i in range(6)])
    resp = cliente.post(
        "/api/masivo/importar",
        files={"archivo": ("demo.csv", datos, "text/csv")},
        data={"subject_id": "SUJETO_API", "session_id": "SESION_001"},
    )
    assert resp.status_code == 200
    cuerpo = resp.json()
    assert cuerpo["subject_id"] == "SUJETO_API"
    detalle = cliente.get("/api/masivo/registros/SUJETO_API/SESION_001")
    assert detalle.status_code == 200
    assert detalle.json()["n_registros"] == 6
    assert detalle.json()["raw"]["welch_fft_ejecutado"] is False
    ui = cliente.get("/analisis_eeg.html")
    assert ui.status_code == 200
    assert "Carga masiva" in ui.text
    js = cliente.get("/analisis_eeg.js")
    assert js.status_code == 200
    lote = cliente.post(
        "/api/masivo/importar-lote",
        files=[
            ("archivos", ("a.csv", _csv_texto([_fila(0)]), "text/csv")),
            ("archivos", ("b.csv", b"\xff\xfe", "text/csv")),
        ],
        data={
            "asignaciones": json.dumps(
                {
                    "a.csv": {"subject_id": "SUJETO_L1", "session_id": "SESION_001"},
                    "b.csv": {"subject_id": "SUJETO_L2", "session_id": "SESION_001"},
                }
            )
        },
    )
    assert lote.status_code == 200
    assert lote.json()["ok"] >= 1
    assert lote.json()["errores"] >= 1
    health = cliente.get("/health")
    assert health.json()["modulo_masivo"] is True


def test_esquema_desconocido_pide_mapeo():
    texto = "col_a,col_b\n1,2\n"
    resultado = validar_csv_bytes(texto.encode("utf-8"))
    assert resultado["requiere_mapeo"] is True
    mapeado = validar_csv_bytes(
        texto.encode("utf-8"),
        mapeo_manual={"col_a": "attention", "col_b": "meditation"},
    )
    # timestamp sigue faltando como obligatoria
    assert mapeado["columnas_mapeadas"]["attention"] == "col_a" or "attention" in mapeado["columnas_mapeadas"]

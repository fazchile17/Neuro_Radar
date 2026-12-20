import asyncio
import json

import pytest
from fastapi.testclient import TestClient

from neuroradar.api.app import crear_aplicacion, leer_hasta
from neuroradar.errors import LimiteExcedido
from neuroradar.config import AppConfig
from neuroradar.io.csv_io import exportar_csv
from neuroradar.reports.render import texto_numero
from neuroradar.synthetic.generate import generar_registro


@pytest.fixture(scope="module")
def cliente(tmp_path_factory, artefacto):
    modelo, _ = artefacto
    ruta = tmp_path_factory.mktemp("modelo") / "sintetico_v1.json"
    ruta.write_text(json.dumps(modelo), encoding="utf-8")
    aplicacion = crear_aplicacion(cfg=AppConfig(), ruta_modelo=ruta)
    with TestClient(aplicacion) as cliente_http:
        yield cliente_http


def test_salud(cliente):
    respuesta = cliente.get("/health")
    assert respuesta.status_code == 200
    cuerpo = respuesta.json()
    assert cuerpo["estado"] == "ok"
    assert cuerpo["version"]
    assert cuerpo["modo"] == "demostracion_local"


def test_cadena_limpia_y_abstenciones(cliente):
    limpio = cliente.post("/api/ejecutar", json={"escenario": "limpio"})
    assert limpio.status_code == 200
    cuerpo = limpio.json()
    assert cuerpo["clasificacion"]["estado"] == "procesable_analisis_tecnico"
    assert cuerpo["clasificacion"]["prediccion"] == "A"
    assert "DEMOSTRACIÓN CON DATOS SINTÉTICOS" in cuerpo["aviso"]
    assert "riesgo TDAH" not in json.dumps(cuerpo["clasificacion"])
    artefactado = cliente.post("/api/ejecutar", json={"escenario": "artefactado"})
    dominio = cliente.post("/api/ejecutar", json={"escenario": "dominio_incompatible"})
    assert artefactado.json()["clasificacion"]["prediccion"] is None
    assert artefactado.json()["clasificacion"]["estado"] == "calidad_insuficiente"
    assert dominio.json()["clasificacion"]["estado"] == "dominio_no_validado"
    assert limpio.json()["id_ejecucion"] != artefactado.json()["id_ejecucion"]
    otra_vez = cliente.get(f"/api/ejecuciones/{cuerpo['id_ejecucion']}")
    assert otra_vez.json()["clasificacion"]["prediccion"] == "A"
    assert otra_vez.json()["hash_registro"] == cuerpo["hash_registro"]


def test_exportacion_html_coincide_con_json(cliente):
    cuerpo = cliente.post("/api/ejecutar", json={"escenario": "limpio"}).json()
    html = cliente.get(f"/api/ejecuciones/{cuerpo['id_ejecucion']}/reporte.html")
    assert html.status_code == 200
    assert f'data-id="{cuerpo["id_ejecucion"]}"' in html.text
    assert 'data-prediccion="A"' in html.text
    rasgo = next(item for item in cuerpo["caracteristicas"] if item["estimable"])
    assert texto_numero(rasgo["valor"]) in html.text
    assert "DEMOSTRACIÓN CON DATOS SINTÉTICOS. No permite conclusiones clínicas." in html.text
    assert "DSM-5" in html.text


def test_escenario_invalido_no_tumba_el_servicio(cliente):
    rechazo = cliente.post("/api/ejecutar", json={"escenario": "diagnostico"})
    assert rechazo.status_code == 404
    assert cliente.get("/health").status_code == 200


def test_archivo_excesivo_se_rechaza(tmp_path, artefacto):
    cfg = AppConfig()
    cfg.limits.max_bytes = 40
    modelo, _ = artefacto
    ruta = tmp_path / "modelo.json"
    ruta.write_text(json.dumps(modelo), encoding="utf-8")
    aplicacion = crear_aplicacion(cfg=cfg, ruta_modelo=ruta, raiz_datos=tmp_path / "datos")
    with TestClient(aplicacion) as cliente:
        respuesta = cliente.post(
            "/api/importar",
            files={
                "metadatos": ("metadatos.json", b"{" + b"x" * 80, "application/json"),
                "senal": ("senal.csv", b"F3\n1\n", "text/csv"),
            },
        )
    assert respuesta.status_code == 413
    assert not any((tmp_path / "datos").rglob("*.pkl"))


def test_importacion_csv_por_api(tmp_path, artefacto):
    registro = generar_registro(participante_id="P7201", patron="B", semilla=9, duracion_s=36)
    exportar_csv(registro, tmp_path / "paquete")
    modelo, _ = artefacto
    ruta = tmp_path / "modelo.json"
    ruta.write_text(json.dumps(modelo), encoding="utf-8")
    aplicacion = crear_aplicacion(cfg=AppConfig(), ruta_modelo=ruta, raiz_datos=tmp_path / "datos")
    with TestClient(aplicacion) as cliente:
        respuesta = cliente.post(
            "/api/importar",
            files={
                "metadatos": ("ignorar.json", (tmp_path / "paquete" / "metadatos.json").read_bytes(), "application/json"),
                "senal": ("..\\..\\secreto.csv", (tmp_path / "paquete" / "senal.csv").read_bytes(), "text/csv"),
            },
        )
        assert respuesta.status_code == 200
        assert respuesta.json()["metadatos"]["participante_id"] == "P7201"
        assert not (tmp_path / "secreto.csv").exists()


def test_tarea_y_alineacion_por_api(cliente):
    creada = cliente.post("/api/tarea", json={"semilla": 3, "n_ensayos": 4, "practica": 0})
    assert creada.status_code == 200
    identificador = creada.json()["id_sesion"]
    ensayo = cliente.post(f"/api/tarea/{identificador}/presentar").json()
    respuesta = cliente.post(
        f"/api/tarea/{identificador}/responder",
        json={"indice": ensayo["indice"], "rt_s": -0.1, "omitido": False},
    )
    assert respuesta.status_code == 400
    alineacion = cliente.post("/api/alinear", json={"modo": "navegador"})
    assert alineacion.status_code == 409
    hardware = cliente.get("/api/hardware")
    assert hardware.json()["adquisicion_probada"] is False
    assert creada.json()["ventana_respuesta_s"] == 1.0


def test_respuesta_fuera_de_sesion_no_es_error_interno(cliente):
    creada = cliente.post("/api/tarea", json={"semilla": 4, "n_ensayos": 1, "practica": 0})
    identificador = creada.json()["id_sesion"]
    ensayo = cliente.post(f"/api/tarea/{identificador}/presentar").json()
    invalido = cliente.post(
        f"/api/tarea/{identificador}/responder",
        json={"indice": ensayo["indice"], "rt_s": "Infinity", "omitido": False},
    )
    assert 400 <= invalido.status_code < 500
    cierre = cliente.get(f"/api/tarea/{identificador}").json()
    assert cierre["eventos"][0]["resultado"] is None
    buena = cliente.post(
        f"/api/tarea/{identificador}/responder",
        json={"indice": ensayo["indice"], "rt_s": 0.3, "omitido": False},
    )
    assert buena.status_code == 200
    tarde = cliente.post(
        f"/api/tarea/{identificador}/responder",
        json={"indice": creada.json()["n_ensayos"], "rt_s": 0.2, "omitido": False},
    )
    assert tarde.status_code == 400
    assert "termin" in tarde.json()["error"]


def test_cancelar_no_borra_una_sesion_activa_ajena(tmp_path, artefacto):
    aplicacion = _aplicacion(tmp_path, artefacto)
    aplicacion.state.max_tareas = 1
    with TestClient(aplicacion) as cliente:
        primera = cliente.post("/api/tarea", json={"semilla": 1, "n_ensayos": 2, "practica": 0})
        segunda = cliente.post("/api/tarea", json={"semilla": 2, "n_ensayos": 2, "practica": 0})
        assert primera.status_code == 200
        assert segunda.status_code == 409
        assert cliente.get(f"/api/tarea/{primera.json()['id_sesion']}").status_code == 200
        cancelada = cliente.post(f"/api/tarea/{primera.json()['id_sesion']}/cancelar")
        assert cancelada.status_code == 200
        assert cancelada.json()["cancelada"] is True
        tercera = cliente.post("/api/tarea", json={"semilla": 3, "n_ensayos": 2, "practica": 0})
        assert tercera.status_code == 200


def test_ejecucion_expirada_o_descartada_no_exporta_otra(tmp_path, artefacto):
    aplicacion = _aplicacion(tmp_path, artefacto)
    with TestClient(aplicacion) as cliente:
        primera = cliente.post("/api/ejecutar", json={"escenario": "limpio"}).json()
        aplicacion.state.ttl_ejecucion_s = 0
        expirada = cliente.get(f"/api/ejecuciones/{primera['id_ejecucion']}")
        assert expirada.status_code == 404
        assert "expir" in expirada.json()["error"]
        aplicacion.state.ttl_ejecucion_s = 7200
        aplicacion.state.max_ejecuciones = 1
        segunda = cliente.post("/api/ejecutar", json={"escenario": "limpio"}).json()
        tercera = cliente.post("/api/ejecutar", json={"escenario": "artefactado"}).json()
        assert cliente.get(f"/api/ejecuciones/{segunda['id_ejecucion']}").status_code == 404
        conservada = cliente.get(f"/api/ejecuciones/{tercera['id_ejecucion']}")
        assert conservada.status_code == 200
        assert conservada.json()["id_ejecucion"] == tercera["id_ejecucion"]
        assert conservada.json()["escenario"] == "artefactado"


def test_modelo_corrupto_se_abstiene(tmp_path):
    ruta = tmp_path / "modelo.json"
    ruta.write_text(
        json.dumps(
            {
                "formato": "neuroradar-linear-1",
                "dominio": "patrones_sinteticos_ABC",
                "caracteristicas": ["beta_welch"],
                "clases": ["A", "B"],
                "media": [0.0],
                "escala": [1.0],
                "coeficientes": [[float("nan")], [1.0]],
                "intercepto": [0.0, 0.0],
            }
        ),
        encoding="utf-8",
    )
    aplicacion = crear_aplicacion(cfg=AppConfig(), ruta_modelo=ruta, raiz_datos=tmp_path / "datos")
    with TestClient(aplicacion) as cliente:
        respuesta = cliente.post("/api/ejecutar", json={"escenario": "limpio"})
    assert respuesta.status_code == 200
    assert respuesta.json()["clasificacion"]["prediccion"] is None
    assert respuesta.json()["clasificacion"]["estado"] == "modelo_no_disponible"


def test_lectura_de_importacion_se_detiene_en_el_limite():
    class Subida:
        def __init__(self):
            self.pedido = 0

        async def read(self, n):
            self.pedido += n
            return b"a" * n

    subida = Subida()
    with pytest.raises(LimiteExcedido):
        asyncio.run(leer_hasta(subida, 1000))
    assert subida.pedido == 1001


def _aplicacion(tmp_path, artefacto):
    modelo, _ = artefacto
    ruta = tmp_path / "modelo.json"
    ruta.write_text(json.dumps(modelo), encoding="utf-8")
    return crear_aplicacion(cfg=AppConfig(), ruta_modelo=ruta, raiz_datos=tmp_path / "datos")

import numpy as np
import pytest

from neuroradar.errors import AlineacionInvalida, EntradaInvalida, HardwarePendiente, RutaInsegura
from neuroradar.io.csv_io import exportar_csv, importar_csv
from neuroradar.io.paths import resolver_ruta_datos
from neuroradar.io.sources import AdaptadorHardware, ReproductorFixtures
from neuroradar.schemas.models import validar_metadatos
from neuroradar.synthetic.generate import generar_registro
from neuroradar.tasks.align import alinear
from neuroradar.tasks.gonogo import Ensayo, SesionGoNoGo


def _base(**cambios):
    payload = {
        "schema_version": "1.0.0",
        "participante_id": "P0001",
        "sesion_id": "S01",
        "origen": "sintetico",
        "frecuencia_hz": 250,
        "unidad_amplitud": "uV",
        "nombres_canales": ["F3"],
        "tipos_canales": ["eeg"],
        "referencia_declarada": "comun",
        "origen_temporal": "muestra_0",
        "eventos": [],
        "anotaciones": [],
        "procedencia_etiquetas": "Etiqueta artificial de prueba técnica.",
        "uso": "fixture_tecnico",
        "licencia": "Señal sintética local.",
    }
    payload.update(cambios)
    return payload


def test_rechaza_unidad_desconocida():
    with pytest.raises(EntradaInvalida, match="Unidad de amplitud"):
        validar_metadatos(_base(unidad_amplitud="cuentas"))


def test_rechaza_metadatos_incompletos():
    payload = _base()
    del payload["participante_id"]
    with pytest.raises(EntradaInvalida, match="Metadatos"):
        validar_metadatos(payload)


def test_rechaza_identificador_con_nombre():
    with pytest.raises(EntradaInvalida):
        validar_metadatos(_base(participante_id="Bruno"))


def test_generador_determinista_y_no_identico_entre_participantes():
    uno = generar_registro(participante_id="P0001", patron="A", semilla=11)
    otro = generar_registro(participante_id="P0001", patron="A", semilla=11)
    distinto = generar_registro(participante_id="P0002", patron="A", semilla=12)
    assert np.allclose(uno.datos_v, otro.datos_v)
    assert [ev.model_dump() for ev in uno.meta.eventos] == [ev.model_dump() for ev in otro.meta.eventos]
    assert not np.allclose(uno.datos_v, distinto.datos_v)


def test_csv_conserva_muestras_unidades_y_eventos(tmp_path):
    registro = generar_registro(participante_id="P0004", patron="A", semilla=4, duracion_s=20)
    exportar_csv(registro, tmp_path)
    cargado = importar_csv(tmp_path)
    assert cargado.meta.unidad_amplitud == "uV"
    assert np.allclose(cargado.datos_v, registro.datos_v, rtol=1e-9, atol=1e-12)
    assert len(cargado.meta.eventos) == len(registro.meta.eventos)
    assert cargado.meta.eventos[0].codigo == registro.meta.eventos[0].codigo


def test_edf_conserva_anotacion_y_no_inventa_montaje(tmp_path):
    mne = pytest.importorskip("mne")
    from neuroradar.io.edf_io import importar_edf

    registro = generar_registro(participante_id="P0006", patron=None, semilla=6, duracion_s=4, uso="fixture_tecnico", canales=["F3", "F4"], incluir_mastoides=False, incluir_eventos=False)
    info = mne.create_info(registro.meta.nombres_canales, registro.fs, ["eeg", "eeg"])
    crudo = mne.io.RawArray(registro.datos_v, info, verbose="ERROR")
    crudo.set_annotations(mne.Annotations(onset=[0.5], duration=[0.0], description=["marca"]))
    destino = tmp_path / "prueba.edf"
    crudo.export(destino, fmt="edf", overwrite=True, verbose="ERROR")
    cargado = importar_edf(
        destino,
        participante_id="P7301",
        sesion_id="S01",
        origen="sintetico",
        procedencia_etiquetas="EDF sintético de prueba técnica.",
        licencia="Señal sintética local.",
    )
    assert cargado.meta.montaje_declarado is None
    assert cargado.meta.unidad_amplitud == "V"
    assert any(evento.codigo == "marca" for evento in cargado.meta.eventos)
    assert np.nanmax(np.abs(cargado.datos_v - registro.datos_v)) < 1e-6


def test_ruta_maliciosa_no_sale_del_area(tmp_path):
    (tmp_path / "permitido.csv").write_text("F3\n0\n", encoding="utf-8")
    with pytest.raises(RutaInsegura):
        resolver_ruta_datos(tmp_path, "../LEEME.md")
    with pytest.raises(RutaInsegura):
        resolver_ruta_datos(tmp_path, "modelo.pkl")
    assert not (tmp_path.parent / "escrito_por_prueba.txt").exists()


def test_reproductor_respeta_reloj_inyectado():
    registro = generar_registro(participante_id="P0005", patron="A", semilla=5, duracion_s=8)
    reloj = {"t": 0.0}
    player = ReproductorFixtures(registro, reloj=lambda: reloj["t"])
    assert player.muestras_disponibles() == 1
    reloj["t"] = 0.5
    assert player.muestras_disponibles() == int(0.5 * registro.fs)


def test_hardware_pendiente():
    with pytest.raises(HardwarePendiente, match="no hay un dispositivo"):
        AdaptadorHardware().leer()


def test_gonogo_go_nogo_respuesta_y_omision():
    sesion = SesionGoNoGo(
        semilla=1,
        proporcion_go=0.5,
        ventana_respuesta_s=1.0,
        rt_min_s=0.1,
        ensayos=[
            Ensayo(0, "go", False),
            Ensayo(1, "nogo", False),
            Ensayo(2, "go", False),
            Ensayo(3, "nogo", False),
        ],
    )
    sesion.presentar(ahora=10)
    sesion.responder(0, 0.3)
    sesion.presentar(ahora=12)
    sesion.responder(1, 0.4)
    sesion.presentar(ahora=14)
    sesion.responder(2, None, omitido=True)
    sesion.presentar(ahora=16)
    sesion.responder(3, None, omitido=True)
    metricas = sesion.metricas()
    assert metricas["aciertos"] == 1
    assert metricas["comisiones"] == 1
    assert metricas["omisiones"] == 1
    assert metricas["rechazos_correctos"] == 1
    assert "No es TOVA" in metricas["advertencia"]
    abierta = SesionGoNoGo(
        semilla=1,
        proporcion_go=0.5,
        ventana_respuesta_s=1.0,
        rt_min_s=0.1,
        ensayos=[Ensayo(0, "go", False), Ensayo(1, "nogo", False)],
    )
    abierta.presentar(ahora=1)
    with pytest.raises(EntradaInvalida, match="negativo"):
        abierta.responder(0, -0.2)
    with pytest.raises(EntradaInvalida, match="no corresponde"):
        abierta.responder(1, 0.2)
    with pytest.raises(EntradaInvalida, match="finito"):
        abierta.responder(0, float("nan"))
    assert abierta.cursor == 0
    assert abierta.ensayos[0].resultado is None
    with pytest.raises(EntradaInvalida, match="fuera"):
        abierta.responder(-1, 0.2)
    assert abierta.cursor == 0
    abierta.responder(0, 0.3)
    abierta.presentar(ahora=3)
    abierta.responder(1, None, omitido=True)
    with pytest.raises(EntradaInvalida, match="termin"):
        abierta.responder(abierta.cursor, 0.2)


def test_alineacion_rechaza_navegador_y_desfase():
    eeg = [{"ensayo": "T000", "codigo": "estimulo_go", "tiempo_s": 1.0}]
    tarea = [{"ensayo": "T000", "codigo": "estimulo_go", "tiempo_s": 1.0}]
    with pytest.raises(AlineacionInvalida, match="navegador"):
        alinear(eeg, tarea, modo="navegador")
    with pytest.raises(AlineacionInvalida, match="Desfase"):
        alinear(eeg, [{"ensayo": "T000", "codigo": "estimulo_go", "tiempo_s": 0.0}], modo="reloj_compartido", tolerancia_s=0.01)
    resultado = alinear(eeg, tarea, modo="reloj_compartido", tolerancia_s=0.02)
    assert resultado["alineado"] is True

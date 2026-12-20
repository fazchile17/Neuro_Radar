import numpy as np
import pytest
from scipy.signal import butter, sosfreqz

from neuroradar.config import AppConfig
from neuroradar.errors import ConfiguracionIncompatible
from neuroradar.features.extract import extraer
from neuroradar.preprocessing.pipeline import _filtrar, procesar
from neuroradar.synthetic.generate import generar_registro, senal_sinusoidal
from neuroradar.synthetic.scenarios import generar_escenario


def test_senal_conocida_conserva_potencia_beta():
    registro = senal_sinusoidal(frecuencia_hz=18, amplitud_v=10e-6, duracion_s=40, canal="F3")
    procesado = procesar(registro, AppConfig())
    rasgos = {item["nombre"]: item for item in extraer(registro, procesado, AppConfig())}
    esperado = (10e-6) ** 2 / 2
    assert rasgos["beta_welch_14_21"]["estimable"] is True
    assert rasgos["beta_welch_14_21"]["valor"] == pytest.approx(esperado, rel=0.05)


def test_razon_con_beta_nula_no_es_infinito():
    registro = senal_sinusoidal(frecuencia_hz=6, amplitud_v=10e-6, duracion_s=40, canal="F3", canales_extra=["C3"])
    procesado = procesar(registro, AppConfig())
    razon = next(item for item in extraer(registro, procesado, AppConfig()) if item["nombre"] == "razon_theta_beta_frontal")
    assert razon["estimable"] is False
    assert razon["valor"] is None
    assert "infinito" in razon["motivo"]


def test_theta_de_120_ms_no_se_estima():
    registro = generar_escenario("limpio")
    procesado = procesar(registro, AppConfig())
    rasgo = next(item for item in extraer(registro, procesado, AppConfig()) if item["nombre"] == "theta_250_370_ms")
    assert rasgo["estimable"] is False
    assert rasgo["valor"] is None
    assert "120 ms" in rasgo["motivo"]


def test_senal_plana_se_excluye_sin_rellenar():
    registro = generar_registro(participante_id="P7101", patron="A", semilla=3)
    registro.datos_v[:, :] = np.nan
    procesado = procesar(registro, AppConfig())
    assert procesado["calidad"]["n_canales_eeg_buenos"] == 0
    assert procesado["datos"].size == 0 or not np.any(procesado["datos"] == 0)


def test_sin_mastoides_ni_parietales_limita_sin_inventar():
    registro = generar_registro(
        participante_id="P7102",
        patron="A",
        semilla=4,
        canales=["Fp1", "F3", "C3"],
        incluir_mastoides=False,
    )
    procesado = procesar(registro, AppConfig())
    assert procesado["referencia"]["tipo"] == "no_disponible"
    assert "promedio" not in procesado["referencia"]["tipo"]
    assert procesado["ica"]["aplicada"] is False
    rasgos = {item["nombre"]: item for item in extraer(registro, procesado, AppConfig())}
    assert rasgos["sincronia_theta_parietal"]["estimable"] is False
    assert "parietales" in rasgos["sincronia_theta_parietal"]["motivo"]


def test_reloj_invalido_no_inventa_rasgos_de_estimulo():
    registro = generar_registro(participante_id="P7103", patron="A", semilla=5, desfase_no_declarado_s=0.4)
    procesado = procesar(registro, AppConfig())
    rasgos = {item["nombre"]: item for item in extraer(registro, procesado, AppConfig())}
    assert procesado["reloj_valido"] is False
    assert rasgos["beta_0_200_ms"]["estimable"] is False
    assert rasgos["sincronia_theta_parietal"]["estimable"] is False
    assert rasgos["rt_sd"]["estimable"] is False


def test_registro_corto_limita_el_filtro():
    registro = generar_registro(participante_id="P7104", patron="A", semilla=6, duracion_s=2)
    procesado = procesar(registro, AppConfig())
    assert procesado["filtro"]["tipo"] == "solo_pasabajos"
    assert any("0,1" in texto for texto in procesado["limitaciones"])


def test_frecuencia_incompatible_falla_antes_de_filtrar():
    registro = generar_registro(participante_id="P7105", patron="A", semilla=7, fs=40, duracion_s=8)
    with pytest.raises(ConfiguracionIncompatible, match="Nyquist"):
        procesar(registro, AppConfig())


def test_discontinuidad_parte_el_filtrado():
    registro = generar_registro(participante_id="P7106", patron="A", semilla=8, artefactos=("discontinuidad",))
    procesado = procesar(registro, AppConfig())
    assert procesado["filtro"]["filtrado_por_segmentos"] is True


def test_atenuacion_del_filtro_cerca_de_la_respuesta_teorica():
    cfg = AppConfig()
    fs = 250.0
    duracion = 60.0
    t = np.arange(int(fs * duracion)) / fs
    sos = butter(cfg.filter.order, [cfg.filter.highpass_hz, cfg.filter.lowpass_hz], btype="bandpass", fs=fs, output="sos")
    _, respuesta = sosfreqz(sos, worN=[0.05, 10.0, 80.0], fs=fs)
    esperado = np.abs(respuesta) ** 2
    assert float(esperado[1]) > 0.9
    assert float(esperado[2]) < 0.05
    relaciones = {}
    for frecuencia in (0.05, 10.0, 80.0):
        senal = np.sin(2 * np.pi * frecuencia * t)[None, :]
        filtrada, _, _ = _filtrar(senal, fs, cfg, [(0, senal.shape[1])])
        nucleo = filtrada[0, int(15 * fs) : int(45 * fs)]
        nucleo = nucleo[np.isfinite(nucleo)]
        relaciones[frecuencia] = float(np.sqrt(np.mean(nucleo**2)) / np.sqrt(0.5))
    assert relaciones[10.0] == pytest.approx(float(esperado[1]), rel=0.15)
    assert relaciones[80.0] < 0.1
    assert relaciones[0.05] < 0.5


def test_figura_comparte_escala_y_conserva_huecos():
    from neuroradar.reports.figures import figura_png, limites_compartidos, serie_grafico

    cruda = np.array([0.0, 1.0, np.nan, 4.0])
    procesada = np.array([8.0, 8.0, 8.0, 8.0])
    inferior, superior = limites_compartidos(cruda, procesada)
    assert inferior < 0
    assert superior > 8
    registro = generar_escenario("limpio")
    procesado = procesar(registro, AppConfig())
    procesado["datos"] = procesado["datos"].copy()
    procesado["datos"][0, 20:40] = np.nan
    serie = serie_grafico(registro, procesado)
    assert None in serie["canales"][0]["procesada_uV"]
    assert 0 not in [valor for valor in serie["canales"][0]["procesada_uV"] if valor is None]
    assert figura_png(registro, procesado)

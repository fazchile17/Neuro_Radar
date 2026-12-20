"""Inspección de calidad. No convierte faltantes en cero ni fabrica canales."""

from __future__ import annotations

import numpy as np
from scipy.signal import welch

from neuroradar.config import AppConfig
from neuroradar.errors import ConfiguracionIncompatible
from neuroradar.schemas.models import RegistroEEG


def inspeccionar(registro: RegistroEEG, cfg: AppConfig) -> dict:
    fs = registro.fs
    nyquist = fs / 2.0
    if cfg.filter.lowpass_hz >= nyquist or cfg.filter.highpass_hz >= nyquist:
        raise ConfiguracionIncompatible(
            f"La frecuencia de muestreo {fs:.3f} Hz no permite el filtro "
            f"{cfg.filter.highpass_hz:g}–{cfg.filter.lowpass_hz:g} Hz (Nyquist = {nyquist:.3f} Hz). "
            "El procesamiento no comenzó."
        )
    if cfg.filter.notch_hz is not None and cfg.filter.notch_hz >= nyquist:
        raise ConfiguracionIncompatible(
            "La frecuencia de notch no es compatible con Nyquist. El procesamiento no comenzó."
        )
    advertencias = []
    exclusiones = []
    if registro.duracion_s < cfg.filter.min_duration_s:
        advertencias.append(
            {
                "codigo": "duracion_corta",
                "detalle": (
                    f"Duración {registro.duracion_s:.2f} s, por debajo de {cfg.filter.min_duration_s:.0f} s "
                    "necesarios para el pasa-altos de 0,1 Hz."
                ),
            }
        )
    reloj_valido = True
    tolerancia_s = cfg.quality.clock_tolerance_samples / fs
    for evento in registro.meta.eventos:
        esperado = evento.muestra / fs + registro.meta.desfase_reloj_s
        if abs(evento.tiempo_s - esperado) > tolerancia_s:
            reloj_valido = False
            advertencias.append(
                {
                    "codigo": "reloj_desalineado",
                    "detalle": (
                        f"El evento {evento.ensayo}/{evento.codigo} no coincide con la muestra "
                        f"(diferencia {evento.tiempo_s - esperado:.4f} s)."
                    ),
                }
            )
            break
    estimulos = [ev for ev in registro.meta.eventos if ev.codigo.startswith("estimulo")]
    if not estimulos:
        advertencias.append(
            {
                "codigo": "eventos_ausentes",
                "detalle": "No hay eventos de estímulo. No se inventarán marcadores.",
            }
        )
    for indice, nombre in enumerate(registro.meta.nombres_canales):
        motivo = _motivo_canal(registro.datos_v[indice], cfg)
        if motivo is not None:
            exclusiones.append({"canal": nombre, "indice": indice, "motivo": motivo})
        elif _ruido_red(registro.datos_v[indice], fs, cfg):
            advertencias.append(
                {
                    "codigo": "ruido_red",
                    "detalle": f"El canal {nombre} concentra energía cerca de {cfg.quality.line_noise_hz:g} Hz. El notch no se activa solo.",
                }
            )
    discontinuidades = [
        anotacion.inicio_muestra
        for anotacion in registro.meta.anotaciones
        if anotacion.codigo == "discontinuidad"
    ]
    eeg_indices = [
        indice
        for indice, tipo in enumerate(registro.meta.tipos_canales)
        if tipo == "eeg"
    ]
    excluidos = {item["indice"] for item in exclusiones}
    buenos = [indice for indice in eeg_indices if indice not in excluidos]
    denominador = len(eeg_indices)
    fraccion = (len(buenos) / denominador) if denominador else 0.0
    return {
        "frecuencia_hz": fs,
        "nyquist_hz": nyquist,
        "duracion_s": registro.duracion_s,
        "n_canales": registro.n_canales,
        "n_muestras": registro.n_muestras,
        "advertencias": advertencias,
        "exclusiones_canales": exclusiones,
        "indices_eeg_buenos": buenos,
        "denominador_canales_eeg": denominador,
        "n_canales_eeg_buenos": len(buenos),
        "fraccion_canales_buenos": fraccion,
        "reloj_valido": reloj_valido,
        "n_estimulos": len(estimulos),
        "discontinuidades_muestra": discontinuidades,
        "umbral_nota": cfg.thresholds_note,
    }


def _motivo_canal(senal: np.ndarray, cfg: AppConfig) -> str | None:
    if senal.size == 0 or not np.isfinite(senal).any():
        return "valores_no_finitos"
    if np.mean(~np.isfinite(senal)) > 0:
        return "valores_no_finitos"
    limite = cfg.quality.saturation_uv * 1e-6
    if float(np.mean(np.abs(senal) >= limite)) >= cfg.quality.saturation_fraction:
        return "saturacion"
    desviacion_uv = float(np.std(senal)) / 1e-6
    if desviacion_uv < cfg.quality.flat_std_uv:
        return "canal_plano"
    return None


def _ruido_red(senal: np.ndarray, fs: float, cfg: AppConfig) -> bool:
    frecuencia = cfg.quality.line_noise_hz
    if not np.isfinite(senal).all() or senal.size < int(fs * 4) or frecuencia >= fs / 2 - 5:
        return False
    nperseg = min(senal.size, int(fs * 2))
    freqs, psd = welch(senal, fs=fs, nperseg=nperseg)
    pico = (freqs >= frecuencia - 1.0) & (freqs <= frecuencia + 1.0)
    alrededor = (freqs >= frecuencia - 8.0) & (freqs <= frecuencia + 8.0) & ~pico
    if not np.any(pico) or not np.any(alrededor):
        return False
    return float(np.max(psd[pico])) > cfg.quality.line_noise_ratio * float(np.median(psd[alrededor]))

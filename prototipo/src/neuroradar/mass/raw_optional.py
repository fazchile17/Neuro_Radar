"""Pipeline opcional de rawValue. No ejecuta Welch/FFT sin fs validada."""

from __future__ import annotations

import math

import numpy as np

from neuroradar.mass.schema import AVISO_RAW


def intentar_analisis_raw(
    raw: np.ndarray,
    *,
    frecuencia_muestreo_hz: float | None,
    unidades: str | None,
    timestamps: list | None = None,
) -> dict:
    """Sólo habilita Welch/FFT si fs, continuidad y unidades están validados explícitamente."""

    if frecuencia_muestreo_hz is None or not math.isfinite(float(frecuencia_muestreo_hz)):
        return {
            "welch_fft_ejecutado": False,
            "motivo_sin_espectral": (
                "Frecuencia de muestreo no validada. " + AVISO_RAW
            ),
        }
    fs = float(frecuencia_muestreo_hz)
    if fs <= 0:
        return {
            "welch_fft_ejecutado": False,
            "motivo_sin_espectral": "La frecuencia de muestreo debe ser positiva.",
        }
    if not unidades:
        return {
            "welch_fft_ejecutado": False,
            "motivo_sin_espectral": (
                "Unidades de rawValue no declaradas. No se calcula densidad espectral."
            ),
        }
    finitos = raw[np.isfinite(raw)]
    if finitos.size < int(fs):
        return {
            "welch_fft_ejecutado": False,
            "motivo_sin_espectral": (
                "Hay menos muestras finitas que una segunda a la fs declarada. "
                "No se ejecuta Welch."
            ),
        }
    if timestamps:
        # continuidad aproximada: no inventar; si hay muchos huecos, abstenerse
        validos = [t for t in timestamps if t]
        if len(validos) >= 3:
            try:
                from datetime import datetime

                marcas = [datetime.fromisoformat(str(t)) for t in validos[: min(len(validos), 200)]]
                deltas = np.diff([m.timestamp() for m in marcas])
                esperado = 1.0 / fs
                if deltas.size and float(np.median(deltas)) > esperado * 5:
                    return {
                        "welch_fft_ejecutado": False,
                        "motivo_sin_espectral": (
                            "Los timestamps no son compatibles con la fs declarada. "
                            "No se ejecuta Welch automáticamente."
                        ),
                    }
            except ValueError:
                pass

    # Pipeline opcional real (SciPy Welch) sólo tras validación
    from scipy.signal import welch

    f, pxx = welch(finitos, fs=fs, nperseg=min(256, finitos.size))
    return {
        "welch_fft_ejecutado": True,
        "motivo_sin_espectral": None,
        "unidades": unidades,
        "frecuencia_muestreo_hz": fs,
        "welch": {
            "frecuencia_hz": [float(x) for x in f[:64]],
            "potencia": [float(x) if math.isfinite(float(x)) else None for x in pxx[:64]],
            "nota": (
                "Densidad espectral exploratoria sobre rawValue con fs y unidades "
                "declaradas por el operador. No es un biomarcador clínico."
            ),
        },
    }


def debe_ejecutar_welch(
    *,
    frecuencia_muestreo_hz: float | None,
    unidades: str | None,
) -> bool:
    return (
        frecuencia_muestreo_hz is not None
        and math.isfinite(float(frecuencia_muestreo_hz))
        and float(frecuencia_muestreo_hz) > 0
        and bool(unidades)
    )

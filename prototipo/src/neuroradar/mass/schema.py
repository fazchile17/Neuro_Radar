"""Esquema y alias del CSV de dispositivo. No asume modelo de hardware."""

from __future__ import annotations

ALGORITMO_VERSION = "mass-device-csv-1.0.0"

EEG_COLUMNS = [
    "timestamp",
    "poorSignal",
    "attention",
    "meditation",
    "rawValue",
    "delta",
    "theta",
    "lowAlpha",
    "highAlpha",
    "lowBeta",
    "highBeta",
    "lowGamma",
    "midGamma",
    "blinkStrength",
]

COLUMNAS_OBLIGATORIAS_MINIMAS = ("timestamp",)

COLUMNAS_CALIDAD = ("poorSignal",)
COLUMNAS_INDICES = ("attention", "meditation")
COLUMNAS_CRUDA = ("rawValue",)
COLUMNAS_BANDAS = (
    "delta",
    "theta",
    "lowAlpha",
    "highAlpha",
    "lowBeta",
    "highBeta",
    "lowGamma",
    "midGamma",
)
COLUMNAS_OPCIONALES = ("blinkStrength",)

ALIAS_COLUMNAS = {
    "timestamp": "timestamp",
    "time": "timestamp",
    "tiempo": "timestamp",
    "datetime": "timestamp",
    "date_time": "timestamp",
    "poorsignal": "poorSignal",
    "poor_signal": "poorSignal",
    "signalquality": "poorSignal",
    "signal_quality": "poorSignal",
    "attention": "attention",
    "atencion": "attention",
    "meditation": "meditation",
    "relajacion": "meditation",
    "relaxation": "meditation",
    "rawvalue": "rawValue",
    "raw_value": "rawValue",
    "raw": "rawValue",
    "delta": "delta",
    "theta": "theta",
    "lowalpha": "lowAlpha",
    "low_alpha": "lowAlpha",
    "highalpha": "highAlpha",
    "high_alpha": "highAlpha",
    "lowbeta": "lowBeta",
    "low_beta": "lowBeta",
    "highbeta": "highBeta",
    "high_beta": "highBeta",
    "lowgamma": "lowGamma",
    "low_gamma": "lowGamma",
    "midgamma": "midGamma",
    "mid_gamma": "midGamma",
    "middlegamma": "midGamma",
    "blinkstrength": "blinkStrength",
    "blink_strength": "blinkStrength",
    "blink": "blinkStrength",
}

RANGO_INDICE = (0.0, 100.0)
RANGO_POOR_SIGNAL = (0.0, 200.0)
UMBRAL_POOR_DEFECTO = 50.0
MAX_ARCHIVOS_LOTE = 100
AVISO_NO_CLINICO = (
    "Análisis exploratorio de indicadores del dispositivo. "
    "No es un diagnóstico ni un biomarcador clínico validado."
)
AVISO_BANDAS = (
    "Las subbandas son métricas entregadas por el dispositivo. "
    "No se etiquetan como µV² ni como densidad espectral física reconstruida."
)
AVISO_RATIO = (
    "Relación exploratoria de indicadores espectrales del dispositivo. "
    "No es un biomarcador diagnóstico."
)
AVISO_RAW = (
    "rawValue se muestra por índice de observación. "
    "Sin frecuencia de muestreo validada no se calcula FFT ni Welch."
)

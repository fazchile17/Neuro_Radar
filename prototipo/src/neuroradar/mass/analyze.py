"""Motor de análisis exploratorio. No ejecuta Welch/FFT sobre raw sin fs validada."""

from __future__ import annotations

import math
from datetime import datetime
from typing import Any

import numpy as np

from neuroradar.mass.raw_optional import intentar_analisis_raw
from neuroradar.mass.schema import (
    ALGORITMO_VERSION,
    AVISO_BANDAS,
    AVISO_NO_CLINICO,
    AVISO_RATIO,
    AVISO_RAW,
    COLUMNAS_BANDAS,
    UMBRAL_POOR_DEFECTO,
)


def _serie(filas: list[dict], columna: str) -> np.ndarray:
    valores = []
    for fila in filas:
        valor = fila.get(columna)
        if valor is None:
            valores.append(np.nan)
        else:
            try:
                numero = float(valor)
            except (TypeError, ValueError):
                valores.append(np.nan)
                continue
            valores.append(numero if math.isfinite(numero) else np.nan)
    return np.asarray(valores, dtype=np.float64)


def _stats(valores: np.ndarray) -> dict[str, Any]:
    finitos = valores[np.isfinite(valores)]
    n = int(valores.size)
    n_validos = int(finitos.size)
    if n_validos == 0:
        return {
            "n": n,
            "n_validos": 0,
            "pct_validos": 0.0,
            "media": None,
            "mediana": None,
            "std": None,
            "min": None,
            "max": None,
            "p25": None,
            "p75": None,
            "p05": None,
            "p95": None,
            "cv": None,
        }
    media = float(np.mean(finitos))
    std = float(np.std(finitos, ddof=1)) if n_validos >= 2 else 0.0
    cv = float(std / abs(media)) if media != 0 else None
    return {
        "n": n,
        "n_validos": n_validos,
        "pct_validos": 100.0 * n_validos / n if n else 0.0,
        "media": media,
        "mediana": float(np.median(finitos)),
        "std": std,
        "min": float(np.min(finitos)),
        "max": float(np.max(finitos)),
        "p25": float(np.percentile(finitos, 25)),
        "p75": float(np.percentile(finitos, 75)),
        "p05": float(np.percentile(finitos, 5)),
        "p95": float(np.percentile(finitos, 95)),
        "cv": cv,
    }


def _outliers_iqr(valores: np.ndarray) -> dict[str, Any]:
    finitos = valores[np.isfinite(valores)]
    if finitos.size < 4:
        return {"metodo": "iqr", "estimable": False, "n": 0, "indices": []}
    q1 = float(np.percentile(finitos, 25))
    q3 = float(np.percentile(finitos, 75))
    iqr = q3 - q1
    inferior = q1 - 1.5 * iqr
    superior = q3 + 1.5 * iqr
    indices = [int(i) for i, v in enumerate(valores) if np.isfinite(v) and (v < inferior or v > superior)]
    return {
        "metodo": "iqr",
        "estimable": True,
        "n": len(indices),
        "inferior": inferior,
        "superior": superior,
        "indices": indices[:50],
        "nota": "Detección descriptiva. No implica artefacto clínico.",
    }


def _analisis_tiempo(filas: list[dict]) -> dict[str, Any]:
    marcas: list[datetime] = []
    for fila in filas:
        dt = fila.get("_timestamp_dt")
        if isinstance(dt, datetime):
            marcas.append(dt)
        elif fila.get("timestamp"):
            try:
                marcas.append(datetime.fromisoformat(str(fila["timestamp"])))
            except ValueError:
                continue
    advertencias = []
    if len(marcas) < 2:
        return {
            "resolucion_suficiente": False,
            "usar_indice_observacion": True,
            "n_timestamps_validos": len(marcas),
            "advertencias": [
                "Resolución temporal insuficiente. Los gráficos usan el índice de observación."
            ],
            "frecuencia_aparente_hz": None,
            "duracion_s": None,
            "duplicados": 0,
            "huecos": [],
        }
    ordenadas = sorted(marcas)
    deltas = np.diff(np.array([m.timestamp() for m in ordenadas], dtype=np.float64))
    deltas_pos = deltas[deltas > 0]
    duplicados = int(np.sum(deltas == 0))
    if duplicados:
        advertencias.append(f"Hay {duplicados} marcas de tiempo duplicadas.")
    mediana = float(np.median(deltas_pos)) if deltas_pos.size else None
    frecuencia = (1.0 / mediana) if mediana and mediana > 0 else None
    huecos = []
    if mediana and mediana > 0:
        umbral = mediana * 3
        for i, delta in enumerate(deltas):
            if delta > umbral:
                huecos.append({"despues_indice_ordenado": i, "delta_s": float(delta)})
        if huecos:
            advertencias.append(f"Se detectaron {len(huecos)} posibles intervalos sin datos.")
    # cambios espectrales
    return {
        "resolucion_suficiente": bool(frecuencia and 0.2 <= frecuencia <= 5.0),
        "usar_indice_observacion": not bool(frecuencia and frecuencia > 0),
        "n_timestamps_validos": len(marcas),
        "inicio": ordenadas[0].isoformat(),
        "fin": ordenadas[-1].isoformat(),
        "duracion_s": float((ordenadas[-1] - ordenadas[0]).total_seconds()),
        "delta_mediana_s": mediana,
        "frecuencia_aparente_hz": frecuencia,
        "duplicados": duplicados,
        "huecos": huecos[:20],
        "advertencias": advertencias,
        "nota": "No se asume que una fila equivale a un segundo ni a 512 Hz.",
    }


def analizar_registro(
    validacion: dict,
    *,
    subject_id: str,
    session_id: str,
    archivo: str,
    sha256: str,
    umbral_poor: float = UMBRAL_POOR_DEFECTO,
    frecuencia_muestreo_raw_hz: float | None = None,
    unidades_raw: str | None = None,
) -> dict:
    filas = validacion.get("filas") or []
    advertencias = list(validacion.get("advertencias") or [])
    advertencias.append(AVISO_NO_CLINICO)
    tiempo = _analisis_tiempo(filas)
    advertencias.extend(tiempo.get("advertencias") or [])

    poor = _serie(filas, "poorSignal")
    attention = _serie(filas, "attention")
    meditation = _serie(filas, "meditation")
    raw = _serie(filas, "rawValue")

    calidad = {
        "disponible": bool(np.isfinite(poor).any()),
        "umbral_deficiente": umbral_poor,
        "pct_poor_igual_cero": None,
        "pct_deficiente": None,
        "n_marcadas": 0,
        "evolucion": [],
        "estadisticas": _stats(poor),
        "nota": (
            "poorSignal=0 indica buen contacto en protocolos ThinkGear típicos, "
            "no garantiza ausencia de artefactos. Interpretación configurable."
        ),
    }
    if calidad["disponible"]:
        finitos = poor[np.isfinite(poor)]
        calidad["pct_poor_igual_cero"] = float(100.0 * np.mean(finitos == 0)) if finitos.size else None
        calidad["pct_deficiente"] = (
            float(100.0 * np.mean(finitos > umbral_poor)) if finitos.size else None
        )
        calidad["n_marcadas"] = int(np.sum(np.isfinite(poor) & (poor > umbral_poor)))
        calidad["evolucion"] = _serie_compacta(poor)

    indices = {
        "attention": {
            **_stats(attention),
            "evolucion": _serie_compacta(attention),
            "outliers": _outliers_iqr(attention),
            "nota": "Índice propietario. No interpreta TDAH ni atención clínica.",
        },
        "meditation": {
            **_stats(meditation),
            "evolucion": _serie_compacta(meditation),
            "outliers": _outliers_iqr(meditation),
            "nota": "Índice propietario. No es medida objetiva universal del estado emocional.",
        },
        "correlacion_exploratoria": None,
    }
    mask = np.isfinite(attention) & np.isfinite(meditation)
    if int(np.sum(mask)) >= 3:
        a = attention[mask]
        b = meditation[mask]
        if float(np.std(a)) > 0 and float(np.std(b)) > 0:
            corr = float(np.corrcoef(a, b)[0, 1])
            indices["correlacion_exploratoria"] = corr if math.isfinite(corr) else None
        else:
            indices["correlacion_exploratoria"] = None

    # ceros iniciales
    if filas:
        primeras = filas[: min(5, len(filas))]
        if all(
            (fila.get("attention") in (0, 0.0, None))
            and (fila.get("meditation") in (0, 0.0, None))
            for fila in primeras
        ):
            advertencias.append(
                "Las primeras filas tienen índices en cero; podrían ser inicialización del dispositivo. "
                "No se eliminan sin justificación verificable."
            )

    bandas = {}
    for nombre in COLUMNAS_BANDAS:
        serie = _serie(filas, nombre)
        bandas[nombre] = {
            **_stats(serie),
            "evolucion": _serie_compacta(serie),
            "outliers": _outliers_iqr(serie),
        }
    low_a = _serie(filas, "lowAlpha")
    high_a = _serie(filas, "highAlpha")
    low_b = _serie(filas, "lowBeta")
    high_b = _serie(filas, "highBeta")
    low_g = _serie(filas, "lowGamma")
    mid_g = _serie(filas, "midGamma")
    theta = _serie(filas, "theta")
    alpha_total = low_a + high_a
    beta_total = low_b + high_b
    gamma_total = low_g + mid_g
    ratio = np.full_like(theta, np.nan)
    mask_ratio = np.isfinite(theta) & np.isfinite(beta_total) & (beta_total != 0)
    ratio[mask_ratio] = theta[mask_ratio] / beta_total[mask_ratio]
    agregados = {
        "alpha_total": {**_stats(alpha_total), "nota": "Suma de indicadores lowAlpha+highAlpha del dispositivo."},
        "beta_total": {**_stats(beta_total), "nota": "Suma de indicadores lowBeta+highBeta del dispositivo."},
        "gamma_total": {**_stats(gamma_total), "nota": "Suma de indicadores lowGamma+midGamma del dispositivo."},
        "theta_beta_ratio": {
            **_stats(ratio),
            "etiqueta": AVISO_RATIO,
            "n_denominador_cero": int(np.sum(np.isfinite(beta_total) & (beta_total == 0))),
        },
    }
    advertencias.append(AVISO_BANDAS)

    raw_info = {
        "disponible": bool(np.isfinite(raw).any()),
        "estadisticas": _stats(raw),
        "evolucion_por_indice": _serie_compacta(raw),
        "aviso": AVISO_RAW,
        "welch_fft_ejecutado": False,
        "motivo_sin_espectral": (
            "No hay frecuencia de muestreo validada, continuidad confirmada y unidades declaradas."
        ),
    }
    espectral_raw = intentar_analisis_raw(
        raw,
        frecuencia_muestreo_hz=frecuencia_muestreo_raw_hz,
        unidades=unidades_raw,
        timestamps=[fila.get("timestamp") for fila in filas],
    )
    raw_info.update(espectral_raw)

    perfil = {
        "algoritmo_version": ALGORITMO_VERSION,
        "aviso": AVISO_NO_CLINICO,
        "subject_id": subject_id,
        "session_id": session_id,
        "archivo": archivo,
        "sha256": sha256,
        "n_registros": len(filas),
        "columnas_mapeadas": validacion.get("columnas_mapeadas"),
        "analisis_disponibles": validacion.get("analisis_disponibles"),
        "estado_validacion": validacion.get("estado"),
        "tiempo": tiempo,
        "calidad": calidad,
        "indices": indices,
        "bandas": bandas,
        "agregados": agregados,
        "raw": raw_info,
        "advertencias": _unicas(advertencias),
        "series_para_grafico": {
            "eje": "indice_observacion" if tiempo.get("usar_indice_observacion") else "tiempo",
            "attention": indices["attention"]["evolucion"],
            "meditation": indices["meditation"]["evolucion"],
            "poorSignal": calidad["evolucion"],
            "bandas": {nombre: bandas[nombre]["evolucion"] for nombre in COLUMNAS_BANDAS},
            "theta_beta_ratio": _serie_compacta(ratio),
        },
    }
    return perfil


def _serie_compacta(valores: np.ndarray, max_puntos: int = 400) -> list[float | None]:
    if valores.size == 0:
        return []
    paso = max(1, int(math.ceil(valores.size / max_puntos)))
    salida = []
    for valor in valores[::paso]:
        if valor is None or not np.isfinite(valor):
            salida.append(None)
        else:
            salida.append(round(float(valor), 6))
    return salida


def _unicas(items: list[str]) -> list[str]:
    vistos = set()
    salida = []
    for item in items:
        if item not in vistos:
            vistos.add(item)
            salida.append(item)
    return salida

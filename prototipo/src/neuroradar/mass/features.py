"""Matriz de características para análisis futuro. Sin clasificadores clínicos."""

from __future__ import annotations

from typing import Any

from neuroradar.mass.schema import ALGORITMO_VERSION, AVISO_NO_CLINICO, COLUMNAS_BANDAS


PROCEDENCIA = {
    "subject_id": "metadato_asignado",
    "session_id": "metadato_asignado",
    "mean_attention": "indice_propietario_dispositivo",
    "std_attention": "indice_propietario_dispositivo",
    "mean_meditation": "indice_propietario_dispositivo",
    "std_meditation": "indice_propietario_dispositivo",
    "mean_delta": "indicador_espectral_dispositivo",
    "mean_theta": "indicador_espectral_dispositivo",
    "mean_low_alpha": "indicador_espectral_dispositivo",
    "mean_high_alpha": "indicador_espectral_dispositivo",
    "mean_low_beta": "indicador_espectral_dispositivo",
    "mean_high_beta": "indicador_espectral_dispositivo",
    "mean_low_gamma": "indicador_espectral_dispositivo",
    "mean_mid_gamma": "indicador_espectral_dispositivo",
    "theta_beta_ratio": "agregacion_exploratoria_neuroradar",
    "signal_quality_percentage": "indicador_poorSignal_dispositivo",
}


def fila_caracteristicas(perfil: dict) -> dict[str, Any]:
    indices = perfil.get("indices") or {}
    bandas = perfil.get("bandas") or {}
    agregados = perfil.get("agregados") or {}
    calidad = perfil.get("calidad") or {}
    mapa_bandas = {
        "delta": "mean_delta",
        "theta": "mean_theta",
        "lowAlpha": "mean_low_alpha",
        "highAlpha": "mean_high_alpha",
        "lowBeta": "mean_low_beta",
        "highBeta": "mean_high_beta",
        "lowGamma": "mean_low_gamma",
        "midGamma": "mean_mid_gamma",
    }
    fila = {
        "subject_id": perfil.get("subject_id"),
        "session_id": perfil.get("session_id"),
        "mean_attention": (indices.get("attention") or {}).get("media"),
        "std_attention": (indices.get("attention") or {}).get("std"),
        "mean_meditation": (indices.get("meditation") or {}).get("media"),
        "std_meditation": (indices.get("meditation") or {}).get("std"),
        "theta_beta_ratio": (agregados.get("theta_beta_ratio") or {}).get("media"),
        "signal_quality_percentage": calidad.get("pct_poor_igual_cero"),
        "missing_flags": {},
    }
    for origen, destino in mapa_bandas.items():
        valor = (bandas.get(origen) or {}).get("media")
        fila[destino] = valor
        if valor is None:
            fila["missing_flags"][destino] = "ausente"
    for clave in (
        "mean_attention",
        "std_attention",
        "mean_meditation",
        "std_meditation",
        "theta_beta_ratio",
        "signal_quality_percentage",
    ):
        if fila.get(clave) is None:
            fila["missing_flags"][clave] = "ausente"
    return fila


def matriz_caracteristicas(perfiles: list[dict], *, normalizar: bool = False) -> dict:
    filas = [fila_caracteristicas(perfil) for perfil in perfiles]
    numericas = [
        "mean_attention",
        "std_attention",
        "mean_meditation",
        "std_meditation",
        *[
            {
                "delta": "mean_delta",
                "theta": "mean_theta",
                "lowAlpha": "mean_low_alpha",
                "highAlpha": "mean_high_alpha",
                "lowBeta": "mean_low_beta",
                "highBeta": "mean_high_beta",
                "lowGamma": "mean_low_gamma",
                "midGamma": "mean_mid_gamma",
            }[b]
            for b in COLUMNAS_BANDAS
        ],
        "theta_beta_ratio",
        "signal_quality_percentage",
    ]
    if normalizar and filas:
        for clave in numericas:
            valores = [fila.get(clave) for fila in filas if isinstance(fila.get(clave), (int, float))]
            if len(valores) < 2:
                continue
            media = sum(valores) / len(valores)
            var = sum((v - media) ** 2 for v in valores) / (len(valores) - 1)
            std = var**0.5
            if std == 0:
                continue
            for fila in filas:
                if isinstance(fila.get(clave), (int, float)):
                    fila[clave] = (fila[clave] - media) / std
                    fila.setdefault("normalizado", True)
    return {
        "algoritmo_version": ALGORITMO_VERSION,
        "aviso": AVISO_NO_CLINICO,
        "procedencia": PROCEDENCIA,
        "normalizado": bool(normalizar),
        "tratamiento_faltantes": "Los ausentes quedan como null y se listan en missing_flags. No se imputan.",
        "filas": filas,
        "n": len(filas),
        "nota_ia": (
            "Matriz preparada para investigación futura. "
            "Esta versión no entrena clasificadores de TEA, TDA ni TDAH."
        ),
    }

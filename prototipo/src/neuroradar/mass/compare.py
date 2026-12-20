"""Comparación exploratoria entre sujetos/sesiones."""

from __future__ import annotations

from neuroradar.mass.features import matriz_caracteristicas
from neuroradar.mass.schema import ALGORITMO_VERSION, AVISO_NO_CLINICO


def comparar_registros(perfiles: list[dict]) -> dict:
    advertencias = [
        AVISO_NO_CLINICO,
        (
            "Comparación exploratoria. Verifique compatibilidad de protocolo, dispositivo, "
            "unidades y condiciones experimentales antes de interpretar diferencias."
        ),
    ]
    if len(perfiles) < 2:
        advertencias.append("Se necesitan al menos dos registros para comparar.")
    protocolos = {
        tuple(sorted((perfil.get("columnas_mapeadas") or {}).keys())) for perfil in perfiles
    }
    if len(protocolos) > 1:
        advertencias.append(
            "Los registros no comparten exactamente el mismo conjunto de columnas mapeadas."
        )
    matriz = matriz_caracteristicas(perfiles)
    # resúmenes por métrica
    metricas = [
        "mean_attention",
        "mean_meditation",
        "signal_quality_percentage",
        "mean_theta",
        "mean_low_beta",
        "mean_high_beta",
        "theta_beta_ratio",
    ]
    resumen = {}
    for metrica in metricas:
        valores = []
        for fila in matriz["filas"]:
            valor = fila.get(metrica)
            if isinstance(valor, (int, float)):
                valores.append(
                    {
                        "subject_id": fila.get("subject_id"),
                        "session_id": fila.get("session_id"),
                        "valor": valor,
                    }
                )
        resumen[metrica] = valores
    # boxplot data
    boxplots = {}
    for metrica, items in resumen.items():
        boxplots[metrica] = [item["valor"] for item in items]
    # heatmap simple: filas sujeto-sesión, columnas métricas
    heatmap = {
        "filas": [f"{f['subject_id']}/{f['session_id']}" for f in matriz["filas"]],
        "columnas": metricas,
        "valores": [[f.get(m) for m in metricas] for f in matriz["filas"]],
    }
    return {
        "algoritmo_version": ALGORITMO_VERSION,
        "aviso": AVISO_NO_CLINICO,
        "advertencias": advertencias,
        "n": len(perfiles),
        "matriz": [
            {k: v for k, v in fila.items() if k != "missing_flags"} | {"missing_flags": fila.get("missing_flags")}
            for fila in matriz["filas"]
        ],
        "barras": resumen,
        "boxplots": boxplots,
        "heatmap": heatmap,
        "procedencia": matriz.get("procedencia"),
        "sin_mapas_topograficos": True,
        "motivo_sin_topografia": (
            "No hay información multicanal ni posiciones de electrodos para mapas cerebrales."
        ),
    }

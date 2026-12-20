"""Figuras con ejes y unidades. No son mapas anatómicos."""

from __future__ import annotations

import io

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

from neuroradar.schemas.models import RegistroEEG


def serie_grafico(registro: RegistroEEG, procesado: dict, segundos: float = 4.0, max_puntos: int = 800) -> dict:
    if procesado["datos"].size == 0 or not procesado["nombres"]:
        return {
            "unidad_visualizacion": "uV",
            "nota": "No hay canales utilizables para dibujar la señal.",
            "canales": [],
        }
    n = min(registro.n_muestras, int(registro.fs * segundos))
    paso = max(1, int(np.ceil(n / max_puntos)))
    tiempos = (np.arange(0, n, paso) / registro.fs).tolist()
    canales = []
    for local, indice in enumerate(procesado["indices_fuente"][:3]):
        cruda = registro.datos_v[indice, :n:paso] / 1e-6
        procesada = procesado["datos"][local, :n:paso] / 1e-6
        canales.append(
            {
                "nombre": registro.meta.nombres_canales[indice],
                "t_s": [round(valor, 4) for valor in tiempos],
                "cruda_uV": _lista(cruda),
                "procesada_uV": _lista(procesada),
            }
        )
    return {
        "unidad_visualizacion": "uV",
        "unidad_interna": "V",
        "nota": "Primeros segundos, diezmados para la vista. El cálculo interno usa voltios.",
        "canales": canales,
    }


def figura_png(registro: RegistroEEG, procesado: dict) -> str:
    import base64

    figura, ejes = plt.subplots(2, 1, figsize=(8, 4.2), sharex=True)
    if procesado["datos"].size == 0 or not procesado["indices_fuente"]:
        ejes[0].text(0.5, 0.5, "Sin canal utilizable", ha="center")
        ejes[1].text(0.5, 0.5, "Sin señal procesada", ha="center")
    else:
        indice = procesado["indices_fuente"][0]
        n = min(registro.n_muestras, int(registro.fs * 4))
        t = np.arange(n) / registro.fs
        nombre = registro.meta.nombres_canales[indice]
        cruda = np.asarray(registro.datos_v[indice, :n] / 1e-6, dtype=np.float64)
        procesada = np.asarray(procesado["datos"][0, :n] / 1e-6, dtype=np.float64)
        cruda = np.where(np.isfinite(cruda), cruda, np.nan)
        procesada = np.where(np.isfinite(procesada), procesada, np.nan)
        ejes[0].plot(t, cruda, color="#1f4e79", lw=0.8)
        if np.isfinite(procesada).any():
            ejes[1].plot(t, procesada, color="#0b6e4f", lw=0.8)
        else:
            ejes[1].text(
                0.5,
                0.5,
                "Señal procesada ausente. Un valor ausente no se dibuja como cero.",
                transform=ejes[1].transAxes,
                ha="center",
                va="center",
            )
        limites = limites_compartidos(cruda, procesada)
        if limites is not None:
            for eje in ejes:
                eje.set_ylim(*limites)
        ejes[0].set_ylabel("µV")
        ejes[0].set_title(f"Señal cruda, canal {nombre}. Escala µV compartida.")
        ejes[1].set_ylabel("µV")
        ejes[1].set_xlabel("Tiempo (s)")
        ejes[1].set_title("Señal procesada. Misma escala. Los huecos no se unen.")
    figura.tight_layout()
    buffer = io.BytesIO()
    figura.savefig(buffer, format="png", dpi=100)
    plt.close(figura)
    return base64.b64encode(buffer.getvalue()).decode("ascii")


def limites_compartidos(*series: np.ndarray) -> tuple[float, float] | None:
    finitos = [np.asarray(serie, dtype=np.float64) for serie in series]
    finitos = [serie[np.isfinite(serie)] for serie in finitos]
    finitos = [serie for serie in finitos if serie.size]
    if not finitos:
        return None
    unidos = np.concatenate(finitos)
    ymin = float(np.min(unidos))
    ymax = float(np.max(unidos))
    if ymin == ymax:
        ymin -= 1.0
        ymax += 1.0
    margen = (ymax - ymin) * 0.05
    return ymin - margen, ymax + margen


def _lista(valores: np.ndarray) -> list[float | None]:
    salida = []
    for valor in np.asarray(valores).tolist():
        if valor is None or not np.isfinite(valor):
            salida.append(None)
        else:
            salida.append(round(float(valor), 4))
    return salida

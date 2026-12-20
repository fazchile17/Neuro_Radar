"""Duración real, series de las ocho bandas y patrones exploratorios.

Los indicadores son métricas precalculadas del dispositivo.
No se diagnostica ni se afirma sincronización neuronal.
"""

from __future__ import annotations

import csv
import json
import math
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np

from neuroradar.mass.schema import (
    ALGORITMO_VERSION,
    AVISO_BANDAS,
    AVISO_NO_CLINICO,
    COLUMNAS_BANDAS,
    UMBRAL_POOR_DEFECTO,
)

TEMPORAL_VERSION = "temporal-dotplot-1.0.0"

COLORES_BANDA = {
    "delta": "#6b7280",
    "theta": "#eab308",
    "lowAlpha": "#14b8a6",
    "highAlpha": "#16a34a",
    "lowBeta": "#2563eb",
    "highBeta": "#7c3aed",
    "lowGamma": "#ec4899",
    "midGamma": "#dc2626",
}

METRICAS_EXTRA = ("attention", "meditation", "poorSignal", "blinkStrength")

PARAMETROS_DEFECTO = {
    "k_mad": 3.0,
    "ventana_movil": 5,
    "min_muestras_estabilidad": 5,
    "umbral_estabilidad_mad": 0.35,
    "ventanas_s": [10, 30, 60],
    "umbral_poor": UMBRAL_POOR_DEFECTO,
    "max_puntos_visuales": 800,
}


def _dt(fila: dict) -> datetime | None:
    marca = fila.get("_timestamp_dt")
    if isinstance(marca, datetime):
        return marca
    texto = fila.get("timestamp")
    if not texto:
        return None
    try:
        return datetime.fromisoformat(str(texto))
    except ValueError:
        return None


def calcular_duracion(filas: list[dict]) -> dict[str, Any]:
    """Duración a partir de timestamps reales. No usa el número de filas como segundos."""

    marcas: list[datetime | None] = [_dt(fila) for fila in filas]
    validos = [(i, marca) for i, marca in enumerate(marcas) if marca is not None]
    duplicados = 0
    for previo, actual in zip(marcas, marcas[1:]):
        if previo is not None and actual is not None and previo == actual:
            duplicados += 1
    base = {
        "duracion_conocida": False,
        "inicio": None,
        "fin": None,
        "duracion_s": None,
        "duracion_minutos": None,
        "duracion_texto": "desconocida",
        "n_registros": len(filas),
        "n_timestamps_validos": len(validos),
        "intervalo_mediano_s": None,
        "timestamps_duplicados": duplicados,
        "intervalos_sin_datos": [],
        "duracion_valida_s": None,
        "nota": "La duración no se infiere del número de filas. Una fila no equivale a un segundo.",
    }
    if len(validos) < 2:
        base["advertencia"] = "Timestamps inválidos o resolución insuficiente. La duración queda desconocida."
        return base
    inicio_i, inicio = min(validos, key=lambda item: item[1])
    fin_i, fin = max(validos, key=lambda item: item[1])
    total = (fin - inicio).total_seconds()
    if total < 0:
        base["advertencia"] = "Los timestamps no permiten una duración positiva."
        return base
    deltas = []
    for (i0, t0), (i1, t1) in zip(validos, validos[1:]):
        delta = (t1 - t0).total_seconds()
        if delta > 0:
            deltas.append({"desde_indice": i0, "hasta_indice": i1, "delta_s": delta})
    positivos = np.asarray([item["delta_s"] for item in deltas], dtype=np.float64)
    mediana = float(np.median(positivos)) if positivos.size else None
    huecos = []
    if mediana and mediana > 0:
        for item in deltas:
            if item["delta_s"] > mediana * 3:
                huecos.append(item)
    valida = float(sum(item["delta_s"] for item in deltas if item not in huecos)) if deltas else 0.0
    minutos = int(total // 60)
    segundos = int(round(total - minutos * 60))
    if segundos == 60:
        minutos += 1
        segundos = 0
    base.update(
        {
            "duracion_conocida": True,
            "inicio": inicio.isoformat(),
            "fin": fin.isoformat(),
            "indice_inicio": inicio_i,
            "indice_fin": fin_i,
            "duracion_s": float(total),
            "duracion_minutos": float(total) / 60.0,
            "duracion_texto": f"{minutos} minutos y {segundos} segundos",
            "intervalo_mediano_s": mediana,
            "intervalos_sin_datos": huecos[:50],
            "duracion_valida_s": valida,
            "advertencia": None,
        }
    )
    return base


def series_completas(filas: list[dict], duracion: dict) -> list[dict]:
    """Una fila por lectura, con las ocho bandas. Conserva el orden y el índice de muestra."""

    inicio = None
    if duracion.get("inicio"):
        inicio = datetime.fromisoformat(duracion["inicio"])
    puntos = []
    for indice, fila in enumerate(filas):
        marca = _dt(fila)
        transcurrido = None
        if inicio is not None and marca is not None:
            transcurrido = (marca - inicio).total_seconds()
        punto = {
            "indice": indice,
            "timestamp": marca.isoformat() if marca else None,
            "t_s": transcurrido,
            "poorSignal": _num(fila.get("poorSignal")),
            "attention": _num(fila.get("attention")),
            "meditation": _num(fila.get("meditation")),
            "blinkStrength": _num(fila.get("blinkStrength")),
            "rawValue": _num(fila.get("rawValue")),
        }
        for banda in COLUMNAS_BANDAS:
            punto[banda] = _num(fila.get(banda))
        puntos.append(punto)
    return puntos


def reducir_visual(puntos: list[dict], columnas: list[str], max_puntos: int = 800) -> list[dict]:
    """Reduce sólo la vista. Conserva el primer punto, el último y extremos de cada cubo."""

    if len(puntos) <= max_puntos:
        return puntos
    cubos = max(1, max_puntos // 3)
    tam = math.ceil(len(puntos) / cubos)
    salida = []
    vistos = set()
    for inicio in range(0, len(puntos), tam):
        bloque = puntos[inicio : inicio + tam]
        candidatos = [bloque[0], bloque[-1]]
        for columna in columnas:
            finitos = [(i, p) for i, p in enumerate(bloque) if isinstance(p.get(columna), (int, float))]
            if not finitos:
                continue
            candidatos.append(min(finitos, key=lambda item: item[1][columna])[1])
            candidatos.append(max(finitos, key=lambda item: item[1][columna])[1])
        for punto in candidatos:
            if punto["indice"] not in vistos:
                vistos.add(punto["indice"])
                salida.append(punto)
    return sorted(salida, key=lambda item: item["indice"])


def analizar_temporal(
    filas: list[dict],
    *,
    subject_id: str,
    session_id: str,
    archivo: str,
    sha256: str,
    parametros: dict | None = None,
) -> dict:
    cfg = {**PARAMETROS_DEFECTO, **(parametros or {})}
    duracion = calcular_duracion(filas)
    puntos = series_completas(filas, duracion)
    advertencias = [
        AVISO_NO_CLINICO,
        AVISO_BANDAS,
        "Las unidades físicas de las subbandas son desconocidas. No se convierten a µV².",
        "No se calcula conectividad cerebral a partir de estas ocho columnas.",
        duracion["nota"],
    ]
    if duracion.get("advertencia"):
        advertencias.append(duracion["advertencia"])
    if duracion["timestamps_duplicados"]:
        advertencias.append(
            "Hay timestamps repetidos. Se conserva el orden y se distinguen por índice de muestra."
        )
    iniciales = _inicializacion(puntos)
    if iniciales:
        advertencias.append(iniciales)

    estadisticas = {banda: _resumen_banda(puntos, banda) for banda in COLUMNAS_BANDAS}
    for extra in METRICAS_EXTRA:
        estadisticas[extra] = _resumen_banda(puntos, extra)
    patrones = []
    if duracion["duracion_conocida"]:
        for banda in COLUMNAS_BANDAS:
            patrones.extend(_patrones_banda(puntos, banda, cfg))
        patrones.extend(_covariacion(puntos, cfg))
        ventanas = _ventanas(puntos, duracion, cfg)
    else:
        ventanas = {
            "disponible": False,
            "motivo": "No hay información temporal válida para ventanas.",
        }
        advertencias.append(ventanas["motivo"])
    patrones.sort(key=lambda item: (item.get("t_s") is None, item.get("t_s") or 0, item["banda"]))
    correlaciones = _correlaciones(puntos)
    return {
        "algoritmo_version": ALGORITMO_VERSION,
        "temporal_version": TEMPORAL_VERSION,
        "aviso": AVISO_NO_CLINICO,
        "subject_id": subject_id,
        "session_id": session_id,
        "archivo": archivo,
        "sha256": sha256,
        "parametros": cfg,
        "fecha_procesamiento": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        "duracion": duracion,
        "estadisticas": estadisticas,
        "patrones": patrones,
        "ventanas": ventanas,
        "correlaciones_exploratorias": correlaciones,
        "advertencias": advertencias,
        "n_puntos": len(puntos),
        "puntos": puntos,
        "colores": COLORES_BANDA,
        "sin_diagnostico": True,
    }


def exportar_temporal(analisis: dict, destino_sesion: Path) -> dict:
    carpeta = destino_sesion / "analisis_temporal"
    individuales = carpeta / "graficos_individuales"
    carpeta.mkdir(parents=True, exist_ok=True)
    individuales.mkdir(parents=True, exist_ok=True)
    duracion = {k: v for k, v in analisis["duracion"].items()}
    (carpeta / "duracion.json").write_text(json.dumps(duracion, ensure_ascii=False, indent=2), encoding="utf-8")
    puntos = analisis["puntos"]
    columnas = ["indice", "timestamp", "t_s", *COLUMNAS_BANDAS, *METRICAS_EXTRA, "rawValue"]
    with (carpeta / "series_temporales.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=columnas, extrasaction="ignore")
        writer.writeheader()
        for punto in puntos:
            writer.writerow(punto)
    with (carpeta / "patrones_detectados.csv").open("w", encoding="utf-8", newline="") as handle:
        campos = [
            "tiempo",
            "t_s",
            "banda",
            "patron",
            "intensidad",
            "calidad",
            "valor",
            "metodo",
            "explicacion",
        ]
        writer = csv.DictWriter(handle, fieldnames=campos, extrasaction="ignore")
        writer.writeheader()
        for patron in analisis["patrones"]:
            writer.writerow(patron)
    _excel_bandas(analisis, carpeta / "estadisticas_por_banda.xlsx")
    _png_conjunto(analisis, carpeta / "grafico_dotplot.png")
    for banda in COLUMNAS_BANDAS:
        if analisis["estadisticas"][banda]["n_validos"]:
            _png_banda(analisis, banda, individuales / f"{banda}.png")
    meta = {
        "algoritmo_version": analisis["algoritmo_version"],
        "temporal_version": analisis["temporal_version"],
        "parametros": analisis["parametros"],
        "fecha_procesamiento": analisis["fecha_procesamiento"],
        "advertencias": analisis["advertencias"],
        "subject_id": analisis["subject_id"],
        "session_id": analisis["session_id"],
        "archivo": analisis["archivo"],
        "sha256": analisis["sha256"],
    }
    (carpeta / "metadatos.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    return {
        "carpeta": "analisis_temporal",
        "duracion": "analisis_temporal/duracion.json",
        "series": "analisis_temporal/series_temporales.csv",
        "patrones": "analisis_temporal/patrones_detectados.csv",
        "excel": "analisis_temporal/estadisticas_por_banda.xlsx",
        "dotplot": "analisis_temporal/grafico_dotplot.png",
    }


def vista_para_cliente(analisis: dict, *, max_puntos: int = 800) -> dict:
    columnas = list(COLUMNAS_BANDAS) + list(METRICAS_EXTRA)
    copia = {k: v for k, v in analisis.items() if k != "puntos"}
    copia["puntos_visuales"] = reducir_visual(analisis["puntos"], columnas, max_puntos)
    copia["n_puntos_visuales"] = len(copia["puntos_visuales"])
    copia["n_puntos_calculo"] = len(analisis["puntos"])
    copia["nota_visual"] = (
        "Los puntos mostrados son lecturas reales. Si el registro es largo, la vista conserva extremos; "
        "las estadísticas usan todos los valores válidos."
    )
    return copia


def _num(valor: Any) -> float | None:
    if valor is None or isinstance(valor, bool):
        return None
    try:
        numero = float(valor)
    except (TypeError, ValueError):
        return None
    return numero if math.isfinite(numero) else None


def _valores(puntos: list[dict], columna: str) -> np.ndarray:
    return np.asarray(
        [punto[columna] if isinstance(punto.get(columna), (int, float)) else np.nan for punto in puntos],
        dtype=np.float64,
    )


def _resumen_banda(puntos: list[dict], columna: str) -> dict:
    valores = _valores(puntos, columna)
    finitos = valores[np.isfinite(valores)]
    if finitos.size == 0:
        return {"n_validos": 0, "media": None, "mediana": None, "std": None, "min": None, "max": None}
    return {
        "n_validos": int(finitos.size),
        "media": float(np.mean(finitos)),
        "mediana": float(np.median(finitos)),
        "std": float(np.std(finitos, ddof=1)) if finitos.size >= 2 else 0.0,
        "min": float(np.min(finitos)),
        "max": float(np.max(finitos)),
        "p05": float(np.percentile(finitos, 5)),
        "p95": float(np.percentile(finitos, 95)),
    }


def _mad(valores: np.ndarray) -> tuple[float, float]:
    mediana = float(np.median(valores))
    mad = float(np.median(np.abs(valores - mediana)))
    return mediana, mad


def _calidad(punto: dict, umbral: float) -> str:
    poor = punto.get("poorSignal")
    if poor is None:
        return "Sin indicador"
    return "Aceptable" if poor <= umbral else "Revisar"


def _tiempo_texto(t_s: float | None) -> str:
    if t_s is None:
        return "desconocido"
    total = max(0, int(round(t_s)))
    return f"{total // 3600:02d}:{(total % 3600) // 60:02d}:{total % 60:02d}"


def _patrones_banda(puntos: list[dict], banda: str, cfg: dict) -> list[dict]:
    valores = _valores(puntos, banda)
    finitos = valores[np.isfinite(valores)]
    if finitos.size < 5:
        return []
    mediana, mad = _mad(finitos)
    q1, q3 = float(np.percentile(finitos, 25)), float(np.percentile(finitos, 75))
    iqr = q3 - q1
    escala = 1.4826 * mad if mad > 0 else (iqr / 1.349 if iqr > 0 else 1.0)
    alto = mediana + cfg["k_mad"] * escala
    bajo = mediana - cfg["k_mad"] * escala
    patrones = []
    for punto, valor in zip(puntos, valores):
        if not np.isfinite(valor):
            continue
        if valor >= alto:
            tipo = "Pico" if valor >= mediana + (cfg["k_mad"] + 1) * escala else "Incremento"
            patrones.append(_patron(punto, banda, tipo, valor, mediana, escala, cfg, "superior"))
        elif valor <= bajo:
            patrones.append(_patron(punto, banda, "Descenso", valor, mediana, escala, cfg, "inferior"))
    patrones.extend(_estabilidad(puntos, valores, banda, mediana, mad, cfg))
    patrones.extend(_tendencia(puntos, valores, banda, cfg))
    return patrones


def _patron(punto, banda, tipo, valor, mediana, escala, cfg, lado) -> dict:
    magnitud = abs(valor - mediana) / escala if escala else None
    intensidad = "Alto" if magnitud and magnitud >= cfg["k_mad"] + 1 else "Moderado"
    return {
        "tiempo": _tiempo_texto(punto.get("t_s")),
        "t_s": punto.get("t_s"),
        "indice": punto["indice"],
        "timestamp": punto.get("timestamp"),
        "banda": banda,
        "patron": tipo,
        "intensidad": intensidad,
        "calidad": _calidad(punto, cfg["umbral_poor"]),
        "valor": valor,
        "linea_base": mediana,
        "magnitud": magnitud,
        "metodo": f"mediana ± {cfg['k_mad']} × MAD robusta (1.4826·MAD)",
        "explicacion": (
            f"{tipo} descriptivo de {banda}: valor {valor:.4g} frente a mediana {mediana:.4g}. "
            "No indica crisis, anomalía neurológica ni síntoma de TEA/TDAH."
        ),
        "lado": lado,
    }


def _estabilidad(puntos, valores, banda, mediana, mad, cfg) -> list[dict]:
    n = int(cfg["min_muestras_estabilidad"])
    if len(valores) < n:
        return []
    if mad <= 0:
        punto = puntos[0]
        return [
            {
                "tiempo": _tiempo_texto(punto.get("t_s")),
                "t_s": punto.get("t_s"),
                "indice": punto["indice"],
                "timestamp": punto.get("timestamp"),
                "banda": banda,
                "patron": "Estabilidad",
                "intensidad": "Baja variabilidad",
                "calidad": _calidad(punto, cfg["umbral_poor"]),
                "valor": mediana,
                "linea_base": mediana,
                "magnitud": 0,
                "desde_indice": 0,
                "hasta_indice": len(puntos) - 1,
                "metodo": "MAD igual a cero: la banda no varía en las lecturas válidas",
                "explicacion": "Período de estabilidad estadística. No describe un estado clínico.",
            }
        ]
    salida = []
    i = 0
    while i <= len(valores) - n:
        ventana = valores[i : i + n]
        if not np.isfinite(ventana).all():
            i += 1
            continue
        if float(np.median(np.abs(ventana - mediana))) <= cfg["umbral_estabilidad_mad"] * mad:
            fin = i + n
            while fin < len(valores) and np.isfinite(valores[fin]) and abs(valores[fin] - mediana) <= cfg["umbral_estabilidad_mad"] * max(mad, 1e-12):
                fin += 1
            punto = puntos[i]
            salida.append(
                {
                    "tiempo": _tiempo_texto(punto.get("t_s")),
                    "t_s": punto.get("t_s"),
                    "indice": punto["indice"],
                    "timestamp": punto.get("timestamp"),
                    "banda": banda,
                    "patron": "Estabilidad",
                    "intensidad": "Baja variabilidad",
                    "calidad": _calidad(punto, cfg["umbral_poor"]),
                    "valor": float(np.median(valores[i:fin])),
                    "linea_base": mediana,
                    "magnitud": None,
                    "desde_indice": i,
                    "hasta_indice": fin - 1,
                    "metodo": "MAD local respecto de la mediana global por debajo del umbral configurado",
                    "explicacion": (
                        f"Intervalo de baja variabilidad en {banda} entre índices {i} y {fin - 1}. "
                        "Es una descripción estadística, no un estado clínico."
                    ),
                }
            )
            i = fin
        else:
            i += 1
    return salida


def _tendencia(puntos, valores, banda, cfg) -> list[dict]:
    ventana = int(cfg["ventana_movil"])
    if len(valores) < ventana * 2:
        return []
    suavizado = []
    for i in range(len(valores)):
        bloque = valores[max(0, i - ventana + 1) : i + 1]
        finitos = bloque[np.isfinite(bloque)]
        suavizado.append(float(np.mean(finitos)) if finitos.size else np.nan)
    salida = []
    signo = 0
    inicio = None
    for i in range(1, len(suavizado)):
        if not np.isfinite(suavizado[i]) or not np.isfinite(suavizado[i - 1]):
            continue
        actual = 1 if suavizado[i] > suavizado[i - 1] else (-1 if suavizado[i] < suavizado[i - 1] else 0)
        if actual == 0:
            continue
        if actual == signo:
            continue
        if signo != 0 and inicio is not None and i - inicio >= ventana:
            punto = puntos[inicio]
            salida.append(
                {
                    "tiempo": _tiempo_texto(punto.get("t_s")),
                    "t_s": punto.get("t_s"),
                    "indice": punto["indice"],
                    "timestamp": punto.get("timestamp"),
                    "banda": banda,
                    "patron": "Aumento sostenido" if signo > 0 else "Disminución sostenida",
                    "intensidad": "Tendencia",
                    "calidad": _calidad(punto, cfg["umbral_poor"]),
                    "valor": suavizado[inicio],
                    "linea_base": None,
                    "magnitud": None,
                    "desde_indice": inicio,
                    "hasta_indice": i,
                    "metodo": f"cambio de pendiente de media móvil de {ventana} observaciones",
                    "explicacion": (
                        "La curva suavizada es una ayuda visual y no una medición adicional del dispositivo."
                    ),
                }
            )
        signo = actual
        inicio = i
    return salida


def _covariacion(puntos, cfg) -> list[dict]:
    series = {banda: _valores(puntos, banda) for banda in COLUMNAS_BANDAS}
    limites = {}
    for banda, valores in series.items():
        finitos = valores[np.isfinite(valores)]
        if finitos.size < 5:
            continue
        mediana, mad = _mad(finitos)
        escala = 1.4826 * mad if mad > 0 else float(np.std(finitos) or 1.0)
        limites[banda] = (mediana + cfg["k_mad"] * escala, mediana - cfg["k_mad"] * escala)
    salida = []
    for i, punto in enumerate(puntos):
        altas = [banda for banda, (alto, _) in limites.items() if np.isfinite(series[banda][i]) and series[banda][i] >= alto]
        bajas = [banda for banda, (_, bajo) in limites.items() if np.isfinite(series[banda][i]) and series[banda][i] <= bajo]
        if len(altas) >= 2:
            salida.append(_co(punto, altas, "Co-variación al alza", cfg))
        if len(bajas) >= 2:
            salida.append(_co(punto, bajas, "Co-variación a la baja", cfg))
    return salida


def _co(punto, bandas, tipo, cfg) -> dict:
    return {
        "tiempo": _tiempo_texto(punto.get("t_s")),
        "t_s": punto.get("t_s"),
        "indice": punto["indice"],
        "timestamp": punto.get("timestamp"),
        "banda": "+".join(bandas),
        "patron": tipo,
        "intensidad": "Concurrente",
        "calidad": _calidad(punto, cfg["umbral_poor"]),
        "valor": None,
        "linea_base": None,
        "magnitud": len(bandas),
        "metodo": "coincidencia temporal de umbrales MAD por banda",
        "explicacion": (
            "Co-variación estadística de indicadores del dispositivo. "
            "No demuestra sincronización neuronal."
        ),
    }


def _ventanas(puntos, duracion, cfg) -> dict:
    mediana = duracion.get("intervalo_mediano_s")
    if not mediana or mediana <= 0:
        return {"disponible": False, "motivo": "Intervalo mediano no calculable."}
    resultado = {}
    for segundos in cfg["ventanas_s"]:
        if segundos < mediana * 2:
            resultado[str(segundos)] = {
                "disponible": False,
                "motivo": "La ventana es más corta que la resolución temporal observada.",
            }
            continue
        grupos: dict[int, list[dict]] = {}
        for punto in puntos:
            if punto.get("t_s") is None:
                continue
            grupos.setdefault(int(punto["t_s"] // segundos), []).append(punto)
        resumen = []
        for clave in sorted(grupos):
            bloque = grupos[clave]
            item = {"ventana": clave, "t_inicio_s": clave * segundos, "n": len(bloque)}
            for banda in COLUMNAS_BANDAS:
                vals = [p[banda] for p in bloque if isinstance(p.get(banda), (int, float))]
                item[banda] = float(np.median(vals)) if vals else None
            resumen.append(item)
        resultado[str(segundos)] = {"disponible": True, "ventanas": resumen}
    return {"disponible": True, "por_duracion_s": resultado}


def _correlaciones(puntos) -> dict:
    pares = [("attention", "meditation"), ("attention", "theta"), ("meditation", "highAlpha")]
    salida = {}
    for a, b in pares:
        xa = _valores(puntos, a)
        xb = _valores(puntos, b)
        mask = np.isfinite(xa) & np.isfinite(xb)
        if int(np.sum(mask)) < 5 or float(np.std(xa[mask])) == 0 or float(np.std(xb[mask])) == 0:
            salida[f"{a}__{b}"] = {"estimable": False, "motivo": "Datos insuficientes o sin variación."}
            continue
        corr = float(np.corrcoef(xa[mask], xb[mask])[0, 1])
        salida[f"{a}__{b}"] = {
            "estimable": bool(math.isfinite(corr)),
            "r": corr if math.isfinite(corr) else None,
            "n": int(np.sum(mask)),
            "nota": "Correlación exploratoria. No implica causalidad ni medida clínica.",
        }
    return salida


def _inicializacion(puntos: list[dict]) -> str | None:
    if not puntos:
        return None
    primeras = puntos[: min(3, len(puntos))]
    if all((p.get("delta") in (0, 0.0, None) and p.get("attention") in (0, 0.0, None)) for p in primeras):
        return (
            "Las primeras lecturas contienen ceros. Podrían ser inicialización del dispositivo. "
            "No se eliminan."
        )
    return None


def _excel_bandas(analisis: dict, ruta: Path) -> None:
    from openpyxl import Workbook

    wb = Workbook()
    hoja = wb.active
    hoja.title = "Bandas"
    hoja.append(["banda", "n", "media", "mediana", "std", "min", "max"])
    for banda in COLUMNAS_BANDAS:
        est = analisis["estadisticas"][banda]
        hoja.append([banda, est["n_validos"], est["media"], est["mediana"], est["std"], est["min"], est["max"]])
    meta = wb.create_sheet("Metadatos")
    meta.append(["temporal_version", analisis["temporal_version"]])
    meta.append(["aviso", analisis["aviso"]])
    meta.append(["duracion", analisis["duracion"].get("duracion_texto")])
    wb.save(ruta)


def _png_conjunto(analisis: dict, ruta: Path) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    figura, eje = plt.subplots(figsize=(9, 4.2))
    for banda, color in COLORES_BANDA.items():
        xs, ys = _xy(analisis["puntos"], banda)
        if xs:
            eje.scatter(xs, ys, s=12, color=color, label=banda)
    eje.set_xlabel("Tiempo transcurrido (s)" if analisis["duracion"]["duracion_conocida"] else "Índice de muestra")
    eje.set_ylabel("Indicador del dispositivo")
    eje.set_title("Dot plot exploratorio. No es un diagnóstico.")
    if eje.collections:
        eje.legend(fontsize=7, ncol=4)
    figura.tight_layout()
    figura.savefig(ruta, dpi=110)
    plt.close(figura)


def _png_banda(analisis: dict, banda: str, ruta: Path) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    xs, ys = _xy(analisis["puntos"], banda)
    est = analisis["estadisticas"][banda]
    figura, eje = plt.subplots(figsize=(8, 3.2))
    eje.scatter(xs, ys, s=14, color=COLORES_BANDA[banda], label="Lectura")
    if est["media"] is not None:
        eje.axhline(est["media"], color="#111827", lw=1, label="Media")
    if est["mediana"] is not None:
        eje.axhline(est["mediana"], color="#6b7280", lw=1, ls="--", label="Mediana")
    eje.set_title(f"{banda}: observaciones originales")
    eje.set_xlabel("Tiempo (s)" if analisis["duracion"]["duracion_conocida"] else "Índice")
    eje.legend(fontsize=8)
    figura.tight_layout()
    figura.savefig(ruta, dpi=110)
    plt.close(figura)


def _xy(puntos: list[dict], columna: str) -> tuple[list[float], list[float]]:
    xs, ys = [], []
    for punto in puntos:
        valor = punto.get(columna)
        if not isinstance(valor, (int, float)):
            continue
        x = punto["t_s"] if punto.get("t_s") is not None else punto["indice"]
        xs.append(float(x))
        ys.append(float(valor))
    return xs, ys

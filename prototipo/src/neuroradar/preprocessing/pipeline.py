"""Filtrado, referencia a mastoides, épocas e ICA no aplicada."""

from __future__ import annotations

import numpy as np
from scipy.signal import butter, iirnotch, sosfiltfilt, tf2sos

from neuroradar.config import AppConfig
from neuroradar.quality.inspect import inspeccionar
from neuroradar.schemas.models import RegistroEEG


def procesar(registro: RegistroEEG, cfg: AppConfig) -> dict:
    calidad = inspeccionar(registro, cfg)
    decisiones: list[dict] = []
    limitaciones: list[str] = []
    nombres = registro.meta.nombres_canales
    tipos = registro.meta.tipos_canales
    excluidos = {item["indice"] for item in calidad["exclusiones_canales"]}
    indices_eeg = [indice for indice in calidad["indices_eeg_buenos"]]
    datos_eeg = registro.datos_v[indices_eeg, :].copy() if indices_eeg else np.zeros((0, registro.n_muestras))
    nombres_eeg = [nombres[indice] for indice in indices_eeg]
    referencia, motivo_ref = _referenciar(registro, cfg, indices_eeg, excluidos)
    if referencia["aplicada"]:
        datos_eeg = datos_eeg - referencia["senal"]
        decisiones.append(
            {
                "paso": "referencia",
                "detalle": "Se restó el promedio de las dos mastoides utilizables. No es una referencia promedio de cuero cabelludo.",
            }
        )
    else:
        limitaciones.append(motivo_ref)
        decisiones.append({"paso": "referencia", "detalle": motivo_ref})
    cortes = _cortes(registro, datos_eeg)
    filtrados, info_filtro, limites_filtro = _filtrar(datos_eeg, registro.fs, cfg, cortes)
    limitaciones.extend(limites_filtro)
    decisiones.append({"paso": "filtro", "detalle": info_filtro})
    ica = _decidir_ica(len(indices_eeg), registro.duracion_s)
    decisiones.append({"paso": "ica", "detalle": ica["motivo"]})
    epocas = _segmentar(filtrados, registro, cfg, calidad["reloj_valido"])
    decisiones.append(
        {
            "paso": "segmentacion",
            "detalle": (
                f"Épocas aceptadas {epocas['n_aceptadas']} de {epocas['n_estimulos']} estímulos. "
                "Las incompletas se rechazan y no se rellenan."
            ),
        }
    )
    return {
        "calidad": _calidad_publica(calidad),
        "datos": filtrados,
        "nombres": nombres_eeg,
        "tipos": [tipos[indice] for indice in indices_eeg],
        "indices_fuente": indices_eeg,
        "referencia": {clave: valor for clave, valor in referencia.items() if clave != "senal"},
        "ica": ica,
        "filtro": info_filtro,
        "epocas": {clave: valor for clave, valor in epocas.items() if clave != "matrices"},
        "ensayos_validos": epocas["muestras"],
        "limitaciones": limitaciones,
        "decisiones": decisiones,
        "reloj_valido": calidad["reloj_valido"],
    }


def _calidad_publica(calidad: dict) -> dict:
    return {clave: valor for clave, valor in calidad.items() if clave != "indices_eeg_buenos"} | {
        "indices_eeg_buenos": list(calidad["indices_eeg_buenos"])
    }


def _referenciar(registro: RegistroEEG, cfg: AppConfig, indices_eeg: list[int], excluidos: set[int]) -> tuple[dict, str]:
    presentes = []
    for nombre in cfg.mastoid_names:
        if nombre not in registro.meta.nombres_canales:
            continue
        indice = registro.meta.nombres_canales.index(nombre)
        if indice in excluidos:
            continue
        presentes.append(indice)
    if len(presentes) >= 2 and indices_eeg:
        m1 = registro.datos_v[presentes[0]]
        m2 = registro.datos_v[presentes[1]]
        if np.isfinite(m1).all() and np.isfinite(m2).all():
            senal = (m1 + m2) / 2.0
            return {
                "aplicada": True,
                "tipo": "mastoides",
                "canales": [registro.meta.nombres_canales[presentes[0]], registro.meta.nombres_canales[presentes[1]]],
                "senal": senal,
            }, "Referencia a mastoides aplicada."
    motivo = (
        "Referencia a mastoides no disponible: se necesitan dos mastoides presentes, finitas y no excluidas. "
        "Se conserva la referencia declarada en el archivo. No se usó el promedio de los canales EEG como si fuera mastoides."
    )
    return {"aplicada": False, "tipo": "no_disponible", "canales": [], "senal": None}, motivo


def _cortes(registro: RegistroEEG, datos_eeg: np.ndarray) -> list[tuple[int, int]]:
    n = registro.n_muestras
    puntos = {0, n}
    for anotacion in registro.meta.anotaciones:
        if anotacion.codigo == "discontinuidad":
            puntos.add(int(np.clip(anotacion.inicio_muestra, 0, n)))
    if datos_eeg.size:
        dif = np.diff(datos_eeg, axis=1)
        if dif.size:
            saltos = np.where(np.nanmax(np.abs(dif), axis=0) > 200e-6)[0] + 1
            for salto in saltos.tolist():
                puntos.add(int(salto))
    orden = sorted(punto for punto in puntos if 0 <= punto <= n)
    return [(a, b) for a, b in zip(orden, orden[1:], strict=False) if b > a]


def _filtrar(datos: np.ndarray, fs: float, cfg: AppConfig, cortes: list[tuple[int, int]]) -> tuple[np.ndarray, dict, list[str]]:
    limitaciones: list[str] = []
    if datos.size == 0:
        return datos.copy(), {"aplicado": False, "motivo": "sin canales EEG utilizables"}, [
            "No hay canales EEG utilizables para filtrar."
        ]
    duracion = datos.shape[1] / fs
    anular_bordes = False
    if duracion < cfg.filter.min_duration_s:
        sos = butter(cfg.filter.order, cfg.filter.lowpass_hz, btype="lowpass", fs=fs, output="sos")
        descripcion = {
            "aplicado": True,
            "tipo": "solo_pasabajos",
            "highpass_hz": None,
            "lowpass_hz": cfg.filter.lowpass_hz,
            "orden": cfg.filter.order,
            "fase": "cero_offline_filtfilt",
            "es_online": False,
            "notch_hz": None,
            "motivo_recorte": (
                "No se aplicó el pasa-altos de 0,1 Hz porque el registro es más corto que la duración mínima "
                f"de {cfg.filter.min_duration_s:.0f} s. El transitorio de ese corte ocuparía la señal."
            ),
        }
        limitaciones.append(descripcion["motivo_recorte"])
    else:
        sos = butter(
            cfg.filter.order,
            [cfg.filter.highpass_hz, cfg.filter.lowpass_hz],
            btype="bandpass",
            fs=fs,
            output="sos",
        )
        anular_bordes = True
        descripcion = {
            "aplicado": True,
            "tipo": "pasa_banda_0.1_45",
            "highpass_hz": cfg.filter.highpass_hz,
            "lowpass_hz": cfg.filter.lowpass_hz,
            "orden": cfg.filter.order,
            "fase": "cero_offline_filtfilt",
            "es_online": False,
            "transicion": "Butterworth de orden configurado, aplicado con filtfilt (fase cero). No es un filtro causal en línea.",
            "borde_excluido_s": cfg.filter.edge_exclude_s,
            "notch_hz": None,
        }
    if cfg.filter.notch_hz is not None:
        b, a = iirnotch(cfg.filter.notch_hz, cfg.filter.notch_q, fs=fs)
        sos = np.vstack([sos, tf2sos(b, a)])
        descripcion["notch_hz"] = cfg.filter.notch_hz
        limitaciones.append(
            f"Notch en {cfg.filter.notch_hz:g} Hz aplicado porque la configuración lo pidió y es compatible con Nyquist."
        )
    salida, segmentos, extra = _filtrar_segmentos(
        datos, sos, cortes, fs, cfg.filter.edge_exclude_s, anular_bordes
    )
    limitaciones.extend(extra)
    descripcion["segmentos"] = segmentos
    descripcion["filtrado_por_segmentos"] = len(segmentos) > 1
    return salida, descripcion, limitaciones


def _filtrar_segmentos(datos, sos, cortes, fs, edge_s, anular_bordes):
    salida = np.full(datos.shape, np.nan, dtype=np.float64)
    segmentos = []
    limitaciones = []
    if not cortes:
        cortes = [(0, datos.shape[1])]
    for inicio, fin in cortes:
        trozo = datos[:, inicio:fin]
        if trozo.shape[1] < 8 or not np.isfinite(trozo).all():
            limitaciones.append(
                f"El tramo {inicio}:{fin} no se filtró (corto o no finito). Esos valores quedan ausentes, no en cero."
            )
            continue
        try:
            filtrado = sosfiltfilt(sos, trozo, axis=-1)
        except ValueError:
            limitaciones.append(
                f"El tramo {inicio}:{fin} es demasiado corto para el filtro solicitado. No se rellenó con ceros."
            )
            continue
        if anular_bordes:
            borde = int(round(edge_s * fs))
            if filtrado.shape[1] <= 2 * borde + int(fs):
                limitaciones.append(
                    f"El tramo {inicio}:{fin} no deja un núcleo tras excluir {edge_s:.0f} s de cada borde."
                )
                continue
            filtrado = filtrado.copy()
            filtrado[:, :borde] = np.nan
            filtrado[:, -borde:] = np.nan
        salida[:, inicio:fin] = filtrado
        segmentos.append({"inicio_muestra": inicio, "fin_muestra": fin})
    return salida, segmentos, limitaciones


def _decidir_ica(n_canales: int, duracion_s: float) -> dict:
    condiciones = n_canales >= 8 and duracion_s >= 60.0
    return {
        "aplicada": False,
        "componentes_excluidos": [],
        "semilla": None,
        "condiciones_minimas": condiciones,
        "motivo": (
            "ICA no aplicada. Este prototipo no tiene un criterio reproducible, validado y ajeno al propio "
            "resultado para decidir qué componentes eliminar. Se conserva el rechazo de canales y épocas. "
            + (
                "Tampoco se cumplen las condiciones mínimas de canales y duración usadas aquí como puerta técnica."
                if not condiciones
                else "Hay duración y canales, pero sin criterio de exclusión no se eliminan componentes."
            )
        ),
    }


def _segmentar(datos: np.ndarray, registro: RegistroEEG, cfg: AppConfig, reloj_valido: bool) -> dict:
    estimulos = [ev for ev in registro.meta.eventos if ev.codigo.startswith("estimulo")]
    rechazadas = []
    muestras = []
    if not reloj_valido:
        return {
            "n_estimulos": len(estimulos),
            "n_aceptadas": 0,
            "n_rechazadas": len(estimulos),
            "rechazadas": [
                {"ensayo": ev.ensayo, "motivo": "reloj_invalido"}
                for ev in estimulos
            ],
            "muestras": [],
            "baseline": "no_aplicada",
            "ventana_s": [cfg.epochs.tmin_s, cfg.epochs.tmax_s],
        }
    if datos.size == 0:
        return {
            "n_estimulos": len(estimulos),
            "n_aceptadas": 0,
            "n_rechazadas": len(estimulos),
            "rechazadas": [{"ensayo": ev.ensayo, "motivo": "sin_canales"} for ev in estimulos],
            "muestras": [],
            "baseline": "no_aplicada",
            "ventana_s": [cfg.epochs.tmin_s, cfg.epochs.tmax_s],
        }
    fs = registro.fs
    limite = cfg.epochs.reject_peak_uv * 1e-6
    for evento in estimulos:
        inicio = evento.muestra + int(round(cfg.epochs.tmin_s * fs))
        fin = evento.muestra + int(round(cfg.epochs.tmax_s * fs))
        if inicio < 0 or fin > datos.shape[1]:
            rechazadas.append({"ensayo": evento.ensayo, "motivo": "epoca_incompleta"})
            continue
        trozo = datos[:, inicio:fin]
        if not np.isfinite(trozo).all():
            rechazadas.append({"ensayo": evento.ensayo, "motivo": "epoca_no_finita_o_en_borde"})
            continue
        if float(np.max(np.abs(trozo))) > limite:
            rechazadas.append({"ensayo": evento.ensayo, "motivo": "amplitud"})
            continue
        b0 = evento.muestra + int(round(cfg.epochs.baseline_tmin_s * fs))
        b1 = evento.muestra + int(round(cfg.epochs.baseline_tmax_s * fs))
        if b0 < inicio or b1 > fin or b1 <= b0:
            rechazadas.append({"ensayo": evento.ensayo, "motivo": "baseline_fuera_de_epoca"})
            continue
        muestras.append(int(evento.muestra))
    return {
        "n_estimulos": len(estimulos),
        "n_aceptadas": len(muestras),
        "n_rechazadas": len(rechazadas),
        "rechazadas": rechazadas,
        "muestras": muestras,
        "baseline": (
            f"Media de {cfg.epochs.baseline_tmin_s:g} a {cfg.epochs.baseline_tmax_s:g} s "
            "disponible para análisis de época. La potencia espectral continua no se sustituye por esa resta."
        ),
        "ventana_s": [cfg.epochs.tmin_s, cfg.epochs.tmax_s],
    }

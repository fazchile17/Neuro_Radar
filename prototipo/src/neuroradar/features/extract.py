"""Características EEG y conductuales. Lo no estimable queda explícito y no se rellena con cero."""

from __future__ import annotations

import numpy as np
from scipy.signal import butter, hilbert, sosfiltfilt, welch

from neuroradar.config import AppConfig
from neuroradar.schemas.models import RegistroEEG

MODELO_CARACTERISTICAS = (
    "beta_welch_14_21",
    "theta_welch_3_7",
    "utla_welch_5_5_10_5",
    "razon_theta_beta_frontal",
    "beta_0_200_ms",
    "sincronia_theta_parietal",
    "rt_cv",
)

EXCLUIDA_ESTRUCTURAL = "theta_250_370_ms"


def extraer(registro: RegistroEEG, procesado: dict, cfg: AppConfig) -> list[dict]:
    datos = procesado["datos"]
    nombres = procesado["nombres"]
    fs = registro.fs
    frontales = _indices(nombres, cfg.frontal_names)
    parietales = _indices(nombres, cfg.parietal_names)
    nucleo, inicio_nucleo, fin_nucleo = _nucleo(datos[frontales, :] if frontales else np.zeros((0, registro.n_muestras)))
    duracion_nucleo = 0.0 if nucleo is None else nucleo.shape[1] / fs
    beta = _potencia(
        nucleo,
        fs,
        tuple(cfg.features.beta_hz),
        cfg.features.min_duration_beta_s,
        "beta_welch_14_21",
        [nombres[i] for i in frontales],
        "V^2",
        (
            "Integral de la densidad espectral de Welch sobre 14–21 Hz, promediada entre canales frontales "
            "presentes. Unidad V². No es un mapa cortical."
        ),
        duracion_nucleo,
        "No hay canales frontales en el montaje; no se asigna esa región a otros electrodos.",
    )
    theta = _potencia(
        nucleo,
        fs,
        tuple(cfg.features.theta_hz),
        cfg.features.min_duration_theta_s,
        "theta_welch_3_7",
        [nombres[i] for i in frontales],
        "V^2",
        "Integral Welch 3–7 Hz en el núcleo continuo frontal, después de excluir bordes no finitos.",
        duracion_nucleo,
        "No hay canales frontales en el montaje; no se asigna esa región a otros electrodos.",
    )
    utla = _potencia(
        nucleo,
        fs,
        tuple(cfg.features.utla_hz),
        cfg.features.min_duration_theta_s,
        "utla_welch_5_5_10_5",
        [nombres[i] for i in frontales],
        "V^2",
        "Integral Welch 5,5–10,5 Hz en el mismo núcleo frontal.",
        duracion_nucleo,
        "No hay canales frontales en el montaje; no se asigna esa región a otros electrodos.",
    )
    razon = _razon(theta, beta, cfg.features.beta_floor_v2)
    beta_ventana = _beta_ventana(datos, nombres, frontales, fs, registro, procesado, cfg)
    theta_ventana = _ausente(
        EXCLUIDA_ESTRUCTURAL,
        "Hz/ventana",
        [nombres[i] for i in frontales],
        "250–370 ms (120 ms)",
        "no_estimable",
        (
            "La ventana dura 120 ms y el período de 3 Hz es 333 ms. "
            "No se estima potencia theta en ese intervalo: una senoide de 3 Hz no cabe en la ventana "
            "y un filtro más largo mezclaría tiempos vecinos haciéndolos pasar por esa resolución."
        ),
    )
    sincronia = _sincronia(datos, nombres, parietales, fs, procesado, cfg)
    rt_sd, rt_cv = _reaccion(registro, cfg, procesado["reloj_valido"])
    return [beta, theta, utla, razon, beta_ventana, theta_ventana, sincronia, rt_sd, rt_cv]


def valor_estimable(caracteristicas: list[dict], nombre: str) -> float | None:
    for item in caracteristicas:
        if item["nombre"] == nombre and item["estimable"]:
            return float(item["valor"])
    return None


def _potencia(nucleo, fs, banda, minimo_s, nombre, canales, unidad, metodo, duracion, motivo_canales):
    if not canales:
        return _ausente(nombre, unidad, [], "nucleo_continuo", "welch", motivo_canales)
    if nucleo is None or duracion < minimo_s:
        return _ausente(
            nombre,
            unidad,
            canales,
            "nucleo_continuo",
            "welch",
            (
                f"Núcleo usable de {duracion:.2f} s, inferior a {minimo_s:.1f} s. "
                "No alcanza la resolución para esa banda. No se informa un cero."
            ),
        )
    nperseg = min(nucleo.shape[1], max(int(fs * 2), 32))
    if nperseg < int(fs):
        return _ausente(
            nombre,
            unidad,
            canales,
            "nucleo_continuo",
            "welch",
            "La resolución frecuencial sería peor que 1 Hz. Característica no estimable.",
        )
    freqs, psd = welch(nucleo, fs=fs, nperseg=nperseg, axis=-1)
    sel = (freqs >= banda[0]) & (freqs <= banda[1])
    if int(np.count_nonzero(sel)) < 1:
        return _ausente(nombre, unidad, canales, "nucleo_continuo", "welch", "La banda no contiene binos de frecuencia.")
    potencia = np.trapezoid(psd[:, sel], freqs[sel], axis=-1)
    return _presente(
        nombre,
        float(np.mean(potencia)),
        unidad,
        canales,
        f"nucleo continuo, bandas {banda[0]:g}–{banda[1]:g} Hz",
        metodo + f" nperseg={nperseg}, df={fs / nperseg:.3f} Hz.",
        "Estimación espectral del tramo continuo, no de la ventana de 120–200 ms.",
    )


def _razon(theta: dict, beta: dict, piso: float) -> dict:
    canales = sorted(set(theta["canales"]) | set(beta["canales"]))
    if not theta["estimable"] or not beta["estimable"]:
        return _ausente(
            "razon_theta_beta_frontal",
            "adimensional",
            canales,
            "nucleo_continuo",
            "cociente_welch",
            "Falta la potencia theta o la potencia beta frontal.",
        )
    beta_v = float(beta["valor"])
    theta_v = float(theta["valor"])
    if (not np.isfinite(beta_v)) or beta_v <= piso or (
        theta_v > 0 and beta_v < max(piso, 1e-3 * theta_v)
    ):
        return _ausente(
            "razon_theta_beta_frontal",
            "adimensional",
            canales,
            "nucleo_continuo",
            "cociente_welch",
            "Denominador beta próximo a cero. La razón no se estima y no se devuelve infinito.",
        )
    return _presente(
        "razon_theta_beta_frontal",
        theta_v / beta_v,
        "adimensional",
        canales,
        "nucleo_continuo",
        "Cociente de potencias Welch theta 3–7 Hz / beta 14–21 Hz. No usa la ventana de 200 ms.",
        "Si la beta de la ventana breve y la beta Welch difieren, no se intercambian.",
    )


def _beta_ventana(datos, nombres, frontales, fs, registro, procesado, cfg) -> dict:
    canales = [nombres[i] for i in frontales]
    if not canales:
        return _ausente(
            "beta_0_200_ms",
            "V^2",
            [],
            "0–200 ms",
            "potencia_media_cuadratica_pasa_banda",
            "No hay canales frontales en el montaje.",
        )
    if not procesado["reloj_valido"]:
        return _ausente(
            "beta_0_200_ms",
            "V^2",
            canales,
            "0–200 ms",
            "potencia_media_cuadratica_pasa_banda",
            "El reloj de los eventos no es consistente. No se atan características al estímulo.",
        )
    ensayos = procesado["ensayos_validos"]
    if len(ensayos) < 3:
        return _ausente(
            "beta_0_200_ms",
            "V^2",
            canales,
            "0–200 ms",
            "potencia_media_cuadratica_pasa_banda",
            "No hay suficientes épocas válidas ligadas a estímulos reales.",
        )
    banda = _pasa_banda(datos[frontales, :], fs, tuple(cfg.features.beta_hz), orden=4)
    potencias = []
    ancho = int(round(0.2 * fs))
    for muestra in ensayos:
        fin = muestra + ancho
        if muestra < 0 or fin > banda.shape[1]:
            continue
        ventana = banda[:, muestra:fin]
        if ventana.shape[1] != ancho or not np.isfinite(ventana).all():
            continue
        potencias.append(float(np.mean(ventana**2)))
    if len(potencias) < 3:
        return _ausente(
            "beta_0_200_ms",
            "V^2",
            canales,
            "0–200 ms",
            "potencia_media_cuadratica_pasa_banda",
            "Las ventanas de 200 ms caen sobre bordes no finitos o épocas rechazadas.",
        )
    return _presente(
        "beta_0_200_ms",
        float(np.mean(potencias)),
        "V^2",
        canales,
        "0–200 ms posteriores a estímulos con época válida",
        (
            "Potencia media cuadrática tras un pasa-banda Butterworth de orden 4, 14–21 Hz, "
            "aplicado con filtfilt sobre los tramos finitos. Es un análisis fuera de línea: "
            "el filtro usa contexto anterior y posterior, así que la ventana no es causal ni está libre de mezcla temporal."
        ),
        "200 ms contienen varios ciclos de beta, a diferencia de una ventana de 120 ms para 3 Hz. Aun así hay mezcla por el filtro.",
    )


def _sincronia(datos, nombres, parietales, fs, procesado, cfg) -> dict:
    canales = [nombres[i] for i in parietales]
    if len(canales) < 2:
        return _ausente(
            "sincronia_theta_parietal",
            "PLV_adimensional",
            canales,
            "0–1 s post-estímulo",
            "plv_hilbert_theta",
            "Hacen falta al menos dos canales parietales declarados. No se reetiqueta otro electrodo como parietal.",
        )
    if not procesado["reloj_valido"] or len(procesado["ensayos_validos"]) < cfg.features.min_trials_sync:
        return _ausente(
            "sincronia_theta_parietal",
            "PLV_adimensional",
            canales,
            "0–1 s post-estímulo",
            "plv_hilbert_theta",
            "Faltan ensayos válidos o el reloj no permite alinear la sincronía al estímulo.",
        )
    banda = _pasa_banda(datos[parietales, :], fs, tuple(cfg.features.theta_hz), orden=2)
    valores = []
    ancho = int(round(fs))
    pares = [(i, j) for i in range(len(parietales)) for j in range(i + 1, len(parietales))]
    fase = np.full(banda.shape, np.nan, dtype=np.float64)
    for inicio, fin in _tramos(np.isfinite(banda).all(axis=0)):
        if fin - inicio < int(fs):
            continue
        fase[:, inicio:fin] = np.angle(hilbert(banda[:, inicio:fin], axis=-1))
    for muestra in procesado["ensayos_validos"]:
        fin = muestra + ancho
        if fin > banda.shape[1]:
            continue
        trozo = banda[:, muestra:fin]
        if not np.isfinite(trozo).all():
            continue
        for i, j in pares:
            delta = fase[i, muestra:fin] - fase[j, muestra:fin]
            valores.append(float(np.abs(np.mean(np.exp(1j * delta)))))
    if len(valores) < cfg.features.min_trials_sync:
        return _ausente(
            "sincronia_theta_parietal",
            "PLV_adimensional",
            canales,
            "0–1 s post-estímulo",
            "plv_hilbert_theta",
            "No quedaron suficientes ventanas finitas para la PLV.",
        )
    return _presente(
        "sincronia_theta_parietal",
        float(np.mean(valores)),
        "PLV_adimensional",
        canales,
        "0–1 s post-estímulo",
        (
            "Phase-locking value entre pares parietales, banda 3–7 Hz, transformada de Hilbert "
            "sobre el registro filtrado en los tramos finitos. Promedio de pares y ensayos."
        ),
        (
            "El filtro de fase cero mezcla tiempos vecinos. La PLV no localiza una fuente parietal "
            "ni demuestra conectividad anatómica."
        ),
    )


def _reaccion(registro: RegistroEEG, cfg: AppConfig, reloj_valido: bool) -> tuple[dict, dict]:
    if not reloj_valido:
        motivo = "Reloj de eventos inconsistente. No se calculan tiempos de reacción."
        return (
            _ausente("rt_sd", "s", [], "respuestas Go válidas", "desviacion_muestral", motivo),
            _ausente("rt_cv", "adimensional", [], "respuestas Go válidas", "coeficiente_variacion", motivo),
        )
    por_ensayo: dict[str, dict] = {}
    for evento in registro.meta.eventos:
        cubo = por_ensayo.setdefault(evento.ensayo, {"go": None, "respuestas": []})
        if evento.codigo == "estimulo_go":
            cubo["go"] = evento.tiempo_s
        elif evento.codigo == "respuesta":
            cubo["respuestas"].append(evento.tiempo_s)
    rts = []
    for cubo in por_ensayo.values():
        if cubo["go"] is None or len(cubo["respuestas"]) != 1:
            continue
        rt = cubo["respuestas"][0] - cubo["go"]
        if rt < 0:
            continue
        if cfg.features.min_rt_s <= rt <= cfg.features.response_window_s:
            rts.append(rt)
    if len(rts) < cfg.features.min_rt_n:
        motivo = (
            f"Hay {len(rts)} respuestas Go válidas y se piden al menos {cfg.features.min_rt_n}. "
            "No se informa una dispersión con n insuficiente."
        )
        return (
            _ausente("rt_sd", "s", [], "respuestas Go válidas", "desviacion_muestral_ddof1", motivo),
            _ausente("rt_cv", "adimensional", [], "respuestas Go válidas", "sd_dividida_por_media", motivo),
        )
    sd = float(np.std(np.asarray(rts), ddof=1))
    media = float(np.mean(rts))
    sd_item = _presente(
        "rt_sd",
        sd,
        "s",
        [],
        "respuestas Go correctas dentro de la ventana",
        f"Desviación típica muestral (ddof=1) de {len(rts)} tiempos de reacción.",
        "Métrica conductual. No está sincronizada con un EEG físico salvo que el registro ya traiga ambos relojes alineados.",
    )
    if media <= 0:
        cv_item = _ausente("rt_cv", "adimensional", [], "respuestas Go válidas", "sd_dividida_por_media", "La media de RT no es positiva.")
    else:
        cv_item = _presente(
            "rt_cv",
            sd / media,
            "adimensional",
            [],
            "respuestas Go correctas dentro de la ventana",
            "Coeficiente de variación: desviación típica muestral dividida por la media.",
            sd_item["limitaciones"],
        )
    return sd_item, cv_item


def _pasa_banda(datos: np.ndarray, fs: float, banda: tuple[float, float], orden: int) -> np.ndarray:
    salida = np.full(datos.shape, np.nan, dtype=np.float64)
    if datos.size == 0:
        return salida
    finito = np.isfinite(datos).all(axis=0)
    for inicio, fin in _tramos(finito):
        if fin - inicio < int(fs):
            continue
        sos = butter(orden, list(banda), btype="bandpass", fs=fs, output="sos")
        try:
            salida[:, inicio:fin] = sosfiltfilt(sos, datos[:, inicio:fin], axis=-1)
        except ValueError:
            continue
    return salida


def _nucleo(datos: np.ndarray):
    if datos.size == 0:
        return None, None, None
    finito = np.isfinite(datos).all(axis=0)
    tramos = _tramos(finito)
    if not tramos:
        return None, None, None
    inicio, fin = max(tramos, key=lambda item: item[1] - item[0])
    return datos[:, inicio:fin], inicio, fin


def _tramos(mascara: np.ndarray) -> list[tuple[int, int]]:
    tramos = []
    inicio = None
    for indice, valor in enumerate(np.asarray(mascara, dtype=bool).tolist()):
        if valor and inicio is None:
            inicio = indice
        elif not valor and inicio is not None:
            tramos.append((inicio, indice))
            inicio = None
    if inicio is not None:
        tramos.append((inicio, len(mascara)))
    return tramos


def _indices(nombres: list[str], region: tuple[str, ...] | list[str]) -> list[int]:
    permitidos = set(region)
    return [indice for indice, nombre in enumerate(nombres) if nombre in permitidos]


def _presente(nombre, valor, unidad, canales, ventana, metodo, limitaciones) -> dict:
    return {
        "nombre": nombre,
        "estimable": True,
        "valor": valor,
        "unidad": unidad,
        "motivo": "",
        "canales": canales,
        "ventana": ventana,
        "metodo": metodo,
        "limitaciones": limitaciones,
        "calidad": "calculada sobre canales y épocas no excluidos",
    }


def _ausente(nombre, unidad, canales, ventana, metodo, motivo) -> dict:
    return {
        "nombre": nombre,
        "estimable": False,
        "valor": None,
        "unidad": unidad,
        "motivo": motivo,
        "canales": canales,
        "ventana": ventana,
        "metodo": metodo,
        "limitaciones": motivo,
        "calidad": "no_estimable",
    }

"""Baseline, partición por participante, métricas y abstención.

El modelo separa patrones artificiales A/B/C. No detecta TDAH.
"""

from __future__ import annotations

import json
import math
from collections import defaultdict
from pathlib import Path

import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

from neuroradar.config import AppConfig
from neuroradar.errors import ModeloIncompatible, ProtocoloEvaluacion, RutaInsegura
from neuroradar.features.extract import EXCLUIDA_ESTRUCTURAL, MODELO_CARACTERISTICAS, extraer
from neuroradar.io.paths import resolver_ruta_datos
from neuroradar.preprocessing.pipeline import procesar
from neuroradar.schemas.models import RegistroEEG

FORMATO = "neuroradar-linear-1"
ESTADOS = (
    "procesable_analisis_tecnico",
    "calidad_insuficiente",
    "configuracion_incompatible",
    "caracteristicas_insuficientes",
    "modelo_no_disponible",
    "dominio_no_validado",
)


def filas_por_participante(registros: list[RegistroEEG], cfg: AppConfig) -> list[dict]:
    grupos: dict[str, list[RegistroEEG]] = defaultdict(list)
    for registro in registros:
        grupos[registro.meta.participante_id].append(registro)
    filas = []
    for participante, sesiones in sorted(grupos.items()):
        patrones = {sesion.meta.patron_artificial for sesion in sesiones}
        if len(patrones) != 1 or None in patrones:
            raise ProtocoloEvaluacion(
                f"El participante {participante} no tiene un único patrón artificial. No se infiere la etiqueta desde el EEG."
            )
        calculadas = []
        for sesion in sesiones:
            procesado = procesar(sesion, cfg)
            calculadas.append(extraer(sesion, procesado, cfg))
        agregadas = _agregar(calculadas)
        filas.append(
            {
                "participante": participante,
                "patron": patrones.pop(),
                "sesiones": [sesion.meta.sesion_id for sesion in sesiones],
                "caracteristicas": agregadas,
            }
        )
    return filas


def dividir_participantes(filas: list[dict], cfg: AppConfig) -> dict:
    por_clase: dict[str, list[str]] = defaultdict(list)
    for fila in filas:
        por_clase[fila["patron"]].append(fila["participante"])
    entrenamiento, validacion, prueba = [], [], []
    minimo = cfg.model.min_participants_per_class
    for clase in sorted(por_clase):
        identificadores = por_clase[clase]
        if len(identificadores) != len(set(identificadores)):
            raise ProtocoloEvaluacion(
                "Un participante tiene más de una fila. Agregue sus sesiones antes de partir; no se parte por ventanas."
            )
        unicos = sorted(set(identificadores))
        if len(unicos) < minimo:
            return {
                "estimable": False,
                "motivo": (
                    f"La clase artificial {clase} tiene {len(unicos)} participantes y el mínimo técnico es {minimo}. "
                    "La evaluación no se estima y no se cambia a una partición por ventanas."
                ),
            }
        n = len(unicos)
        n_prueba = 1 if n < 10 else max(1, n // 5)
        n_validacion = 1 if n < 10 else max(1, n // 5)
        n_entrenamiento = n - n_prueba - n_validacion
        if n_entrenamiento < 2:
            return {
                "estimable": False,
                "motivo": f"La clase {clase} no deja dos participantes para entrenar.",
            }
        entrenamiento.extend(unicos[:n_entrenamiento])
        validacion.extend(unicos[n_entrenamiento : n_entrenamiento + n_validacion])
        prueba.extend(unicos[n_entrenamiento + n_validacion :])
    exigir_particiones_disjuntas(entrenamiento, validacion, prueba)
    return {
        "estimable": True,
        "entrenamiento": entrenamiento,
        "validacion": validacion,
        "prueba": prueba,
        "motivo": "",
    }


def exigir_particiones_disjuntas(*grupos: list[str]) -> None:
    conjuntos = [set(grupo) for grupo in grupos]
    for i, primero in enumerate(conjuntos):
        for segundo in conjuntos[i + 1 :]:
            conflicto = sorted(primero & segundo)
            if conflicto:
                raise ProtocoloEvaluacion(
                    "Hay participantes repetidos entre particiones: " + ", ".join(conflicto)
                )


class ProtocoloCongelado:
    def __init__(self, division: dict):
        if not division.get("estimable"):
            raise ProtocoloEvaluacion(division.get("motivo") or "Evaluación no estimable.")
        self.division = division
        self.prueba_usada = False

    def marcar_prueba(self) -> None:
        if self.prueba_usada:
            raise ProtocoloEvaluacion(
                "El conjunto de prueba ya se usó. No se reutiliza para ajustar ni para repetir la evaluación oficial."
            )
        self.prueba_usada = True


def entrenar_y_evaluar(filas: list[dict], cfg: AppConfig, *, semilla: int) -> dict:
    division = dividir_participantes(filas, cfg)
    if not division["estimable"]:
        return {
            "estimable": False,
            "motivo": division["motivo"],
            "estado": "caracteristicas_insuficientes",
        }
    protocolo = ProtocoloCongelado(division)
    nombres, matriz, etiquetas, participantes, omitidos = _matriz(filas)
    if len(nombres) < 2:
        return {
            "estimable": False,
            "motivo": "Quedaron menos de dos características estimables en todo el dataset. No se imputaron ceros.",
            "omitidos": omitidos,
        }
    indice = {participante: i for i, participante in enumerate(participantes)}
    ent = [indice[item] for item in division["entrenamiento"] if item in indice]
    val = [indice[item] for item in division["validacion"] if item in indice]
    prueba = [indice[item] for item in division["prueba"] if item in indice]
    if min(len(ent), len(val), len(prueba)) < 1:
        return {
            "estimable": False,
            "motivo": "Después de excluir filas con características ausentes no quedan participantes en cada partición.",
            "omitidos": omitidos,
        }
    exigir_particiones_disjuntas(
        [participantes[i] for i in ent],
        [participantes[i] for i in val],
        [participantes[i] for i in prueba],
    )
    clases_entrenamiento = {etiquetas[i] for i in ent}
    if len(clases_entrenamiento) < 2:
        return {
            "estimable": False,
            "motivo": "El entrenamiento no contiene al menos dos clases artificiales.",
            "omitidos": omitidos,
        }
    mejor = None
    for c_valor in cfg.model.c_grid:
        tubo = _tubo(c_valor, semilla)
        tubo.fit(matriz[ent], etiquetas[ent])
        predicciones = tubo.predict(matriz[val])
        aciertos = float(np.mean(predicciones == etiquetas[val]))
        if mejor is None or aciertos > mejor["aciertos_validacion"]:
            mejor = {"c": float(c_valor), "tubo": tubo, "aciertos_validacion": aciertos}
    assert mejor is not None
    tubo = mejor["tubo"]
    protocolo.marcar_prueba()
    prediccion_prueba = tubo.predict(matriz[prueba])
    prediccion_base = _mayoria(etiquetas[ent], len(prueba))
    metricas = metricas_multiclase(etiquetas[prueba], prediccion_prueba, sorted(clases_entrenamiento | set(etiquetas[prueba])))
    metricas_base = metricas_multiclase(
        etiquetas[prueba],
        prediccion_base,
        sorted(clases_entrenamiento | set(etiquetas[prueba])),
    )
    intervalo = intervalo_por_participante(
        etiquetas[prueba].tolist(),
        prediccion_prueba.tolist(),
        cfg.model.min_test_for_interval,
    )
    escalador = tubo.named_steps["escalador"]
    clasificador = tubo.named_steps["clasificador"]
    return {
        "estimable": True,
        "formato": FORMATO,
        "dominio": cfg.model.domain,
        "origenes_permitidos": list(cfg.model.allowed_origins),
        "clases": [str(clase) for clase in clasificador.classes_],
        "caracteristicas": nombres,
        "caracteristica_excluida": {
            "nombre": EXCLUIDA_ESTRUCTURAL,
            "motivo": "Ventana de 120 ms insuficiente para estimar theta 3–7 Hz.",
        },
        "media": escalador.mean_.tolist(),
        "escala": escalador.scale_.tolist(),
        "coeficientes": clasificador.coef_.tolist(),
        "intercepto": clasificador.intercept_.tolist(),
        "C": mejor["c"],
        "semilla": semilla,
        "participantes_entrenamiento": [participantes[i] for i in ent],
        "participantes_validacion": [participantes[i] for i in val],
        "participantes_prueba": [participantes[i] for i in prueba],
        "omitidos": omitidos,
        "aciertos_validacion": mejor["aciertos_validacion"],
        "metricas_prueba": metricas,
        "metricas_baseline_mayoria": metricas_base,
        "intervalo_prueba": intervalo,
        "prueba_consumida": True,
        "uso_permitido": "Sólo registros sintéticos de patrones A/B/C generados por este prototipo.",
        "advertencia": (
            "Resultado de software sobre patrones artificiales. No es sensibilidad, precisión clínica "
            "ni detección de TDAH. Las puntuaciones no están calibradas."
        ),
    }


def metricas_multiclase(y_real, y_pred, clases: list[str]) -> dict:
    reales = [str(valor) for valor in list(y_real)]
    predichos = [str(valor) for valor in list(y_pred)]
    if len(reales) != len(predichos):
        raise ProtocoloEvaluacion("Las etiquetas y las predicciones no tienen el mismo tamaño.")
    indice = {clase: i for i, clase in enumerate(clases)}
    matriz = [[0 for _ in clases] for _ in clases]
    for real, predicho in zip(reales, predichos, strict=True):
        if real not in indice or predicho not in indice:
            raise ProtocoloEvaluacion("Apareció una clase fuera de la lista declarada.")
        matriz[indice[real]][indice[predicho]] += 1
    total = len(reales)
    aciertos = sum(matriz[i][i] for i in range(len(clases)))
    por_clase = {}
    for i, clase in enumerate(clases):
        tp = matriz[i][i]
        fp = sum(matriz[fila][i] for fila in range(len(clases))) - tp
        fn = sum(matriz[i]) - tp
        tn = total - tp - fp - fn
        ppv = tp / (tp + fp) if (tp + fp) else None
        sensibilidad = tp / (tp + fn) if (tp + fn) else None
        especificidad = tn / (tn + fp) if (tn + fp) else None
        f1 = None
        if ppv is not None and sensibilidad is not None and (ppv + sensibilidad) > 0:
            f1 = 2 * ppv * sensibilidad / (ppv + sensibilidad)
        por_clase[clase] = {
            "valor_predictivo_positivo": ppv,
            "sensibilidad": sensibilidad,
            "especificidad": especificidad,
            "f1": f1,
            "soporte": tp + fn,
        }
    return {
        "definiciones": {
            "accuracy": "Proporción de participantes de prueba clasificados en su patrón artificial. No es el valor predictivo positivo.",
            "valor_predictivo_positivo": "TP / (TP + FP) de cada clase. No se llama accuracy.",
            "sensibilidad": "TP / (TP + FN) de cada clase.",
            "especificidad": "TN / (TN + FP), uno contra el resto.",
            "f1": "Media armónica del valor predictivo positivo y la sensibilidad.",
        },
        "accuracy": (aciertos / total) if total else None,
        "n_participantes": total,
        "matriz_confusion": matriz,
        "clases": list(clases),
        "por_clase": por_clase,
    }


def intervalo_por_participante(reales: list[str], predichos: list[str], minimo: int) -> dict:
    if len(reales) < minimo:
        return {
            "estimable": False,
            "unidad": "participante",
            "motivo": (
                f"Hay {len(reales)} participantes en la prueba y se piden al menos {minimo} "
                "para un intervalo. No se remuestrean ventanas como si fueran personas."
            ),
        }
    rng = np.random.default_rng(0)
    reales_arr = np.asarray(reales)
    pred_arr = np.asarray(predichos)
    n = len(reales)
    muestras = []
    for _ in range(1000):
        indices = rng.integers(0, n, n)
        muestras.append(float(np.mean(reales_arr[indices] == pred_arr[indices])))
    return {
        "estimable": True,
        "unidad": "participante",
        "metodo": "bootstrap percentil, 1000 remuestras de participantes",
        "nivel": 0.95,
        "inferior": float(np.quantile(muestras, 0.025)),
        "superior": float(np.quantile(muestras, 0.975)),
        "n_participantes": n,
    }


def guardar_modelo(artefacto: dict, ruta: Path) -> None:
    if not artefacto.get("estimable"):
        raise ModeloIncompatible("No se guarda un artefacto de una evaluación no estimable.")
    ruta.parent.mkdir(parents=True, exist_ok=True)
    ruta.write_text(json.dumps(artefacto, ensure_ascii=False, indent=2), encoding="utf-8")


def cargar_modelo(ruta: Path, *, raiz: Path | None = None) -> dict:
    if raiz is not None:
        try:
            ruta = resolver_ruta_datos(raiz, str(ruta))
        except RutaInsegura:
            raise
    ruta = Path(ruta)
    if ruta.suffix.lower() != ".json":
        raise ModeloIncompatible(
            "Sólo se cargan artefactos JSON propios de NeuroRadar. No se aceptan pickle ni joblib."
        )
    if not ruta.is_file():
        raise ModeloIncompatible("No se encontró el artefacto del modelo en la ruta controlada.")
    try:
        payload = json.loads(ruta.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ModeloIncompatible("El artefacto no es JSON legible.") from exc
    if payload.get("formato") != FORMATO or payload.get("dominio") != "patrones_sinteticos_ABC":
        raise ModeloIncompatible("El artefacto no pertenece a este prototipo o a este dominio sintético.")
    for clave in ("caracteristicas", "clases", "media", "escala", "coeficientes", "intercepto"):
        if clave not in payload:
            raise ModeloIncompatible(f"Falta {clave} en el artefacto.")
    _validar_forma_modelo(payload)
    return payload


def predecir(modelo: dict, valores: list[float]) -> dict:
    if len(valores) != len(modelo["caracteristicas"]):
        raise ModeloIncompatible("El orden de características no coincide con el artefacto.")
    media = np.asarray(modelo["media"], dtype=np.float64)
    escala = np.asarray(modelo["escala"], dtype=np.float64)
    escala = np.where(escala == 0, 1.0, escala)
    coef = np.asarray(modelo["coeficientes"], dtype=np.float64)
    intercepto = np.asarray(modelo["intercepto"], dtype=np.float64)
    x_entrada = np.asarray(valores, dtype=np.float64)
    if not np.isfinite(x_entrada).all() or not np.isfinite(coef).all():
        raise ModeloIncompatible("El modelo o la entrada contienen un valor no finito. No se imputa.")
    x = (x_entrada - media) / escala
    logits = x @ coef.T + intercepto
    logits = logits - np.max(logits)
    expuestos = np.exp(logits)
    prob = expuestos / np.sum(expuestos)
    indice = int(np.argmax(prob))
    return {
        "clase": modelo["clases"][indice],
        "puntuaciones_no_calibradas": {
            clase: float(prob[i]) for i, clase in enumerate(modelo["clases"])
        },
    }


def _validar_forma_modelo(payload: dict) -> None:
    nombres = payload["caracteristicas"]
    clases = payload["clases"]
    if (
        not isinstance(nombres, list)
        or not nombres
        or len(set(nombres)) != len(nombres)
        or any(not isinstance(nombre, str) or not nombre for nombre in nombres)
    ):
        raise ModeloIncompatible("El orden de características del artefacto no es válido.")
    if (
        not isinstance(clases, list)
        or len(clases) < 2
        or len(set(clases)) != len(clases)
        or any(not isinstance(clase, str) or not clase for clase in clases)
    ):
        raise ModeloIncompatible("Las clases del artefacto no son válidas.")
    _vector_finito(payload["media"], len(nombres), "media")
    _vector_finito(payload["escala"], len(nombres), "escala")
    coeficientes = payload["coeficientes"]
    if not isinstance(coeficientes, list) or len(coeficientes) != len(clases):
        raise ModeloIncompatible("Los coeficientes no coinciden con las clases.")
    for fila in coeficientes:
        _vector_finito(fila, len(nombres), "coeficientes")
    _vector_finito(payload["intercepto"], len(clases), "intercepto")


def _vector_finito(valor, n: int, nombre: str) -> None:
    if not isinstance(valor, list) or len(valor) != n:
        raise ModeloIncompatible(f"{nombre} no tiene la longitud esperada.")
    for item in valor:
        if isinstance(item, bool) or not isinstance(item, (int, float)):
            raise ModeloIncompatible(f"{nombre} contiene un valor no numérico.")
        if not math.isfinite(float(item)):
            raise ModeloIncompatible(f"{nombre} contiene un valor no finito.")


def clasificar(registro: RegistroEEG, procesado: dict, caracteristicas: list[dict], modelo: dict | None, cfg: AppConfig) -> dict:
    aviso = (
        "Puntuaciones no calibradas de un modelo experimental. "
        "No son confianza clínica, riesgo ni probabilidad diagnóstica."
    )
    if registro.meta.origen not in cfg.model.allowed_origins or registro.meta.es_persona:
        return _abstencion(
            "dominio_no_validado",
            "El modelo se entrenó sólo con patrones sintéticos A/B/C. No se aplica a este origen.",
        )
    fraccion = procesado["calidad"]["fraccion_canales_buenos"]
    if procesado["calidad"]["denominador_canales_eeg"] == 0 or fraccion < cfg.quality.min_good_channel_fraction:
        return _abstencion(
            "calidad_insuficiente",
            (
                f"Canales EEG utilizables: {procesado['calidad']['n_canales_eeg_buenos']} de "
                f"{procesado['calidad']['denominador_canales_eeg']}. "
                "No se emite una clase."
            ),
        )
    if modelo is None:
        return _abstencion(
            "modelo_no_disponible",
            "No hay un artefacto de modelo compatible en la ruta controlada.",
        )
    if modelo.get("dominio") != cfg.model.domain:
        return _abstencion("dominio_no_validado", "El artefacto pertenece a otro dominio.")
    por_nombre = {item["nombre"]: item for item in caracteristicas}
    faltantes = []
    valores = []
    for nombre in modelo["caracteristicas"]:
        item = por_nombre.get(nombre)
        if item is None or not item["estimable"] or item["valor"] is None:
            faltantes.append(nombre)
        else:
            valores.append(float(item["valor"]))
    if faltantes:
        return _abstencion(
            "caracteristicas_insuficientes",
            "No se imputaron características ausentes: " + ", ".join(faltantes),
        )
    prediccion = predecir(modelo, valores)
    return {
        "estado": "procesable_analisis_tecnico",
        "prediccion": prediccion["clase"],
        "puntuaciones_no_calibradas": prediccion["puntuaciones_no_calibradas"],
        "detalle": "Clasificación experimental de un patrón artificial. No es un diagnóstico.",
        "aviso": aviso,
        "umbral": cfg.thresholds_note,
    }


def _abstencion(estado: str, detalle: str) -> dict:
    return {
        "estado": estado,
        "prediccion": None,
        "puntuaciones_no_calibradas": None,
        "detalle": detalle,
        "aviso": "Sin clasificación. El prototipo no informa riesgo de TDAH ni un diagnóstico.",
        "umbral": "No se aplicó un umbral de decisión clínica.",
    }


def _matriz(filas: list[dict]):
    completas = []
    omitidos = []
    for fila in filas:
        mapa = {item["nombre"]: item for item in fila["caracteristicas"]}
        if any(not mapa.get(nombre, {}).get("estimable") for nombre in MODELO_CARACTERISTICAS):
            omitidos.append(
                {
                    "participante": fila["participante"],
                    "motivo": "Alguna característica del vector quedó no estimable. No se imputó.",
                }
            )
            continue
        completas.append(fila)
    if not completas:
        return [], np.zeros((0, 0)), np.asarray([]), [], omitidos
    nombres = list(MODELO_CARACTERISTICAS)
    matriz = np.asarray(
        [[float(next(item["valor"] for item in fila["caracteristicas"] if item["nombre"] == nombre)) for nombre in nombres] for fila in completas],
        dtype=np.float64,
    )
    etiquetas = np.asarray([fila["patron"] for fila in completas])
    participantes = [fila["participante"] for fila in completas]
    return nombres, matriz, etiquetas, participantes, omitidos


def _agregar(listas: list[list[dict]]) -> list[dict]:
    nombres = [item["nombre"] for item in listas[0]]
    agregadas = []
    for nombre in nombres:
        versiones = [next(item for item in lista if item["nombre"] == nombre) for lista in listas]
        if any(not item["estimable"] for item in versiones):
            base = dict(versiones[0])
            base["estimable"] = False
            base["valor"] = None
            base["motivo"] = "En alguna sesión del mismo participante la característica no fue estimable. No se promedió con ceros."
            agregadas.append(base)
        else:
            base = dict(versiones[0])
            base["valor"] = float(np.mean([item["valor"] for item in versiones]))
            agregadas.append(base)
    return agregadas


def _tubo(c_valor: float, semilla: int) -> Pipeline:
    return Pipeline(
        steps=[
            ("escalador", StandardScaler()),
            (
                "clasificador",
                LogisticRegression(C=float(c_valor), solver="lbfgs", max_iter=1000, random_state=semilla),
            ),
        ]
    )


def _mayoria(etiquetas: np.ndarray, n: int) -> np.ndarray:
    valores, cuentas = np.unique(etiquetas, return_counts=True)
    orden = np.lexsort((valores.astype(str), -cuentas))
    clase = valores[orden[0]]
    return np.asarray([clase] * n)

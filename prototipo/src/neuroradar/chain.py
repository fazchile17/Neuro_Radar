"""Cadena de análisis y utilidades de hash. No entrena al consultar un registro."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime
from zoneinfo import ZoneInfo

from neuroradar import __version__
from neuroradar.config import AppConfig
from neuroradar.features.extract import extraer
from neuroradar.modeling.evaluate import clasificar
from neuroradar.preprocessing.pipeline import procesar
from neuroradar.reports.figures import figura_png, serie_grafico
from neuroradar.schemas.models import RegistroEEG


def hash_registro(registro: RegistroEEG) -> str:
    resumen = hashlib.sha256()
    resumen.update(registro.meta.model_dump_json().encode("utf-8"))
    resumen.update(registro.datos_v.tobytes())
    return resumen.hexdigest()


def marca_tiempo() -> dict:
    try:
        zona = ZoneInfo("America/Santiago")
        ahora = datetime.now(zona)
        nombre = "America/Santiago"
    except Exception:
        ahora = datetime.now().astimezone()
        nombre = str(ahora.tzinfo)
    return {"fecha_hora": ahora.isoformat(timespec="seconds"), "zona": nombre}


def analizar(registro: RegistroEEG, cfg: AppConfig, modelo: dict | None = None) -> dict:
    procesado = procesar(registro, cfg)
    caracteristicas = extraer(registro, procesado, cfg)
    clasificacion = clasificar(registro, procesado, caracteristicas, modelo, cfg)
    return {
        "grafico": serie_grafico(registro, procesado),
        "figura_png_base64": figura_png(registro, procesado),
        "version_software": __version__,
        "version_configuracion": cfg.config_version,
        "version_esquema": registro.meta.schema_version,
        "hash_registro": hash_registro(registro),
        "metadatos": json.loads(registro.meta.model_dump_json()),
        "calidad": procesado["calidad"],
        "referencia": procesado["referencia"],
        "ica": procesado["ica"],
        "filtro": procesado["filtro"],
        "epocas": procesado["epocas"],
        "limitaciones": procesado["limitaciones"],
        "decisiones": _decisiones_texto(procesado["decisiones"]),
        "caracteristicas": caracteristicas,
        "clasificacion": clasificacion,
        "conducta": _conducta(caracteristicas),
        "aviso": _aviso(registro),
    }


def _decisiones_texto(decisiones: list[dict]) -> list[dict]:
    salida = []
    for decision in decisiones:
        detalle = decision["detalle"]
        if not isinstance(detalle, str):
            detalle = json.dumps(detalle, ensure_ascii=False, default=str)
        salida.append({"paso": decision["paso"], "detalle": detalle})
    return salida


def _conducta(caracteristicas: list[dict]) -> dict:
    por_nombre = {item["nombre"]: item for item in caracteristicas}
    return {
        "rt_sd": por_nombre.get("rt_sd"),
        "rt_cv": por_nombre.get("rt_cv"),
        "nota": "La variabilidad de reacción sólo existe si el registro trae respuestas Go alineadas a su propio reloj.",
    }


def _aviso(registro: RegistroEEG) -> str:
    if registro.meta.origen == "sintetico":
        return "DEMOSTRACIÓN CON DATOS SINTÉTICOS. No permite conclusiones clínicas."
    return (
        "Análisis técnico local. No hay un modelo validado para este origen: "
        "la clasificación se abstiene. No es un registro clínico interpretado."
    )

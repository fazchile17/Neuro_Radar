"""Contratos versionados de registro, eventos y metadatos."""

from __future__ import annotations

import math
import re
from typing import Literal

import numpy as np
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from neuroradar.errors import EntradaInvalida

SCHEMA_VERSION = "1.0.0"
PARTICIPANT_RE = re.compile(r"^P[0-9]{4,8}$")
SESSION_RE = re.compile(r"^S[0-9]{2,4}$")
RUT_RE = re.compile(r"\d{1,2}\.\d{3}\.\d{3}-[\dkK]")
UNIT_SCALE = {"V": 1.0, "mV": 1e-3, "uV": 1e-6, "µV": 1e-6, "μV": 1e-6}
ORIGIN = Literal["sintetico", "publico", "real"]
CHANNEL_TYPE = Literal["eeg", "eog", "emg", "stim", "misc", "mastoid"]


class Evento(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ensayo: str = Field(min_length=1, max_length=32)
    codigo: str = Field(min_length=1, max_length=64)
    muestra: int = Field(ge=0)
    tiempo_s: float
    reloj: str = Field(min_length=1, max_length=64)

    @field_validator("tiempo_s")
    @classmethod
    def _tiempo_finito(cls, value: float) -> float:
        if not math.isfinite(value) or value < 0:
            raise ValueError("El tiempo del evento debe ser finito y no negativo.")
        return value


class Anotacion(BaseModel):
    model_config = ConfigDict(extra="forbid")

    inicio_muestra: int = Field(ge=0)
    fin_muestra: int = Field(ge=0)
    codigo: str = Field(min_length=1, max_length=64)
    detalle: str = Field(default="", max_length=300)

    @model_validator(mode="after")
    def _orden(self):
        if self.fin_muestra < self.inicio_muestra:
            raise ValueError("La anotación termina antes de empezar.")
        return self


class MetadatosEEG(BaseModel):
    """Metadatos obligatorios. Los identificadores son seudónimos, sin nombre ni RUT."""

    model_config = ConfigDict(extra="forbid")

    schema_version: Literal["1.0.0"]
    participante_id: str
    sesion_id: str
    origen: ORIGIN
    frecuencia_hz: float
    unidad_amplitud: str
    nombres_canales: list[str]
    tipos_canales: list[CHANNEL_TYPE]
    referencia_declarada: str = Field(min_length=1, max_length=120)
    origen_temporal: str = Field(min_length=1, max_length=80)
    desfase_reloj_s: float = 0.0
    eventos: list[Evento]
    anotaciones: list[Anotacion]
    procedencia_etiquetas: str = Field(min_length=8, max_length=400)
    patron_artificial: Literal["A", "B", "C"] | None = None
    uso: Literal["evaluacion", "fixture_tecnico", "compuerta_dominio"] = "evaluacion"
    es_persona: bool = False
    procedencia_autorizada: bool = False
    licencia: str = Field(min_length=3, max_length=240)
    semilla: int | None = None
    montaje_declarado: str | None = None
    nota: str = Field(default="", max_length=400)

    @field_validator("participante_id")
    @classmethod
    def _participante(cls, value: str) -> str:
        if not PARTICIPANT_RE.match(value):
            raise ValueError(
                "El participante debe ser un seudónimo P seguido de 4 a 8 dígitos, sin nombre ni RUT."
            )
        return value

    @field_validator("sesion_id")
    @classmethod
    def _sesion(cls, value: str) -> str:
        if not SESSION_RE.match(value):
            raise ValueError("La sesión debe tener la forma S seguida de 2 a 4 dígitos.")
        return value

    @field_validator("frecuencia_hz")
    @classmethod
    def _fs(cls, value: float) -> float:
        if not math.isfinite(value) or value <= 0 or value > 10_000:
            raise ValueError("La frecuencia de muestreo debe ser finita, positiva y razonable.")
        return value

    @field_validator("unidad_amplitud")
    @classmethod
    def _unidad(cls, value: str) -> str:
        if value not in UNIT_SCALE:
            raise ValueError(
                "Unidad de amplitud desconocida. Use V, mV o uV. "
                "No se aceptan cuentas del conversor ni unidades sin convertir."
            )
        return value

    @field_validator("nota", "procedencia_etiquetas", "referencia_declarada")
    @classmethod
    def _sin_rut(cls, value: str) -> str:
        if RUT_RE.search(value):
            raise ValueError("El metadato parece contener un RUT. No se admite en el prototipo.")
        return value

    @model_validator(mode="after")
    def _coherencia(self):
        if len(self.nombres_canales) != len(self.tipos_canales):
            raise ValueError("Los nombres y los tipos de canal no coinciden.")
        if len(self.nombres_canales) == 0:
            raise ValueError("Faltan los canales del registro.")
        if len(set(self.nombres_canales)) != len(self.nombres_canales):
            raise ValueError("Hay canales repetidos.")
        if self.patron_artificial is not None and self.origen != "sintetico":
            raise ValueError(
                "Un patrón artificial A/B/C sólo puede etiquetar un origen sintético."
            )
        if self.uso == "evaluacion" and self.origen == "sintetico" and self.patron_artificial is None:
            raise ValueError(
                "Un registro sintético de evaluación necesita patrón artificial A, B o C."
            )
        if self.es_persona and not self.procedencia_autorizada:
            raise ValueError(
                "Un registro de persona exige procedencia autorizada explícita. "
                "Este prototipo no inventa consentimientos."
            )
        if self.origen == "real" and self.uso != "compuerta_dominio" and not self.procedencia_autorizada:
            raise ValueError(
                "El origen real requiere procedencia autorizada, o marcarse como compuerta de dominio."
            )
        if any(codigo.lower() in {"tdah", "tea", "dsm-5", "icd-11"} for codigo in _codigos(self)):
            raise ValueError(
                "No se aceptan etiquetas clínicas como códigos de evento. "
                "DSM-5 e ICD-11 no se infieren del registro."
            )
        return self


def _codigos(meta: MetadatosEEG) -> list[str]:
    return [ev.codigo for ev in meta.eventos]


class RegistroEEG:
    """Señal en voltios y metadatos validados. No rellena faltantes con cero."""

    def __init__(self, meta: MetadatosEEG, datos_v: np.ndarray):
        array = np.asarray(datos_v, dtype=np.float64)
        if array.ndim != 2:
            raise EntradaInvalida("La señal debe ser una matriz canales × muestras.")
        if array.shape[0] != len(meta.nombres_canales):
            raise EntradaInvalida("El número de canales no coincide con los metadatos.")
        if array.shape[1] < 1:
            raise EntradaInvalida("El registro no tiene muestras.")
        for evento in meta.eventos:
            if evento.muestra >= array.shape[1]:
                raise EntradaInvalida(
                    f"El evento {evento.ensayo}/{evento.codigo} apunta fuera de la señal."
                )
        self.meta = meta
        self.datos_v = array

    @property
    def fs(self) -> float:
        return float(self.meta.frecuencia_hz)

    @property
    def n_canales(self) -> int:
        return int(self.datos_v.shape[0])

    @property
    def n_muestras(self) -> int:
        return int(self.datos_v.shape[1])

    @property
    def duracion_s(self) -> float:
        return self.n_muestras / self.fs

    def indice(self, nombre: str) -> int:
        return self.meta.nombres_canales.index(nombre)

    def escala_a_voltios(self) -> float:
        return UNIT_SCALE[self.meta.unidad_amplitud]


def validar_metadatos(payload: dict) -> MetadatosEEG:
    try:
        return MetadatosEEG.model_validate(payload)
    except Exception as exc:
        raise EntradaInvalida(f"Metadatos incompletos o inválidos: {exc}") from exc


def convertir_a_voltios(valores: np.ndarray, unidad: str) -> np.ndarray:
    if unidad not in UNIT_SCALE:
        raise EntradaInvalida(
            f"Unidad de amplitud desconocida: {unidad}. Use V, mV o uV."
        )
    datos = np.asarray(valores, dtype=np.float64)
    return datos * UNIT_SCALE[unidad]

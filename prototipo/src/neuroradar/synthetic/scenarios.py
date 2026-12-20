"""Escenarios de la demostración local."""

from __future__ import annotations

from neuroradar.schemas.models import RegistroEEG
from neuroradar.synthetic.generate import generar_registro

ESCENARIOS = (
    "limpio",
    "artefactado",
    "canales_insuficientes",
    "eventos_ausentes",
    "dominio_incompatible",
)


def generar_escenario(nombre: str, *, semilla: int = 20261022) -> RegistroEEG:
    if nombre not in ESCENARIOS:
        raise KeyError(f"Escenario desconocido: {nombre}")
    if nombre == "limpio":
        return generar_registro(
            participante_id="P0101",
            patron="A",
            semilla=semilla,
            uso="evaluacion",
            nota="Escenario limpio: señal sintética con mastoides, eventos y patrón artificial A.",
        )
    if nombre == "artefactado":
        return generar_registro(
            participante_id="P0102",
            patron="A",
            semilla=semilla + 3,
            uso="fixture_tecnico",
            artefactos=("nan", "plano", "saturado", "red"),
            nota="Escenario con NaN, canal plano, saturación y ruido de red. Sigue siendo sintético.",
        )
    if nombre == "canales_insuficientes":
        return generar_registro(
            participante_id="P0103",
            patron=None,
            semilla=semilla + 5,
            uso="fixture_tecnico",
            canales=["O1"],
            incluir_mastoides=False,
            incluir_eventos=False,
            nota="Sólo un canal occipital. No se inventan regiones frontales ni parietales.",
        )
    if nombre == "eventos_ausentes":
        return generar_registro(
            participante_id="P0104",
            patron="B",
            semilla=semilla + 7,
            uso="fixture_tecnico",
            incluir_eventos=False,
            nota="Registro sin marcadores de estímulo. No se fabrican eventos.",
        )
    return generar_registro(
        participante_id="P0901",
        patron=None,
        semilla=semilla + 11,
        uso="compuerta_dominio",
        origen="real",
        incluir_eventos=False,
        nota=(
            "Compuerta de dominio: la forma de onda es fabricada y no pertenece a una persona. "
            "El origen se marca como real para comprobar que el modelo sintético se abstiene."
        ),
    )

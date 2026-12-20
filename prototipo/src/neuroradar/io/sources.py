"""Fuentes de EEG: contrato, reproductor de fixtures y adaptador de hardware pendiente."""

from __future__ import annotations

from typing import Protocol

from neuroradar.errors import HardwarePendiente
from neuroradar.schemas.models import RegistroEEG


class FuenteEEG(Protocol):
    def leer(self) -> RegistroEEG:
        """Devuelve un registro completo respetando el reloj declarado en los metadatos."""


class ReproductorFixtures:
    """Entrega muestras según el reloj de los datos, no según un reloj inventado.

    `reloj` es una función que devuelve segundos monotónicos. En pruebas se sustituye.
    """

    def __init__(self, registro: RegistroEEG, reloj=None):
        self.registro = registro
        self._reloj = reloj or _reloj_datos
        self._inicio = None
        self._cursor = 0

    def leer(self) -> RegistroEEG:
        self._avanzar_hasta_el_final()
        return self.registro

    def muestras_disponibles(self) -> int:
        if self._inicio is None:
            self._inicio = float(self._reloj())
        transcurrido = float(self._reloj()) - self._inicio
        debidas = int(transcurrido * self.registro.fs) + 1
        debidas = max(0, min(self.registro.n_muestras, debidas))
        nuevas = debidas - self._cursor
        self._cursor = debidas
        return max(0, nuevas)

    def _avanzar_hasta_el_final(self) -> None:
        if self._inicio is None:
            self._inicio = float(self._reloj())
        self._cursor = self.registro.n_muestras


def _reloj_datos() -> float:
    # El reloj por defecto no espera tiempo real: una prueba o un lote lee el fixture completo.
    return 1e12


class AdaptadorHardware:
    """Marcador explícito de una adquisición no probada."""

    estado = "pendiente"
    dispositivo = None

    def leer(self) -> RegistroEEG:
        raise HardwarePendiente(
            "Adquisición de hardware pendiente: no hay un dispositivo EEG verificado en este equipo. "
            "Este adaptador no representa una captura real."
        )

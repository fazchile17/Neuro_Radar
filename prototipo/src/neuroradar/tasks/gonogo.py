"""Tarea experimental Go/NoGo propia. No es TOVA ni una prueba clínica validada."""

from __future__ import annotations

import math
import time
import uuid
from dataclasses import dataclass, field

import numpy as np

from neuroradar.errors import EntradaInvalida


@dataclass
class Ensayo:
    indice: int
    tipo: str
    practica: bool
    inicio_s: float | None = None
    rt_s: float | None = None
    resultado: str | None = None


@dataclass
class SesionGoNoGo:
    semilla: int
    proporcion_go: float
    ventana_respuesta_s: float
    rt_min_s: float
    ensayos: list[Ensayo]
    id_sesion: str = field(default_factory=lambda: uuid.uuid4().hex)
    cursor: int = 0
    reloj: str = "monotonic"
    cancelada: bool = False
    _abierta: bool = False
    _t0: float | None = None

    def presentar(self, ahora: float | None = None) -> Ensayo:
        if self.cancelada:
            raise EntradaInvalida("La sesión fue cancelada. No se presentan más ensayos.")
        if self.cursor >= len(self.ensayos):
            raise EntradaInvalida("No quedan ensayos en la sesión.")
        ensayo = self.ensayos[self.cursor]
        if ensayo.inicio_s is not None and ensayo.resultado is None:
            raise EntradaInvalida("Hay un ensayo abierto. Cierra la respuesta antes de avanzar.")
        if ahora is None:
            marca = time.monotonic()
        else:
            marca = float(ahora)
            if not math.isfinite(marca):
                raise EntradaInvalida("El reloj de presentación debe ser un número finito.")
        if self._t0 is None:
            self._t0 = marca
        ensayo.inicio_s = marca - self._t0
        self._abierta = True
        return ensayo

    def cancelar(self) -> None:
        self.cancelada = True
        self._abierta = False

    def responder(self, indice: int, rt_s: float | None, *, omitido: bool = False) -> Ensayo:
        if self.cancelada or self.cursor >= len(self.ensayos):
            raise EntradaInvalida("La sesión ya terminó. No se aceptan más respuestas.")
        if isinstance(indice, bool) or not isinstance(indice, int) or indice < 0 or indice >= len(self.ensayos):
            raise EntradaInvalida(
                "El índice queda fuera de la sesión. No hay un ensayo con ese número."
            )
        if indice != self.cursor:
            raise EntradaInvalida(
                "La respuesta no corresponde al ensayo abierto. No se reasigna a otro ensayo."
            )
        ensayo = self.ensayos[indice]
        if ensayo.inicio_s is None:
            raise EntradaInvalida("No se puede responder un ensayo que no se ha presentado.")
        if ensayo.resultado is not None:
            raise EntradaInvalida("Ese ensayo ya tiene una respuesta registrada.")
        if rt_s is not None:
            try:
                rt_s = float(rt_s)
            except (TypeError, ValueError) as exc:
                raise EntradaInvalida("El tiempo de reacción debe ser un número finito.") from exc
            if not math.isfinite(rt_s):
                raise EntradaInvalida("El tiempo de reacción debe ser un número finito.")
            if rt_s < 0:
                raise EntradaInvalida("El tiempo de reacción no puede ser negativo.")
        if omitido or rt_s is None:
            ensayo.rt_s = None
            ensayo.resultado = "omision" if ensayo.tipo == "go" else "rechazo_correcto"
        else:
            if rt_s < self.rt_min_s:
                ensayo.rt_s = float(rt_s)
                ensayo.resultado = "anticipacion"
            elif rt_s > self.ventana_respuesta_s:
                ensayo.rt_s = float(rt_s)
                ensayo.resultado = "fuera_de_ventana"
            elif ensayo.tipo == "go":
                ensayo.rt_s = float(rt_s)
                ensayo.resultado = "acierto"
            else:
                ensayo.rt_s = float(rt_s)
                ensayo.resultado = "comision"
        self._abierta = False
        self.cursor += 1
        return ensayo

    def metricas(self) -> dict:
        utiles = [ensayo for ensayo in self.ensayos if not ensayo.practica and ensayo.resultado]
        go = [ensayo for ensayo in utiles if ensayo.tipo == "go"]
        nogo = [ensayo for ensayo in utiles if ensayo.tipo == "nogo"]
        aciertos = [ensayo for ensayo in go if ensayo.resultado == "acierto"]
        rts = [float(ensayo.rt_s) for ensayo in aciertos if ensayo.rt_s is not None]
        omisiones = sum(1 for ensayo in go if ensayo.resultado in {"omision", "fuera_de_ventana"})
        comisiones = sum(1 for ensayo in nogo if ensayo.resultado == "comision")
        media = float(np.mean(rts)) if rts else None
        sd = float(np.std(rts, ddof=1)) if len(rts) >= 2 else None
        cv = float(sd / media) if sd is not None and media and media > 0 else None
        return {
            "n_go": len(go),
            "n_nogo": len(nogo),
            "aciertos": len(aciertos),
            "omisiones": omisiones,
            "comisiones": comisiones,
            "rechazos_correctos": sum(1 for ensayo in nogo if ensayo.resultado == "rechazo_correcto"),
            "rt_media_s": media,
            "rt_sd_s": sd,
            "rt_cv": cv,
            "reloj": (
                "Si la respuesta llega desde el navegador, el tiempo de reacción lo mide el reloj "
                "performance.now del cliente entre el dibujo del estímulo y la tecla. "
                "El inicio que guarda el servidor es el de la petición, no el instante exacto en pantalla. "
                "Ninguno de los dos está sincronizado con un EEG físico."
            ),
            "ventana_respuesta_s": self.ventana_respuesta_s,
            "advertencia": (
                "Tarea Go/NoGo experimental propia. No es TOVA ni un test clínico validado."
            ),
        }

    def exportar_eventos(self) -> dict:
        return {
            "id_sesion": self.id_sesion,
            "semilla": self.semilla,
            "proporcion_go": self.proporcion_go,
            "reloj": (
                "rt_s del navegador: performance.now del cliente. "
                "inicio_s del servidor: reloj monotónico de la petición de presentación, "
                "no el timestamp exacto del estímulo mostrado. Sin sincronía EEG."
            ),
            "ventana_respuesta_s": self.ventana_respuesta_s,
            "cancelada": self.cancelada,
            "advertencia": "Exportación conductual sin datos personales y sin sincronía EEG.",
            "eventos": [
                {
                    "ensayo": f"T{ensayo.indice:03d}",
                    "tipo": ensayo.tipo,
                    "practica": ensayo.practica,
                    "inicio_s": ensayo.inicio_s,
                    "rt_s": ensayo.rt_s,
                    "resultado": ensayo.resultado,
                }
                for ensayo in self.ensayos
            ],
            "metricas": self.metricas(),
        }


def planificar_ensayos(
    n: int,
    *,
    semilla: int,
    proporcion_go: float = 0.7,
    practica: int = 0,
    isi_s: float = 1.5,
    inicio_s: float = 0.0,
) -> list[Ensayo]:
    if n < 1:
        raise EntradaInvalida("La tarea necesita al menos un ensayo.")
    if not 0 < proporcion_go < 1:
        raise EntradaInvalida("La proporción Go debe estar entre 0 y 1.")
    rng = np.random.default_rng(semilla)
    ensayos = []
    for indice in range(n):
        tipo = "go" if float(rng.random()) < proporcion_go else "nogo"
        ensayos.append(
            Ensayo(
                indice=indice,
                tipo=tipo,
                practica=indice < practica,
                inicio_s=inicio_s + indice * isi_s,
            )
        )
    return ensayos


def nueva_sesion(
    *,
    semilla: int,
    n_ensayos: int = 20,
    proporcion_go: float = 0.7,
    practica: int = 4,
    ventana_respuesta_s: float = 1.0,
    rt_min_s: float = 0.1,
) -> SesionGoNoGo:
    planes = planificar_ensayos(
        n_ensayos,
        semilla=semilla,
        proporcion_go=proporcion_go,
        practica=practica,
        isi_s=0.0,
        inicio_s=0.0,
    )
    for ensayo in planes:
        ensayo.inicio_s = None
    return SesionGoNoGo(
        semilla=semilla,
        proporcion_go=proporcion_go,
        ventana_respuesta_s=ventana_respuesta_s,
        rt_min_s=rt_min_s,
        ensayos=planes,
    )


def simular_respuestas(
    ensayos: list[Ensayo],
    rng: np.random.Generator,
    *,
    rt_media_s: float,
    rt_sd_s: float,
    tasa_omision: float,
    tasa_comision: float,
    ventana_s: float,
    rt_min_s: float,
) -> list[dict]:
    """Genera eventos de una sesión ya anclada al reloj de las muestras."""

    eventos = []
    for ensayo in ensayos:
        if ensayo.inicio_s is None:
            raise EntradaInvalida("El ensayo simulado no tiene inicio en el reloj de datos.")
        eventos.append(
            {
                "ensayo": f"T{ensayo.indice:03d}",
                "codigo": "estimulo_go" if ensayo.tipo == "go" else "estimulo_nogo",
                "tiempo_s": float(ensayo.inicio_s),
            }
        )
        if ensayo.practica:
            continue
        if ensayo.tipo == "go":
            if float(rng.random()) < tasa_omision:
                continue
            rt = float(rng.normal(rt_media_s, rt_sd_s))
            rt = min(max(rt, rt_min_s), ventana_s - 0.01)
            eventos.append(
                {
                    "ensayo": f"T{ensayo.indice:03d}",
                    "codigo": "respuesta",
                    "tiempo_s": float(ensayo.inicio_s) + rt,
                }
            )
        elif float(rng.random()) < tasa_comision:
            rt = float(rng.normal(rt_media_s, max(rt_sd_s, 0.02)))
            rt = min(max(rt, rt_min_s), ventana_s - 0.01)
            eventos.append(
                {
                    "ensayo": f"T{ensayo.indice:03d}",
                    "codigo": "respuesta",
                    "tiempo_s": float(ensayo.inicio_s) + rt,
                }
            )
    return eventos

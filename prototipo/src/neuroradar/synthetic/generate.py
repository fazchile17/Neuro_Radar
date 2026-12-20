"""Generador determinista de EEG sintético.

Los patrones A, B y C son diferencias artificiales de amplitud, sincronía y conducta.
No representan subtipos clínicos ni diagnósticos.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from neuroradar.schemas.models import RegistroEEG, validar_metadatos
from neuroradar.tasks.gonogo import Ensayo, planificar_ensayos, simular_respuestas

UV = 1e-6
CANALES_BASE = ["Fp1", "Fp2", "F3", "F4", "C3", "C4", "P3", "P4"]
FRONTALES = {"Fp1", "Fp2", "Fz", "F3", "F4", "F7", "F8", "AF3", "AF4", "AFz"}
PARIETALES = {"Pz", "P3", "P4", "P7", "P8", "CP1", "CP2", "CPz"}
MASROIDES = ["M1", "M2"]

DESCRIPCION_PATRONES = (
    "Cada clase suma senoides de amplitud conocida y una fase propia del participante, "
    "más ruido gaussiano. A acentúa beta frontal 18 Hz, theta parietal en fase y RT poco variable. "
    "B acentúa theta frontal 6 Hz, frecuencias parietales distintas y RT más variable. "
    "C acentúa 8 Hz (banda 5,5–10,5 Hz) y una sincronía parietal intermedia. "
    "Las señales de una misma clase no son copias: cambian fase, amplitud y ruido con la semilla."
)


@dataclass(frozen=True)
class Receta:
    beta_uv: float
    theta_uv: float
    utla_uv: float
    sincronia: str
    rt_media_s: float
    rt_sd_s: float
    omision: float
    comision: float


RECETAS = {
    "A": Receta(14.0, 3.0, 3.0, "alta", 0.32, 0.025, 0.02, 0.02),
    "B": Receta(2.5, 14.0, 3.5, "baja", 0.48, 0.12, 0.08, 0.15),
    "C": Receta(5.0, 5.0, 14.0, "media", 0.38, 0.05, 0.04, 0.06),
}


def generar_registro(
    *,
    participante_id: str = "P0001",
    sesion_id: str = "S01",
    patron: str | None = "A",
    semilla: int = 20261022,
    fs: float = 250.0,
    duracion_s: float = 36.0,
    canales: list[str] | None = None,
    incluir_mastoides: bool = True,
    incluir_eventos: bool = True,
    artefactos: tuple[str, ...] = (),
    uso: str = "evaluacion",
    origen: str = "sintetico",
    desfase_declarado_s: float = 0.0,
    desfase_no_declarado_s: float = 0.0,
    nota: str = "",
) -> RegistroEEG:
    if origen == "sintetico" and uso == "evaluacion" and patron not in RECETAS:
        raise ValueError("El registro de evaluación necesita un patrón artificial A, B o C.")
    receta = RECETAS.get(patron) if patron in RECETAS else RECETAS["A"]
    nombres = list(canales or CANALES_BASE)
    if incluir_mastoides:
        for mastoide in MASROIDES:
            if mastoide not in nombres:
                nombres.append(mastoide)
    tipos = ["mastoid" if nombre in MASROIDES else "eeg" for nombre in nombres]
    n = int(round(duracion_s * fs))
    t = np.arange(n) / fs
    rng = np.random.default_rng(int(semilla) % (2**32))
    datos = np.zeros((len(nombres), n), dtype=np.float64)
    for indice, nombre in enumerate(nombres):
        if nombre in MASROIDES:
            datos[indice] = rng.normal(0.0, 1.0 * UV, size=n)
            continue
        datos[indice] = rng.normal(0.0, 1.5 * UV, size=n)
        if nombre in FRONTALES and patron in RECETAS:
            fase = float(rng.uniform(0, 2 * np.pi))
            jitter = float(rng.uniform(0.92, 1.08))
            datos[indice] += jitter * receta.beta_uv * UV * np.sin(2 * np.pi * 18.0 * t + fase)
            datos[indice] += jitter * receta.theta_uv * UV * np.sin(2 * np.pi * 6.0 * t + fase / 2)
            datos[indice] += jitter * receta.utla_uv * UV * np.sin(2 * np.pi * 8.0 * t + fase / 3)
        elif nombre in PARIETALES and patron in RECETAS:
            datos[indice] += _parietal(nombre, receta.sincronia, t, rng)
    _aplicar_artefactos(datos, nombres, t, artefactos)
    eventos, anotaciones = _eventos(
        receta if patron in RECETAS else None,
        rng,
        fs=fs,
        n=n,
        duracion_s=duracion_s,
        incluir_eventos=incluir_eventos and patron in RECETAS,
        desfase_declarado_s=desfase_declarado_s,
        desfase_no_declarado_s=desfase_no_declarado_s,
    )
    if "discontinuidad" in artefactos:
        corte = n // 2
        datos[:, corte:] += 250 * UV
        anotaciones.append(
            {
                "inicio_muestra": corte,
                "fin_muestra": corte,
                "codigo": "discontinuidad",
                "detalle": "Salto insertado por el generador para probar el filtro por segmentos.",
            }
        )
    meta = validar_metadatos(
        {
            "schema_version": "1.0.0",
            "participante_id": participante_id,
            "sesion_id": sesion_id,
            "origen": origen,
            "frecuencia_hz": fs,
            "unidad_amplitud": "uV",
            "nombres_canales": nombres,
            "tipos_canales": tipos,
            "referencia_declarada": "comun_del_generador",
            "origen_temporal": "muestra_0",
            "desfase_reloj_s": desfase_declarado_s,
            "eventos": eventos,
            "anotaciones": anotaciones,
            "procedencia_etiquetas": (
                "Etiqueta artificial asignada por el generador, no por un profesional ni por las propias características. "
                "Los patrones A/B/C no son diagnósticos."
            ),
            "patron_artificial": patron if origen == "sintetico" else None,
            "uso": uso,
            "es_persona": False,
            "procedencia_autorizada": False,
            "licencia": "Generado localmente para demostración de software. No es un dato personal ni un registro clínico.",
            "semilla": int(semilla),
            "montaje_declarado": None,
            "nota": nota,
        }
    )
    return RegistroEEG(meta, datos)


def generar_dataset(
    *,
    n_por_clase: int = 5,
    semilla: int = 20261022,
    fs: float = 250.0,
    duracion_s: float = 36.0,
    incluir_mastoides: bool = True,
) -> list[RegistroEEG]:
    registros = []
    correlativo = 1
    for patron in ("A", "B", "C"):
        for _ in range(n_por_clase):
            registros.append(
                generar_registro(
                    participante_id=f"P{correlativo:04d}",
                    patron=patron,
                    semilla=semilla + correlativo * 97,
                    fs=fs,
                    duracion_s=duracion_s,
                    incluir_mastoides=incluir_mastoides,
                )
            )
            correlativo += 1
    return registros


def manifiesto_sintetico(registros: list[RegistroEEG], *, semilla: int) -> dict:
    return {
        "origen": "sintetico",
        "licencia": "Generado localmente para demostración de software. No hay licencia de datos clínicos porque no son datos de personas.",
        "etiquetas": "Patrones artificiales A, B y C. No son subtipos clínicos ni categorías DSM-5 o ICD-11.",
        "procedencia_etiquetas": "Parámetro del generador, independiente del clasificador.",
        "semilla_base": semilla,
        "descripcion_patrones": DESCRIPCION_PATRONES,
        "n_registros": len(registros),
        "participantes": [reg.meta.participante_id for reg in registros],
        "patrones": [reg.meta.patron_artificial for reg in registros],
        "es_persona": False,
    }


def senal_sinusoidal(
    *,
    frecuencia_hz: float,
    amplitud_v: float,
    fs: float = 250.0,
    duracion_s: float = 40.0,
    canal: str = "F3",
    canales_extra: list[str] | None = None,
    con_eventos: bool = True,
    semilla: int = 7,
) -> RegistroEEG:
    nombres = [canal, *(canales_extra or [])]
    n = int(round(duracion_s * fs))
    t = np.arange(n) / fs
    datos = np.zeros((len(nombres), n), dtype=np.float64)
    datos[0] = amplitud_v * np.sin(2 * np.pi * frecuencia_hz * t)
    rng = np.random.default_rng(semilla)
    for indice in range(1, len(nombres)):
        datos[indice] = rng.normal(0.0, 0.2e-6, size=n)
    eventos = []
    if con_eventos:
        inicio = 6.0
        while inicio < duracion_s - 6.5:
            muestra = int(round(inicio * fs))
            eventos.append(
                {
                    "ensayo": f"T{len(eventos):03d}",
                    "codigo": "estimulo_go",
                    "muestra": muestra,
                    "tiempo_s": muestra / fs,
                    "reloj": "muestra_0",
                }
            )
            if len(eventos) % 2 == 1:
                rt = 0.3
                muestra_r = int(round((inicio + rt) * fs))
                eventos.append(
                    {
                        "ensayo": eventos[-1]["ensayo"],
                        "codigo": "respuesta",
                        "muestra": muestra_r,
                        "tiempo_s": muestra_r / fs,
                        "reloj": "muestra_0",
                    }
                )
            inicio += 1.5
    meta = validar_metadatos(
        {
            "schema_version": "1.0.0",
            "participante_id": "P8001",
            "sesion_id": "S01",
            "origen": "sintetico",
            "frecuencia_hz": fs,
            "unidad_amplitud": "V",
            "nombres_canales": nombres,
            "tipos_canales": ["eeg"] * len(nombres),
            "referencia_declarada": "comun_del_generador",
            "origen_temporal": "muestra_0",
            "desfase_reloj_s": 0.0,
            "eventos": eventos,
            "anotaciones": [],
            "procedencia_etiquetas": "Sin etiqueta de clase: señal sinusoidal de prueba técnica.",
            "patron_artificial": None,
            "uso": "fixture_tecnico",
            "es_persona": False,
            "procedencia_autorizada": False,
            "licencia": "Señal sintética de prueba, sin datos personales.",
            "semilla": semilla,
            "montaje_declarado": None,
            "nota": "Oscilación de amplitud conocida para verificar el estimador.",
        }
    )
    return RegistroEEG(meta, datos)


def _parietal(nombre: str, sincronia: str, t: np.ndarray, rng: np.random.Generator) -> np.ndarray:
    if sincronia == "alta":
        return 8.0 * UV * np.sin(2 * np.pi * 6.0 * t + 0.4)
    if sincronia == "baja":
        frecuencia = 5.6 if nombre.endswith("3") or nombre == "P3" else 7.1
        fase = float(rng.uniform(0, 2 * np.pi))
        return 8.0 * UV * np.sin(2 * np.pi * frecuencia * t + fase)
    deriva = 0.9 * np.sin(2 * np.pi * 0.35 * t)
    fase = 0.0 if nombre.endswith("3") or nombre == "P3" else 0.6
    return 8.0 * UV * np.sin(2 * np.pi * 6.0 * t + deriva + fase)


def _aplicar_artefactos(datos: np.ndarray, nombres: list[str], t: np.ndarray, artefactos: tuple[str, ...]) -> None:
    eeg = [indice for indice, nombre in enumerate(nombres) if nombre not in MASROIDES]
    if "nan" in artefactos and eeg:
        datos[eeg[0], :] = np.nan
    if "plano" in artefactos and len(eeg) > 1:
        datos[eeg[1], :] = 0.0
    if "saturado" in artefactos and len(eeg) > 2:
        datos[eeg[2], :] = 800 * UV
    if "saturado" in artefactos and len(eeg) > 3:
        datos[eeg[3], :] = -700 * UV
    if "red" in artefactos and len(eeg) > 4:
        datos[eeg[4], :] += 40 * UV * np.sin(2 * np.pi * 50.0 * t)


def _eventos(
    receta: Receta | None,
    rng: np.random.Generator,
    *,
    fs: float,
    n: int,
    duracion_s: float,
    incluir_eventos: bool,
    desfase_declarado_s: float,
    desfase_no_declarado_s: float,
) -> tuple[list[dict], list[dict]]:
    if not incluir_eventos or receta is None:
        return [], []
    inicio = 6.0
    fin = duracion_s - 6.5
    if fin - inicio < 1.5:
        return [], []
    n_ensayos = int((fin - inicio) / 1.5)
    planes = planificar_ensayos(
        n_ensayos,
        semilla=int(rng.integers(0, 2**31 - 1)),
        proporcion_go=0.75,
        isi_s=1.5,
        inicio_s=inicio,
    )
    n_go = sum(1 for ensayo in planes if ensayo.tipo == "go")
    for ensayo in planes:
        if n_go >= 8:
            break
        if ensayo.tipo == "nogo":
            ensayo.tipo = "go"
            n_go += 1
    crudos = simular_respuestas(
        planes,
        rng,
        rt_media_s=receta.rt_media_s,
        rt_sd_s=receta.rt_sd_s,
        tasa_omision=receta.omision,
        tasa_comision=receta.comision,
        ventana_s=1.0,
        rt_min_s=0.12,
    )
    eventos = []
    for item in crudos:
        muestra = int(round(item["tiempo_s"] * fs))
        if muestra < 0 or muestra >= n:
            continue
        eventos.append(
            {
                "ensayo": item["ensayo"],
                "codigo": item["codigo"],
                "muestra": muestra,
                "tiempo_s": muestra / fs + desfase_declarado_s + desfase_no_declarado_s,
                "reloj": "muestra_0",
            }
        )
    return eventos, []

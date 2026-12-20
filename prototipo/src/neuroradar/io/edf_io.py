"""Importación EDF mediante MNE, si el paquete está instalado.

No inventa montaje ni eventos: sólo traslada canales, unidades reconocibles y anotaciones presentes.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np

from neuroradar.errors import EntradaInvalida, SoporteEdfNoDisponible
from neuroradar.io.paths import exigir_limites, resolver_ruta_datos
from neuroradar.schemas.models import UNIT_SCALE, Anotacion, Evento, RegistroEEG, validar_metadatos


def mne_disponible() -> bool:
    try:
        import mne  # noqa: F401
    except Exception:
        return False
    return True


def importar_edf(
    ruta: Path,
    *,
    participante_id: str,
    sesion_id: str,
    origen: str,
    procedencia_etiquetas: str,
    licencia: str,
    raiz: Path | None = None,
    limites=None,
    procedencia_autorizada: bool = False,
    es_persona: bool = False,
) -> RegistroEEG:
    if raiz is not None:
        ruta = resolver_ruta_datos(raiz, str(ruta))
    ruta = Path(ruta)
    if ruta.suffix.lower() != ".edf":
        raise EntradaInvalida("El importador EDF sólo acepta archivos .edf.")
    if not ruta.is_file():
        raise EntradaInvalida("No se encontró el archivo EDF indicado.")
    if limites is not None:
        exigir_limites(n_bytes=ruta.stat().st_size, limites=limites)
    try:
        import mne
    except Exception as exc:
        raise SoporteEdfNoDisponible(
            "MNE no está disponible en este entorno. El EDF no se importó y no se simuló su contenido."
        ) from exc
    try:
        raw = mne.io.read_raw_edf(ruta, preload=True, verbose="ERROR")
    except Exception as exc:
        raise EntradaInvalida(f"EDF ilegible o incompatible: {exc}") from exc
    unidades = dict(getattr(raw, "_orig_units", {}) or {})
    desconocidas = []
    for nombre in raw.ch_names:
        unidad = unidades.get(nombre)
        if unidad is None:
            continue
        normalizada = _normalizar_unidad(unidad)
        if normalizada not in UNIT_SCALE and normalizada not in {"V"}:
            desconocidas.append(f"{nombre}:{unidad}")
    if desconocidas:
        raise EntradaInvalida(
            "Hay canales con unidades que este prototipo no convierte: "
            + ", ".join(desconocidas)
        )
    datos = raw.get_data()
    if limites is not None:
        exigir_limites(
            n_muestras=datos.shape[1],
            n_canales=datos.shape[0],
            duracion_s=datos.shape[1] / float(raw.info["sfreq"]),
            limites=limites,
        )
    tipos = []
    for tipo in raw.get_channel_types():
        tipos.append(_tipo_canal(tipo))
    eventos = []
    anotaciones = []
    for indice, anotacion in enumerate(raw.annotations):
        inicio = int(round(float(anotacion["onset"]) * float(raw.info["sfreq"])))
        duracion = int(round(float(anotacion["duration"]) * float(raw.info["sfreq"])))
        codigo = str(anotacion["description"])[:64] or "anotacion"
        anotaciones.append(
            {
                "inicio_muestra": max(0, inicio),
                "fin_muestra": max(0, inicio + max(duracion, 0)),
                "codigo": _codigo_seguro(codigo),
                "detalle": "Anotación presente en el EDF",
            }
        )
        if inicio >= 0:
            eventos.append(
                {
                    "ensayo": f"E{indice:03d}",
                    "codigo": _codigo_seguro(codigo),
                    "muestra": inicio,
                    "tiempo_s": max(0.0, float(anotacion["onset"])),
                    "reloj": "anotacion_edf",
                }
            )
    referencia = "no_declarada_en_edf"
    payload = {
        "schema_version": "1.0.0",
        "participante_id": participante_id,
        "sesion_id": sesion_id,
        "origen": origen,
        "frecuencia_hz": float(raw.info["sfreq"]),
        "unidad_amplitud": "V",
        "nombres_canales": list(raw.ch_names),
        "tipos_canales": tipos,
        "referencia_declarada": referencia,
        "origen_temporal": "inicio_archivo_edf",
        "desfase_reloj_s": 0.0,
        "eventos": eventos,
        "anotaciones": anotaciones,
        "procedencia_etiquetas": procedencia_etiquetas,
        "patron_artificial": None,
        "uso": "compuerta_dominio" if origen != "sintetico" else "fixture_tecnico",
        "es_persona": es_persona,
        "procedencia_autorizada": procedencia_autorizada,
        "licencia": licencia,
        "montaje_declarado": None,
        "nota": "Importación EDF sin inventar montaje. MNE entrega la señal en voltios.",
    }
    meta = validar_metadatos(payload)
    # Evita que una anotación fuera de rango tumbe un archivo con onset ligeramente redondeado.
    n = datos.shape[1]
    meta.eventos = [Evento.model_validate(ev) for ev in meta.model_dump()["eventos"] if ev["muestra"] < n]
    meta.anotaciones = [
        Anotacion.model_validate(an)
        for an in meta.model_dump()["anotaciones"]
        if an["inicio_muestra"] < n
    ]
    return RegistroEEG(meta, np.asarray(datos, dtype=np.float64))


def _normalizar_unidad(unidad: str) -> str:
    texto = unidad.strip()
    reemplazos = {"µV": "uV", "μV": "uV", "UV": "uV", "uv": "uV", "mv": "mV", "v": "V"}
    return reemplazos.get(texto, texto)


def _tipo_canal(tipo: str) -> str:
    mapa = {
        "eeg": "eeg",
        "eog": "eog",
        "emg": "emg",
        "stim": "stim",
        "misc": "misc",
        "ecg": "misc",
        "bio": "misc",
        "seeg": "eeg",
    }
    return mapa.get(tipo, "misc")


def _codigo_seguro(codigo: str) -> str:
    limpio = "".join(caracter if caracter.isalnum() or caracter in "-_" else "_" for caracter in codigo)
    return (limpio or "anotacion")[:64]

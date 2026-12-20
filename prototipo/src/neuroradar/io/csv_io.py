"""Lectura y escritura CSV con metadatos. Conserva la señal declarada, sin inventar eventos."""

from __future__ import annotations

import csv
import json
from pathlib import Path

import numpy as np

from neuroradar.errors import EntradaInvalida
from neuroradar.io.paths import exigir_limites, resolver_ruta_datos
from neuroradar.schemas.models import RegistroEEG, convertir_a_voltios, validar_metadatos


def exportar_csv(registro: RegistroEEG, directorio: Path) -> dict[str, str]:
    directorio.mkdir(parents=True, exist_ok=True)
    meta_path = directorio / "metadatos.json"
    csv_path = directorio / "senal.csv"
    meta_path.write_text(
        json.dumps(registro.meta.model_dump(mode="json"), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    escala = registro.escala_a_voltios()
    original = registro.datos_v / escala
    with csv_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(registro.meta.nombres_canales)
        for columna in original.T:
            writer.writerow([format(float(valor), ".17g") for valor in columna])
    return {"metadatos": str(meta_path), "senal": str(csv_path)}


def importar_csv(directorio: Path, *, raiz: Path | None = None, limites=None) -> RegistroEEG:
    base = directorio if raiz is None else resolver_ruta_datos(raiz, str(directorio))
    if raiz is not None:
        base = resolver_ruta_datos(raiz, str(Path(directorio)))
    else:
        base = Path(directorio)
    meta_path = base / "metadatos.json"
    csv_path = base / "senal.csv"
    if not meta_path.is_file() or not csv_path.is_file():
        raise EntradaInvalida(
            "La importación CSV necesita metadatos.json y senal.csv. No se completa el montaje por intuición."
        )
    if limites is not None:
        exigir_limites(n_bytes=meta_path.stat().st_size + csv_path.stat().st_size, limites=limites)
    try:
        payload = json.loads(meta_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise EntradaInvalida(f"Los metadatos no son JSON válido: {exc}") from exc
    meta = validar_metadatos(payload)
    with csv_path.open("r", encoding="utf-8", newline="") as handle:
        reader = csv.reader(handle)
        try:
            encabezado = next(reader)
        except StopIteration as exc:
            raise EntradaInvalida("El CSV de señal está vacío.") from exc
        if encabezado != meta.nombres_canales:
            raise EntradaInvalida(
                "Las columnas del CSV no coinciden con los canales declarados. "
                "No se reordenan ni se inventan canales."
            )
        filas = []
        for numero, fila in enumerate(reader, start=2):
            if len(fila) != len(encabezado):
                raise EntradaInvalida(f"La fila {numero} no tiene todas las columnas.")
            convertida = []
            for celda in fila:
                texto = celda.strip()
                if texto == "":
                    convertida.append(np.nan)
                else:
                    try:
                        convertida.append(float(texto))
                    except ValueError as exc:
                        raise EntradaInvalida(
                            f"Valor no numérico en la fila {numero}. No se reemplaza por cero."
                        ) from exc
            filas.append(convertida)
    if not filas:
        raise EntradaInvalida("El CSV no contiene muestras.")
    matriz = np.asarray(filas, dtype=np.float64).T
    if limites is not None:
        exigir_limites(
            n_muestras=matriz.shape[1],
            n_canales=matriz.shape[0],
            duracion_s=matriz.shape[1] / meta.frecuencia_hz,
            limites=limites,
        )
    voltios = convertir_a_voltios(matriz, meta.unidad_amplitud)
    try:
        return RegistroEEG(meta, voltios)
    except EntradaInvalida:
        raise
    except Exception as exc:
        raise EntradaInvalida(str(exc)) from exc

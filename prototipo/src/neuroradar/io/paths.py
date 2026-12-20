"""Rutas confinadas al área de datos del prototipo."""

from __future__ import annotations

from pathlib import Path

from neuroradar.errors import LimiteExcedido, RutaInsegura

PROHIBIDOS = {".pkl", ".pickle", ".joblib"}


def resolver_ruta_datos(raiz: Path, relativo: str) -> Path:
    if not isinstance(relativo, str) or relativo == "" or relativo.strip() != relativo:
        raise RutaInsegura("Nombre de archivo vacío o no permitido.")
    if any(caracter in relativo for caracter in '<>:"|?*'):
        raise RutaInsegura("El nombre de archivo contiene caracteres no permitidos.")
    bruto = Path(relativo)
    if bruto.is_absolute() or any(parte == ".." for parte in bruto.parts):
        raise RutaInsegura("La ruta sale del área de datos permitida.")
    if bruto.suffix.lower() in PROHIBIDOS:
        raise RutaInsegura(
            "No se cargan archivos pickle ni modelos arbitrarios enviados por el usuario."
        )
    destino = (raiz / bruto).resolve()
    base = raiz.resolve()
    if not destino.is_relative_to(base):
        raise RutaInsegura("La ruta sale del área de datos permitida.")
    return destino


def exigir_limites(
    *,
    n_bytes: int | None = None,
    n_muestras: int | None = None,
    n_canales: int | None = None,
    duracion_s: float | None = None,
    limites,
) -> None:
    if n_bytes is not None and n_bytes > limites.max_bytes:
        raise LimiteExcedido(
            f"El archivo supera el límite de {limites.max_bytes} bytes. No se procesó."
        )
    if n_canales is not None and n_canales > limites.max_channels:
        raise LimiteExcedido("Hay más canales que el límite configurado.")
    if n_muestras is not None and n_canales is not None:
        if n_muestras * n_canales > limites.max_samples:
            raise LimiteExcedido(
                "El registro supera el límite de muestras. No se cargó en memoria."
            )
    elif n_muestras is not None and n_muestras > limites.max_samples:
        raise LimiteExcedido("El registro supera el límite de muestras.")
    if duracion_s is not None and duracion_s > limites.max_duration_s:
        raise LimiteExcedido("La duración supera el límite configurado.")

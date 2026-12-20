"""Validación de CSV de dispositivo. Importación parcial cuando falten columnas."""

from __future__ import annotations

import csv
import io
import math
import re
from datetime import datetime
from typing import Any

from neuroradar.mass.schema import (
    ALIAS_COLUMNAS,
    COLUMNAS_BANDAS,
    COLUMNAS_CALIDAD,
    COLUMNAS_CRUDA,
    COLUMNAS_INDICES,
    COLUMNAS_OBLIGATORIAS_MINIMAS,
    COLUMNAS_OPCIONALES,
    EEG_COLUMNS,
    RANGO_INDICE,
    RANGO_POOR_SIGNAL,
)


def normalizar_nombre(nombre: str) -> str:
    limpio = (nombre or "").strip().lstrip("\ufeff").strip()
    clave = re.sub(r"[\s\-]+", "_", limpio).lower()
    return ALIAS_COLUMNAS.get(clave, limpio)


def detectar_separador(texto: str) -> str:
    muestra = texto[:8192]
    try:
        dialecto = csv.Sniffer().sniff(muestra, delimiters=",;\t")
        return dialecto.delimiter
    except csv.Error:
        conteos = {",": muestra.count(","), ";": muestra.count(";"), "\t": muestra.count("\t")}
        return max(conteos, key=conteos.get) if any(conteos.values()) else ","


def parsear_timestamp(valor: Any) -> datetime | None:
    if valor is None:
        return None
    texto = str(valor).strip()
    if not texto:
        return None
    candidatos = [
        texto,
        texto.replace("Z", "+00:00"),
    ]
    for candidato in candidatos:
        try:
            return datetime.fromisoformat(candidato)
        except ValueError:
            pass
    for formato in (
        "%Y-%m-%d %H:%M:%S.%f",
        "%Y-%m-%d %H:%M:%S",
        "%d/%m/%Y %H:%M:%S",
        "%Y/%m/%d %H:%M:%S",
    ):
        try:
            return datetime.strptime(texto, formato)
        except ValueError:
            continue
    return None


def _float_o_none(valor: Any) -> float | None:
    if valor is None:
        return None
    texto = str(valor).strip()
    if texto == "" or texto.lower() in {"nan", "null", "none", "na"}:
        return None
    try:
        numero = float(texto.replace(",", "."))
    except ValueError:
        return float("nan")
    return numero


def validar_csv_bytes(
    contenido: bytes,
    *,
    mapeo_manual: dict[str, str] | None = None,
) -> dict:
    """Valida e interpreta un CSV. Nunca diagnostica."""

    advertencias: list[str] = []
    errores: list[str] = []
    bom = contenido.startswith(b"\xef\xbb\xbf")
    try:
        texto = contenido.decode("utf-8-sig")
        encoding = "utf-8-sig" if bom else "utf-8"
    except UnicodeDecodeError as exc:
        return {
            "valido": False,
            "estado": "corrupto",
            "errores": [f"Codificación no UTF-8 legible: {exc}"],
            "advertencias": [],
            "columnas_detectadas": [],
            "columnas_mapeadas": {},
            "columnas_faltantes": list(EEG_COLUMNS),
            "requiere_mapeo": False,
            "filas": [],
            "n_filas": 0,
            "encoding": None,
            "separador": None,
            "analisis_disponibles": [],
        }

    if not texto.strip():
        return {
            "valido": False,
            "estado": "vacio",
            "errores": ["El CSV está vacío."],
            "advertencias": [],
            "columnas_detectadas": [],
            "columnas_mapeadas": {},
            "columnas_faltantes": list(EEG_COLUMNS),
            "requiere_mapeo": False,
            "filas": [],
            "n_filas": 0,
            "encoding": encoding,
            "separador": None,
            "analisis_disponibles": [],
        }

    separador = detectar_separador(texto)
    lector = csv.reader(io.StringIO(texto), delimiter=separador)
    try:
        encabezados_crudos = next(lector)
    except StopIteration:
        return {
            "valido": False,
            "estado": "vacio",
            "errores": ["El CSV no tiene encabezado."],
            "advertencias": [],
            "columnas_detectadas": [],
            "columnas_mapeadas": {},
            "columnas_faltantes": list(EEG_COLUMNS),
            "requiere_mapeo": False,
            "filas": [],
            "n_filas": 0,
            "encoding": encoding,
            "separador": separador,
            "analisis_disponibles": [],
        }

    columnas_detectadas = [c.strip() for c in encabezados_crudos]
    mapeo: dict[str, str] = {}
    usados = set()
    for original in columnas_detectadas:
        canonico = normalizar_nombre(original)
        if mapeo_manual and original in mapeo_manual:
            canonico = mapeo_manual[original]
        if canonico in EEG_COLUMNS and canonico not in usados:
            mapeo[original] = canonico
            usados.add(canonico)

    if mapeo_manual:
        for origen, destino in mapeo_manual.items():
            if destino in EEG_COLUMNS and destino not in usados and origen in columnas_detectadas:
                mapeo[origen] = destino
                usados.add(destino)

    columnas_mapeadas = {destino: origen for origen, destino in mapeo.items()}
    columnas_faltantes = [c for c in EEG_COLUMNS if c not in columnas_mapeadas]
    conocidas = set(columnas_mapeadas)
    if not conocidas.intersection(EEG_COLUMNS):
        return {
            "valido": False,
            "estado": "esquema_desconocido",
            "errores": ["Ninguna columna coincide con el esquema conocido."],
            "advertencias": [
                "Ofrezca un mapeo manual de columnas. El archivo no se rechaza de forma definitiva."
            ],
            "columnas_detectadas": columnas_detectadas,
            "columnas_mapeadas": {},
            "columnas_faltantes": list(EEG_COLUMNS),
            "requiere_mapeo": True,
            "filas": [],
            "n_filas": 0,
            "encoding": encoding,
            "separador": separador,
            "analisis_disponibles": [],
        }

    for obligatoria in COLUMNAS_OBLIGATORIAS_MINIMAS:
        if obligatoria not in columnas_mapeadas:
            errores.append(f"Falta la columna obligatoria mínima: {obligatoria}.")

    filas: list[dict[str, Any]] = []
    filas_vacias = 0
    no_numericos = 0
    nan_inf = 0
    timestamps_invalidos = 0
    fuera_rango_indices = 0
    incompletas = 0
    vistos_contenido: set[tuple] = set()
    duplicadas = 0
    indices_col = {}
    for i, nombre in enumerate(encabezados_crudos):
        limpio = nombre.strip()
        if mapeo_manual and limpio in mapeo_manual:
            indices_col[i] = mapeo_manual[limpio]
        elif limpio in mapeo:
            indices_col[i] = mapeo[limpio]
        elif nombre in mapeo:
            indices_col[i] = mapeo[nombre]
        else:
            indices_col[i] = normalizar_nombre(limpio)

    for numero_fila, valores in enumerate(lector, start=2):
        if not valores or all(str(v).strip() == "" for v in valores):
            filas_vacias += 1
            continue
        registro: dict[str, Any] = {"_fila_origen": numero_fila}
        presentes = 0
        for indice, valor in enumerate(valores):
            canonico = indices_col.get(indice)
            if canonico not in EEG_COLUMNS:
                continue
            if canonico == "timestamp":
                marca = parsear_timestamp(valor)
                if marca is None:
                    timestamps_invalidos += 1
                    registro[canonico] = None
                    registro["_timestamp_texto"] = str(valor).strip()
                else:
                    registro[canonico] = marca.isoformat()
                    registro["_timestamp_dt"] = marca
                presentes += 1
                continue
            texto_valor = str(valor).strip()
            if texto_valor.lower() in {"nan", "inf", "+inf", "-inf", "infinity", "-infinity"}:
                nan_inf += 1
                registro[canonico] = None
                continue
            numero = _float_o_none(valor)
            if numero is None:
                registro[canonico] = None
                continue
            if isinstance(numero, float) and (math.isnan(numero) or math.isinf(numero)):
                nan_inf += 1
                registro[canonico] = None
                continue
            registro[canonico] = float(numero)
            presentes += 1
            if canonico in COLUMNAS_INDICES and not (RANGO_INDICE[0] <= numero <= RANGO_INDICE[1]):
                fuera_rango_indices += 1
                advertencias.append(
                    f"Fila {numero_fila}: {canonico}={numero} fuera del rango esperado "
                    f"{RANGO_INDICE[0]}–{RANGO_INDICE[1]} (índice propietario)."
                )
            if canonico in COLUMNAS_CALIDAD and not (
                RANGO_POOR_SIGNAL[0] <= numero <= RANGO_POOR_SIGNAL[1]
            ):
                advertencias.append(
                    f"Fila {numero_fila}: poorSignal={numero} fuera del rango típico 0–200."
                )
        # detectar texto no numérico en columnas conocidas
        for indice, valor in enumerate(valores):
            canonico = indices_col.get(indice)
            if canonico not in EEG_COLUMNS or canonico == "timestamp":
                continue
            texto = str(valor).strip()
            if texto and not _es_numero_texto(texto) and texto.lower() not in {"nan", "null", "none", "na"}:
                no_numericos += 1

        utiles = [c for c in EEG_COLUMNS if c != "timestamp" and registro.get(c) is not None]
        if len(utiles) < 2:
            incompletas += 1
        clave = tuple(registro.get(c) for c in EEG_COLUMNS)
        if clave in vistos_contenido:
            duplicadas += 1
            registro["_duplicada"] = True
        else:
            vistos_contenido.add(clave)
            registro["_duplicada"] = False
        filas.append(registro)

    if filas_vacias:
        advertencias.append(f"Se omitieron {filas_vacias} filas vacías.")
    if no_numericos:
        advertencias.append(f"Hay {no_numericos} celdas no numéricas en columnas de métricas.")
    if nan_inf:
        advertencias.append(f"Hay {nan_inf} valores NaN o infinitos; se trataron como ausentes.")
    if timestamps_invalidos:
        advertencias.append(f"Hay {timestamps_invalidos} timestamps inválidos o truncados.")
    if duplicadas:
        advertencias.append(f"Hay {duplicadas} filas duplicadas por contenido.")
    if incompletas:
        advertencias.append(f"Hay {incompletas} filas potencialmente incompletas.")
    if columnas_faltantes:
        advertencias.append(
            "Columnas ausentes: " + ", ".join(columnas_faltantes) + ". Se importa de forma parcial."
        )

    analisis = _analisis_disponibles(columnas_mapeadas)
    valido = len(errores) == 0 and len(filas) > 0
    estado = "ok" if valido else ("parcial" if filas and not errores else "invalido")
    if errores and not filas:
        estado = "invalido"
    elif errores:
        estado = "parcial"

    return {
        "valido": valido and not errores,
        "estado": estado,
        "errores": errores,
        "advertencias": _unicas(advertencias),
        "columnas_detectadas": columnas_detectadas,
        "columnas_mapeadas": columnas_mapeadas,
        "columnas_faltantes": columnas_faltantes,
        "requiere_mapeo": False,
        "filas": filas,
        "n_filas": len(filas),
        "encoding": encoding,
        "separador": separador,
        "analisis_disponibles": analisis,
        "conteos": {
            "filas_vacias": filas_vacias,
            "no_numericos": no_numericos,
            "nan_inf": nan_inf,
            "timestamps_invalidos": timestamps_invalidos,
            "filas_duplicadas": duplicadas,
            "filas_incompletas": incompletas,
            "indices_fuera_rango": fuera_rango_indices,
        },
    }


def _es_numero_texto(texto: str) -> bool:
    try:
        float(texto.replace(",", "."))
        return True
    except ValueError:
        return False


def _analisis_disponibles(columnas_mapeadas: dict) -> list[str]:
    disponibles = ["metadatos"]
    if any(c in columnas_mapeadas for c in COLUMNAS_CALIDAD):
        disponibles.append("calidad")
    if any(c in columnas_mapeadas for c in COLUMNAS_INDICES):
        disponibles.append("indices_propietarios")
    if any(c in columnas_mapeadas for c in COLUMNAS_CRUDA):
        disponibles.append("raw_descriptivo")
    if any(c in columnas_mapeadas for c in COLUMNAS_BANDAS):
        disponibles.append("bandas_dispositivo")
    if "timestamp" in columnas_mapeadas:
        disponibles.append("tiempo")
    if any(c in columnas_mapeadas for c in COLUMNAS_OPCIONALES):
        disponibles.append("blink")
    return disponibles


def _unicas(items: list[str]) -> list[str]:
    vistos = set()
    salida = []
    for item in items:
        if item not in vistos:
            vistos.add(item)
            salida.append(item)
    return salida

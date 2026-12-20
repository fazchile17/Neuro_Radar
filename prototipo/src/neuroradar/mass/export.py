"""Exportación CSV, JSON, Excel y gráficos PNG. No crea hojas vacías innecesarias."""

from __future__ import annotations

import csv
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from openpyxl import Workbook

from neuroradar.mass.schema import ALGORITMO_VERSION, AVISO_NO_CLINICO, COLUMNAS_BANDAS


def exportar_registro(perfil: dict, validacion: dict, destino: Path) -> dict:
    resultados = destino / "resultados"
    graficos = destino / "graficos"
    resultados.mkdir(parents=True, exist_ok=True)
    graficos.mkdir(parents=True, exist_ok=True)

    perfil_ruta = resultados / "perfil.json"
    perfil_ruta.write_text(json.dumps(perfil, ensure_ascii=False, indent=2), encoding="utf-8")

    generados = {
        "perfil_json": str(perfil_ruta.relative_to(destino)).replace("\\", "/"),
        "archivos": [],
    }

    stats_rows = _filas_estadisticas(perfil)
    if stats_rows:
        ruta = resultados / "estadisticas.csv"
        _csv(ruta, ["grupo", "metricas", "valor"], stats_rows)
        generados["archivos"].append("resultados/estadisticas.csv")

    if perfil.get("calidad", {}).get("disponible"):
        ruta = resultados / "calidad.csv"
        _csv(
            ruta,
            ["clave", "valor"],
            [
                ["pct_poor_igual_cero", perfil["calidad"].get("pct_poor_igual_cero")],
                ["pct_deficiente", perfil["calidad"].get("pct_deficiente")],
                ["n_marcadas", perfil["calidad"].get("n_marcadas")],
                ["umbral_deficiente", perfil["calidad"].get("umbral_deficiente")],
                ["media", perfil["calidad"]["estadisticas"].get("media")],
                ["std", perfil["calidad"]["estadisticas"].get("std")],
            ],
        )
        generados["archivos"].append("resultados/calidad.csv")

    bandas_rows = []
    for nombre in COLUMNAS_BANDAS:
        est = perfil.get("bandas", {}).get(nombre) or {}
        if est.get("n_validos"):
            bandas_rows.append(
                [
                    nombre,
                    est.get("media"),
                    est.get("mediana"),
                    est.get("std"),
                    est.get("min"),
                    est.get("max"),
                    est.get("cv"),
                ]
            )
    if bandas_rows:
        ruta = resultados / "bandas.csv"
        _csv(
            ruta,
            ["banda", "media", "mediana", "std", "min", "max", "cv"],
            bandas_rows,
        )
        generados["archivos"].append("resultados/bandas.csv")

    xlsx = resultados / "informe.xlsx"
    _excel_individual(perfil, validacion, xlsx)
    generados["archivos"].append("resultados/informe.xlsx")

    series = perfil.get("series_para_grafico") or {}
    if series.get("attention"):
        ruta = graficos / "atencion.png"
        _plot_serie(series["attention"], "Atención (índice propietario)", ruta, "#1f4e79")
        generados["archivos"].append("graficos/atencion.png")
    if series.get("meditation"):
        ruta = graficos / "relajacion.png"
        _plot_serie(series["meditation"], "Relajación/meditación (índice propietario)", ruta, "#0b6e4f")
        generados["archivos"].append("graficos/relajacion.png")
    if series.get("poorSignal"):
        ruta = graficos / "calidad.png"
        _plot_serie(series["poorSignal"], "poorSignal (indicador de contacto)", ruta, "#8a4b08")
        generados["archivos"].append("graficos/calidad.png")
    bandas_plot = series.get("bandas") or {}
    if any(bandas_plot.get(n) for n in COLUMNAS_BANDAS):
        ruta = graficos / "bandas.png"
        _plot_bandas(bandas_plot, ruta)
        generados["archivos"].append("graficos/bandas.png")

    generados["algoritmo_version"] = ALGORITMO_VERSION
    generados["fecha_procesamiento"] = datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")
    return generados


def exportar_comparacion(comparacion: dict, destino: Path) -> dict:
    destino.mkdir(parents=True, exist_ok=True)
    resumen = destino / "resumen.json"
    resumen.write_text(json.dumps(comparacion, ensure_ascii=False, indent=2), encoding="utf-8")
    matriz = comparacion.get("matriz") or []
    csv_ruta = destino / "matriz_caracteristicas.csv"
    if matriz:
        encabezados = list(matriz[0].keys())
        _csv(csv_ruta, encabezados, [[fila.get(c) for c in encabezados] for fila in matriz])
    xlsx = destino / "comparacion_general.xlsx"
    _excel_comparacion(comparacion, xlsx)
    return {
        "resumen_json": str(resumen.name),
        "matriz_csv": str(csv_ruta.name) if matriz else None,
        "excel": str(xlsx.name),
        "algoritmo_version": ALGORITMO_VERSION,
        "fecha_procesamiento": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        "aviso": AVISO_NO_CLINICO,
    }


def _filas_estadisticas(perfil: dict) -> list[list[Any]]:
    filas = []
    for grupo, bloque in (
        ("attention", perfil.get("indices", {}).get("attention")),
        ("meditation", perfil.get("indices", {}).get("meditation")),
    ):
        if not bloque:
            continue
        for clave in ("media", "mediana", "std", "min", "max", "p25", "p75", "pct_validos"):
            filas.append([grupo, clave, bloque.get(clave)])
    for nombre, bloque in (perfil.get("bandas") or {}).items():
        for clave in ("media", "mediana", "std", "min", "max", "cv"):
            if bloque.get("n_validos"):
                filas.append([nombre, clave, bloque.get(clave)])
    return filas


def _excel_valor(valor: Any):
    if isinstance(valor, (dict, list, tuple)):
        return json.dumps(valor, ensure_ascii=False)
    return valor


def _csv(ruta: Path, encabezados: list[str], filas: list[list[Any]]) -> None:
    with ruta.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(encabezados)
        for fila in filas:
            writer.writerow(fila)


def _excel_individual(perfil: dict, validacion: dict, ruta: Path) -> None:
    wb = Workbook()
    resumen = wb.active
    resumen.title = "Resumen"
    for fila in (
        ("subject_id", perfil.get("subject_id")),
        ("session_id", perfil.get("session_id")),
        ("archivo", perfil.get("archivo")),
        ("sha256", perfil.get("sha256")),
        ("n_registros", perfil.get("n_registros")),
        ("algoritmo_version", perfil.get("algoritmo_version")),
        ("aviso", perfil.get("aviso")),
        ("estado_validacion", perfil.get("estado_validacion")),
    ):
        resumen.append(list(fila))

    if perfil.get("calidad", {}).get("disponible"):
        hoja = wb.create_sheet("Calidad")
        hoja.append(["clave", "valor"])
        for clave, valor in perfil["calidad"].items():
            if clave == "evolucion":
                continue
            if isinstance(valor, dict):
                for sub, v in valor.items():
                    hoja.append([f"{clave}.{sub}", v])
            else:
                hoja.append([clave, valor])

    for titulo, clave in (("Atención", "attention"), ("Relajación", "meditation")):
        bloque = perfil.get("indices", {}).get(clave)
        if bloque and bloque.get("n_validos"):
            hoja = wb.create_sheet(titulo)
            hoja.append(["metrica", "valor"])
            for metrica, valor in bloque.items():
                if metrica in {"evolucion", "outliers"}:
                    continue
                hoja.append([metrica, valor])

    if any((perfil.get("bandas") or {}).get(n, {}).get("n_validos") for n in COLUMNAS_BANDAS):
        hoja = wb.create_sheet("Bandas")
        hoja.append(["banda", "media", "mediana", "std", "min", "max", "cv"])
        for nombre in COLUMNAS_BANDAS:
            est = perfil.get("bandas", {}).get(nombre) or {}
            if est.get("n_validos"):
                hoja.append(
                    [
                        nombre,
                        est.get("media"),
                        est.get("mediana"),
                        est.get("std"),
                        est.get("min"),
                        est.get("max"),
                        est.get("cv"),
                    ]
                )

    hoja = wb.create_sheet("Estadísticas")
    hoja.append(["grupo", "metrica", "valor"])
    for fila in _filas_estadisticas(perfil):
        hoja.append(fila)

    hoja = wb.create_sheet("Metadatos")
    hoja.append(["clave", "valor"])
    hoja.append(["encoding", validacion.get("encoding")])
    hoja.append(["separador", validacion.get("separador")])
    hoja.append(["columnas_detectadas", json.dumps(validacion.get("columnas_detectadas"), ensure_ascii=False)])
    hoja.append(["columnas_mapeadas", json.dumps(validacion.get("columnas_mapeadas"), ensure_ascii=False)])
    hoja.append(["analisis_disponibles", json.dumps(validacion.get("analisis_disponibles"), ensure_ascii=False)])

    hoja = wb.create_sheet("Advertencias")
    hoja.append(["advertencia"])
    for item in perfil.get("advertencias") or []:
        hoja.append([item])

    wb.save(ruta)


def _excel_comparacion(comparacion: dict, ruta: Path) -> None:
    wb = Workbook()
    hoja = wb.active
    hoja.title = "Matriz"
    matriz = comparacion.get("matriz") or []
    if matriz:
        encabezados = list(matriz[0].keys())
        hoja.append(encabezados)
        for fila in matriz:
            hoja.append([_excel_valor(fila.get(c)) for c in encabezados])
    else:
        hoja.append(["aviso", comparacion.get("aviso") or AVISO_NO_CLINICO])
    meta = wb.create_sheet("Metadatos")
    meta.append(["algoritmo_version", comparacion.get("algoritmo_version")])
    meta.append(["aviso", comparacion.get("aviso")])
    meta.append(["n_registros", len(matriz)])
    adv = wb.create_sheet("Advertencias")
    adv.append(["advertencia"])
    for item in comparacion.get("advertencias") or []:
        adv.append([item])
    wb.save(ruta)


def _plot_serie(valores: list, titulo: str, ruta: Path, color: str) -> None:
    ys = [v if isinstance(v, (int, float)) else float("nan") for v in valores]
    xs = list(range(len(ys)))
    figura, eje = plt.subplots(figsize=(8, 3.2))
    eje.plot(xs, ys, color=color, lw=1.0)
    eje.set_title(titulo)
    eje.set_xlabel("Índice de observación")
    eje.set_ylabel("Valor del dispositivo")
    figura.tight_layout()
    figura.savefig(ruta, dpi=110)
    plt.close(figura)


def _plot_bandas(bandas: dict, ruta: Path) -> None:
    figura, eje = plt.subplots(figsize=(8, 4))
    for nombre, serie in bandas.items():
        if not serie:
            continue
        ys = [v if isinstance(v, (int, float)) else float("nan") for v in serie]
        eje.plot(range(len(ys)), ys, lw=0.9, label=nombre)
    eje.set_title("Subbandas del dispositivo (no µV² físico)")
    eje.set_xlabel("Índice de observación")
    eje.legend(fontsize=8, ncol=2)
    figura.tight_layout()
    figura.savefig(ruta, dpi=110)
    plt.close(figura)

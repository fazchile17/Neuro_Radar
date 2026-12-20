"""Rutas FastAPI del módulo de carga masiva. Local, sin envío externo."""

from __future__ import annotations

import json
from pathlib import Path

from fastapi import APIRouter, File, Form, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from neuroradar.errors import EntradaInvalida, LimiteExcedido, NeuroRadarError, RutaInsegura
from neuroradar.mass.compare import comparar_registros
from neuroradar.mass.export import exportar_comparacion
from neuroradar.mass.schema import ALGORITMO_VERSION, AVISO_NO_CLINICO, MAX_ARCHIVOS_LOTE
from neuroradar.mass.store import AlmacenMasivo, nombre_seguro
from neuroradar.mass.temporal import analizar_temporal, vista_para_cliente
from neuroradar.mass.validate import validar_csv_bytes


class SolicitudReanalisis(BaseModel):
    model_config = ConfigDict(extra="forbid")
    subject_id: str
    session_id: str
    umbral_poor: float = 50.0
    frecuencia_muestreo_raw_hz: float | None = None
    unidades_raw: str | None = None
    mapeo_manual: dict[str, str] | None = None


class SolicitudComparacion(BaseModel):
    model_config = ConfigDict(extra="forbid")
    registros: list[dict] = Field(default_factory=list)


class SolicitudCarpeta(BaseModel):
    model_config = ConfigDict(extra="forbid")
    carpeta: str
    patron: str = "*.csv"


def crear_router_masivo(almacen: AlmacenMasivo) -> APIRouter:
    router = APIRouter(prefix="/api/masivo", tags=["masivo"])

    @router.get("/estado")
    def estado():
        return {
            "modulo": "Analisis EEG / Carga masiva",
            "algoritmo_version": ALGORITMO_VERSION,
            "max_archivos_lote": MAX_ARCHIVOS_LOTE,
            "registros": len(almacen.listar_registros()),
            "aviso": AVISO_NO_CLINICO,
            "local": True,
        }

    @router.get("/historial")
    def historial():
        return {"items": almacen.listar_historial(), "aviso": AVISO_NO_CLINICO}

    @router.get("/registros")
    def registros():
        return {"items": almacen.listar_registros(), "aviso": AVISO_NO_CLINICO}

    @router.get("/registros/{subject_id}/{session_id}/temporal")
    def temporal(subject_id: str, session_id: str, max_puntos: int = 800):
        try:
            analisis = _temporal_de_sesion(almacen, subject_id, session_id)
        except NeuroRadarError as exc:
            return _error(404, exc.codigo, str(exc))
        return vista_para_cliente(analisis, max_puntos=max(50, min(max_puntos, 5000)))

    @router.post("/comparar-temporal")
    def comparar_temporal(solicitud: SolicitudComparacion):
        try:
            if len(solicitud.registros) < 2:
                raise EntradaInvalida("Seleccione al menos dos registros.")
            sujetos = []
            for item in solicitud.registros:
                analisis = _temporal_de_sesion(almacen, item["subject_id"], item["session_id"])
                sujetos.append(
                    {
                        "subject_id": analisis["subject_id"],
                        "session_id": analisis["session_id"],
                        "duracion": analisis["duracion"],
                        "estadisticas": {
                            banda: analisis["estadisticas"][banda]
                            for banda in (
                                "delta",
                                "theta",
                                "lowAlpha",
                                "highAlpha",
                                "lowBeta",
                                "highBeta",
                                "lowGamma",
                                "midGamma",
                            )
                        },
                        "n_patrones": len(analisis["patrones"]),
                        "patrones": analisis["patrones"][:40],
                        "puntos_visuales": vista_para_cliente(analisis)["puntos_visuales"],
                        "pct_calidad": _pct_calidad(analisis),
                    }
                )
            return {
                "aviso": AVISO_NO_CLINICO,
                "advertencia_porcentaje": (
                    "El eje 0–100 % es exploratorio y no representa eventos equivalentes entre sujetos."
                ),
                "advertencia_protocolo": "No se asume que las sesiones compartan protocolo, dispositivo o condiciones.",
                "sujetos": sujetos,
            }
        except NeuroRadarError as exc:
            return _error(400, exc.codigo, str(exc))
        except KeyError:
            return _error(400, "entrada_invalida", "Cada registro requiere subject_id y session_id.")

    @router.get("/registros/{subject_id}/{session_id}")
    def detalle(subject_id: str, session_id: str):
        try:
            perfil = almacen.obtener_perfil(subject_id, session_id)
        except NeuroRadarError as exc:
            return _error(404, exc.codigo, str(exc))
        return perfil

    @router.post("/validar")
    async def validar(archivo: UploadFile = File(...), mapeo_manual: str | None = Form(None)):
        try:
            contenido = await _leer(archivo, almacen.max_bytes_archivo)
            mapeo = json.loads(mapeo_manual) if mapeo_manual else None
            resultado = validar_csv_bytes(contenido, mapeo_manual=mapeo)
            resultado = {k: v for k, v in resultado.items() if k != "filas"}
            resultado["archivo"] = nombre_seguro(archivo.filename or "entrada.csv")
            resultado["aviso"] = AVISO_NO_CLINICO
            return resultado
        except NeuroRadarError as exc:
            return _error(400 if exc.codigo != "limite" else 413, exc.codigo, str(exc))
        except json.JSONDecodeError:
            return _error(400, "entrada_invalida", "mapeo_manual no es JSON válido.")

    @router.post("/importar")
    async def importar(
        archivo: UploadFile = File(...),
        subject_id: str | None = Form(None),
        session_id: str | None = Form(None),
        mapeo_manual: str | None = Form(None),
        umbral_poor: float = Form(50.0),
        frecuencia_muestreo_raw_hz: float | None = Form(None),
        unidades_raw: str | None = Form(None),
        forzar_duplicado: bool = Form(False),
    ):
        try:
            contenido = await _leer(archivo, almacen.max_bytes_archivo)
            mapeo = json.loads(mapeo_manual) if mapeo_manual else None
            return almacen.importar_archivo(
                contenido,
                archivo.filename or "entrada.csv",
                subject_id=subject_id,
                session_id=session_id,
                mapeo_manual=mapeo,
                umbral_poor=umbral_poor,
                frecuencia_muestreo_raw_hz=frecuencia_muestreo_raw_hz,
                unidades_raw=unidades_raw,
                forzar_duplicado=forzar_duplicado,
            )
        except NeuroRadarError as exc:
            codigo = 413 if exc.codigo == "limite" else 400
            return _error(codigo, exc.codigo, str(exc))
        except json.JSONDecodeError:
            return _error(400, "entrada_invalida", "mapeo_manual no es JSON válido.")

    @router.post("/importar-lote")
    async def importar_lote(
        archivos: list[UploadFile] = File(...),
        asignaciones: str | None = Form(None),
        umbral_poor: float = Form(50.0),
    ):
        try:
            if len(archivos) > MAX_ARCHIVOS_LOTE:
                raise LimiteExcedido(f"El lote admite como máximo {MAX_ARCHIVOS_LOTE} archivos.")
            pares = []
            for archivo in archivos:
                contenido = await _leer(archivo, almacen.max_bytes_archivo)
                pares.append((archivo.filename or "entrada.csv", contenido))
            asig = json.loads(asignaciones) if asignaciones else {}
            return almacen.importar_lote(pares, asignaciones=asig, umbral_poor=umbral_poor)
        except NeuroRadarError as exc:
            codigo = 413 if exc.codigo == "limite" else 400
            return _error(codigo, exc.codigo, str(exc))
        except json.JSONDecodeError:
            return _error(400, "entrada_invalida", "asignaciones no es JSON válido.")

    @router.post("/importar-carpeta")
    def importar_carpeta(solicitud: SolicitudCarpeta):
        """Importa CSV desde una carpeta local confiable (p. ej. DATOS del repo)."""
        try:
            carpeta = _resolver_carpeta_origen(solicitud.carpeta, almacen.raiz)
            return almacen.importar_desde_carpeta(carpeta, patron=solicitud.patron)
        except NeuroRadarError as exc:
            return _error(400, exc.codigo, str(exc))

    @router.post("/reanalizar")
    def reanalizar(solicitud: SolicitudReanalisis):
        try:
            return almacen.reanalizar(
                solicitud.subject_id,
                solicitud.session_id,
                umbral_poor=solicitud.umbral_poor,
                frecuencia_muestreo_raw_hz=solicitud.frecuencia_muestreo_raw_hz,
                unidades_raw=solicitud.unidades_raw,
                mapeo_manual=solicitud.mapeo_manual,
            )
        except NeuroRadarError as exc:
            return _error(400, exc.codigo, str(exc))

    @router.post("/comparar")
    def comparar(solicitud: SolicitudComparacion):
        try:
            if len(solicitud.registros) < 2:
                raise EntradaInvalida("Seleccione al menos dos registros para comparar.")
            perfiles = []
            for item in solicitud.registros:
                perfiles.append(
                    almacen.obtener_perfil(item["subject_id"], item["session_id"])
                )
            resultado = comparar_registros(perfiles)
            exportacion = exportar_comparacion(resultado, almacen.comparaciones_dir)
            resultado["exportacion"] = exportacion
            return resultado
        except NeuroRadarError as exc:
            return _error(400, exc.codigo, str(exc))
        except KeyError:
            return _error(400, "entrada_invalida", "Cada registro requiere subject_id y session_id.")

    @router.get("/matriz-ia")
    def matriz_ia(normalizar: bool = False):
        from neuroradar.mass.features import matriz_caracteristicas

        perfiles = [
            almacen.obtener_perfil(item["subject_id"], item["session_id"])
            for item in almacen.listar_registros()
        ]
        return matriz_caracteristicas(perfiles, normalizar=normalizar)

    @router.get("/export-temporal/{subject_id}/{session_id}/{nombre}")
    def descargar_temporal(subject_id: str, session_id: str, nombre: str):
        permitidos = {
            "duracion.json": "analisis_temporal/duracion.json",
            "series_temporales.csv": "analisis_temporal/series_temporales.csv",
            "patrones_detectados.csv": "analisis_temporal/patrones_detectados.csv",
            "estadisticas_por_banda.xlsx": "analisis_temporal/estadisticas_por_banda.xlsx",
            "grafico_dotplot.png": "analisis_temporal/grafico_dotplot.png",
        }
        relativo = permitidos.get(nombre)
        if nombre.startswith("graficos_individuales/") and nombre.count("/") == 1:
            banda = nombre.split("/", 1)[1]
            if banda in {
                "delta.png",
                "theta.png",
                "lowAlpha.png",
                "highAlpha.png",
                "lowBeta.png",
                "highBeta.png",
                "lowGamma.png",
                "midGamma.png",
            }:
                relativo = f"analisis_temporal/graficos_individuales/{banda}"
        if relativo is None:
            return _error(404, "no_encontrada", "Exportación temporal no permitida.")
        ruta = almacen.sujetos_dir / subject_id / session_id / relativo
        if not ruta.is_file():
            return _error(404, "no_encontrada", "Ese análisis temporal todavía no está exportado.")
        return FileResponse(ruta, filename=ruta.name)

    @router.get("/export/{subject_id}/{session_id}/{tipo}")
    def descargar(subject_id: str, session_id: str, tipo: str):
        base = almacen.sujetos_dir / subject_id / session_id
        mapa = {
            "perfil": base / "resultados" / "perfil.json",
            "excel": base / "resultados" / "informe.xlsx",
            "estadisticas": base / "resultados" / "estadisticas.csv",
            "bandas": base / "resultados" / "bandas.csv",
            "calidad": base / "resultados" / "calidad.csv",
            "atencion": base / "graficos" / "atencion.png",
            "relajacion": base / "graficos" / "relajacion.png",
            "bandas_png": base / "graficos" / "bandas.png",
            "calidad_png": base / "graficos" / "calidad.png",
        }
        ruta = mapa.get(tipo)
        if ruta is None or not ruta.is_file():
            return _error(404, "no_encontrada", "No hay un archivo exportado de ese tipo.")
        return FileResponse(ruta, filename=ruta.name)

    @router.get("/export-comparacion/{tipo}")
    def descargar_comparacion(tipo: str):
        mapa = {
            "json": almacen.comparaciones_dir / "resumen.json",
            "csv": almacen.comparaciones_dir / "matriz_caracteristicas.csv",
            "excel": almacen.comparaciones_dir / "comparacion_general.xlsx",
        }
        ruta = mapa.get(tipo)
        if ruta is None or not ruta.is_file():
            return _error(404, "no_encontrada", "No hay comparación exportada de ese tipo.")
        return FileResponse(ruta, filename=ruta.name)

    return router


async def _leer(upload: UploadFile, max_bytes: int) -> bytes:
    nombre = (upload.filename or "").lower()
    if nombre.endswith((".pkl", ".pickle", ".joblib")):
        raise RutaInsegura("No se aceptan pickle.")
    total = 0
    partes = []
    while True:
        bloque = await upload.read(65536)
        if not bloque:
            break
        total += len(bloque)
        if total > max_bytes:
            raise LimiteExcedido("El archivo supera el límite configurado. No se procesó.")
        partes.append(bloque)
    return b"".join(partes)


def _resolver_carpeta_origen(carpeta: str, raiz_almacen: Path) -> Path:
    """Permite DATOS del repo o subcarpetas del almacén. Bloquea path traversal."""
    from neuroradar.config import project_root

    texto = (carpeta or "").strip().replace("\\", "/")
    if not texto or any(parte == ".." for parte in Path(texto).parts):
        raise RutaInsegura("Ruta de carpeta no permitida.")
    candidato = Path(texto)
    if candidato.is_absolute():
        raise RutaInsegura("Use una ruta relativa controlada, no una ruta absoluta.")
    # Alias explícito: la carpeta DATOS del repositorio (no confundir con prototipo/datos).
    if texto.upper() == "DATOS":
        repo_datos = (project_root().parent / "DATOS").resolve()
        if repo_datos.is_dir() and repo_datos.name == "DATOS":
            return repo_datos
        raise EntradaInvalida("No se encontró la carpeta DATOS del repositorio.")
    for base in (raiz_almacen, project_root(), project_root().parent):
        prueba = (base / candidato).resolve()
        try:
            prueba.relative_to(base.resolve())
        except ValueError:
            continue
        if not prueba.is_dir():
            continue
        # Evitar coincidencias por case-folding de Windows (DATOS ≠ datos).
        if prueba.name != candidato.name and prueba.name.lower() == candidato.name.lower():
            exacto = next((h for h in prueba.parent.iterdir() if h.name == candidato.name and h.is_dir()), None)
            if exacto is None:
                continue
            prueba = exacto.resolve()
        return prueba
    raise EntradaInvalida(f"No se encontró la carpeta relativa: {texto}")


def _temporal_de_sesion(almacen: AlmacenMasivo, subject_id: str, session_id: str) -> dict:
    from neuroradar.mass.store import normalizar_sesion, normalizar_sujeto

    sujeto = normalizar_sujeto(subject_id)
    sesion = session_id.upper() if session_id.upper().startswith("SESION_") else normalizar_sesion(session_id, [session_id])
    original = almacen.sujetos_dir / sujeto / sesion / "original"
    if not original.is_dir():
        raise EntradaInvalida("No hay una sesión importada con ese sujeto y sesión.")
    csvs = list(original.glob("*.csv"))
    if not csvs:
        raise EntradaInvalida("No se encontró el CSV original.")
    contenido = csvs[0].read_bytes()
    validacion = validar_csv_bytes(contenido)
    perfil = almacen.obtener_perfil(sujeto, sesion)
    return analizar_temporal(
        validacion.get("filas") or [],
        subject_id=sujeto,
        session_id=sesion,
        archivo=csvs[0].name,
        sha256=perfil.get("sha256") or "",
    )


def _pct_calidad(analisis: dict) -> float | None:
    puntos = analisis.get("puntos") or []
    utiles = [p for p in puntos if isinstance(p.get("poorSignal"), (int, float))]
    if not utiles:
        return None
    umbral = analisis["parametros"]["umbral_poor"]
    return 100.0 * sum(1 for p in utiles if p["poorSignal"] <= umbral) / len(utiles)


def _error(estado: int, codigo: str, mensaje: str) -> JSONResponse:
    return JSONResponse({"error": mensaje, "codigo": codigo}, status_code=estado)

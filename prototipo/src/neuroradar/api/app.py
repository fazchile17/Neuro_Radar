"""API local. No se expone en la red y no conserva resultados entre ejecuciones distintas."""

from __future__ import annotations

import math
import time
import uuid
from pathlib import Path

import numpy as np
from fastapi import FastAPI, File, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, field_validator

from neuroradar import __version__
from neuroradar.chain import analizar, marca_tiempo
from neuroradar.config import AppConfig, load_config, project_root
from neuroradar.errors import (
    AlineacionInvalida,
    ConfiguracionIncompatible,
    EntradaInvalida,
    HardwarePendiente,
    LimiteExcedido,
    ModeloIncompatible,
    NeuroRadarError,
    RutaInsegura,
)
from neuroradar.io.csv_io import importar_csv
from neuroradar.io.sources import AdaptadorHardware
from neuroradar.modeling.evaluate import cargar_modelo
from neuroradar.reports.render import render_html
from neuroradar.synthetic.scenarios import ESCENARIOS, generar_escenario
from neuroradar.mass.api import crear_router_masivo
from neuroradar.mass.store import AlmacenMasivo
from neuroradar.tasks.align import alinear
from neuroradar.tasks.gonogo import nueva_sesion


class SolicitudEscenario(BaseModel):
    model_config = ConfigDict(extra="forbid")
    escenario: str


class SolicitudTarea(BaseModel):
    model_config = ConfigDict(extra="ignore")
    semilla: int = 20261022
    n_ensayos: int = 12
    proporcion_go: float | None = None
    practica: int | None = None


class SolicitudRespuesta(BaseModel):
    indice: int
    rt_s: float | None = None
    omitido: bool = False

    @field_validator("rt_s")
    @classmethod
    def rt_finito(cls, valor: float | None) -> float | None:
        if valor is not None and not math.isfinite(valor):
            raise ValueError("El tiempo de reacción debe ser un número finito.")
        return valor


class SolicitudAlineacion(BaseModel):
    model_config = ConfigDict(extra="ignore")
    eventos_eeg: list[dict] = []
    eventos_tarea: list[dict] = []
    modo: str | None = None
    tolerancia_s: float = 0.02
    desfase_s: float = 0.0
    mapeo: list[dict] | None = None


def crear_aplicacion(
    cfg: AppConfig | None = None,
    ruta_modelo: Path | None = None,
    raiz_datos: Path | None = None,
) -> FastAPI:
    configuracion = cfg or load_config(project_root() / "config" / "default.json")
    datos = raiz_datos or (project_root() / "datos")
    datos.mkdir(parents=True, exist_ok=True)
    aplicacion = FastAPI(title="NeuroRadar", version=__version__)
    aplicacion.state.cfg = configuracion
    aplicacion.state.ruta_modelo = ruta_modelo
    aplicacion.state.datos = datos
    aplicacion.state.ejecuciones = {}
    aplicacion.state.marcas_ejecucion = {}
    aplicacion.state.tareas = {}
    aplicacion.state.marcas_tarea = {}
    aplicacion.state.max_ejecuciones = 40
    aplicacion.state.ttl_ejecucion_s = 7200.0
    aplicacion.state.max_tareas = 20
    aplicacion.state.ttl_tarea_s = 7200.0
    almacen_masivo = AlmacenMasivo(
        datos / "neuro_radar_data",
        max_bytes_archivo=configuracion.limits.max_bytes,
    )
    aplicacion.state.almacen_masivo = almacen_masivo
    aplicacion.include_router(crear_router_masivo(almacen_masivo))

    @aplicacion.get("/health")
    def salud():
        return {
            "estado": "ok",
            "version": __version__,
            "modo": "demostracion_local",
            "sintetico": True,
            "host_previsto": "127.0.0.1",
            "modulo_masivo": True,
        }

    @aplicacion.get("/api/config")
    def ver_config():
        return _jsonable(configuracion.to_dict())

    @aplicacion.post("/api/ejecutar")
    def ejecutar(solicitud: SolicitudEscenario):
        escenario = solicitud.escenario
        if escenario not in ESCENARIOS:
            return _error(404, "escenario_desconocido", "El escenario no existe.")
        try:
            registro = generar_escenario(escenario)
            resultado = analizar(registro, configuracion, _modelo(aplicacion))
        except ConfiguracionIncompatible as exc:
            return _error(400, exc.codigo, str(exc))
        except NeuroRadarError as exc:
            return _error(400, exc.codigo, str(exc))
        return _guardar(aplicacion, resultado, escenario)

    @aplicacion.post("/api/importar")
    async def importar(
        metadatos: UploadFile = File(...),
        senal: UploadFile = File(...),
    ):
        if Path(metadatos.filename or "").suffix.lower() in {".pkl", ".pickle", ".joblib"}:
            return _error(400, "ruta_insegura", "No se aceptan modelos pickle.")
        if Path(senal.filename or "").suffix.lower() in {".pkl", ".pickle", ".joblib"}:
            return _error(400, "ruta_insegura", "No se aceptan archivos pickle.")
        try:
            cuerpo_meta = await leer_hasta(metadatos, configuracion.limits.max_bytes)
            cuerpo_senal = await leer_hasta(senal, configuracion.limits.max_bytes - len(cuerpo_meta))
        except LimiteExcedido as exc:
            return _error(413, exc.codigo, str(exc))
        destino = datos / "entradas" / uuid.uuid4().hex
        destino.mkdir(parents=True, exist_ok=True)
        (destino / "metadatos.json").write_bytes(cuerpo_meta)
        (destino / "senal.csv").write_bytes(cuerpo_senal)
        try:
            registro = importar_csv(destino, limites=configuracion.limits)
            resultado = analizar(registro, configuracion, _modelo(aplicacion))
        except (EntradaInvalida, LimiteExcedido, ConfiguracionIncompatible, ModeloIncompatible) as exc:
            return _error(400, exc.codigo, str(exc))
        return _guardar(aplicacion, resultado, "importacion")

    @aplicacion.get("/api/ejecuciones/{id_ejecucion}")
    def obtener(id_ejecucion: str):
        item, fallo = _buscar_ejecucion(aplicacion, id_ejecucion)
        if fallo:
            return _error(404, fallo, _mensaje_ejecucion(fallo))
        return _jsonable(item)

    @aplicacion.get("/api/ejecuciones/{id_ejecucion}/reporte.json")
    def reporte_json(id_ejecucion: str):
        item, fallo = _buscar_ejecucion(aplicacion, id_ejecucion)
        if fallo:
            return _error(404, fallo, _mensaje_ejecucion(fallo))
        return JSONResponse(_jsonable(item))

    @aplicacion.get("/api/ejecuciones/{id_ejecucion}/reporte.html", response_class=HTMLResponse)
    def reporte_html(id_ejecucion: str):
        item, fallo = _buscar_ejecucion(aplicacion, id_ejecucion)
        if fallo:
            return HTMLResponse(f"<p>{_mensaje_ejecucion(fallo)}</p>", status_code=404)
        return HTMLResponse(render_html(item))

    @aplicacion.post("/api/tarea")
    def crear_tarea(solicitud: SolicitudTarea):
        try:
            sesion = nueva_sesion(
                semilla=solicitud.semilla,
                n_ensayos=solicitud.n_ensayos,
                proporcion_go=configuracion.task.p_go if solicitud.proporcion_go is None else solicitud.proporcion_go,
                practica=configuracion.task.practice_trials if solicitud.practica is None else solicitud.practica,
                ventana_respuesta_s=configuracion.task.response_window_s,
                rt_min_s=configuracion.task.min_rt_s,
            )
        except (TypeError, ValueError, NeuroRadarError) as exc:
            return _error(400, "entrada_invalida", str(exc))
        _purgar_tareas(aplicacion)
        activas = sum(1 for item in aplicacion.state.tareas.values() if _tarea_activa(item))
        if activas >= aplicacion.state.max_tareas:
            return _error(
                409,
                "limite",
                "Hay demasiadas sesiones de tarea abiertas. Cancele una antes de crear otra. No se elimina una sesión activa.",
            )
        aplicacion.state.tareas[sesion.id_sesion] = sesion
        _marcar_tarea(aplicacion, sesion.id_sesion)
        return {
            "id_sesion": sesion.id_sesion,
            "advertencia": "Tarea Go/NoGo experimental. No es TOVA ni un test clínico. No sincroniza un EEG físico.",
            "n_ensayos": len(sesion.ensayos),
            "ventana_respuesta_s": sesion.ventana_respuesta_s,
            "reloj": (
                "El tiempo de reacción del navegador usa performance.now entre el dibujo y la tecla. "
                "El servidor marca la petición de presentación, no el instante exacto en pantalla. Sin sincronía EEG."
            ),
        }

    @aplicacion.post("/api/tarea/{id_sesion}/presentar")
    def presentar(id_sesion: str):
        sesion = aplicacion.state.tareas.get(id_sesion)
        if sesion is None:
            return _error(404, "no_encontrada", "La sesión de tarea no existe.")
        try:
            ensayo = sesion.presentar()
        except NeuroRadarError as exc:
            return _error(400, exc.codigo, str(exc))
        return {"indice": ensayo.indice, "tipo": ensayo.tipo, "practica": ensayo.practica}

    @aplicacion.post("/api/tarea/{id_sesion}/responder")
    def responder(id_sesion: str, solicitud: SolicitudRespuesta):
        sesion = aplicacion.state.tareas.get(id_sesion)
        if sesion is None:
            return _error(404, "no_encontrada", "La sesión de tarea no existe.")
        try:
            ensayo = sesion.responder(solicitud.indice, solicitud.rt_s, omitido=solicitud.omitido)
        except NeuroRadarError as exc:
            return _error(400, exc.codigo, str(exc))
        _marcar_tarea(aplicacion, id_sesion)
        return {"indice": ensayo.indice, "resultado": ensayo.resultado, "rt_s": ensayo.rt_s}

    @aplicacion.post("/api/tarea/{id_sesion}/cancelar")
    def cancelar_tarea(id_sesion: str):
        sesion = aplicacion.state.tareas.get(id_sesion)
        if sesion is None:
            return _error(404, "no_encontrada", "La sesión de tarea no existe.")
        sesion.cancelar()
        _marcar_tarea(aplicacion, id_sesion)
        return sesion.exportar_eventos()

    @aplicacion.get("/api/tarea/{id_sesion}")
    def cerrar_tarea(id_sesion: str):
        sesion = aplicacion.state.tareas.get(id_sesion)
        if sesion is None:
            return _error(404, "no_encontrada", "La sesión de tarea no existe.")
        return sesion.exportar_eventos()

    @aplicacion.post("/api/alinear")
    def alinear_relojes(solicitud: SolicitudAlineacion):
        try:
            return alinear(
                solicitud.eventos_eeg,
                solicitud.eventos_tarea,
                modo=solicitud.modo,
                tolerancia_s=solicitud.tolerancia_s,
                desfase_s=solicitud.desfase_s,
                mapeo=solicitud.mapeo,
            )
        except AlineacionInvalida as exc:
            return _error(409, exc.codigo, str(exc))
        except (TypeError, ValueError) as exc:
            return _error(400, "entrada_invalida", str(exc))

    @aplicacion.get("/api/hardware")
    def hardware():
        adaptador = AdaptadorHardware()
        try:
            adaptador.leer()
        except HardwarePendiente as exc:
            return {
                "estado": adaptador.estado,
                "detalle": str(exc),
                "adquisicion_probada": False,
            }
        return {"estado": "inesperado", "adquisicion_probada": False}

    web = project_root() / "web"
    if web.is_dir():
        aplicacion.mount("/", StaticFiles(directory=web, html=True), name="web")
    return aplicacion


def _modelo(aplicacion: FastAPI):
    ruta = aplicacion.state.ruta_modelo
    if ruta is None:
        candidata = project_root() / "modelos" / "sintetico_v1.json"
        ruta = candidata if candidata.is_file() else None
    if ruta is None:
        return None
    try:
        return cargar_modelo(Path(ruta))
    except (ModeloIncompatible, RutaInsegura):
        return None


def _guardar(aplicacion: FastAPI, resultado: dict, escenario: str) -> dict:
    _purgar_ejecuciones(aplicacion)
    identificador = uuid.uuid4().hex
    paquete = {
        "id_ejecucion": identificador,
        "escenario": escenario,
        "marca_tiempo": marca_tiempo(),
        **resultado,
    }
    paquete = _jsonable(paquete)
    while len(aplicacion.state.ejecuciones) >= aplicacion.state.max_ejecuciones:
        if not aplicacion.state.marcas_ejecucion:
            break
        antiguo = min(aplicacion.state.marcas_ejecucion, key=aplicacion.state.marcas_ejecucion.get)
        aplicacion.state.ejecuciones.pop(antiguo, None)
        aplicacion.state.marcas_ejecucion.pop(antiguo, None)
    aplicacion.state.ejecuciones[identificador] = paquete
    aplicacion.state.marcas_ejecucion[identificador] = time.monotonic()
    return paquete


def leer_hasta(upload: UploadFile, max_bytes: int):
    return _leer_hasta(upload, max_bytes)


async def _leer_hasta(upload: UploadFile, max_bytes: int) -> bytes:
    if max_bytes < 0:
        raise LimiteExcedido("El archivo supera el límite configurado. No se procesó.")
    total = 0
    partes = []
    while True:
        pedido = min(65536, max_bytes - total + 1)
        if pedido <= 0:
            raise LimiteExcedido("El archivo supera el límite configurado. No se procesó.")
        bloque = await upload.read(pedido)
        if not bloque:
            break
        total += len(bloque)
        if total > max_bytes:
            raise LimiteExcedido("El archivo supera el límite configurado. No se procesó.")
        partes.append(bloque)
    return b"".join(partes)


def _buscar_ejecucion(aplicacion: FastAPI, identificador: str):
    item = aplicacion.state.ejecuciones.get(identificador)
    if item is None:
        return None, "no_encontrada"
    marca = aplicacion.state.marcas_ejecucion.get(identificador)
    if marca is None or time.monotonic() - marca >= aplicacion.state.ttl_ejecucion_s:
        aplicacion.state.ejecuciones.pop(identificador, None)
        aplicacion.state.marcas_ejecucion.pop(identificador, None)
        return None, "expirada"
    return item, None


def _mensaje_ejecucion(fallo: str) -> str:
    if fallo == "expirada":
        return "La ejecución expiró en esta instancia. No se exporta otra en su lugar."
    return "No hay una ejecución con ese identificador. No se exporta otra en su lugar."


def _purgar_ejecuciones(aplicacion: FastAPI) -> None:
    ahora = time.monotonic()
    for identificador in list(aplicacion.state.ejecuciones):
        marca = aplicacion.state.marcas_ejecucion.get(identificador, 0)
        if ahora - marca >= aplicacion.state.ttl_ejecucion_s:
            aplicacion.state.ejecuciones.pop(identificador, None)
            aplicacion.state.marcas_ejecucion.pop(identificador, None)


def _tarea_activa(sesion) -> bool:
    return (not sesion.cancelada) and sesion.cursor < len(sesion.ensayos)


def _marcar_tarea(aplicacion: FastAPI, identificador: str) -> None:
    aplicacion.state.marcas_tarea[identificador] = time.monotonic()


def _purgar_tareas(aplicacion: FastAPI) -> None:
    ahora = time.monotonic()
    for identificador in list(aplicacion.state.tareas):
        sesion = aplicacion.state.tareas[identificador]
        if _tarea_activa(sesion):
            continue
        marca = aplicacion.state.marcas_tarea.get(identificador, ahora)
        if ahora - marca >= aplicacion.state.ttl_tarea_s:
            aplicacion.state.tareas.pop(identificador, None)
            aplicacion.state.marcas_tarea.pop(identificador, None)


def _error(estado: int, codigo: str, mensaje: str) -> JSONResponse:
    return JSONResponse({"error": mensaje, "codigo": codigo}, status_code=estado)


def _jsonable(valor):
    if isinstance(valor, dict):
        return {str(clave): _jsonable(item) for clave, item in valor.items()}
    if isinstance(valor, (list, tuple)):
        return [_jsonable(item) for item in valor]
    if isinstance(valor, np.ndarray):
        return _jsonable(valor.tolist())
    if isinstance(valor, np.floating):
        numero = float(valor)
        return numero if math.isfinite(numero) else None
    if isinstance(valor, np.integer):
        return int(valor)
    if isinstance(valor, float):
        return valor if math.isfinite(valor) else None
    return valor

"""Almacenamiento local de importaciones masivas. Conserva originales intactos."""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from neuroradar.errors import EntradaInvalida, LimiteExcedido, RutaInsegura
from neuroradar.io.paths import resolver_ruta_datos
from neuroradar.mass.analyze import analizar_registro
from neuroradar.mass.export import exportar_registro
from neuroradar.mass.temporal import analizar_temporal, exportar_temporal
from neuroradar.mass.features import matriz_caracteristicas
from neuroradar.mass.schema import ALGORITMO_VERSION, AVISO_NO_CLINICO, MAX_ARCHIVOS_LOTE
from neuroradar.mass.validate import validar_csv_bytes


def nombre_seguro(nombre: str) -> str:
    bruto = str(nombre or "").replace("\\", "/")
    if not bruto or bruto != bruto.strip() or ".." in bruto or bruto.startswith("/") or ":" in bruto:
        raise RutaInsegura("Nombre de archivo no permitido.")
    base = Path(bruto).name
    limpio = re.sub(r"[^A-Za-z0-9._\-]+", "_", base).strip("._")
    if not limpio or limpio in {".", ".."} or ".." in limpio:
        raise RutaInsegura("Nombre de archivo no permitido.")
    return limpio[:180]


def seudonimo_desde_archivo(nombre: str, usados: set[str]) -> str:
    """Deriva un ID público seudonimizado. No reutiliza fragmentos del nombre como ID público."""

    digest = hashlib.sha256(nombre.encode("utf-8")).hexdigest()[:8].upper()
    candidato = f"SUJETO_{digest}"
    n = 1
    while candidato in usados:
        n += 1
        candidato = f"SUJETO_{digest}_{n:02d}"
    return candidato


def normalizar_sujeto(valor: str | None) -> str:
    if not valor or not str(valor).strip():
        raise EntradaInvalida("Debe indicar un identificador de sujeto seudonimizado.")
    texto = str(valor).strip().upper()
    if not re.fullmatch(r"SUJETO_[A-Z0-9_\-]{1,40}", texto):
        raise EntradaInvalida(
            "El sujeto debe tener la forma SUJETO_XXX (sin nombres reales como identificador público)."
        )
    return texto


def normalizar_sesion(valor: str | None, existentes: list[str]) -> str:
    if valor and str(valor).strip():
        texto = str(valor).strip().upper()
        if not re.fullmatch(r"SESION_[A-Z0-9_\-]{1,40}", texto):
            raise EntradaInvalida("La sesión debe tener la forma SESION_XXX.")
        return texto
    n = 1
    while True:
        candidato = f"SESION_{n:03d}"
        if candidato not in existentes:
            return candidato
        n += 1


class AlmacenMasivo:
    def __init__(self, raiz: Path, *, max_bytes_archivo: int = 20_000_000):
        self.raiz = Path(raiz)
        self.raiz.mkdir(parents=True, exist_ok=True)
        self.max_bytes_archivo = max_bytes_archivo
        self.sujetos_dir = self.raiz / "sujetos"
        self.comparaciones_dir = self.raiz / "comparaciones"
        self.sujetos_dir.mkdir(parents=True, exist_ok=True)
        self.comparaciones_dir.mkdir(parents=True, exist_ok=True)
        self.historial_path = self.raiz / "historial_importaciones.json"
        if not self.historial_path.is_file():
            self._escribir_historial([])

    def _leer_historial(self) -> list[dict]:
        return json.loads(self.historial_path.read_text(encoding="utf-8"))

    def _escribir_historial(self, items: list[dict]) -> None:
        self.historial_path.write_text(
            json.dumps(items, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    def listar_historial(self) -> list[dict]:
        return self._leer_historial()

    def listar_registros(self) -> list[dict]:
        salida = []
        for sujeto in sorted(self.sujetos_dir.glob("SUJETO_*")):
            if not sujeto.is_dir():
                continue
            for sesion in sorted(sujeto.glob("SESION_*")):
                perfil = sesion / "resultados" / "perfil.json"
                if perfil.is_file():
                    data = json.loads(perfil.read_text(encoding="utf-8"))
                    salida.append(
                        {
                            "subject_id": sujeto.name,
                            "session_id": sesion.name,
                            "archivo": data.get("archivo"),
                            "sha256": data.get("sha256"),
                            "n_registros": data.get("n_registros"),
                            "estado_validacion": data.get("estado_validacion"),
                            "ruta": str(sesion.relative_to(self.raiz)).replace("\\", "/"),
                        }
                    )
        return salida

    def sesiones_de_sujeto(self, subject_id: str) -> list[str]:
        carpeta = self.sujetos_dir / subject_id
        if not carpeta.is_dir():
            return []
        return sorted(p.name for p in carpeta.glob("SESION_*") if p.is_dir())

    def sujetos_usados(self) -> set[str]:
        return {p.name for p in self.sujetos_dir.glob("SUJETO_*") if p.is_dir()}

    def sha256_conocidos(self) -> dict[str, dict]:
        conocidos = {}
        for item in self.listar_registros():
            if item.get("sha256"):
                conocidos[item["sha256"]] = item
        return conocidos

    def importar_archivo(
        self,
        contenido: bytes,
        nombre_original: str,
        *,
        subject_id: str | None = None,
        session_id: str | None = None,
        mapeo_manual: dict[str, str] | None = None,
        umbral_poor: float = 50.0,
        frecuencia_muestreo_raw_hz: float | None = None,
        unidades_raw: str | None = None,
        forzar_duplicado: bool = False,
    ) -> dict:
        if len(contenido) > self.max_bytes_archivo:
            raise LimiteExcedido(
                f"El archivo supera el límite de {self.max_bytes_archivo} bytes."
            )
        seguro = nombre_seguro(nombre_original)
        if not seguro.lower().endswith(".csv"):
            raise EntradaInvalida("Sólo se aceptan archivos .csv en la carga masiva.")
        digest = hashlib.sha256(contenido).hexdigest()
        conocidos = self.sha256_conocidos()
        if digest in conocidos and not forzar_duplicado:
            previo = conocidos[digest]
            return {
                "estado": "duplicado",
                "sha256": digest,
                "mensaje": "El archivo ya fue importado (mismo SHA-256).",
                "registro_previo": previo,
                "aviso": AVISO_NO_CLINICO,
            }

        validacion = validar_csv_bytes(contenido, mapeo_manual=mapeo_manual)
        if validacion.get("requiere_mapeo"):
            return {
                "estado": "requiere_mapeo",
                "sha256": digest,
                "archivo": seguro,
                "validacion": {
                    k: v for k, v in validacion.items() if k != "filas"
                },
                "aviso": AVISO_NO_CLINICO,
            }
        if validacion.get("estado") in {"corrupto", "vacio", "invalido"} and not validacion.get("filas"):
            entrada = {
                "id_importacion": uuid.uuid4().hex,
                "estado": "error",
                "archivo": seguro,
                "sha256": digest,
                "errores": validacion.get("errores"),
                "advertencias": validacion.get("advertencias"),
                "marca_tiempo": _ahora(),
            }
            self._append_historial(entrada)
            return {**entrada, "aviso": AVISO_NO_CLINICO}

        usados = self.sujetos_usados()
        sujeto = normalizar_sujeto(subject_id) if subject_id else seudonimo_desde_archivo(seguro, usados)
        if subject_id:
            sujeto = normalizar_sujeto(subject_id)
        sesiones = self.sesiones_de_sujeto(sujeto)
        sesion = normalizar_sesion(session_id, sesiones)

        destino = self.sujetos_dir / sujeto / sesion
        original_dir = destino / "original"
        resultados_dir = destino / "resultados"
        graficos_dir = destino / "graficos"
        for carpeta in (original_dir, resultados_dir, graficos_dir):
            carpeta.mkdir(parents=True, exist_ok=True)
        ruta_original = original_dir / seguro
        ruta_original.write_bytes(contenido)

        perfil = analizar_registro(
            validacion,
            subject_id=sujeto,
            session_id=sesion,
            archivo=seguro,
            sha256=digest,
            umbral_poor=umbral_poor,
            frecuencia_muestreo_raw_hz=frecuencia_muestreo_raw_hz,
            unidades_raw=unidades_raw,
        )
        temporal = analizar_temporal(
            validacion.get("filas") or [],
            subject_id=sujeto,
            session_id=sesion,
            archivo=seguro,
            sha256=digest,
            parametros={"umbral_poor": umbral_poor},
        )
        perfil["duracion_registro"] = temporal["duracion"]
        perfil["n_patrones"] = len(temporal["patrones"])
        exportacion = exportar_registro(perfil, validacion, destino)
        exportacion["analisis_temporal"] = exportar_temporal(temporal, destino)
        entrada = {
            "id_importacion": uuid.uuid4().hex,
            "estado": "ok" if validacion.get("estado") in {"ok", "parcial"} else validacion.get("estado"),
            "subject_id": sujeto,
            "session_id": sesion,
            "archivo": seguro,
            "sha256": digest,
            "n_registros": perfil.get("n_registros"),
            "columnas_detectadas": validacion.get("columnas_detectadas"),
            "columnas_mapeadas": validacion.get("columnas_mapeadas"),
            "errores": validacion.get("errores"),
            "advertencias": perfil.get("advertencias"),
            "analisis_disponibles": validacion.get("analisis_disponibles"),
            "exportacion": exportacion,
            "ruta": str(destino.relative_to(self.raiz)).replace("\\", "/"),
            "algoritmo_version": ALGORITMO_VERSION,
            "marca_tiempo": _ahora(),
            "aviso": AVISO_NO_CLINICO,
        }
        self._append_historial(entrada)
        (resultados_dir / "importacion.json").write_text(
            json.dumps(entrada, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        return entrada

    def reanalizar(
        self,
        subject_id: str,
        session_id: str,
        *,
        umbral_poor: float = 50.0,
        frecuencia_muestreo_raw_hz: float | None = None,
        unidades_raw: str | None = None,
        mapeo_manual: dict[str, str] | None = None,
    ) -> dict:
        sujeto = normalizar_sujeto(subject_id)
        sesion = normalizar_sesion(session_id, [session_id])
        destino = self.sujetos_dir / sujeto / sesion
        original_dir = destino / "original"
        if not original_dir.is_dir():
            raise EntradaInvalida("No hay una sesión importada con ese sujeto y sesión.")
        csvs = list(original_dir.glob("*.csv"))
        if not csvs:
            raise EntradaInvalida("No se encontró el CSV original de la sesión.")
        ruta = csvs[0]
        return self.importar_archivo(
            ruta.read_bytes(),
            ruta.name,
            subject_id=sujeto,
            session_id=sesion,
            mapeo_manual=mapeo_manual,
            umbral_poor=umbral_poor,
            frecuencia_muestreo_raw_hz=frecuencia_muestreo_raw_hz,
            unidades_raw=unidades_raw,
            forzar_duplicado=True,
        )

    def obtener_perfil(self, subject_id: str, session_id: str) -> dict:
        ruta = self.sujetos_dir / normalizar_sujeto(subject_id) / session_id.upper() / "resultados" / "perfil.json"
        if not ruta.is_file():
            # tolerar SESION_xxx exacto
            ruta = self.sujetos_dir / normalizar_sujeto(subject_id) / session_id / "resultados" / "perfil.json"
        if not ruta.is_file():
            raise EntradaInvalida("No hay perfil para ese sujeto y sesión.")
        return json.loads(ruta.read_text(encoding="utf-8"))

    def importar_lote(
        self,
        archivos: list[tuple[str, bytes]],
        *,
        asignaciones: dict[str, dict] | None = None,
        umbral_poor: float = 50.0,
    ) -> dict:
        if not archivos:
            raise EntradaInvalida("El lote no contiene archivos.")
        if len(archivos) > MAX_ARCHIVOS_LOTE:
            raise LimiteExcedido(f"El lote admite como máximo {MAX_ARCHIVOS_LOTE} archivos.")
        resultados = []
        asignaciones = asignaciones or {}
        for indice, (nombre, contenido) in enumerate(archivos):
            meta = asignaciones.get(nombre) or asignaciones.get(str(indice)) or {}
            try:
                item = self.importar_archivo(
                    contenido,
                    nombre,
                    subject_id=meta.get("subject_id"),
                    session_id=meta.get("session_id"),
                    mapeo_manual=meta.get("mapeo_manual"),
                    umbral_poor=umbral_poor,
                    frecuencia_muestreo_raw_hz=meta.get("frecuencia_muestreo_raw_hz"),
                    unidades_raw=meta.get("unidades_raw"),
                    forzar_duplicado=bool(meta.get("forzar_duplicado")),
                )
            except Exception as exc:  # noqa: BLE001 - el lote no debe detenerse
                item = {
                    "estado": "error",
                    "archivo": nombre_seguro(nombre) if nombre else f"archivo_{indice}",
                    "errores": [str(exc)],
                    "aviso": AVISO_NO_CLINICO,
                    "marca_tiempo": _ahora(),
                }
                self._append_historial(
                    {
                        "id_importacion": uuid.uuid4().hex,
                        **item,
                    }
                )
            resultados.append(item)
        ok = sum(1 for item in resultados if item.get("estado") in {"ok", "parcial"})
        return {
            "total": len(resultados),
            "ok": ok,
            "errores": sum(1 for item in resultados if item.get("estado") == "error"),
            "duplicados": sum(1 for item in resultados if item.get("estado") == "duplicado"),
            "requiere_mapeo": sum(1 for item in resultados if item.get("estado") == "requiere_mapeo"),
            "items": resultados,
            "aviso": AVISO_NO_CLINICO,
            "algoritmo_version": ALGORITMO_VERSION,
            "marca_tiempo": _ahora(),
        }

    def importar_desde_carpeta(self, carpeta: Path, *, patron: str = "*.csv") -> dict:
        carpeta = Path(carpeta)
        if not carpeta.is_dir():
            raise EntradaInvalida("La carpeta de origen no existe.")
        archivos = []
        for ruta in sorted(carpeta.glob(patron)):
            if ruta.is_file():
                archivos.append((ruta.name, ruta.read_bytes()))
        return self.importar_lote(archivos)

    def matriz_ia(self) -> dict:
        perfiles = []
        for item in self.listar_registros():
            perfiles.append(self.obtener_perfil(item["subject_id"], item["session_id"]))
        return matriz_caracteristicas(perfiles)

    def _append_historial(self, entrada: dict) -> None:
        items = self._leer_historial()
        items.insert(0, entrada)
        self._escribir_historial(items[:500])


def _ahora() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")

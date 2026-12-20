"""Alineación entre la tarea y el EEG. Rechaza correspondencias implícitas."""

from __future__ import annotations

from neuroradar.errors import AlineacionInvalida


def alinear(
    eventos_eeg: list[dict],
    eventos_tarea: list[dict],
    *,
    modo: str | None,
    tolerancia_s: float = 0.02,
    desfase_s: float = 0.0,
    mapeo: list[dict] | None = None,
) -> dict:
    if modo in {None, "", "navegador", "sin_correspondencia"}:
        raise AlineacionInvalida(
            "Las marcas de la versión de navegador no equivalen a sincronización con un EEG físico. "
            "Hace falta un reloj compartido o una correspondencia explícita."
        )
    if tolerancia_s < 0:
        raise AlineacionInvalida("La tolerancia de alineación no puede ser negativa.")
    if modo == "reloj_compartido":
        pares = _emparejar_por_orden(eventos_eeg, eventos_tarea)
        detalles = []
        for eeg, tarea in pares:
            delta = float(eeg["tiempo_s"]) - (float(tarea["tiempo_s"]) + desfase_s)
            if abs(delta) > tolerancia_s:
                raise AlineacionInvalida(
                    f"Desfase de {delta:.4f} s, mayor que la tolerancia de {tolerancia_s:.4f} s."
                )
            detalles.append({"ensayo": eeg.get("ensayo"), "desfase_s": delta})
        return {
            "alineado": True,
            "modo": modo,
            "tolerancia_s": tolerancia_s,
            "n_pares": len(detalles),
            "pares": detalles,
        }
    if modo == "mapeo_explicito":
        if not mapeo:
            raise AlineacionInvalida("Falta el mapeo explícito entre ensayos de la tarea y del EEG.")
        detalles = []
        eeg_por_ensayo = {ev.get("ensayo"): ev for ev in eventos_eeg}
        tarea_por_ensayo = {ev.get("ensayo"): ev for ev in eventos_tarea}
        for item in mapeo:
            eeg = eeg_por_ensayo.get(item.get("eeg"))
            tarea = tarea_por_ensayo.get(item.get("tarea"))
            if eeg is None or tarea is None:
                raise AlineacionInvalida("El mapeo cita un ensayo que no existe.")
            delta = float(eeg["tiempo_s"]) - float(tarea["tiempo_s"])
            if abs(delta) > tolerancia_s:
                raise AlineacionInvalida(
                    f"El par explícito supera la tolerancia: {delta:.4f} s."
                )
            detalles.append({"eeg": item.get("eeg"), "tarea": item.get("tarea"), "desfase_s": delta})
        return {
            "alineado": True,
            "modo": modo,
            "tolerancia_s": tolerancia_s,
            "n_pares": len(detalles),
            "pares": detalles,
        }
    raise AlineacionInvalida("Modo de alineación desconocido.")


def _emparejar_por_orden(eventos_eeg: list[dict], eventos_tarea: list[dict]) -> list[tuple[dict, dict]]:
    estimulos_eeg = [ev for ev in eventos_eeg if str(ev.get("codigo", "")).startswith("estimulo")]
    estimulos_tarea = [ev for ev in eventos_tarea if str(ev.get("codigo", "")).startswith("estimulo")]
    if len(estimulos_eeg) != len(estimulos_tarea) or not estimulos_eeg:
        raise AlineacionInvalida(
            "No hay la misma cantidad de estímulos en el EEG y en la tarea. No se fuerza la alineación."
        )
    pares = []
    for eeg, tarea in zip(estimulos_eeg, estimulos_tarea, strict=True):
        if eeg.get("codigo") != tarea.get("codigo"):
            raise AlineacionInvalida(
                "El orden Go/NoGo no coincide entre la tarea y el EEG. Alineación rechazada."
            )
        pares.append((eeg, tarea))
    return pares

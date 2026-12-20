"""Reporte HTML y utilidades de texto. El HTML sale del mismo diccionario que el JSON."""

from __future__ import annotations

import html


def texto_numero(valor) -> str:
    if valor is None:
        return "no estimable"
    return format(float(valor), ".6g")


def render_html(ejecucion: dict) -> str:
    meta = ejecucion["metadatos"]
    clasificacion = ejecucion["clasificacion"]
    filas = []
    for item in ejecucion["caracteristicas"]:
        filas.append(
            "<tr>"
            f"<td>{html.escape(item['nombre'])}</td>"
            f"<td data-valor=\"{html.escape(texto_numero(item['valor']))}\">{html.escape(texto_numero(item['valor']))}</td>"
            f"<td>{html.escape(item['unidad'])}</td>"
            f"<td>{html.escape(item['motivo'] or item['limitaciones'])}</td>"
            "</tr>"
        )
    advertencias = "".join(
        f"<li>{html.escape(item['codigo'])}: {html.escape(item['detalle'])}</li>"
        for item in ejecucion["calidad"]["advertencias"]
    ) or "<li>Sin advertencias registradas.</li>"
    exclusiones = "".join(
        f"<li>{html.escape(item['canal'])}: {html.escape(item['motivo'])}</li>"
        for item in ejecucion["calidad"]["exclusiones_canales"]
    ) or "<li>Ningún canal excluido.</li>"
    limitaciones = "".join(f"<li>{html.escape(texto)}</li>" for texto in ejecucion["limitaciones"]) or "<li>Sin limitaciones adicionales de esta ejecución.</li>"
    prediccion = clasificacion["prediccion"] or "abstención"
    figura = ejecucion.get("figura_png_base64") or ""
    imagen = (
        f"<img alt=\"Señal cruda y procesada\" src=\"data:image/png;base64,{figura}\"/>"
        if figura
        else "<p>No hay figura de señal en esta ejecución.</p>"
    )
    return f"""<!DOCTYPE html>
<html lang="es">
<head>
<meta charset="utf-8"/>
<title>Reporte NeuroRadar {html.escape(ejecucion['id_ejecucion'])}</title>
<style>
body {{ font-family: "Segoe UI", sans-serif; margin: 2rem; color: #1c1c1c; }}
.aviso {{ background: #fff4cc; border: 1px solid #c9a227; padding: 0.8rem 1rem; font-weight: 600; }}
table {{ border-collapse: collapse; width: 100%; margin-top: 1rem; }}
td, th {{ border: 1px solid #ccc; padding: 0.4rem; text-align: left; vertical-align: top; }}
img {{ max-width: 100%; }}
</style>
</head>
<body>
<p class="aviso">{html.escape(ejecucion["aviso"])}</p>
<h1>Reporte técnico de una ejecución</h1>
<p>Identificador <strong data-id="{html.escape(ejecucion["id_ejecucion"])}">{html.escape(ejecucion["id_ejecucion"])}</strong>.
Fecha {html.escape(ejecucion["marca_tiempo"]["fecha_hora"])} ({html.escape(ejecucion["marca_tiempo"]["zona"])}).</p>
<p>Software {html.escape(ejecucion["version_software"])}, configuración {html.escape(ejecucion["version_configuracion"])},
hash del registro <code>{html.escape(ejecucion["hash_registro"])}</code>.</p>
<p>Participante seudónimo {html.escape(meta["participante_id"])}, sesión {html.escape(meta["sesion_id"])},
origen {html.escape(meta["origen"])}. Etiqueta artificial de generación: {html.escape(str(meta.get("patron_artificial")))}.
Esa etiqueta no es una salida clínica ni entra como variable al clasificador.</p>
<p>Procedencia: {html.escape(meta["procedencia_etiquetas"])}</p>
<h2>Calidad</h2>
<p>Canales EEG utilizables: {ejecucion["calidad"]["n_canales_eeg_buenos"]} de {ejecucion["calidad"]["denominador_canales_eeg"]}.</p>
<ul>{advertencias}</ul>
<ul>{exclusiones}</ul>
<h2>Procesamiento</h2>
<p>Referencia: {html.escape(ejecucion["referencia"]["tipo"])}. ICA aplicada: {"sí" if ejecucion["ica"]["aplicada"] else "no"}.</p>
<p>{html.escape(ejecucion["ica"]["motivo"])}</p>
<ul>{limitaciones}</ul>
<h2>Señal</h2>
{imagen}
<h2>Características</h2>
<table>
<thead><tr><th>Nombre</th><th>Valor</th><th>Unidad</th><th>Motivo o límite</th></tr></thead>
<tbody>
{"".join(filas)}
</tbody>
</table>
<h2>Clasificación experimental</h2>
<p>Estado <strong data-estado="{html.escape(clasificacion["estado"])}">{html.escape(clasificacion["estado"])}</strong>.
Salida: <strong data-prediccion="{html.escape(prediccion)}">{html.escape(prediccion)}</strong>.</p>
<p>{html.escape(clasificacion["detalle"])}</p>
<p>{html.escape(clasificacion["aviso"])}</p>
<p>Este reporte no diagnostica, no propone tratamiento y no asigna categorías DSM-5 ni ICD-11 a partir del EEG.
Los patrones A, B y C, cuando aparecen, son etiquetas de una demostración sintética.</p>
</body>
</html>
"""

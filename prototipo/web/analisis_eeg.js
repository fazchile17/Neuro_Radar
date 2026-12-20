const estadoProgreso = document.querySelector("#progreso-texto");
const barra = document.querySelector("#progreso");
const tablaLote = document.querySelector("#tabla-lote");
const inputArchivos = document.querySelector("#archivos");
const zona = document.querySelector("#zona-drop");
let seleccion = [];

document.querySelectorAll("[data-panel]").forEach((boton) => {
  boton.addEventListener("click", () => {
    document.querySelectorAll("[data-panel]").forEach((b) => b.classList.remove("activo"));
    boton.classList.add("activo");
    ["carga", "individual", "comparacion", "exportacion", "temporal"].forEach((id) => {
      document.querySelector(`#panel-${id}`).hidden = boton.dataset.panel !== id;
    });
    if (boton.dataset.panel !== "carga") refrescarRegistros();
  });
});

function texto(valor) {
  return String(valor ?? "").replace(/[&<>"']/g, (c) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", "\"": "&quot;", "'": "&#39;",
  }[c]));
}

function archivosDesdeLista(lista) {
  seleccion = [...lista].filter((f) => f.name.toLowerCase().endsWith(".csv")).slice(0, 100);
  pintarSeleccion();
}

inputArchivos.addEventListener("change", () => archivosDesdeLista(inputArchivos.files || []));

["dragenter", "dragover"].forEach((ev) => {
  zona.addEventListener(ev, (e) => {
    e.preventDefault();
    zona.classList.add("sobre");
  });
});
["dragleave", "drop"].forEach((ev) => {
  zona.addEventListener(ev, (e) => {
    e.preventDefault();
    zona.classList.remove("sobre");
  });
});
zona.addEventListener("drop", (e) => {
  archivosDesdeLista(e.dataTransfer.files || []);
});

function pintarSeleccion() {
  tablaLote.innerHTML = "";
  seleccion.forEach((archivo, indice) => {
    const sujeto = `SUJETO_${String(indice + 1).padStart(3, "0")}`;
    const fila = document.createElement("tr");
    fila.dataset.nombre = archivo.name;
    fila.innerHTML = `
      <td>${texto(archivo.name)}</td>
      <td><input data-campo="subject_id" value="${sujeto}"/></td>
      <td><input data-campo="session_id" value="SESION_001"/></td>
      <td class="estado">pendiente</td>
      <td class="n">—</td>
      <td class="cols">—</td>
      <td class="detalle">—</td>
    `;
    tablaLote.appendChild(fila);
  });
  estadoProgreso.textContent = `${seleccion.length} archivo(s) listos.`;
  barra.value = 0;
}

function asignacionesDesdeTabla() {
  const mapa = {};
  [...tablaLote.querySelectorAll("tr")].forEach((fila) => {
    const nombre = fila.dataset.nombre;
    mapa[nombre] = {
      subject_id: fila.querySelector('[data-campo="subject_id"]').value.trim(),
      session_id: fila.querySelector('[data-campo="session_id"]').value.trim(),
    };
  });
  return mapa;
}

document.querySelector("#boton-validar").addEventListener("click", async () => {
  if (!seleccion.length) {
    estadoProgreso.textContent = "Seleccione al menos un CSV.";
    return;
  }
  barra.max = seleccion.length;
  for (let i = 0; i < seleccion.length; i += 1) {
    const archivo = seleccion[i];
    const fila = tablaLote.querySelectorAll("tr")[i];
    const form = new FormData();
    form.append("archivo", archivo, archivo.name);
    try {
      const resp = await fetch("/api/masivo/validar", { method: "POST", body: form });
      const datos = await resp.json();
      fila.querySelector(".estado").textContent = datos.estado || (resp.ok ? "ok" : "error");
      fila.querySelector(".n").textContent = datos.n_filas ?? "—";
      fila.querySelector(".cols").textContent = (datos.columnas_detectadas || []).join(", ");
      fila.querySelector(".detalle").textContent = (datos.errores || datos.advertencias || []).slice(0, 2).join(" | ") || "validado";
    } catch (error) {
      fila.querySelector(".estado").textContent = "error_red";
      fila.querySelector(".detalle").textContent = "No se pudo contactar el servicio.";
    }
    barra.value = i + 1;
    estadoProgreso.textContent = `Validando ${i + 1}/${seleccion.length}`;
  }
  estadoProgreso.textContent = "Validación terminada.";
  await cargarHistorial();
});

document.querySelector("#boton-procesar").addEventListener("click", async () => {
  if (!seleccion.length) {
    estadoProgreso.textContent = "Seleccione al menos un CSV.";
    return;
  }
  const form = new FormData();
  seleccion.forEach((archivo) => form.append("archivos", archivo, archivo.name));
  form.append("asignaciones", JSON.stringify(asignacionesDesdeTabla()));
  form.append("umbral_poor", document.querySelector("#umbral-poor").value || "50");
  estadoProgreso.textContent = "Procesando lote…";
  barra.value = 0;
  try {
    const resp = await fetch("/api/masivo/importar-lote", { method: "POST", body: form });
    const datos = await resp.json();
    if (!resp.ok) {
      estadoProgreso.textContent = datos.error || "Lote rechazado.";
      return;
    }
    const porNombre = Object.fromEntries((datos.items || []).map((item) => [item.archivo, item]));
    [...tablaLote.querySelectorAll("tr")].forEach((fila) => {
      const item = porNombre[fila.dataset.nombre] || {};
      fila.querySelector(".estado").textContent = item.estado || "desconocido";
      fila.querySelector(".n").textContent = item.n_registros ?? "—";
      fila.querySelector(".cols").textContent = (item.columnas_detectadas || []).join(", ");
      fila.querySelector(".detalle").textContent = (item.errores || item.advertencias || []).slice(0, 2).join(" | ") || item.mensaje || "";
      if (item.subject_id) fila.querySelector('[data-campo="subject_id"]').value = item.subject_id;
      if (item.session_id) fila.querySelector('[data-campo="session_id"]').value = item.session_id;
    });
    barra.value = 100;
    estadoProgreso.textContent = `Lote: ${datos.ok} ok, ${datos.errores} errores, ${datos.duplicados} duplicados de ${datos.total}.`;
  } catch (error) {
    estadoProgreso.textContent = "No se pudo contactar el servicio local.";
  }
  await cargarHistorial();
  await refrescarRegistros();
});

document.querySelector("#boton-datos-repo").addEventListener("click", async () => {
  estadoProgreso.textContent = "Importando carpeta DATOS…";
  try {
    const resp = await fetch("/api/masivo/importar-carpeta", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ carpeta: "DATOS", patron: "*.csv" }),
    });
    const datos = await resp.json();
    if (!resp.ok) {
      estadoProgreso.textContent = datos.error || "No se pudo importar DATOS.";
      return;
    }
    estadoProgreso.textContent = `DATOS: ${datos.ok} ok / ${datos.total} total (${datos.duplicados} duplicados, ${datos.errores} errores).`;
    barra.value = 100;
  } catch (error) {
    estadoProgreso.textContent = "No se pudo contactar el servicio.";
  }
  await cargarHistorial();
  await refrescarRegistros();
});

async function cargarHistorial() {
  try {
    const resp = await fetch("/api/masivo/historial");
    const datos = await resp.json();
    document.querySelector("#historial").textContent = JSON.stringify(datos.items?.slice(0, 20) || [], null, 2);
  } catch (error) {
    document.querySelector("#historial").textContent = "Historial no disponible.";
  }
}

async function refrescarRegistros() {
  const resp = await fetch("/api/masivo/registros");
  const datos = await resp.json();
  const items = datos.items || [];
  const opciones = items.map((item) =>
    `<option value="${texto(item.subject_id)}|${texto(item.session_id)}">${texto(item.subject_id)} / ${texto(item.session_id)} — ${texto(item.archivo)}</option>`
  ).join("");
  document.querySelector("#selector-registro").innerHTML = opciones;
  document.querySelector("#selector-export").innerHTML = opciones;
  document.querySelector("#selector-temporal").innerHTML = opciones;
  document.querySelector("#lista-comparar").innerHTML = items.map((item) =>
    `<label><input type="checkbox" data-sid="${texto(item.subject_id)}" data-ses="${texto(item.session_id)}"/> ${texto(item.subject_id)} / ${texto(item.session_id)}</label>`
  ).join("<br/>");
}

document.querySelector("#boton-cargar-registro").addEventListener("click", async () => {
  const valor = document.querySelector("#selector-registro").value;
  if (!valor) return;
  const [subject_id, session_id] = valor.split("|");
  const resp = await fetch(`/api/masivo/registros/${encodeURIComponent(subject_id)}/${encodeURIComponent(session_id)}`);
  const perfil = await resp.json();
  if (!resp.ok) {
    document.querySelector("#detalle-individual").textContent = perfil.error || "No encontrado";
    return;
  }
  document.querySelector("#detalle-individual").innerHTML = `
    <dl>
      <dt>Sujeto</dt><dd>${texto(perfil.subject_id)}</dd>
      <dt>Sesión</dt><dd>${texto(perfil.session_id)}</dd>
      <dt>Archivo</dt><dd>${texto(perfil.archivo)}</dd>
      <dt>Registros</dt><dd>${texto(perfil.n_registros)}</dd>
      <dt>Calidad % poorSignal=0</dt><dd>${texto(perfil.calidad?.pct_poor_igual_cero)}</dd>
      <dt>Media atención</dt><dd>${texto(perfil.indices?.attention?.media)}</dd>
      <dt>Media relajación</dt><dd>${texto(perfil.indices?.meditation?.media)}</dd>
      <dt>Welch/FFT raw</dt><dd>${texto(perfil.raw?.welch_fft_ejecutado)}</dd>
    </dl>
    <p>${texto((perfil.advertencias || []).slice(0, 5).join(" · "))}</p>
  `;
  dibujarSerie("lienzo-atencion", perfil.series_para_grafico?.attention || [], "#1f4e79", "Atención");
  dibujarSerie("lienzo-relajacion", perfil.series_para_grafico?.meditation || [], "#0b6e4f", "Relajación");
  dibujarBandas(perfil.series_para_grafico?.bandas || {});
});

document.querySelector("#boton-reanalizar").addEventListener("click", async () => {
  const valor = document.querySelector("#selector-registro").value;
  if (!valor) return;
  const [subject_id, session_id] = valor.split("|");
  const resp = await fetch("/api/masivo/reanalizar", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      subject_id,
      session_id,
      umbral_poor: Number(document.querySelector("#umbral-poor").value || 50),
    }),
  });
  const datos = await resp.json();
  document.querySelector("#detalle-individual").textContent = resp.ok
    ? `Reanalizado: ${datos.subject_id}/${datos.session_id}`
    : (datos.error || "Error");
  await refrescarRegistros();
});

document.querySelector("#boton-comparar").addEventListener("click", async () => {
  const registros = [...document.querySelectorAll("#lista-comparar input:checked")].map((input) => ({
    subject_id: input.dataset.sid,
    session_id: input.dataset.ses,
  }));
  const resp = await fetch("/api/masivo/comparar", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ registros }),
  });
  const datos = await resp.json();
  document.querySelector("#salida-comparacion").textContent = JSON.stringify(datos, null, 2);
  if (resp.ok) dibujarBarras(datos.barras?.mean_attention || []);
});

document.querySelectorAll("[data-export]").forEach((boton) => {
  boton.addEventListener("click", () => {
    const valor = document.querySelector("#selector-export").value;
    if (!valor) {
      document.querySelector("#estado-export").textContent = "Elija un registro.";
      return;
    }
    const [subject_id, session_id] = valor.split("|");
    const tipo = boton.dataset.export;
    window.location.href = `/api/masivo/export/${encodeURIComponent(subject_id)}/${encodeURIComponent(session_id)}/${tipo}`;
    document.querySelector("#estado-export").textContent = `Descarga solicitada: ${tipo}`;
  });
});

function dibujarSerie(id, valores, color, titulo) {
  const lienzo = document.querySelector(`#${id}`);
  const ctx = lienzo.getContext("2d");
  ctx.clearRect(0, 0, lienzo.width, lienzo.height);
  ctx.fillStyle = "#fff";
  ctx.fillRect(0, 0, lienzo.width, lienzo.height);
  ctx.fillStyle = "#222";
  ctx.fillText(titulo, 10, 16);
  const finitos = valores.filter((v) => typeof v === "number" && Number.isFinite(v));
  if (!finitos.length) {
    ctx.fillText("Sin datos finitos", 10, 40);
    return;
  }
  const min = Math.min(...finitos);
  const max = Math.max(...finitos);
  ctx.beginPath();
  ctx.strokeStyle = color;
  valores.forEach((valor, i) => {
    if (typeof valor !== "number" || !Number.isFinite(valor)) return;
    const x = 40 + (i / Math.max(valores.length - 1, 1)) * (lienzo.width - 60);
    const y = 30 + ((max - valor) / (max - min || 1)) * (lienzo.height - 50);
    if (i === 0) ctx.moveTo(x, y);
    else ctx.lineTo(x, y);
  });
  ctx.stroke();
  ctx.fillText(`${min.toFixed(2)} – ${max.toFixed(2)}`, 10, lienzo.height - 8);
}

function dibujarBandas(bandas) {
  const lienzo = document.querySelector("#lienzo-bandas");
  const ctx = lienzo.getContext("2d");
  ctx.clearRect(0, 0, lienzo.width, lienzo.height);
  ctx.fillStyle = "#fff";
  ctx.fillRect(0, 0, lienzo.width, lienzo.height);
  ctx.fillStyle = "#222";
  ctx.fillText("Subbandas del dispositivo", 10, 16);
  const colores = ["#1f4e79", "#0b6e4f", "#8a4b08", "#6b2d5c", "#2f5d50", "#7a5c00", "#3d5a80", "#9a3412"];
  Object.entries(bandas).forEach(([nombre, serie], idx) => {
    const finitos = (serie || []).filter((v) => typeof v === "number" && Number.isFinite(v));
    if (!finitos.length) return;
    const min = Math.min(...finitos);
    const max = Math.max(...finitos);
    ctx.beginPath();
    ctx.strokeStyle = colores[idx % colores.length];
    serie.forEach((valor, i) => {
      if (typeof valor !== "number" || !Number.isFinite(valor)) return;
      const x = 40 + (i / Math.max(serie.length - 1, 1)) * (lienzo.width - 60);
      const y = 30 + ((max - valor) / (max - min || 1)) * (lienzo.height - 50);
      if (i === 0) ctx.moveTo(x, y);
      else ctx.lineTo(x, y);
    });
    ctx.stroke();
    ctx.fillStyle = colores[idx % colores.length];
    ctx.fillText(nombre, 10 + idx * 90, 32);
  });
}

function dibujarBarras(items) {
  const lienzo = document.querySelector("#lienzo-barras");
  const ctx = lienzo.getContext("2d");
  ctx.clearRect(0, 0, lienzo.width, lienzo.height);
  ctx.fillStyle = "#fff";
  ctx.fillRect(0, 0, lienzo.width, lienzo.height);
  if (!items.length) return;
  const max = Math.max(...items.map((i) => i.valor));
  const ancho = (lienzo.width - 40) / items.length;
  items.forEach((item, i) => {
    const alto = ((item.valor || 0) / (max || 1)) * (lienzo.height - 60);
    ctx.fillStyle = "#1f4e79";
    ctx.fillRect(20 + i * ancho, lienzo.height - 30 - alto, Math.max(ancho - 8, 4), alto);
    ctx.fillStyle = "#222";
    ctx.fillText(item.subject_id, 20 + i * ancho, lienzo.height - 10);
  });
}

const BANDAS = ["delta", "theta", "lowAlpha", "highAlpha", "lowBeta", "highBeta", "lowGamma", "midGamma"];
const COLORES = {
  delta: "#6b7280", theta: "#eab308", lowAlpha: "#14b8a6", highAlpha: "#16a34a",
  lowBeta: "#2563eb", highBeta: "#7c3aed", lowGamma: "#ec4899", midGamma: "#dc2626",
};
let analisisTemporal = null;
let bandasActivas = new Set(BANDAS);
let escalaLog = false;
let vista = { t0: null, t1: null };
let focoIndice = null;

document.querySelector("#boton-temporal").addEventListener("click", cargarTemporal);
document.querySelector("#bandas-todas").addEventListener("click", () => {
  bandasActivas = new Set(BANDAS);
  document.querySelectorAll("#leyenda-bandas input").forEach((input) => { input.checked = true; });
  dibujarDot();
});
document.querySelector("#escala-lineal").addEventListener("click", () => { escalaLog = false; dibujarDot(); });
document.querySelector("#escala-log").addEventListener("click", () => { escalaLog = true; dibujarDot(); });
document.querySelector("#zoom-reset").addEventListener("click", () => { vista = { t0: null, t1: null }; focoIndice = null; dibujarDot(); });
document.querySelector("#export-puntos").addEventListener("click", exportarPuntosVisibles);
document.querySelector("#filtro-banda").addEventListener("input", pintarPatrones);
document.querySelector("#filtro-patron").addEventListener("input", pintarPatrones);
document.querySelector("#filtro-calidad").addEventListener("change", pintarPatrones);
document.querySelector("#boton-comparar-temporal").addEventListener("click", compararTemporal);
document.querySelector("#lienzo-dot").addEventListener("wheel", (evento) => {
  evento.preventDefault();
  if (!analisisTemporal) return;
  const rango = rangoActual();
  const centro = (rango[0] + rango[1]) / 2;
  const factor = evento.deltaY > 0 ? 1.25 : 0.8;
  const mitad = ((rango[1] - rango[0]) * factor) / 2;
  vista = { t0: centro - mitad, t1: centro + mitad };
  dibujarDot();
}, { passive: false });
let arrastre = null;
document.querySelector("#lienzo-dot").addEventListener("mousedown", (evento) => { arrastre = evento.offsetX; });
document.querySelector("#lienzo-dot").addEventListener("mouseup", (evento) => {
  if (arrastre == null || !analisisTemporal) return;
  const rango = rangoActual();
  const ancho = document.querySelector("#lienzo-dot").width - 70;
  const delta = ((arrastre - evento.offsetX) / ancho) * (rango[1] - rango[0]);
  vista = { t0: rango[0] + delta, t1: rango[1] + delta };
  arrastre = null;
  dibujarDot();
});
document.querySelector("#lienzo-dot").addEventListener("mousemove", (evento) => {
  if (!analisisTemporal) return;
  const hit = puntoCercano(evento.offsetX, evento.offsetY);
  document.querySelector("#tooltip-dot").textContent = hit
    ? `${hit.banda} · ${hit.timestamp || "sin timestamp"} · índice ${hit.indice} · valor ${hit.valor}`
    : "Pase el cursor sobre un punto.";
});

async function cargarTemporal() {
  const valor = document.querySelector("#selector-temporal").value;
  if (!valor) return;
  const [subject_id, session_id] = valor.split("|");
  const resp = await fetch(`/api/masivo/registros/${encodeURIComponent(subject_id)}/${encodeURIComponent(session_id)}/temporal`);
  const datos = await resp.json();
  if (!resp.ok) {
    document.querySelector("#duracion-temporal").textContent = datos.error || "No se pudo cargar.";
    return;
  }
  analisisTemporal = datos;
  vista = { t0: null, t1: null };
  const dur = datos.duracion || {};
  document.querySelector("#duracion-temporal").textContent = dur.duracion_conocida
    ? `Inicio ${dur.inicio}. Fin ${dur.fin}. Duración ${dur.duracion_texto}. Intervalo mediano ${dur.intervalo_mediano_s} s. Duplicados ${dur.timestamps_duplicados}. Cálculo sobre ${datos.n_puntos_calculo} lecturas; vista ${datos.n_puntos_visuales}.`
    : "Duración desconocida: los timestamps no tienen resolución suficiente.";
  document.querySelector("#export-png").href = `/api/masivo/export-temporal/${encodeURIComponent(subject_id)}/${encodeURIComponent(session_id)}/grafico_dotplot.png`;
  const leyenda = document.querySelector("#leyenda-bandas");
  leyenda.innerHTML = BANDAS.map((banda) =>
    `<label><input type="checkbox" data-banda="${banda}" checked/> <span style="color:${COLORES[banda]}">${banda}</span></label>`
  ).join("");
  leyenda.querySelectorAll("input").forEach((input) => {
    input.addEventListener("change", () => {
      if (input.checked) bandasActivas.add(input.dataset.banda);
      else bandasActivas.delete(input.dataset.banda);
      dibujarDot();
    });
  });
  pintarPatrones();
  dibujarDot();
  dibujarExtra();
}

function puntosVisibles() {
  const puntos = analisisTemporal?.puntos_visuales || [];
  const [t0, t1] = rangoActual();
  return puntos.filter((punto) => {
    const t = punto.t_s ?? punto.indice;
    return t >= t0 && t <= t1;
  });
}

function rangoActual() {
  const puntos = analisisTemporal?.puntos_visuales || [];
  const tiempos = puntos.map((punto) => punto.t_s ?? punto.indice).filter((t) => Number.isFinite(t));
  const min = tiempos.length ? Math.min(...tiempos) : 0;
  const max = tiempos.length ? Math.max(...tiempos) : 1;
  return [vista.t0 ?? min, vista.t1 ?? max];
}

function dibujarDot() {
  const lienzo = document.querySelector("#lienzo-dot");
  const ctx = lienzo.getContext("2d");
  ctx.clearRect(0, 0, lienzo.width, lienzo.height);
  ctx.fillStyle = "#fff";
  ctx.fillRect(0, 0, lienzo.width, lienzo.height);
  if (!analisisTemporal) return;
  const visibles = puntosVisibles();
  const valores = [];
  visibles.forEach((punto) => BANDAS.forEach((banda) => {
    if (bandasActivas.has(banda) && Number.isFinite(punto[banda]) && punto[banda] > 0 || (bandasActivas.has(banda) && Number.isFinite(punto[banda]) && !escalaLog)) {
      if (Number.isFinite(punto[banda]) && (!escalaLog || punto[banda] > 0)) valores.push(punto[banda]);
    }
  }));
  if (!valores.length) {
    ctx.fillStyle = "#222";
    ctx.fillText("Sin puntos visibles para las bandas activas.", 16, 40);
    return;
  }
  const [t0, t1] = rangoActual();
  const yMin = Math.min(...valores);
  const yMax = Math.max(...valores);
  const yDe = (valor) => {
    const v = escalaLog ? Math.log10(valor) : valor;
    const a = escalaLog ? Math.log10(Math.min(...valores.filter((n) => n > 0))) : yMin;
    const b = escalaLog ? Math.log10(yMax) : yMax;
    return 30 + ((b - v) / (b - a || 1)) * (lienzo.height - 60);
  };
  const xDe = (t) => 50 + ((t - t0) / (t1 - t0 || 1)) * (lienzo.width - 70);
  ctx.fillStyle = "#222";
  ctx.fillText(escalaLog ? "Escala logarítmica del indicador" : "Escala lineal del indicador", 12, 16);
  BANDAS.forEach((banda) => {
    if (!bandasActivas.has(banda)) return;
    ctx.fillStyle = COLORES[banda];
    visibles.forEach((punto) => {
      const valor = punto[banda];
      if (!Number.isFinite(valor) || (escalaLog && valor <= 0)) return;
      ctx.fillRect(xDe(punto.t_s ?? punto.indice) - 2, yDe(valor) - 2, 4, 4);
    });
  });
  if (focoIndice != null) {
    ctx.strokeStyle = "#111";
    const x = xDe(focoIndice);
    ctx.strokeRect(x - 6, 24, 12, lienzo.height - 48);
  }
}

function dibujarExtra() {
  const lienzo = document.querySelector("#lienzo-extra");
  const ctx = lienzo.getContext("2d");
  ctx.clearRect(0, 0, lienzo.width, lienzo.height);
  ctx.fillStyle = "#fff";
  ctx.fillRect(0, 0, lienzo.width, lienzo.height);
  const series = [
    ["attention", "#1f4e79"],
    ["meditation", "#0b6e4f"],
    ["poorSignal", "#8a4b08"],
    ["blinkStrength", "#9a3412"],
  ];
  const puntos = analisisTemporal?.puntos_visuales || [];
  series.forEach(([clave, color], idx) => {
    ctx.strokeStyle = color;
    ctx.beginPath();
    puntos.forEach((punto, i) => {
      if (!Number.isFinite(punto[clave])) return;
      const x = 40 + (i / Math.max(puntos.length - 1, 1)) * (lienzo.width - 60);
      const y = 20 + idx * 48 + (1 - punto[clave] / (Math.max(...puntos.map((p) => p[clave]).filter(Number.isFinite)) || 1)) * 36;
      if (i === 0) ctx.moveTo(x, y);
      else ctx.lineTo(x, y);
    });
    ctx.stroke();
    ctx.fillStyle = color;
    ctx.fillText(clave, 8, 28 + idx * 48);
  });
}

function pintarPatrones() {
  const cuerpo = document.querySelector("#tabla-patrones");
  cuerpo.innerHTML = "";
  const banda = document.querySelector("#filtro-banda").value.trim().toLowerCase();
  const patron = document.querySelector("#filtro-patron").value.trim().toLowerCase();
  const calidad = document.querySelector("#filtro-calidad").value;
  (analisisTemporal?.patrones || []).filter((item) => {
    if (banda && !String(item.banda).toLowerCase().includes(banda)) return false;
    if (patron && !String(item.patron).toLowerCase().includes(patron)) return false;
    if (calidad && item.calidad !== calidad) return false;
    return true;
  }).slice(0, 200).forEach((item) => {
    const fila = document.createElement("tr");
    fila.innerHTML = `<td>${texto(item.tiempo)}</td><td>${texto(item.banda)}</td><td>${texto(item.patron)}</td><td>${texto(item.intensidad)}</td><td>${texto(item.calidad)}</td>`;
    fila.addEventListener("click", () => {
      focoIndice = item.t_s ?? item.indice;
      const ancho = 15;
      vista = { t0: (focoIndice || 0) - ancho, t1: (focoIndice || 0) + ancho };
      document.querySelector("#explicacion-patron").textContent = `${item.explicacion} Método: ${item.metodo}`;
      dibujarDot();
    });
    cuerpo.appendChild(fila);
  });
}

function puntoCercano(x, y) {
  if (!analisisTemporal) return null;
  const [t0, t1] = rangoActual();
  const lienzo = document.querySelector("#lienzo-dot");
  let mejor = null;
  let distancia = 12;
  puntosVisibles().forEach((punto) => {
    BANDAS.forEach((banda) => {
      if (!bandasActivas.has(banda) || !Number.isFinite(punto[banda])) return;
      const px = 50 + (((punto.t_s ?? punto.indice) - t0) / (t1 - t0 || 1)) * (lienzo.width - 70);
      if (Math.abs(px - x) < distancia) {
        distancia = Math.abs(px - x);
        mejor = { banda, timestamp: punto.timestamp, indice: punto.indice, valor: punto[banda] };
      }
    });
  });
  return mejor;
}

function exportarPuntosVisibles() {
  const filas = ["indice,timestamp,t_s," + [...bandasActivas].join(",")];
  puntosVisibles().forEach((punto) => {
    filas.push([punto.indice, punto.timestamp, punto.t_s, ...[...bandasActivas].map((banda) => punto[banda])].join(","));
  });
  const blob = new Blob([filas.join("\n")], { type: "text/csv" });
  const url = URL.createObjectURL(blob);
  const enlace = document.createElement("a");
  enlace.href = url;
  enlace.download = "puntos_mostrados.csv";
  enlace.click();
  URL.revokeObjectURL(url);
}

async function compararTemporal() {
  const registros = [...document.querySelectorAll("#lista-comparar input:checked")].map((input) => ({
    subject_id: input.dataset.sid,
    session_id: input.dataset.ses,
  }));
  const resp = await fetch("/api/masivo/comparar-temporal", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ registros }),
  });
  const datos = await resp.json();
  const modo = document.querySelector("input[name='eje-comp']:checked").value;
  document.querySelector("#salida-temporal-comp").textContent = resp.ok
    ? `Eje ${modo}. ${datos.advertencia_porcentaje}\n` + JSON.stringify(datos.sujetos?.map((s) => ({
      id: s.subject_id, duracion: s.duracion.duracion_texto, patrones: s.n_patrones, calidad: s.pct_calidad,
    })), null, 2)
    : (datos.error || "No se pudo comparar.");
}

cargarHistorial();
refrescarRegistros().catch(() => {});

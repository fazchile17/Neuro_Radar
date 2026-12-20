const estado = document.querySelector("#estado");
const botones = [...document.querySelectorAll("[data-escenario]")];
const botonImportar = document.querySelector("#boton-importar");
const selectorCanal = document.querySelector("#canal-senal");
let ocupado = false;
let ultimoGrafico = null;
let sesionActiva = null;

function bloquear(activo) {
  ocupado = activo;
  botones.forEach((boton) => { boton.disabled = activo; });
  botonImportar.disabled = activo;
}

function ocultarResultado() {
  document.querySelector("#panel-resultado").hidden = true;
}

async function ejecutar(escenario) {
  if (ocupado) return;
  bloquear(true);
  estado.textContent = "Cargando y procesando el escenario…";
  ocultarResultado();
  try {
    const respuesta = await fetch("/api/ejecutar", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ escenario }),
    });
    const datos = await respuesta.json();
    if (!respuesta.ok) {
      estado.textContent = datos.error || "La solicitud fue rechazada.";
      return;
    }
    pintar(datos);
    estado.textContent = "Ejecución terminada.";
  } catch (error) {
    ocultarResultado();
    estado.textContent = "No se pudo contactar el servicio local. Puede volver a intentar el escenario.";
  } finally {
    bloquear(false);
  }
}

botones.forEach((boton) => {
  boton.addEventListener("click", () => ejecutar(boton.dataset.escenario));
});

document.querySelector("#importar").addEventListener("submit", async (evento) => {
  evento.preventDefault();
  if (ocupado) return;
  const meta = document.querySelector("#archivo-meta").files[0];
  const senal = document.querySelector("#archivo-senal").files[0];
  if (!meta || !senal) {
    estado.textContent = "Faltan el JSON de metadatos o el CSV de la señal.";
    return;
  }
  bloquear(true);
  ocultarResultado();
  estado.textContent = "Importando…";
  const formulario = new FormData();
  formulario.append("metadatos", meta);
  formulario.append("senal", senal);
  try {
    const respuesta = await fetch("/api/importar", { method: "POST", body: formulario });
    const datos = await respuesta.json();
    if (!respuesta.ok) {
      ocultarResultado();
      estado.textContent = datos.error || "Importación rechazada.";
      return;
    }
    pintar(datos);
    estado.textContent = "Importación procesada.";
  } catch (error) {
    ocultarResultado();
    estado.textContent = "No se pudo contactar el servicio local. La importación no se completó. Puede volver a intentarlo.";
  } finally {
    bloquear(false);
  }
});

function texto(valor) {
  return String(valor ?? "").replace(/[&<>"']/g, (caracter) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", "\"": "&quot;", "'": "&#39;",
  }[caracter]));
}

function pintar(datos) {
  document.querySelector("#panel-resultado").hidden = false;
  const meta = datos.metadatos;
  document.querySelector("#metadatos").innerHTML = [
    ["Ejecución", datos.id_ejecucion],
    ["Fecha", `${datos.marca_tiempo.fecha_hora} (${datos.marca_tiempo.zona})`],
    ["Origen", meta.origen],
    ["Participante", meta.participante_id],
    ["Frecuencia", `${meta.frecuencia_hz} Hz`],
    ["Unidad declarada", meta.unidad_amplitud],
    ["Etiqueta artificial de generación", meta.patron_artificial ?? "ninguna"],
    ["Hash", datos.hash_registro],
    ["Aviso", datos.aviso],
  ].map(([clave, valor]) => `<dt>${texto(clave)}</dt><dd>${texto(valor)}</dd>`).join("");
  const calidad = datos.calidad;
  const items = [
    `Canales EEG utilizables: ${calidad.n_canales_eeg_buenos} de ${calidad.denominador_canales_eeg}.`,
    ...calidad.advertencias.map((item) => `${item.codigo}: ${item.detalle}`),
    ...calidad.exclusiones_canales.map((item) => `Excluido ${item.canal}: ${item.motivo}`),
  ];
  document.querySelector("#calidad").innerHTML = items.map((item) => `<li>${texto(item)}</li>`).join("");
  document.querySelector("#tabla").innerHTML = datos.caracteristicas.map((item) => {
    const valor = item.estimable ? item.valor : "no estimable";
    return `<tr><td>${texto(item.nombre)}</td><td>${texto(valor)}</td><td>${texto(item.unidad)}</td><td>${texto(item.motivo || item.limitaciones)}</td></tr>`;
  }).join("");
  const clasificacion = datos.clasificacion;
  const caja = document.querySelector("#clasificacion");
  caja.className = clasificacion.prediccion ? "ok" : "abstencion";
  caja.textContent = clasificacion.prediccion
    ? `Patrón artificial ${clasificacion.prediccion}. ${clasificacion.detalle} ${clasificacion.aviso}`
    : `Abstención (${clasificacion.estado}). ${clasificacion.detalle}`;
  document.querySelector("#enlace-json").href = `/api/ejecuciones/${datos.id_ejecucion}/reporte.json`;
  document.querySelector("#enlace-html").href = `/api/ejecuciones/${datos.id_ejecucion}/reporte.html`;
  document.querySelector("#nota-senal").textContent = datos.grafico.nota || "";
  ultimoGrafico = datos.grafico;
  llenarCanales(datos.grafico);
  dibujar(datos.grafico, selectorCanal.value);
}

function llenarCanales(grafico) {
  const previo = selectorCanal.value;
  selectorCanal.innerHTML = "";
  grafico.canales.forEach((canal, indice) => {
    const opcion = document.createElement("option");
    opcion.value = String(indice);
    opcion.textContent = canal.nombre;
    selectorCanal.appendChild(opcion);
  });
  if ([...selectorCanal.options].some((opcion) => opcion.value === previo)) {
    selectorCanal.value = previo;
  }
}

selectorCanal.addEventListener("change", () => {
  if (ultimoGrafico) dibujar(ultimoGrafico, selectorCanal.value);
});

function finito(valor) {
  return typeof valor === "number" && Number.isFinite(valor);
}

function segmentos(tiempos, valores) {
  const n = Math.min(tiempos.length, valores.length);
  const pasos = [];
  for (let i = 1; i < n; i += 1) {
    if (finito(tiempos[i]) && finito(tiempos[i - 1]) && tiempos[i] > tiempos[i - 1]) {
      pasos.push(tiempos[i] - tiempos[i - 1]);
    }
  }
  pasos.sort((a, b) => a - b);
  const paso = pasos.length ? pasos[Math.floor(pasos.length / 2)] : null;
  const trozos = [];
  let actual = [];
  const cerrar = () => {
    if (actual.length) trozos.push(actual);
    actual = [];
  };
  for (let i = 0; i < n; i += 1) {
    const t = tiempos[i];
    const v = valores[i];
    if (!finito(t) || !finito(v)) {
      cerrar();
      continue;
    }
    if (actual.length && paso && t - actual[actual.length - 1].t > paso * 2.5) {
      cerrar();
    }
    actual.push({ t, v });
  }
  cerrar();
  return trozos;
}

function dibujar(grafico, indiceCanal) {
  const lienzo = document.querySelector("#lienzo");
  const ctx = lienzo.getContext("2d");
  const ancho = lienzo.width;
  const alto = lienzo.height;
  ctx.clearRect(0, 0, ancho, alto);
  ctx.fillStyle = "#fff";
  ctx.fillRect(0, 0, ancho, alto);
  const nota = document.querySelector("#escala-senal");
  if (!grafico.canales.length) {
    ctx.fillStyle = "#222";
    ctx.font = "14px Segoe UI, sans-serif";
    ctx.fillText("Sin canal utilizable. No se inventa una anatomía ni un cero.", 16, 40);
    nota.textContent = grafico.nota || "Sin canal utilizable.";
    return;
  }
  const canal = grafico.canales[Number(indiceCanal) || 0] || grafico.canales[0];
  const cruda = segmentos(canal.t_s, canal.cruda_uV);
  const procesada = segmentos(canal.t_s, canal.procesada_uV);
  const puntos = [...cruda, ...procesada].flat();
  if (!puntos.length) {
    ctx.fillStyle = "#222";
    ctx.font = "14px Segoe UI, sans-serif";
    ctx.fillText("Sin valores finitos. Un valor ausente no se dibuja como cero.", 16, 40);
    nota.textContent = `Canal ${canal.nombre}. No hay amplitud finita en el tramo mostrado.`;
    return;
  }
  let tMin = Math.min(...puntos.map((punto) => punto.t));
  let tMax = Math.max(...puntos.map((punto) => punto.t));
  let yMin = Math.min(...puntos.map((punto) => punto.v));
  let yMax = Math.max(...puntos.map((punto) => punto.v));
  if (tMin === tMax) tMax = tMin + 1;
  if (yMin === yMax) {
    yMin -= 1;
    yMax += 1;
  }
  const margen = { izq: 58, der: 16, sup: 22, inf: 28 };
  const panelAlto = (alto - margen.sup - margen.inf - 16) / 2;
  const paneles = [
    { trozos: cruda, color: "#1f4e79", titulo: "Cruda", y: margen.sup },
    { trozos: procesada, color: "#0b6e4f", titulo: "Procesada", y: margen.sup + panelAlto + 16 },
  ];
  ctx.font = "12px Segoe UI, sans-serif";
  ctx.fillStyle = "#222";
  paneles.forEach((panel) => {
    ctx.fillText(`${panel.titulo} · ${canal.nombre}`, margen.izq, panel.y - 6);
    ctx.strokeStyle = "#ccc";
    ctx.strokeRect(margen.izq, panel.y, ancho - margen.izq - margen.der, panelAlto);
    ctx.strokeStyle = panel.color;
    ctx.lineWidth = 1.2;
    panel.trozos.forEach((trozo) => {
      ctx.beginPath();
      trozo.forEach((punto, indice) => {
        const x = margen.izq + ((punto.t - tMin) / (tMax - tMin)) * (ancho - margen.izq - margen.der);
        const y = panel.y + ((yMax - punto.v) / (yMax - yMin)) * panelAlto;
        if (indice === 0) ctx.moveTo(x, y);
        else ctx.lineTo(x, y);
      });
      if (trozo.length === 1) {
        const x = margen.izq + ((trozo[0].t - tMin) / (tMax - tMin)) * (ancho - margen.izq - margen.der);
        const y = panel.y + ((yMax - trozo[0].v) / (yMax - yMin)) * panelAlto;
        ctx.fillStyle = panel.color;
        ctx.fillRect(x - 2, y - 2, 4, 4);
      }
      ctx.stroke();
    });
    ctx.fillStyle = "#222";
    ctx.fillText(`${yMax.toFixed(2)} µV`, 4, panel.y + 12);
    ctx.fillText(`${yMin.toFixed(2)} µV`, 4, panel.y + panelAlto);
  });
  ctx.fillText(`${tMin.toFixed(2)} s`, margen.izq, alto - 8);
  ctx.fillText(`${tMax.toFixed(2)} s`, ancho - 70, alto - 8);
  nota.textContent = `Canal ${canal.nombre}. Tiempo ${tMin.toFixed(3)}–${tMax.toFixed(3)} s. Escala compartida ${yMin.toFixed(3)} a ${yMax.toFixed(3)} µV. Un valor ausente no se dibuja como cero.`;
}

function limpiarEscuchas() {
  if (!sesionActiva) return;
  if (sesionActiva.alResponder) window.removeEventListener("keydown", sesionActiva.alResponder);
  clearTimeout(sesionActiva.temporizador);
  sesionActiva.alResponder = null;
  sesionActiva.temporizador = null;
}

function tareaEnCurso() {
  return Boolean(sesionActiva && !sesionActiva.cerrada);
}

document.querySelector("#iniciar-tarea").addEventListener("click", async () => {
  const aviso = document.querySelector("#tarea-estado");
  if (tareaEnCurso()) {
    aviso.textContent = "Ya hay una tarea en curso. Termínela o cancélela antes de abrir otra.";
    return;
  }
  let creada;
  try {
    creada = await fetch("/api/tarea", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ semilla: 20261022, n_ensayos: 8, practica: 2 }),
    });
  } catch (error) {
    aviso.textContent = "No se pudo contactar el servicio. No se abrió una tarea.";
    return;
  }
  const datos = await creada.json();
  if (!creada.ok || typeof datos.ventana_respuesta_s !== "number") {
    aviso.textContent = datos.error || "El servicio no indicó la ventana de respuesta. La tarea no comienza.";
    return;
  }
  sesionActiva = {
    id: datos.id_sesion,
    ventanaMs: datos.ventana_respuesta_s * 1000,
    cerrada: false,
    alResponder: null,
    temporizador: null,
  };
  document.querySelector("#alinear").disabled = false;
  document.querySelector("#cancelar-tarea").disabled = false;
  document.querySelector("#tarea-salida").textContent = "";
  await siguienteEnsayo();
});

async function siguienteEnsayo() {
  if (!tareaEnCurso()) return;
  const id = sesionActiva.id;
  limpiarEscuchas();
  let respuesta;
  try {
    respuesta = await fetch(`/api/tarea/${id}/presentar`, { method: "POST" });
  } catch (error) {
    document.querySelector("#tarea-estado").textContent = "Se perdió el contacto al pedir el estímulo. La tarea queda detenida. Puede cancelarla e iniciarla de nuevo.";
    return;
  }
  if (sesionActiva?.id !== id) return;
  if (!respuesta.ok) {
    await cerrarVista(id);
    return;
  }
  const ensayo = await respuesta.json();
  const dibujadoEn = performance.now();
  document.querySelector("#estimulo").textContent = ensayo.tipo === "go" ? "IR" : "ALTO";
  document.querySelector("#tarea-estado").textContent = ensayo.practica ? "Práctica" : "Ensayo puntuable";
  const indice = ensayo.indice;
  const alResponder = async (evento) => {
    if (evento.code !== "Space" || evento.repeat) return;
    if (sesionActiva?.id !== id || sesionActiva.indiceAbierto !== indice) return;
    evento.preventDefault();
    limpiarEscuchas();
    const rt = (performance.now() - dibujadoEn) / 1000;
    const ok = await enviarRespuesta(id, { indice, rt_s: rt, omitido: false });
    if (ok && sesionActiva?.id === id) await siguienteEnsayo();
  };
  sesionActiva.alResponder = alResponder;
  sesionActiva.indiceAbierto = indice;
  window.addEventListener("keydown", alResponder);
  sesionActiva.temporizador = setTimeout(async () => {
    if (sesionActiva?.id !== id || sesionActiva.indiceAbierto !== indice) return;
    limpiarEscuchas();
    const ok = await enviarRespuesta(id, { indice, rt_s: null, omitido: true });
    if (ok && sesionActiva?.id === id) await siguienteEnsayo();
  }, sesionActiva.ventanaMs);
}

async function enviarRespuesta(id, cuerpo) {
  try {
    const respuesta = await fetch(`/api/tarea/${id}/responder`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(cuerpo),
    });
    if (!respuesta.ok) {
      const datos = await respuesta.json().catch(() => ({}));
      document.querySelector("#tarea-estado").textContent = datos.error || "La respuesta fue rechazada. El ensayo no avanzó.";
      if (tareaEnCurso() && sesionActiva.id === id) rearmar(id, cuerpo.indice);
      return false;
    }
    return true;
  } catch (error) {
    document.querySelector("#tarea-estado").textContent = "No se pudo registrar la respuesta. El ensayo no avanzó. Compruebe el servicio y vuelva a pulsar espacio, o cancele la tarea.";
    if (tareaEnCurso() && sesionActiva.id === id) rearmar(id, cuerpo.indice);
    return false;
  }
}

function rearmar(id, indice) {
  if (!tareaEnCurso() || sesionActiva.id !== id) return;
  const dibujadoEn = performance.now();
  const alResponder = async (evento) => {
    if (evento.code !== "Space" || evento.repeat) return;
    if (sesionActiva?.id !== id || sesionActiva.indiceAbierto !== indice) return;
    evento.preventDefault();
    limpiarEscuchas();
    const rt = (performance.now() - dibujadoEn) / 1000;
    const ok = await enviarRespuesta(id, { indice, rt_s: rt, omitido: false });
    if (ok && sesionActiva?.id === id) await siguienteEnsayo();
  };
  sesionActiva.alResponder = alResponder;
  window.addEventListener("keydown", alResponder);
}

async function cerrarVista(id) {
  limpiarEscuchas();
  if (sesionActiva && sesionActiva.id === id) sesionActiva.cerrada = true;
  document.querySelector("#estimulo").textContent = "Tarea terminada";
  document.querySelector("#cancelar-tarea").disabled = true;
  try {
    const cierre = await fetch(`/api/tarea/${id}`);
    const datos = await cierre.json();
    document.querySelector("#tarea-salida").textContent = JSON.stringify(datos, null, 2);
    document.querySelector("#tarea-estado").textContent = cierre.ok
      ? "Tarea cerrada. Los tiempos del navegador no están sincronizados con un EEG."
      : (datos.error || "No se pudo leer el cierre de la tarea.");
  } catch (error) {
    document.querySelector("#tarea-estado").textContent = "La tarea terminó, pero no se pudo leer el resumen. El servicio no respondió.";
  }
  if (sesionActiva && sesionActiva.id === id) sesionActiva = null;
}

document.querySelector("#cancelar-tarea").addEventListener("click", async () => {
  if (!sesionActiva) return;
  const id = sesionActiva.id;
  limpiarEscuchas();
  sesionActiva.cerrada = true;
  document.querySelector("#estimulo").textContent = "Tarea cancelada";
  document.querySelector("#cancelar-tarea").disabled = true;
  try {
    const respuesta = await fetch(`/api/tarea/${id}/cancelar`, { method: "POST" });
    const datos = await respuesta.json();
    document.querySelector("#tarea-salida").textContent = JSON.stringify(datos, null, 2);
    document.querySelector("#tarea-estado").textContent = respuesta.ok
      ? "Tarea cancelada. Puede iniciar otra."
      : (datos.error || "No se pudo cancelar la tarea.");
  } catch (error) {
    document.querySelector("#tarea-estado").textContent = "No se pudo contactar el servicio para cancelar. Las teclas de esta tarea ya no se escuchan.";
  }
  if (sesionActiva && sesionActiva.id === id) sesionActiva = null;
});

document.querySelector("#alinear").addEventListener("click", async () => {
  try {
    const respuesta = await fetch("/api/alinear", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ modo: "navegador", eventos_eeg: [], eventos_tarea: [] }),
    });
    const datos = await respuesta.json();
    document.querySelector("#tarea-estado").textContent = datos.error || "Alineación aceptada.";
  } catch (error) {
    document.querySelector("#tarea-estado").textContent = "No se pudo contactar el servicio para la alineación.";
  }
});

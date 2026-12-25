import { graficar } from "./grafico.js";

const EJEMPLOS = [
  "¿Qué sectores crecieron más en ingresos en 2025?",
  "Top 10 de empresas del Valle del Cauca por utilidad neta",
  "¿Cómo ha evolucionado el margen neto de la construcción?",
  "¿Cuántas empresas de Antioquia vendieron más de 100 mil millones en 2025?",
  "Compara el endeudamiento de comercio e industria desde 2021",
  "¿Cuáles son los departamentos con mejor razón corriente?",
];

const $ = (id) => document.getElementById(id);
const miles = (n) => n.toLocaleString("es-CO");
const consultas = [];
let anterior = null; // plan de la respuesta en pantalla: permite preguntar «¿y en 2023?»

function crear(etiqueta, propiedades = {}, ...hijos) {
  const e = Object.assign(document.createElement(etiqueta), propiedades);
  e.append(...hijos.filter((h) => h !== null && h !== undefined));
  return e;
}

async function pedir(ruta, cuerpo) {
  const r = await fetch(ruta, cuerpo && {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(cuerpo),
  });
  if (!r.ok) {
    const detalle = await r.json().catch(() => ({}));
    throw new Error(typeof detalle.detail === "string" ? detalle.detail : "No se pudo completar la consulta.");
  }
  return r;
}

function tabla(datos) {
  const alinear = (i) => (["texto", "anio"].includes(datos.columnas[i].formato) ? "" : "num");
  const encabezado = crear("tr", {}, ...datos.columnas.map((c, i) => crear("th", { scope: "col", className: alinear(i) }, c.etiqueta)));
  const filas = datos.texto.map((f) => crear("tr", {}, ...f.map((v, i) => crear("td", { className: alinear(i) }, v))));
  return crear("div", { className: "tabla", tabIndex: 0 }, crear("table", {}, crear("thead", {}, encabezado), crear("tbody", {}, ...filas)));
}

function cifras(datos) {
  return crear("dl", { className: "cifras" }, ...datos.columnas.map((c, i) => crear("div", {}, crear("dt", {}, c.etiqueta), crear("dd", {}, datos.texto[0][i]))));
}

async function exportar(datos, boton) {
  boton.disabled = true;
  try {
    const url = URL.createObjectURL(await (await pedir("api/exportar", datos.plan)).blob());
    crear("a", { href: url, download: "analisis.csv" }).click();
    URL.revokeObjectURL(url);
  } finally {
    boton.disabled = false;
  }
}

function calculo(datos) {
  const parametros = datos.parametros?.length ? crear("p", { className: "parametros" }, `Valores de los signos ?: ${datos.parametros.join(", ")}`) : null;
  return crear("details", {}, crear("summary", {}, "Cómo se calculó"), crear("pre", {}, datos.sql), parametros);
}

function mostrar(datos) {
  const caja = $("resultado");
  const soloCifra = datos.filas.length === 1 && datos.columnas.every((c) => !["texto", "anio"].includes(c.formato));
  const partes = [
    crear("p", { className: "hecha" }, datos.pregunta),
    crear("p", { className: "frase" }, datos.respuesta),
  ];
  if (datos.estado === "ok") {
    if (datos.supuestos.length) partes.push(crear("ul", { className: "nota" }, ...datos.supuestos.map((s) => crear("li", {}, s))));
    if (soloCifra) partes.push(cifras(datos));
    else if (datos.filas.length) partes.push(graficar(datos), tabla(datos));
    const boton = crear("button", { type: "button", className: "secundario" }, "Exportar a Excel");
    boton.addEventListener("click", () => exportar(datos, boton));
    const t = datos.tiempos;
    partes.push(
      crear("div", { className: "acciones" },
        crear("p", { className: "tiempos" }, `Modelo ${(t.modelo_ms / 1000).toLocaleString("es-CO", { maximumFractionDigits: 1 })} s, consulta ${t.consulta_ms} ms`),
        boton),
      calculo(datos),
    );
  }
  caja.replaceChildren(...partes.filter(Boolean));
  caja.hidden = false;
  $("inicio").hidden = true;
  if (datos.estado === "ok") anterior = datos.plan;
  $("continuar").hidden = anterior === null;
}

function empezar() {
  anterior = null;
  $("resultado").hidden = true;
  $("continuar").hidden = true;
  $("inicio").hidden = false;
  $("entrada").value = "";
  $("entrada").focus();
}

function anotar(datos) {
  consultas.unshift(datos);
  consultas.length = Math.min(consultas.length, 12);
  $("historial").replaceChildren(...consultas.map((d) => {
    const boton = crear("button", { type: "button" }, d.pregunta);
    boton.addEventListener("click", () => mostrar(d));
    return crear("li", {}, boton);
  }));
}

async function preguntar(texto) {
  const boton = $("enviar");
  if (boton.disabled) return;
  $("entrada").value = texto;
  boton.disabled = true;
  boton.textContent = "Calculando…";
  try {
    const datos = await (await pedir("api/preguntar", { pregunta: texto, anterior })).json();
    mostrar(datos);
    anotar(datos);
    $("entrada").value = "";
  } catch (e) {
    mostrar({ pregunta: texto, respuesta: e.message, estado: "error", filas: [], columnas: [] });
  } finally {
    boton.disabled = false;
    boton.textContent = "Consultar";
  }
}

$("formulario").addEventListener("submit", (e) => {
  e.preventDefault();
  preguntar($("entrada").value.trim());
});

$("nueva").addEventListener("click", empezar);

$("ejemplos").append(...EJEMPLOS.map((t) => {
  const boton = crear("button", { type: "button" }, t);
  boton.addEventListener("click", () => preguntar(t));
  return crear("li", {}, boton);
}));

try {
  const [estado, catalogo] = await Promise.all(["api/estado", "api/catalogo"].map(async (r) => (await pedir(r)).json()));
  $("estado").replaceChildren(`En este equipo: ${estado.modelo}`, crear("span", {}, `, ${miles(estado.empresas)} empresas, ${estado.desde} a ${estado.hasta}`));
  $("metricas").append(...catalogo.metricas.flatMap((m) => [crear("dt", {}, m.etiqueta), crear("dd", {}, m.definicion)]));
} catch {
  $("estado").textContent = "Sin conexión con el servicio";
}

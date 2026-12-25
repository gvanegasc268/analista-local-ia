// Gráficos SVG sin librerías: barras para comparar, líneas para ver la evolución.

const NS = "http://www.w3.org/2000/svg";
const SERIES = ["var(--serie-1)", "var(--serie-2)", "var(--serie-3)"];
const MAXIMO_BARRAS = 15;

function nodo(nombre, atributos = {}, texto) {
  const n = document.createElementNS(NS, nombre);
  for (const [k, v] of Object.entries(atributos)) n.setAttribute(k, v);
  if (texto !== undefined) n.textContent = texto;
  return n;
}

// En una pantalla angosta el lienzo es más angosto, no más pequeño: así el texto conserva su tamaño.
const angosto = () => window.innerWidth < 640;

const recortar = (t, n) => (t.length > n ? `${t.slice(0, n - 1).trimEnd()}…` : t);

/** Decide si el resultado se entiende mejor con un gráfico. Devuelve null cuando basta la tabla. */
export function graficar(datos) {
  const { columnas, filas } = datos;
  if (filas.length < 2) return null;
  const dims = columnas.flatMap((c, i) => (["texto", "anio"].includes(c.formato) ? [i] : []));
  const variacion = columnas.findIndex((c) => c.nombre.endsWith("_variacion"));
  const medida = variacion >= 0 ? variacion : columnas.findIndex((c, i) => !dims.includes(i));
  const anio = columnas.findIndex((c) => c.formato === "anio");

  if (dims.length === 1 && anio < 0) return barras(datos, dims[0], medida);
  if (dims.length === 1) return lineas(datos, anio, medida, null);
  if (dims.length === 2 && anio >= 0) {
    const grupo = dims.find((i) => i !== anio);
    const nombres = new Set(filas.map((f) => f[grupo]));
    if (nombres.size <= SERIES.length) return lineas(datos, anio, medida, grupo);
  }
  return null;
}

function marco(descripcion) {
  const caja = document.createElement("div");
  caja.className = "grafico";
  const globo = document.createElement("div");
  globo.className = "globo";
  globo.hidden = true;
  const mostrar = (x, y, titulo, detalle) => {
    globo.replaceChildren(Object.assign(document.createElement("b"), { textContent: titulo }), detalle);
    globo.style.left = `clamp(90px, ${x}%, calc(100% - 90px))`;
    globo.style.top = `${y}%`;
    globo.hidden = false;
  };
  const ocultar = () => { globo.hidden = true; };
  const lienzo = (ancho, alto) => {
    const svg = nodo("svg", { viewBox: `0 0 ${ancho} ${alto}`, role: "img", "aria-label": descripcion });
    caja.append(svg, globo);
    return svg;
  };
  return { caja, lienzo, mostrar, ocultar };
}

function escuchar(zona, mostrar, ocultar) {
  zona.addEventListener("pointerenter", mostrar);
  zona.addEventListener("focus", mostrar);
  zona.addEventListener("pointerleave", ocultar);
  zona.addEventListener("blur", ocultar);
}

function barras({ columnas, filas, texto }, dim, medida) {
  const visibles = filas.slice(0, MAXIMO_BARRAS);
  const valores = visibles.map((f) => f[medida] ?? 0);
  const minimo = Math.min(0, ...valores);
  const maximo = Math.max(0, ...valores);
  const [ancho, izquierda, derecha, paso, letras] = angosto() ? [400, 128, 120, 32, 16] : [760, 230, 130, 32, 30];
  const margen = minimo < 0 ? (angosto() ? 62 : 110) : 0;
  const util = ancho - izquierda - derecha - margen;
  const x = (v) => izquierda + margen + ((v - minimo) / (maximo - minimo || 1)) * util;

  const { caja, lienzo, mostrar, ocultar } = marco(`${columnas[medida].etiqueta} por ${columnas[dim].etiqueta.toLowerCase()}`);
  const alto = visibles.length * paso + 4;
  const svg = lienzo(ancho, alto);
  visibles.forEach((fila, i) => {
    const v = valores[i];
    const y = i * paso + 6;
    const [x0, x1] = [Math.min(x(0), x(v)), Math.max(x(0), x(v))];
    const largo = Math.max(x1 - x0, 1);
    const r = Math.min(4, largo);
    const forma = v >= 0
      ? `M${x0} ${y}h${largo - r}q${r} 0 ${r} ${r}v${20 - 2 * r}q0 ${r} ${-r} ${r}h${r - largo}z`
      : `M${x1} ${y}h${r - largo}q${-r} 0 ${-r} ${r}v${20 - 2 * r}q0 ${r} ${r} ${r}h${largo - r}z`;
    const nombre = String(fila[dim]);
    const zona = nodo("rect", { class: "zona", x: 0, y: y - 6, width: ancho, height: paso, tabindex: 0, "aria-label": `${nombre}: ${texto[i][medida]}` });
    svg.append(
      zona,
      nodo("path", { class: "barra-dato", d: forma, fill: v < 0 ? "var(--baja)" : SERIES[0], "pointer-events": "none" }),
      nodo("text", { x: izquierda - 10, y: y + 15, "text-anchor": "end", "pointer-events": "none" }, recortar(nombre, letras)),
      nodo("text", { class: "valor", x: v < 0 ? x0 - 8 : x1 + 8, y: y + 15, "text-anchor": v < 0 ? "end" : "start", "pointer-events": "none" }, texto[i][medida]),
    );
    const centro = (((x0 + x1) / 2) / ancho) * 100;
    escuchar(zona, () => mostrar(centro, (y / alto) * 100, nombre, `${columnas[medida].etiqueta}: ${texto[i][medida]}`), ocultar);
  });
  svg.append(nodo("line", { class: "rejilla", x1: x(0), x2: x(0), y1: 0, y2: alto }));
  if (filas.length > visibles.length) {
    const pie = Object.assign(document.createElement("p"), { className: "tiempos", textContent: `El gráfico muestra los primeros ${MAXIMO_BARRAS}; la tabla los trae todos.` });
    caja.append(pie);
  }
  return caja;
}

function lineas({ columnas, filas, texto }, anio, medida, grupo) {
  const series = new Map();
  filas.forEach((f, i) => {
    if (f[medida] === null) return;
    const nombre = grupo === null ? columnas[medida].etiqueta : String(f[grupo]);
    if (!series.has(nombre)) series.set(nombre, []);
    series.get(nombre).push({ anio: f[anio], valor: f[medida], texto: texto[i][medida] });
  });
  const anios = [...new Set(filas.map((f) => f[anio]))].sort();
  if (anios.length < 2) return null;
  const valores = filas.map((f) => f[medida] ?? 0);
  const minimo = Math.min(0, ...valores);
  const maximo = Math.max(0, ...valores) || 1;
  const [ancho, alto, izq, der, sup, inf] = angosto() ? [400, 240, 4, 118, 26, 30] : [760, 280, 20, 150, 26, 30];
  const x = (a) => izq + 30 + (anios.indexOf(a) / (anios.length - 1)) * (ancho - izq - der - 30);
  const y = (v) => sup + (1 - (v - minimo) / (maximo - minimo)) * (alto - sup - inf);

  const { caja, lienzo, mostrar, ocultar } = marco(`${columnas[medida].etiqueta} por año`);
  if (series.size > 1) {
    const leyenda = document.createElement("div");
    leyenda.className = "leyenda";
    [...series.keys()].forEach((nombre, i) => {
      const marca = document.createElement("i");
      marca.style.background = SERIES[i];
      const item = document.createElement("span");
      item.append(marca, nombre);
      leyenda.append(item);
    });
    caja.append(leyenda);
  }
  const svg = lienzo(ancho, alto);
  for (let i = 0; i <= 3; i += 1) {
    const h = sup + (i / 3) * (alto - sup - inf);
    svg.append(nodo("line", { class: "rejilla", x1: izq, x2: ancho - der + 10, y1: h, y2: h }));
  }
  anios.forEach((a) => svg.append(nodo("text", { x: x(a), y: alto - 6, "text-anchor": "middle" }, a)));

  const finales = [];
  [...series.values()].forEach((puntos, i) => {
    puntos.sort((a, b) => a.anio - b.anio);
    svg.append(nodo("polyline", {
      points: puntos.map((p) => `${x(p.anio)},${y(p.valor)}`).join(" "),
      fill: "none", stroke: SERIES[i], "stroke-width": 2, "stroke-linejoin": "round", "stroke-linecap": "round",
    }));
    puntos.forEach((p) => svg.append(nodo("circle", { cx: x(p.anio), cy: y(p.valor), r: 4.5, fill: SERIES[i], stroke: "var(--superficie)", "stroke-width": 2 })));
    finales.push(puntos.at(-1));
    if (series.size === 1) {
      svg.append(nodo("text", { class: "valor", x: x(puntos[0].anio), y: y(puntos[0].valor) - 12, "text-anchor": "middle" }, puntos[0].texto));
    }
  });
  finales.sort((a, b) => y(a.valor) - y(b.valor));
  let previo = -Infinity;
  for (const p of finales) {
    previo = Math.max(y(p.valor), previo + 17); // si dos líneas terminan juntas, la segunda etiqueta baja
    svg.append(nodo("text", { class: "valor", x: x(p.anio) + 12, y: previo + 4 }, p.texto));
  }

  const banda = (ancho - izq - der - 30) / (anios.length - 1);
  anios.forEach((a) => {
    const detalle = document.createElement("span");
    const lineasTexto = [...series].flatMap(([n, ps]) => ps.filter((p) => p.anio === a).map((p) => (series.size > 1 ? `${n}: ${p.texto}` : p.texto)));
    lineasTexto.forEach((t, i) => detalle.append(...(i ? [document.createElement("br"), t] : [t])));
    const zona = nodo("rect", { class: "zona", x: x(a) - banda / 2, y: 0, width: banda, height: alto - inf, tabindex: 0, "aria-label": `${a}: ${lineasTexto.join("; ")}` });
    const tope = Math.min(...[...series.values()].flat().filter((p) => p.anio === a).map((p) => y(p.valor)));
    escuchar(zona, () => mostrar((x(a) / ancho) * 100, (tope / alto) * 100, String(a), detalle), ocultar);
    svg.append(zona);
  });
  return caja;
}

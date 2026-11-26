/* TramaLab · interfaz del compilador TramaDSL 2.0 (6 fases). */

/* Mermaid se carga de forma tolerante: si el CDN no está disponible, el resto
   de la interfaz funciona y solo los diagramas muestran un aviso. */
let mermaid = null;
const mermaidReady = import("https://cdn.jsdelivr.net/npm/mermaid@11/dist/mermaid.esm.min.mjs")
  .then(module => { mermaid = module.default; configureMermaid(); return mermaid; })
  .catch(error => { console.warn("No se pudo cargar Mermaid.", error); return null; });

function configureMermaid() {
  mermaid.initialize({
    startOnLoad: false, theme: "base", securityLevel: "strict",
    flowchart: { curve: "linear", htmlLabels: false, nodeSpacing: 38, rankSpacing: 48 },
    themeVariables: {
      background: "#ffffff", primaryColor: "#f8edef", primaryTextColor: "#242424", primaryBorderColor: "#a52a35",
      lineColor: "#606060", secondaryColor: "#f2f2f2", tertiaryColor: "#ffffff", edgeLabelBackground: "#ffffff",
      fontFamily: "Segoe UI, Arial, sans-serif"
    }
  });
}

const $ = id => document.getElementById(id);
const readJSON = (id, fallback) => {
  const element = $(id);
  if (!element) return fallback;
  try { return JSON.parse(element.textContent); } catch { return fallback; }
};

function el(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (value == null || value === false) continue;
    if (key === "class") node.className = value;
    else if (key === "text") node.textContent = value;
    else if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else node.setAttribute(key, value === true ? "" : value);
  }
  for (const child of children.flat()) {
    if (child == null || child === false) continue;
    node.append(child instanceof Node ? child : document.createTextNode(String(child)));
  }
  return node;
}

const models = readJSON("modelos-data", []);
const ejemplos = readJSON("ejemplos-data", []);
const editor = $("codigo");
const MAX_FILAS = 2000;
let ultimo = null;          // último resultado de compilación
let codigoCompilado = "";   // código fuente de ese resultado

/* ------------------------------------------------------------------ menú */
const sidebar = $("sidebar"), sidebarToggle = $("sidebarToggle"), sidebarOverlay = $("sidebarOverlay");
function closeSidebar() {
  sidebar?.classList.remove("open"); sidebarOverlay?.classList.remove("visible");
  document.body.classList.remove("menu-open");
  sidebarToggle?.setAttribute("aria-expanded", "false");
}
function toggleSidebar() {
  const open = !sidebar.classList.contains("open");
  sidebar.classList.toggle("open", open); sidebarOverlay.classList.toggle("visible", open);
  document.body.classList.toggle("menu-open", open);
  sidebarToggle?.setAttribute("aria-expanded", String(open));
}
sidebarToggle?.addEventListener("click", toggleSidebar);
sidebarOverlay?.addEventListener("click", closeSidebar);
document.addEventListener("keydown", e => { if (e.key === "Escape") closeSidebar(); });
window.addEventListener("resize", () => { if (window.innerWidth > 760) closeSidebar(); });

const navItems = [...document.querySelectorAll(".nav-item")];
const setActiveNav = id => navItems.forEach(item => item.classList.toggle("active", item.dataset.section === id));
navItems.forEach(item => item.addEventListener("click", () => { setActiveNav(item.getAttribute("href").slice(1)); closeSidebar(); }));
/* La sección activa es la última cuyo inicio ya pasó por debajo de la barra superior. */
const seccionesNav = ["inicio", "entrada", "pipeline", "automatas", "gramatica"].map($).filter(Boolean);
let navPendiente = false;
window.addEventListener("scroll", () => {
  if (navPendiente) return;
  navPendiente = true;
  requestAnimationFrame(() => {
    navPendiente = false;
    let activa = seccionesNav[0];
    for (const s of seccionesNav) if (s.getBoundingClientRect().top <= 140) activa = s;
    setActiveNav(activa.id);
  });
}, { passive: true });

/* ------------------------------------------------------------------ editor */
const lineNumbers = $("lineNumbers");
function updateLineNumbers() {
  const count = Math.max(1, editor.value.split("\n").length);
  lineNumbers.textContent = Array.from({ length: count }, (_, i) => i + 1).join("\n");
  $("lineCount").textContent = count === 1 ? "1 línea" : `${count} líneas`;
}
function updateCursor() {
  const before = editor.value.slice(0, editor.selectionStart).split("\n");
  $("cursorPos").textContent = `Línea ${before.length}, columna ${before.at(-1).length + 1}`;
}
editor.addEventListener("input", updateLineNumbers);
editor.addEventListener("scroll", () => { lineNumbers.scrollTop = editor.scrollTop; });
["keyup", "click", "select"].forEach(ev => editor.addEventListener(ev, updateCursor));
editor.addEventListener("keydown", e => {
  if ((e.ctrlKey || e.metaKey) && e.key === "Enter") { e.preventDefault(); compilarPrograma(); }
  if (e.key === "Tab" && !e.shiftKey) {
    e.preventDefault();
    const { selectionStart: s, selectionEnd: f } = editor;
    editor.setRangeText("    ", s, f, "end");
    updateLineNumbers();
  }
});

function irALinea(linea, columna = 1) {
  const lines = editor.value.split("\n");
  let start = 0;
  for (let i = 0; i < Math.min(linea - 1, lines.length); i++) start += lines[i].length + 1;
  const end = start + (lines[linea - 1]?.length ?? 0);
  editor.focus();
  editor.setSelectionRange(start + Math.max(0, columna - 1), end);
  const lineHeight = parseFloat(getComputedStyle(editor).lineHeight) || 24;
  editor.scrollTop = Math.max(0, (linea - 4) * lineHeight);
  $("entrada").scrollIntoView({ behavior: "smooth", block: "start" });
  updateCursor();
}

const selectorEjemplo = $("ejemploSelector");
function cargarEjemplo(id) {
  const ejemplo = ejemplos.find(e => e.id === id) || ejemplos[0];
  if (!ejemplo) return;
  editor.value = ejemplo.codigo;
  $("fileName").textContent = `${ejemplo.id}.dsl`;
  updateLineNumbers();
  compilarPrograma();
}
selectorEjemplo?.addEventListener("change", () => cargarEjemplo(selectorEjemplo.value));
$("cargarEjemplo").addEventListener("click", () => cargarEjemplo(selectorEjemplo?.value));
$("limpiarCodigo").addEventListener("click", () => { editor.value = ""; updateLineNumbers(); editor.focus(); });

$("archivo").addEventListener("change", async event => {
  const file = event.target.files?.[0];
  if (!file) return;
  const ext = file.name.split(".").pop().toLowerCase();
  if (!["txt", "log", "dsl"].includes(ext)) { alert("Selecciona un archivo TXT, LOG o DSL."); event.target.value = ""; return; }
  if (file.size > 1024 * 1024) { alert("El archivo no puede superar 1 MB."); event.target.value = ""; return; }
  editor.value = await file.text();
  $("fileName").textContent = file.name;
  $("fileLabel").textContent = file.name;
  updateLineNumbers();
  event.target.value = "";
  compilarPrograma();
});

$("compilerForm").addEventListener("submit", e => { e.preventDefault(); compilarPrograma(); });


/* ------------------------------------------------------------------ modo estático
   En GitHub Pages no hay servidor: el mismo motor en Python (carpeta motor/) se
   ejecuta en el navegador con Pyodide (CPython compilado a WebAssembly). */
const ESTATICO = document.documentElement.dataset.modo === "estatico";
let pyodidePromesa = null;

function cargarMotorPython() {
  if (pyodidePromesa) return pyodidePromesa;
  pyodidePromesa = (async () => {
    setTopStatus("Cargando el motor Python (WebAssembly)…", "busy");
    const base = new URL("./", location.href).href;
    const dirPyodide = base + (document.documentElement.dataset.pyodide ?? "pyodide/");
    const dirMotor = base + (document.documentElement.dataset.motor ?? "motor-py/");
    const { loadPyodide } = await import(dirPyodide + "pyodide.mjs");
    const py = await loadPyodide({ indexURL: dirPyodide });
    const archivos = await (await fetch(dirMotor + "manifest.json")).json();
    for (const entrada of archivos) {
      // Cada entrada es "ruta" o [archivo publicado, ruta dentro del motor].
      const [archivo, ruta] = Array.isArray(entrada) ? entrada : [entrada, entrada];
      const texto = await (await fetch(dirMotor + archivo)).text();
      const destino = "/app/" + ruta;
      py.FS.mkdirTree(destino.slice(0, destino.lastIndexOf("/")));
      py.FS.writeFile(destino, texto);
    }
    py.runPython(`
import sys, json
sys.path.insert(0, "/app")
from motor.compilador import compilar
from motor.ejecutor import ejecutar_python
from motor.web import recortar_para_api
`);
    return py;
  })();
  pyodidePromesa.catch(() => { pyodidePromesa = null; });
  return pyodidePromesa;
}

async function compilarEnNavegador(codigo) {
  const py = await cargarMotorPython();
  py.globals.set("codigo_fuente", codigo);
  return JSON.parse(py.runPython("json.dumps(recortar_para_api(compilar(codigo_fuente)), ensure_ascii=False)"));
}

async function ejecutarPythonEnNavegador(programa) {
  const py = await cargarMotorPython();
  py.globals.set("programa_generado", programa);
  return JSON.parse(py.runPython("json.dumps(ejecutar_python(programa_generado), ensure_ascii=False)"));
}

/* ------------------------------------------------------------ compilación */
async function compilarPrograma() {
  const codigo = editor.value;
  const boton = $("compilarButton");
  if (!codigo.trim()) { mostrarErrorGeneral("Escribe un programa TramaDSL para compilar."); return; }
  boton.disabled = true;
  boton.textContent = "Compilando…";
  setTopStatus("Compilando…", "busy");
  try {
    let datos;
    if (ESTATICO) {
      datos = await compilarEnNavegador(codigo);
    } else {
      const respuesta = await fetch("/api/compilar", {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ codigo })
      });
      datos = await respuesta.json();
      if (!respuesta.ok) throw new Error(datos.error || `Error HTTP ${respuesta.status}`);
    }
    ultimo = datos;
    codigoCompilado = codigo;
    renderResultado(datos);
  } catch (error) {
    mostrarErrorGeneral(`No se pudo compilar: ${error.message}`);
  } finally {
    boton.disabled = false;
    boton.innerHTML = 'Compilar programa <span aria-hidden="true">→</span>';
  }
}

function setTopStatus(texto, estado) {
  $("topStatus").textContent = texto;
  $("topStatusDot").className = `status-dot ${estado || ""}`;
}

function mostrarErrorGeneral(mensaje) {
  setTopStatus(mensaje, "error");
  const empty = $("emptyState");
  empty.hidden = false;
  empty.querySelector("h3").textContent = "No se pudo compilar";
  empty.querySelector("p").textContent = mensaje;
}

const ESTADOS = { ok: ["✓", "Completada"], error: ["✗", "Con errores"], omitida: ["–", "Omitida"] };

function renderResultado(r) {
  $("emptyState").hidden = true;
  ["metricsGrid", "resultsCard"].concat(ESTATICO ? [] : ["reportRow"]).forEach(id => { $(id).hidden = false; });

  // Tarjetas de fase + barra lateral.
  r.fases.forEach(f => {
    const card = document.querySelector(`.phase-card[data-fase="${f.numero}"]`);
    card.className = `phase-card ${f.estado}`;
    card.querySelector(".phase-state").textContent = `${ESTADOS[f.estado][0]} ${f.estado === "omitida" ? "omitida" : f.tiempo_ms + " ms"}`;
    card.querySelector(".phase-summary").textContent = f.resumen;
    const li = document.querySelector(`#sidebarPhases li[data-fase="${f.numero}"]`);
    if (li) li.className = f.estado;
  });

  const res = r.resumen;
  $("mTokens").textContent = res.cantidad_tokens;
  $("mSentencias").textContent = res.cantidad_sentencias;
  $("mSimbolos").textContent = res.cantidad_simbolos;
  $("mErrores").textContent = res.cantidad_errores;
  $("mErrores").className = res.cantidad_errores ? "text-danger" : "text-success";
  $("mErroresDetalle").textContent = `${res.errores_lexicos} léx. · ${res.errores_sintacticos} sint. · ${res.errores_semanticos} sem. · ${res.cantidad_advertencias} adv.`;
  $("mTac").textContent = r.valido ? `${res.tac_antes} → ${res.tac_despues}` : "—";
  $("mTiempo").textContent = `${res.tiempo_ms} ms`;

  const badge = $("resultBadge");
  badge.textContent = r.valido ? "COMPILACIÓN EXITOSA" : "COMPILACIÓN CON ERRORES";
  badge.className = `step-badge ${r.valido ? "badge-ok" : "badge-error"}`;
  setTopStatus(r.valido ? `Compilado en ${res.tiempo_ms} ms` : `${res.cantidad_errores} error(es) de compilación`, r.valido ? "ok" : "error");
  $("reportCodigo").value = codigoCompilado;

  const aviso = $("trimNotice");
  aviso.hidden = !(r.recortado && r.recortado.length);
  aviso.textContent = aviso.hidden ? "" : `Programa muy grande: para mantener la página ágil se recortó la vista de ${r.recortado.join(", ")}. La compilación se realizó completa y el PDF incluye un resumen.`;

  renderDiagnosticos(r);
  renderTokens(r.lexico, res.cantidad_tokens);
  renderAST(r.sintactico.ast);
  renderSimbolos(r.semantico, r.fases[2].estado);
  renderTAC(r);
  renderDestino();
  limpiarConsola();
  if (!r.valido) {
    // Abre la pestaña de la primera fase con errores.
    const primera = r.fases.find(f => f.estado === "error");
    activarPestana({ 1: "tokens", 2: "ast", 3: "simbolos" }[primera?.numero] || "tokens");
  }
}

function renderDiagnosticos(r) {
  const lista = $("diagList");
  lista.replaceChildren();
  const items = [
    ...r.errores.map(e => ({ ...e, tipo: "error" })),
    ...r.advertencias.map(e => ({ ...e, tipo: "advertencia" }))
  ].sort((a, b) => a.linea - b.linea || a.columna - b.columna);
  $("diagnosticsPanel").hidden = items.length === 0;
  $("diagCount").textContent = `${r.errores.length} errores · ${r.advertencias.length} advertencias`;
  items.slice(0, 300).forEach(d => {
    lista.append(el("li", { class: `diag ${d.tipo}`, tabindex: "0", role: "button",
      onclick: () => irALinea(d.linea, d.columna),
      onkeydown: e => { if (e.key === "Enter") irALinea(d.linea, d.columna); } },
      el("span", { class: "diag-kind", text: d.tipo === "error" ? `Error ${d.fase}` : "Advertencia" }),
      el("span", { class: "diag-pos", text: `L${d.linea}:${d.columna}` }),
      el("span", { class: "diag-msg", text: d.mensaje })));
  });
}

/* ------------------------------------------------------------------ pestañas */
const rtabs = [...document.querySelectorAll(".rtab")];
function activarPestana(nombre) {
  rtabs.forEach(b => { const on = b.dataset.rtab === nombre; b.classList.toggle("active", on); b.setAttribute("aria-selected", String(on)); });
  document.querySelectorAll(".rpanel").forEach(p => { p.hidden = p.id !== `rpanel-${nombre}`; });
}
rtabs.forEach(b => b.addEventListener("click", () => activarPestana(b.dataset.rtab)));

/* ------------------------------------------------------------------ 1 · tokens */
function renderTokens(lexico, total = lexico.tokens.length) {
  const body = $("tokBody");
  body.replaceChildren();
  const tokens = lexico.tokens;
  $("tokCount").textContent = `${total} tokens · ${lexico.errores.length} errores léxicos`;
  const filas = [
    ...tokens.map(t => ({ ...t, error: false })),
    ...lexico.errores.map(e => ({ tipo: "ERROR_LÉXICO", categoria: e.mensaje, lexema: e.caracter, linea: e.linea, columna: e.columna, error: true }))
  ].sort((a, b) => a.linea - b.linea || a.columna - b.columna);
  const fragment = document.createDocumentFragment();
  filas.slice(0, MAX_FILAS).forEach((t, i) => {
    fragment.append(el("tr", { class: t.error ? "row-error" : "" },
      el("td", { class: "muted", text: i + 1 }),
      el("td", {}, el("span", { class: `token-tag cat-${(t.error ? "error" : t.categoria).toLowerCase()}`, text: t.tipo })),
      el("td", { class: "muted small", text: t.categoria }),
      el("td", { class: "mono", text: t.lexema }),
      el("td", { text: t.linea }), el("td", { text: t.columna })));
  });
  if (!filas.length) fragment.append(el("tr", {}, el("td", { colspan: 6, class: "empty-cell", text: "No se reconocieron tokens." })));
  body.append(fragment);
  const nota = $("tokNote");
  const totalFilas = total + lexico.errores.length;
  nota.hidden = totalFilas <= MAX_FILAS && filas.length === totalFilas;
  nota.textContent = `Se muestran las primeras ${Math.min(MAX_FILAS, filas.length)} filas de ${totalFilas}.`;
}

/* ------------------------------------------------------------------ 2 · AST */
const CAMPOS_HIJOS = { Program: ["body"], VarDecl: ["init"], Assign: ["value"], IfStmt: ["test", "consequent", "alternate"],
  CommandStmt: ["argument"], BinaryExpr: ["left", "right"], UnaryExpr: ["argument"] };
const ETIQUETA_CAMPO = { body: "cuerpo", init: "valor inicial", value: "valor", test: "condición", consequent: "ENTONCES",
  alternate: "SINO", argument: "argumento", left: "izquierda", right: "derecha" };

function resumenNodo(n) {
  switch (n.type) {
    case "Program": return `${n.body.length} sentencias`;
    case "VarDecl": return `DEF ${n.name}`;
    case "Assign": return `${n.name} =`;
    case "IfStmt": return n.alternate ? "SI … SINO" : "SI";
    case "CommandStmt": return n.command;
    case "BinaryExpr": return `operador ${n.operator}`;
    case "UnaryExpr": return "negación −";
    case "Literal": return n.raw ?? String(n.value);
    case "Identifier": return n.label ? `${n.name} (etiqueta)` : n.name;
    case "ErrorNode": return n.message;
    default: return "";
  }
}

let nodosAST = 0;
function nodoAST(n, campo) {
  nodosAST++;
  const cabecera = el("summary", {},
    campo ? el("span", { class: "ast-field", text: ETIQUETA_CAMPO[campo] || campo }) : null,
    el("span", { class: `ast-type t-${n.type}`, text: n.type }),
    el("span", { class: "ast-label", text: resumenNodo(n) }),
    n.dataType ? el("span", { class: `ast-dtype d-${n.dataType}`, text: n.dataType }) : null,
    n.ref && n.ref !== n.name ? el("span", { class: "ast-ref", text: `ref ${n.ref}` }) : null,
    el("span", { class: "ast-pos", text: `L${n.line}:${n.column}` }));
  const campos = CAMPOS_HIJOS[n.type] || [];
  if (!campos.length || nodosAST > 3000) return el("div", { class: "ast-leaf" }, ...cabecera.childNodes);
  const contenedor = el("details", { open: true }, cabecera);
  const hijos = el("div", { class: "ast-children" });
  campos.forEach(c => {
    const valor = n[c];
    if (valor == null) return;
    if (Array.isArray(valor)) {
      if (n.type === "Program") { valor.forEach(h => hijos.append(nodoAST(h))); return; }
      const grupo = el("details", { open: true, class: "ast-group" },
        el("summary", {}, el("span", { class: "ast-field", text: ETIQUETA_CAMPO[c] }), el("span", { class: "ast-label", text: `${valor.length} sentencia(s)` })));
      const interior = el("div", { class: "ast-children" });
      valor.forEach(h => interior.append(nodoAST(h)));
      grupo.append(interior);
      hijos.append(grupo);
    } else {
      hijos.append(nodoAST(valor, c));
    }
  });
  contenedor.append(hijos);
  return contenedor;
}

function renderAST(ast) {
  nodosAST = 0;
  const arbol = $("astTree");
  arbol.replaceChildren(nodoAST(ast));
  if (nodosAST > 3000) arbol.append(el("p", { class: "table-note", text: "Árbol truncado: más de 3000 nodos. Usa «Ver JSON» para el árbol completo." }));
  $("astJson").textContent = "";
  $("astJson").hidden = true;
  arbol.hidden = false;
  $("astJsonToggle").textContent = "Ver JSON";
}
$("astExpand").addEventListener("click", () => $("astTree").querySelectorAll("details").forEach(d => { d.open = true; }));
$("astCollapse").addEventListener("click", () => $("astTree").querySelectorAll("details").forEach((d, i) => { d.open = i === 0; }));
$("astJsonToggle").addEventListener("click", () => {
  const json = $("astJson"), arbol = $("astTree");
  const mostrar = json.hidden;
  if (mostrar && !json.textContent && ultimo) {
    const texto = JSON.stringify(ultimo.sintactico.ast, null, 2);
    json.textContent = texto.length > 400000 ? texto.slice(0, 400000) + "\n… (truncado)" : texto;
  }
  json.hidden = !mostrar; arbol.hidden = mostrar;
  $("astJsonToggle").textContent = mostrar ? "Ver árbol" : "Ver JSON";
});

/* ------------------------------------------------------------------ 3 · símbolos */
function renderSimbolos(sem, estado) {
  const body = $("symBody");
  body.replaceChildren();
  $("symCount").textContent = estado === "omitida" ? "fase omitida" : `${sem.simbolos.length} símbolos`;
  if (estado === "omitida") {
    body.append(el("tr", {}, el("td", { colspan: 9, class: "empty-cell", text: "El análisis semántico requiere un programa sin errores léxicos ni sintácticos." })));
  } else if (!sem.simbolos.length) {
    body.append(el("tr", {}, el("td", { colspan: 9, class: "empty-cell", text: "El programa no declara variables." })));
  }
  sem.simbolos.slice(0, MAX_FILAS).forEach(s => body.append(el("tr", {},
    el("td", { class: "mono strong", text: s.nombre }),
    el("td", {}, el("span", { class: `ast-dtype d-${s.tipo}`, text: s.tipo })),
    el("td", { class: "mono", text: s.valor_inicial }),
    el("td", { class: "small", text: s.ambito }),
    el("td", { text: s.linea }), el("td", { text: s.usos }), el("td", { text: s.asignaciones }),
    el("td", {}, el("span", { class: `state-pill ${s.usos ? "used" : "unused"}`, text: s.estado })),
    el("td", { class: "mono muted", text: s.nombre_ir }))));
  const pintar = (lista, items, vacio) => {
    lista.replaceChildren();
    if (!items.length) { lista.append(el("li", { class: "clean-message", text: vacio })); return; }
    items.slice(0, 200).forEach(e => lista.append(el("li", { onclick: () => irALinea(e.linea, e.columna) },
      el("strong", { text: `L${e.linea}:${e.columna} ` }), e.mensaje)));
  };
  $("semErrCount").textContent = sem.errores.length;
  $("semWarnCount").textContent = sem.advertencias.length;
  pintar($("semErrList"), sem.errores, estado === "omitida" ? "Fase omitida." : "Sin errores semánticos.");
  pintar($("semWarnList"), sem.advertencias, "Sin advertencias.");
}

/* ------------------------------------------------------------------ resaltado */
const KW = {
  python: /^(def|if|elif|else|return|not|and|or|raise|import|pass|None|True|False|in|is)$/,
  javascript: /^(function|if|else|return|let|const|throw|new|typeof|null|true|false|use strict)$/,
  tac: /^(IF_FALSE|GOTO|PARAM|CALL|true|false)$/
};
function resaltar(codigo, lenguaje) {
  const frag = document.createDocumentFragment();
  const patron = lenguaje === "python"
    ? /("""[\s\S]*?"""|"(?:[^"\\\n]|\\.)*"|#[^\n]*|\b\d+(?:\.\d+)?\b|[A-Za-z_][\w]*)/g
    : /("(?:[^"\\\n]|\\.)*"|\/\/[^\n]*|\/\*\*[\s\S]*?\*\/|\b\d+(?:\.\d+)?\b|[A-Za-z_][\w]*)/g;
  let ultimoIndice = 0;
  for (const m of codigo.matchAll(patron)) {
    if (m.index > ultimoIndice) frag.append(codigo.slice(ultimoIndice, m.index));
    const t = m[0];
    let clase = "";
    if (t.startsWith('"')) clase = "hl-str";
    else if (t.startsWith("#") || t.startsWith("//") || t.startsWith("/*")) clase = "hl-com";
    else if (/^\d/.test(t)) clase = "hl-num";
    else if (KW[lenguaje]?.test(t)) clase = "hl-kw";
    else if (lenguaje === "tac" && /^(t\d+)$/.test(t)) clase = "hl-tmp";
    else if (lenguaje === "tac" && /^(L\d+)$/.test(t)) clase = "hl-lbl";
    frag.append(clase ? el("span", { class: clase, text: t }) : t);
    ultimoIndice = m.index + t.length;
  }
  frag.append(codigo.slice(ultimoIndice));
  return frag;
}

/* ------------------------------------------------------------------ 4·5 · TAC */
let vistaTac = "texto";
function listaTAC(tac, cambiadas) {
  if (!tac.length) return el("p", { class: "empty-cell", text: "Sin instrucciones." });
  if (vistaTac === "cuadruplas") {
    const body = el("tbody");
    tac.slice(0, MAX_FILAS).forEach(i => body.append(el("tr", {},
      el("td", { class: "muted", text: i.n }), el("td", { class: "mono strong", text: i.op }),
      el("td", { class: "mono", text: i.arg1 }), el("td", { class: "mono", text: i.arg2 }), el("td", { class: "mono", text: i.resultado }))));
    return el("div", { class: "table-scroll tall" }, el("table", { class: "quad-table" },
      el("thead", {}, el("tr", {}, el("th", { text: "#" }), el("th", { text: "OP" }), el("th", { text: "ARG1" }), el("th", { text: "ARG2" }), el("th", { text: "RESULTADO" }))), body));
  }
  const ol = el("ol", { class: "tac-list" });
  tac.slice(0, MAX_FILAS).forEach(i => {
    const li = el("li", { class: `${i.tipo === "label" ? "tac-label" : ""} ${cambiadas?.has(i.texto) ? "tac-changed" : ""}` });
    li.append(el("span", { class: "tac-n", text: String(i.n).padStart(2, " ") }), el("code", {}, resaltar(i.texto, "tac")));
    if (i.linea) li.append(el("span", { class: "tac-src", text: `L${i.linea}` }));
    ol.append(li);
  });
  return ol;
}
function renderTAC(r) {
  const antes = r.intermedio.tac, despues = r.optimizacion.tac;
  const omitida = !r.valido;
  $("tacAntesCount").textContent = omitida ? "fase omitida" : `${antes.length} instrucciones`;
  $("tacDespuesCount").textContent = omitida ? "fase omitida" : `${despues.length} instrucciones`;
  const nuevas = new Set((r.optimizacion.cambios || []).map(c => c.despues));
  $("tacAntes").replaceChildren(omitida ? el("p", { class: "empty-cell", text: "Corrige los errores del front-end para generar el TAC." }) : listaTAC(antes));
  $("tacDespues").replaceChildren(omitida ? el("p", { class: "empty-cell", text: "—" }) : listaTAC(despues, nuevas));

  const stats = $("optStats");
  stats.replaceChildren();
  const est = r.optimizacion.estadisticas;
  if (est) {
    [["Instrucciones", "instrucciones"], ["Temporales", "temporales"], ["Operaciones", "operaciones"], ["Saltos", "saltos"], ["Etiquetas", "etiquetas"]]
      .forEach(([t, k]) => stats.append(el("div", { class: "stat" }, el("span", { text: t }), el("strong", { text: `${est.antes[k]} → ${est.despues[k]}` }))));
    stats.append(el("div", { class: "stat highlight" }, el("span", { text: "Reducción" }), el("strong", { text: `${est.reduccion_porcentaje} %` })));
  }
  const chips = $("passChips");
  chips.replaceChildren();
  Object.entries(r.optimizacion.cambios_por_pasada || {}).forEach(([p, n]) => chips.append(el("span", { class: "pass-chip", text: `${p} · ${n}` })));
  const body = $("optLogBody");
  body.replaceChildren();
  const cambios = r.optimizacion.cambios || [];
  $("optLogCount").textContent = omitida ? "" : `${r.optimizacion.total_cambios} transformaciones${r.optimizacion.total_cambios > cambios.length ? ` (se muestran ${cambios.length})` : ""}`;
  if (!cambios.length) body.append(el("tr", {}, el("td", { colspan: 5, class: "empty-cell", text: omitida ? "Fase omitida." : "El TAC ya era óptimo para estas pasadas." })));
  cambios.forEach((c, i) => body.append(el("tr", {},
    el("td", { class: "muted", text: i + 1 }), el("td", {}, el("span", { class: "pass-chip small", text: c.pasada })),
    el("td", { class: "mono", text: c.antes }), el("td", { class: `mono ${c.despues === "(eliminada)" ? "muted" : "strong"}`, text: c.despues }),
    el("td", { class: "small", text: c.detalle || "" }))));
}
document.querySelectorAll("[data-tacview]").forEach(b => b.addEventListener("click", () => {
  vistaTac = b.dataset.tacview;
  document.querySelectorAll("[data-tacview]").forEach(x => x.classList.toggle("active", x === b));
  if (ultimo) renderTAC(ultimo);
}));

/* ------------------------------------------------------------------ 6 · destino */
let destinoLenguaje = "python", destinoOrigen = "optimizado";
function codigoDestino(lenguaje = destinoLenguaje, origen = destinoOrigen) {
  if (!ultimo?.valido) return "";
  const d = origen === "optimizado" ? ultimo.destino : ultimo.destino.sin_optimizar;
  return d[lenguaje];
}
function renderDestino() {
  const pre = $("targetCode");
  pre.replaceChildren();
  const codigo = codigoDestino();
  const valido = ultimo?.valido;
  const truncado = (ultimo?.recortado || []).includes("código destino");
  ["runButton", "compareButton", "downloadButton", "copyButton"].forEach(id => { $(id).disabled = !valido || truncado; });
  $("downloadButton").textContent = `Descargar ${destinoLenguaje === "python" ? ".py" : ".js"}`;
  $("runButton").textContent = `▶ Ejecutar salida (${destinoLenguaje === "python" ? "Python" : "JavaScript"})`;
  $("targetNote").textContent = destinoOrigen === "optimizado"
    ? "Generado desde el TAC optimizado (fase 5)."
    : "Generado desde el TAC sin optimizar: traducción literal del programa.";
  if (!valido) { pre.append("// El código destino se genera cuando el programa compila sin errores."); return; }
  codigo.split("\n").forEach(linea => pre.append(el("span", { class: "ln" }, resaltar(linea, destinoLenguaje)), "\n"));
}
document.querySelectorAll("[data-target]").forEach(b => b.addEventListener("click", () => {
  destinoLenguaje = b.dataset.target;
  document.querySelectorAll("[data-target]").forEach(x => x.classList.toggle("active", x === b));
  renderDestino();
}));
document.querySelectorAll("[data-origen]").forEach(b => b.addEventListener("click", () => {
  destinoOrigen = b.dataset.origen;
  document.querySelectorAll("[data-origen]").forEach(x => x.classList.toggle("active", x === b));
  renderDestino();
}));

$("downloadButton").addEventListener("click", () => {
  const codigo = codigoDestino();
  if (!codigo) return;
  const ext = destinoLenguaje === "python" ? "py" : "js";
  const blob = new Blob([codigo], { type: destinoLenguaje === "python" ? "text/x-python" : "text/javascript" });
  const url = URL.createObjectURL(blob);
  el("a", { href: url, download: `programa_tramalab.${ext}` }).click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
});
$("copyButton").addEventListener("click", async () => {
  try { await navigator.clipboard.writeText(codigoDestino()); $("copyButton").textContent = "Copiado ✓"; }
  catch { $("copyButton").textContent = "No se pudo copiar"; }
  setTimeout(() => { $("copyButton").textContent = "Copiar"; }, 1400);
});

/* Sandbox de JavaScript: Web Worker sin acceso al DOM, con tiempo límite. */
function ejecutarJS(codigo) {
  return new Promise(resolve => {
    const fuente = `
      self.onmessage = (e) => {
        const salida = [];
        const log = (...a) => { if (salida.length < 2000) salida.push(a.map(String).join(" ")); };
        self.console = { log, info: log, warn: log, error: log };
        const t0 = performance.now();
        try { (new Function(e.data))(); self.postMessage({ salida, error: null, tiempo_ms: performance.now() - t0 }); }
        catch (err) { self.postMessage({ salida, error: (err && err.name ? err.name + ": " : "") + (err && err.message ? err.message : String(err)), tiempo_ms: performance.now() - t0 }); }
      };`;
    const url = URL.createObjectURL(new Blob([fuente], { type: "text/javascript" }));
    const worker = new Worker(url);
    const fin = datos => { clearTimeout(reloj); worker.terminate(); URL.revokeObjectURL(url); resolve({ lenguaje: "javascript", ...datos }); };
    const reloj = setTimeout(() => fin({ salida: [], error: "Tiempo de ejecución agotado (3 s).", tiempo_ms: 3000 }), 3000);
    worker.onmessage = e => fin(e.data);
    worker.onerror = e => { e.preventDefault(); fin({ salida: [], error: e.message || "Error al ejecutar el programa.", tiempo_ms: 0 }); };
    worker.postMessage(codigo);
  });
}

async function ejecutarPython(origen) {
  if (ESTATICO) return ejecutarPythonEnNavegador(codigoDestino("python", origen));
  const respuesta = await fetch("/api/ejecutar", {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ codigo: codigoCompilado, optimizado: origen === "optimizado" })
  });
  const datos = await respuesta.json();
  if (!respuesta.ok) return { lenguaje: "python", salida: [], error: datos.error || `Error HTTP ${respuesta.status}`, tiempo_ms: 0 };
  return datos;
}

function limpiarConsola() {
  $("consoleTitle").textContent = "Consola";
  $("consoleMeta").textContent = "";
  $("consoleBody").replaceChildren(el("span", { class: "console-hint", text: "Pulsa «▶ Ejecutar salida». Python se ejecuta en un sandbox del servidor; JavaScript, en un Web Worker aislado del navegador." }));
}

function pintarEjecucion(res, titulo) {
  const body = $("consoleBody");
  body.append(el("div", { class: "console-sep", text: `$ ${titulo}` }));
  res.salida.forEach(l => body.append(el("div", { class: "console-line", text: l })));
  if (!res.salida.length && !res.error) body.append(el("div", { class: "console-line muted", text: "(el programa no produjo salida)" }));
  if (res.error) body.append(el("div", { class: "console-line console-error", text: `✗ ${res.error}` }));
  body.append(el("div", { class: "console-line muted", text: `Proceso terminado · ${Number(res.tiempo_ms).toFixed(2)} ms` }));
  body.scrollTop = body.scrollHeight;
}

$("runButton").addEventListener("click", async () => {
  if (!ultimo?.valido) return;
  const boton = $("runButton");
  boton.disabled = true;
  $("consoleBody").replaceChildren();
  $("consoleTitle").textContent = destinoLenguaje === "python" ? (ESTATICO ? "Python 3 · Pyodide (WebAssembly)" : "Python 3 · sandbox del servidor") : "JavaScript · Web Worker";
  try {
    const res = destinoLenguaje === "python" ? await ejecutarPython(destinoOrigen) : await ejecutarJS(codigoDestino());
    $("consoleMeta").textContent = res.error ? "terminó con error" : "exit 0";
    pintarEjecucion(res, destinoLenguaje === "python" ? `python programa_tramalab.py  (${ESTATICO ? "Pyodide en el navegador" : "sandbox del servidor"})` : "js programa_tramalab.js  (Web Worker)");
  } finally { boton.disabled = false; }
});

$("compareButton").addEventListener("click", async () => {
  if (!ultimo?.valido) return;
  $("consoleBody").replaceChildren();
  $("consoleTitle").textContent = "Python vs JavaScript";
  const [py, js] = await Promise.all([ejecutarPython(destinoOrigen), ejecutarJS(codigoDestino("javascript"))]);
  pintarEjecucion(py, `python programa_tramalab.py  (${ESTATICO ? "Pyodide en el navegador" : "sandbox del servidor"})`);
  pintarEjecucion(js, "js programa_tramalab.js  (Web Worker)");
  const iguales = JSON.stringify(py.salida) === JSON.stringify(js.salida) && !py.error === !js.error;
  $("consoleBody").append(el("div", { class: `console-verdict ${iguales ? "ok" : "bad"}`,
    text: iguales ? "✓ Ambas traducciones producen exactamente la misma salida." : "✗ Las salidas difieren." }));
  $("consoleMeta").textContent = iguales ? "salidas idénticas" : "salidas distintas";
});

/* ------------------------------------------------------------------ autómatas */
const selector = $("tokenSelector");
const selectedModel = () => models.find(m => m.token === selector?.value) || models[0];

async function drawDiagram(element, source) {
  if (!element) return;
  element.removeAttribute("data-processed");
  element.replaceChildren();
  if (!source) { element.textContent = "No hay un diagrama disponible."; return; }
  await mermaidReady;
  if (!mermaid) { element.textContent = "No se pudo cargar la librería de diagramas (se requiere conexión a Internet)."; return; }
  element.textContent = String(source);
  try { await mermaid.run({ nodes: [element] }); }
  catch (error) {
    element.replaceChildren(el("p", { class: "diagram-error", text: "No se pudo representar el diagrama." }));
    console.error(error);
  }
}

function renderTransitionTable(tabla) {
  const container = $("transitionTable");
  container.replaceChildren();
  if (!tabla) return;
  const head = el("tr", {}, el("th", { text: "ESTADO" }), ...tabla.columnas.map(c => el("th", { text: c })));
  const body = el("tbody", {}, ...tabla.filas.map(f => el("tr", {},
    el("td", { class: f.final ? "final-state" : "", text: `${f.estado}${f.inicial ? " →" : ""}${f.final ? " *" : ""}` }),
    ...f.transiciones.map(t => el("td", { class: t === "—" ? "no-transition" : "", text: t })))));
  container.append(el("table", { class: "transitions-table" }, el("thead", {}, head), body));
}

function renderQuintuple(q) {
  const container = $("quintupleContent");
  container.replaceChildren();
  if (!q) return;
  const fmt = v => v == null ? "—" : Array.isArray(v) ? `{ ${v.join(", ")} }` : String(v);
  [["Q", q.Q], ["Σ", q.Sigma], ["δ", q.delta], ["q₀", q.q0], ["F", q.F]].forEach(([k, v]) =>
    container.append(el("div", { class: "quintuple-item" }, el("span", { class: "quintuple-symbol", text: k }), el("code", { text: fmt(v) }))));
}

function renderExamples(ejemplos) {
  const box = $("regexExamples");
  box.replaceChildren();
  const grupo = (titulo, items) => {
    if (!items?.length) return;
    const linea = el("div", { class: "example-line" }, el("strong", { text: `${titulo}: ` }));
    items.forEach(item => linea.append(
      el("code", { class: "sim-chip", title: "Simular esta cadena", onclick: () => { $("simInput").value = item.texto; activateTab("simulador"); simular(); },
        text: item.texto === "" ? "(cadena vacía)" : item.texto }), ` ${item.acepta ? "✓" : "✗"}  `));
    box.append(linea);
  };
  grupo("Aceptadas", ejemplos?.aceptados);
  grupo("Rechazadas", ejemplos?.rechazados);
}

let activeTab = "afnd";
async function drawActiveDiagram() {
  const m = selectedModel();
  if (!m) return;
  if (activeTab === "afnd") await drawDiagram($("afndDiagram"), m.afnd_diagrama);
  if (activeTab === "afd") await drawDiagram($("afdDiagram"), m.afd_diagrama);
}
async function renderSelectedModel() {
  const m = selectedModel();
  if (!m) return;
  $("regexValue").textContent = m.regex;
  $("regexDesc").textContent = m.descripcion;
  renderExamples(m.ejemplos);
  $("afndCount").textContent = `${m.cantidad_estados_afnd} estados · inicial ${m.afnd_inicial} · final ${m.afnd_final}`;
  $("afdCount").textContent = `${m.cantidad_estados_afd} estados · inicial ${m.afd_inicial} · finales ${m.afd_finales.join(", ") || "ninguno"}`;
  renderTransitionTable(m.tabla);
  renderQuintuple(m.quintupla);
  $("simResult").replaceChildren(); $("simTrace").replaceChildren();
  await drawActiveDiagram();
}
selector?.addEventListener("change", renderSelectedModel);

function activateTab(name) {
  activeTab = name;
  document.querySelectorAll(".tab-button").forEach(b => { const on = b.dataset.tab === name; b.classList.toggle("active", on); b.setAttribute("aria-selected", String(on)); });
  document.querySelectorAll(".automata-panel").forEach(p => { const on = p.id === `panel-${name}`; p.classList.toggle("hidden", !on); p.hidden = !on; });
  drawActiveDiagram();
}
document.querySelectorAll(".tab-button").forEach(b => b.addEventListener("click", () => activateTab(b.dataset.tab)));

function simular() {
  const m = selectedModel();
  const texto = $("simInput").value;
  const afd = m.afd;
  let estado = afd.inicial;
  const pasos = [el("span", { class: "sim-state start", text: `D${estado}` })];
  let rechazo = null;
  for (const [i, c] of [...texto].entries()) {
    const destino = afd.transiciones[String(estado)]?.[c];
    if (destino === undefined) { rechazo = `No hay transición desde D${estado} con '${c}' (posición ${i + 1}): el AFD va al estado sumidero.`; pasos.push(el("span", { class: "sim-arrow bad", text: ` —${c}→ ` }), el("span", { class: "sim-state sink", text: "∅" })); break; }
    estado = destino;
    pasos.push(el("span", { class: "sim-arrow", text: ` —${c === " " ? "␣" : c}→ ` }), el("span", { class: `sim-state ${afd.finales.includes(estado) ? "final" : ""}`, text: `D${estado}` }));
  }
  const acepta = !rechazo && afd.finales.includes(estado);
  $("simTrace").replaceChildren(...pasos);
  $("simResult").replaceChildren(el("div", { class: `sim-verdict ${acepta ? "ok" : "bad"}` },
    el("strong", { text: acepta ? `✓ Cadena aceptada por ${m.token}` : `✗ Cadena rechazada por ${m.token}` }),
    el("span", { text: rechazo || (acepta ? `Termina en el estado final D${estado}.` : `Termina en D${estado}, que no es final.`) })));
}
$("simButton").addEventListener("click", simular);
$("simInput").addEventListener("keydown", e => { if (e.key === "Enter") simular(); });

/* ------------------------------------------------------------------ inicio */
updateLineNumbers();
renderSelectedModel().catch(console.error);
compilarPrograma();

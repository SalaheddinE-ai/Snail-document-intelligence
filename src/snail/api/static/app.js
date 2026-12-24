import { PER_SHELL, TONES, drawShell, isOpen, svg } from "./shell.js";
import { fieldName, lang, locale, readable, reasonText, switchLanguage, t } from "./text.js";

const app = document.querySelector("#app");
const live = document.querySelector("#live");
const still = matchMedia("(prefers-reduced-motion: reduce)");
const narrow = matchMedia("(max-width: 820px)");

const state = {
  documents: [], loaded: false, band: null, search: "", shell: 0, message: null, adding: null,
  run: null, field: null, page: 1, zoom: narrow.matches ? 2 : 1.25, editing: false, error: null, undo: [], busy: false,
};

// ---------------------------------------------------------------- helpers

function el(tag, options = {}, ...children) {
  const node = document.createElement(tag);
  for (const [name, value] of Object.entries(options)) {
    if (value === undefined || value === null || value === false) continue;
    if (name.startsWith("on")) node.addEventListener(name.slice(2), value);
    else if (name === "style") Object.assign(node.style, value);
    else node.setAttribute(name, value === true ? "" : value);
  }
  node.append(...children.flat(Infinity).filter((child) => child !== null && child !== undefined && child !== false));
  return node;
}
const button = (label, onclick, options = {}) => el("button", { type: "button", class: "btn", onclick, ...options }, label);

class Refused extends Error {
  constructor(status, body) { super(typeof body.detail === "string" ? body.detail : ""); this.status = status; this.body = body; }
}
async function api(path, options = {}) {
  let response;
  try { response = await fetch(`/api/${path}`, options); } catch { throw new Refused(0, { detail: t.offline }); }
  const body = await response.json().catch(() => ({}));
  if (!response.ok) throw new Refused(response.status, body);
  return body;
}
const say = (text) => { state.message = text; live.textContent = text ?? ""; };
const message = () => state.message && el("div", { class: "message" }, el("span", {}, state.message),
  el("button", { type: "button", onclick: () => { say(null); render(); } }, t.close));

async function loadDocuments() {
  const all = [];
  let total = 1;
  while (all.length < total) {
    const part = await api(`documents?offset=${all.length}&limit=500`);
    total = part.total;
    all.push(...part.documents);
    if (!part.documents.length) break;
  }
  state.documents = all;
  state.loaded = true;
}

const openFields = (entry) => entry.fields.filter(isOpen);
const allDoubts = () => state.documents.reduce((sum, entry) => sum + openFields(entry).length, 0);
const fieldNames = () => [...new Set(state.documents.flatMap((entry) => entry.fields.map((field) => field.name)))];
const go = (hash) => { if (location.hash === hash) route(); else location.hash = hash; };

const mascot = (mood) => el("img", { src: `/static/snail-${mood}.webp`, alt: "" });

// ---------------------------------------------------------------- adding documents

async function addAll(jobs) {
  if (state.adding || !jobs.length) return;
  const problems = [];
  for (const [index, job] of jobs.entries()) {
    state.adding = { name: job.name, index, count: jobs.length };
    if (!state.run) render();
    try {
      const result = await job.send();
      if (result.already_known && jobs.length === 1) problems.push(t.known(job.name));
      await loadDocuments();
    } catch (error) {
      problems.push(t.failed(job.name, error.message));
      if (error.status === 0) break;
    }
  }
  state.adding = null;
  say(problems.length ? problems.join(" · ") : null);
  render();
}
const addFiles = (files) => addAll([...files].map((file) => ({
  name: file.name,
  send: () => api("documents", {
    method: "POST", body: file,
    headers: { "Content-Type": file.type || "application/octet-stream", "X-Filename": encodeURIComponent(file.name) },
  }),
})));
async function addSamples() {
  try {
    const names = await api("samples");
    await addAll(names.map((name) => ({ name, send: () => api(`samples/${name}`, { method: "POST" }) })));
  } catch (error) { say(error.message); render(); }
}
for (const kind of ["dragover", "dragleave", "drop"]) {
  addEventListener(kind, (event) => {
    if (!event.dataTransfer?.types.includes("Files")) return;
    event.preventDefault();
    app.firstElementChild?.classList.toggle("drop", kind === "dragover" && !state.run);
    if (kind === "drop" && !state.run) addFiles(event.dataTransfer.files);
  });
}

// ---------------------------------------------------------------- the shell

function highlight(run) {
  for (const node of app.querySelectorAll("[data-run]")) node.classList.toggle("hot", node.dataset.run === run);
}
function summary(entry) {
  const open = openFields(entry);
  if (open.length) return open.map((field) => fieldName(field.name)).join(", ");
  if (!entry.fields.length) return t.unnamed;
  return entry.fields.some((field) => field.status !== "proposed") ? t.settled : t.sure;
}
function results() {
  const wanted = state.search.trim().toLowerCase();
  const list = state.documents.filter((entry) => (!wanted
    || [entry.filename, ...entry.fields.map((field) => String(field.value ?? ""))].some((text) => text.toLowerCase().includes(wanted)))
    && (state.band === null || entry.fields.some((field) => field.name === state.band && field.reason)));
  if (!list.length) return [el("p", { class: "none" }, t.noMatch)];
  return list.map((entry) => el("a", {
    href: `#/document/${entry.run_id}`, "data-run": entry.run_id,
    onpointerenter: () => highlight(entry.run_id), onpointerleave: () => highlight(null),
  },
  el("span", { class: "thumb" }, el("img", { src: `/api/runs/${entry.run_id}/pages/1?width=240`, alt: "", loading: "lazy" })),
  el("span", {}, el("b", {}, entry.filename), el("span", { class: openFields(entry).length ? "q" : "" }, summary(entry)))));
}
function addTools() {
  const files = el("input", { type: "file", accept: "application/pdf,.pdf", multiple: true, hidden: true, onchange: () => addFiles(files.files) });
  return [files, button(t.add, () => files.click(), { class: "btn go", disabled: Boolean(state.adding), id: "add" })];
}
// Keep the same picture while documents are read, so that it goes on moving.
let eater = null;
function progress() {
  if (!state.adding) { eater = null; return null; }
  eater ??= mascot(still.matches ? "reading" : "eating");
  return el("div", { class: "progress" }, eater, el("div", {},
    t.reading(state.adding.name, state.adding.index + 1, state.adding.count),
    el("span", {}, el("i", { style: { width: `${(100 * (state.adding.index + 0.5)) / state.adding.count}%` } }))));
}

function renderHome() {
  const { documents } = state;
  const names = fieldNames();
  const shells = Math.max(1, Math.ceil(documents.length / PER_SHELL));
  state.shell = Math.min(state.shell, shells - 1);
  const shown = documents.slice(state.shell * PER_SHELL, (state.shell + 1) * PER_SHELL);
  const language = button(t.language, () => { switchLanguage(); render(); }, { id: "language" });
  const drawing = drawShell(shown, {
    names, happy: documents.length > 0 && !allDoubts(), band: state.band, onHover: highlight,
    label: (entry) => `${entry.filename}: ${openFields(entry).length ? `${t.doubts(openFields(entry).length)}, ` : ""}${summary(entry)}`,
    onOpen: (entry) => go(`#/document/${entry.run_id}`),
  });
  const left = el("section", { class: "left" },
    el("p", { class: "name" }, mascot(documents.length && !allDoubts() ? "happy" : "calm"), el("b", {}, "Snail")),
    el("h1", {}, documents.length ? t.doubts(allDoubts()) : t.noDocument),
    documents.length > 0 && el("div", { class: "row bands", role: "group", "aria-label": t.bands }, names.map((name, index) => button(
      [el("i", { style: { background: TONES[index % TONES.length] } }), fieldName(name)],
      () => { state.band = state.band === name ? null : name; render(); },
      { "aria-pressed": String(state.band === name), id: `band-${index}` },
    ))),
    drawing,
    shells > 1 && el("div", { class: "row pages" },
      button("←", () => { state.shell -= 1; render(); }, { disabled: state.shell === 0, "aria-label": t.newer, id: "newer" }),
      t.shellPage(state.shell + 1, shells),
      button("→", () => { state.shell += 1; render(); }, { disabled: state.shell === shells - 1, "aria-label": t.older, id: "older" })));
  let right;
  if (documents.length) {
    const list = el("div", { class: "docs" }, results());
    right = el("section", { class: "right" },
      el("div", { class: "row tools" },
        el("input", { type: "search", id: "search", placeholder: t.search, "aria-label": t.search, value: state.search,
          oninput: (event) => { state.search = event.target.value; list.replaceChildren(...results()); } }),
        addTools(), language, progress()),
      list);
  } else {
    right = el("section", { class: "right" }, el("div", { class: "start" }, el("p", {}, t.startText),
      el("div", { class: "row" }, addTools(), button(t.samples, addSamples, { disabled: Boolean(state.adding), id: "samples" }), language), progress()));
  }
  app.replaceChildren(el("div", { class: "home" }, message(), left, right));
}

// ---------------------------------------------------------------- decisions

const selected = () => state.run.fields.find((field) => field.name === state.field);
function select(name) {
  state.field = name;
  state.editing = false;
  state.error = null;
  const span = selected()?.evidence[0];
  if (span) state.page = span.page_number;
}
function accepted(run) {
  state.run = run;
  const entry = state.documents.find((item) => item.run_id === run.run_id);
  if (entry) for (const field of entry.fields) {
    const now = run.fields.find((item) => item.name === field.name);
    if (now) Object.assign(field, { status: now.status, value: now.value });
  }
}
const send = (decisions) => api(`runs/${state.run.run_id}/decisions`, {
  method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(decisions),
});

async function decide(decisions) {
  if (state.busy) return;
  state.busy = true;
  const { run } = state;
  try {
    const before = decisions.map(({ field, revision }) => ({ field, to_revision: revision }));
    accepted(await send(decisions));
    state.undo.push({ run: run.run_id, fields: before });
    say(null);
    const names = run.fields.map((field) => field.name);
    const from = names.indexOf(decisions.at(-1).field);
    const next = [...names.slice(from + 1), ...names.slice(0, from + 1)]
      .find((name) => isOpen(state.run.fields.find((field) => field.name === name)));
    select(next ?? decisions.at(-1).field);
    live.textContent = t.doubts(allDoubts());
  } catch (error) { await explain(error, decisions[0]); }
  state.busy = false;
  render(true);
}
async function explain(error, decision) {
  if (error.status === 409) {
    accepted(await api(`runs/${state.run.run_id}`).catch(() => state.run));
    say(t.conflict);
  } else if (error.status === 422 && decision) {
    if (state.field !== decision.field) select(decision.field);
    state.editing = true;
    state.error = { text: t.refused[error.body.code] ?? error.message, candidates: error.body.candidates ?? [], typed: decision.value };
  } else say(error.message || t.offline);
}
async function undo() {
  const last = state.undo.at(-1);
  if (!last || state.busy) return;
  state.busy = true;
  try {
    if (state.run.run_id !== last.run) state.run = await api(`runs/${last.run}`);
    accepted(await send(last.fields.map(({ field, to_revision }) => ({
      field, action: "restore", to_revision, revision: state.run.fields.find((item) => item.name === field).revision,
    }))));
    state.undo.pop();
    select(last.fields[0].field);
    history.replaceState(null, "", `#/document/${last.run}`);
  } catch (error) { await explain(error); }
  state.busy = false;
  render(true);
}
const request = (field, action, more = {}) => ({ field: field.name, action, revision: field.revision, ...more });

// ---------------------------------------------------------------- the trace

const SNAIL = () => svg("image", { class: "snail", href: `/static/snail-${selected() && isOpen(selected()) ? "reading" : "calm"}.webp`, width: 74, height: 55 });
const nacre = () => svg("linearGradient", { id: "nacre" }, ...[["0", "#dff6f2"], [".35", "#fbe6f6"], [".7", "#dfeaff"], ["1", "#fffbe6"]]
  .map(([offset, color]) => svg("stop", { offset, "stop-color": color })));

function place(box) {
  return { left: `${box.x0 * 100}%`, top: `${box.y0 * 100}%`, width: `${(box.x1 - box.x0) * 100}%`, height: `${(box.y1 - box.y0) * 100}%` };
}
// Part of a line. Letters have different widths, so measure them with the font.
const ruler = document.createElement("canvas").getContext("2d");
function part(line, span) {
  if (!line?.bbox) return null;
  ruler.font = "20px Arial, sans-serif";
  const width = (text) => ruler.measureText(text).width;
  const whole = width(line.text) || 1;
  const { x0, x1, y0, y1 } = line.bbox;
  return { y0, y1, x0: x0 + ((x1 - x0) * width(line.text.slice(0, span.start_char))) / whole,
    x1: x0 + ((x1 - x0) * width(line.text.slice(0, span.end_char))) / whole };
}

function why(field) {
  if (field.status === "proposed") return t.sure;
  if (isOpen(field)) return reasonText(field);
  return t[field.status] + (field.status !== "rejected" && !field.evidence.length ? `. ${t.noPlace}` : "");
}
const shownValue = (field) => (field.value === null ? (field.status === "rejected" ? t.absent : t.nothing) : String(field.value));

function choices(field, candidates) {
  return candidates.map((value) => button(readable(value), () => decide([request(field, "edit", { value })]), { class: "btn go" }));
}
function actions(field) {
  if (state.editing) {
    const input = el("input", { type: "text", id: "value", autocomplete: "off", "aria-label": fieldName(field.name),
      value: state.error?.typed ?? field.value ?? "", placeholder: field.name.includes("date") ? t.dateHint : null });
    const submit = (event) => { event.preventDefault(); decide([request(field, "edit", { value: input.value })]); };
    return [el("form", { class: "row", onsubmit: submit }, input, el("button", { class: "btn go" }, t.save),
      button(t.cancel, () => { state.editing = false; state.error = null; render(); }),
      field.status !== "rejected" && !isOpen(field) && button(t.reject, () => decide([request(field, "reject")]))),
    state.error ? el("p", { class: "err", role: "alert" }, state.error.text) : el("p", {}, t.pointChange),
    state.error?.candidates.length > 0 && el("div", { class: "row" }, choices(field, state.error.candidates))];
  }
  const edit = (label) => button(label, () => { state.editing = true; render(); document.querySelector("#value")?.select(); }, { id: "edit" });
  if (!isOpen(field)) return el("div", { class: "row" }, edit(t.change));
  if (field.value === null) {
    const missing = state.run.fields.filter((item) => isOpen(item) && item.value === null);
    return [el("p", {}, t.point), el("div", { class: "row" }, edit(t.write), button(t.confirmAbsent, () => decide([request(field, "reject")])),
      missing.length > 1 && button(t.allAbsent(missing.length), () => decide(missing.map((item) => request(item, "reject")))))];
  }
  const acceptable = !field.candidates.length && field.reason !== "schema_violation";
  return el("div", { class: "row" }, choices(field, field.candidates),
    acceptable && button(t.accept, () => decide([request(field, "accept")]), { class: "btn go" }),
    edit(t.correct), button(t.reject, () => decide([request(field, "reject")])));
}
function historyOf(field) {
  if (!field.history.length) return null;
  const when = (text) => new Date(text).toLocaleString(locale(), { dateStyle: "short", timeStyle: "short" });
  return el("details", {}, el("summary", {}, t.history(field.history.length)), el("ol", {},
    el("li", {}, `${t.proposal} : ${field.proposed.value ?? t.nothing}`),
    field.history.map((item) => el("li", {}, `${when(item.created_at)}, ${item.reviewer} ${t.actions[item.action]} ${
      item.action === "reject" ? "" : item.value ?? (item.status === "rejected" ? t.absent : t.nothing)}`))));
}
function nextDocument() {
  const here = state.documents.findIndex((entry) => entry.run_id === state.run.run_id);
  const order = [...state.documents.slice(here + 1), ...state.documents.slice(0, Math.max(0, here))];
  return order.find((entry) => openFields(entry).length);
}

function renderTrace(moved) {
  const { run } = state;
  const old = app.querySelector(".pane");
  const same = old?.dataset.key === `${run.run_id}/${state.page}/${state.zoom}`;
  const scroll = same ? [old.scrollTop, old.scrollLeft] : null;
  const page = run.pages.find((item) => item.number === state.page) ?? run.pages[0];
  const field = selected();
  const open = run.fields.filter(isOpen).length;
  const following = nextDocument();
  const index = state.documents.findIndex((entry) => entry.run_id === run.run_id);
  const first = Math.floor(Math.max(0, index) / PER_SHELL) * PER_SHELL;

  // Keep the same picture between two drawings, so that it does not blink.
  const source = `/api/runs/${run.run_id}/pages/${page.number}?width=1600`;
  let picture = app.querySelector(".sheet img");
  if (picture?.getAttribute("src") !== source) picture = el("img", { src: source });
  picture.alt = t.page(page.number, run.pages.length);
  const sheet = el("div", { class: "sheet", style: { width: `${state.zoom * 100}%`, aspectRatio: `${page.width} / ${page.height}` } },
    picture,
    page.lines.filter((line) => line.bbox).map((line) => el("button", {
      type: "button", class: "ln", tabindex: field && (state.editing || isOpen(field)) ? null : "-1", title: line.text, "aria-label": t.take(line.text), style: place(line.bbox),
      onclick: () => { if (field) decide([request(field, "edit", { block_id: line.id })]); },
    })));
  for (const item of run.fields) {
    // The trail goes to the end of the first occurrence on this page.
    let occurrence = 0;
    for (const span of item.evidence.filter((one) => one.page_number === page.number)) {
      if (span.part === 0) occurrence += 1;
      const box = part(page.lines.find((line) => line.id === span.block_id), span);
      if (box) sheet.append(el("span", { class: `mark${item === field ? " on" : ""}${isOpen(item) ? " q" : ""}`,
        "data-field": item.name, "data-first": occurrence <= 1, style: place(box) }));
    }
  }
  const pane = el("div", { class: "pane", tabindex: "0", role: "region", "aria-label": t.document, "data-key": `${run.run_id}/${page.number}/${state.zoom}`, onscroll: () => drawTrails(false) }, sheet);
  const view = (label, text, change, options) => el("button", { type: "button", "aria-label": label, title: label, onclick: () => { change(); render(); }, ...options }, text);
  const step = (by) => () => { state.page += by; };
  const zoom = (by) => () => { state.zoom = Math.min(3, Math.max(1, state.zoom + by)); };
  const trace = el("div", { class: "trace" }, message(),
    el("header", { class: "bar" },
      el("button", { type: "button", class: "back", id: "back", "aria-label": t.back, title: t.back, onclick: () => go("#/") },
        drawShell(state.documents.slice(first, first + PER_SHELL), { names: fieldNames(), happy: !allDoubts() })),
      el("h1", {}, run.filename),
      el("div", { class: "row" },
        button(t.undo, undo, { disabled: !state.undo.length, id: "undo" }),
        el("a", { class: "btn", href: `/api/runs/${run.run_id}/export`, download: "" }, t.export),
        button(t.next, () => go(`#/document/${following.run_id}`), { class: `btn${open ? "" : " go"}`, disabled: !following, id: "next" }))),
    el("section", { class: "desk" }, pane, el("div", { class: "view" },
      run.pages.length > 1 && [view(t.previousPage, "‹", step(-1), { disabled: page.number <= 1, id: "page-back" }), el("span", {}, t.page(page.number, run.pages.length)),
        view(t.nextPage, "›", step(1), { disabled: page.number >= run.pages.length, id: "page-next" })],
      view(t.zoomOut, "−", zoom(-0.25), { disabled: state.zoom <= 1, id: "zoom-out" }), view(t.zoomIn, "+", zoom(0.25), { disabled: state.zoom >= 3, id: "zoom-in" }))),
    el("section", { class: "side" },
      el("p", { class: "sum" }, !open && mascot("happy"), open ? t.docDoubts(open) : allDoubts() ? t.docDone : t.doubts(0)),
      run.unread_pages.length > 0 && el("p", { class: "q" }, t.unread(run.unread_pages.join(", "))),
      run.fields.length ? run.fields.map((item, at) => el("div", { class: `box${item === field ? " on" : ""}` },
        el("button", { type: "button", class: "fld", id: `field-${at}`, "data-field": item.name, "aria-pressed": String(item === field), onclick: () => { select(item.name); render(true); } },
          el("small", {}, fieldName(item.name)), el("b", {}, shownValue(item)), el("span", { class: isOpen(item) ? "q" : "" }, why(item))),
        item === field && [actions(item), historyOf(item)])) : el("p", {}, t.unnamed)),
    svg("svg", { class: "trail", "aria-hidden": "true" }, svg("defs", {}, nacre()), svg("g", { class: "paths" }), SNAIL()));
  app.replaceChildren(trace);

  const mark = [...sheet.querySelectorAll(".mark.on[data-first]")].at(-1);
  if (scroll) [pane.scrollTop, pane.scrollLeft] = scroll;
  if (mark && (moved || !scroll)) {
    const top = mark.offsetTop, right = mark.offsetLeft + mark.offsetWidth;
    if (!scroll || top < pane.scrollTop + 30 || top > pane.scrollTop + pane.clientHeight - 60) pane.scrollTop = Math.max(0, top - pane.clientHeight * 0.4);
    if (!scroll || right > pane.scrollLeft + pane.clientWidth - 40 || mark.offsetLeft < pane.scrollLeft) pane.scrollLeft = Math.max(0, right - pane.clientWidth + 90);
  }
  drawTrails(moved);
}

let frame = 0;
function drawTrails(moving) {
  const trace = app.querySelector(".trace");
  if (!trace) return;
  cancelAnimationFrame(frame);
  const paths = trace.querySelector(".paths"), snail = trace.querySelector(".snail"), field = selected();
  const origin = trace.getBoundingClientRect(), pane = trace.querySelector(".pane").getBoundingClientRect();
  const drawn = [];
  let main = null, rest = null;
  for (const label of trace.querySelectorAll(".fld")) {
    const here = label.getBoundingClientRect(), chosen = label.dataset.field === field?.name;
    if (narrow.matches && !chosen) continue;
    const x = here.left - origin.left - (narrow.matches ? -30 : 12);
    const y = narrow.matches ? pane.bottom - origin.top - 6 : here.top - origin.top + (chosen ? 40 : 34);
    if (chosen) rest = [x, y];
    const mark = [...trace.querySelectorAll(".mark[data-first]")].filter((item) => item.dataset.field === label.dataset.field).at(-1);
    if (!mark) continue;
    const box = mark.getBoundingClientRect(), middle = (box.top + box.bottom) / 2;
    if (middle < pane.top || middle > pane.bottom || box.right < pane.left) continue;
    const ex = Math.min(box.right + 8, pane.right - 10) - origin.left, ey = middle - origin.top, wide = x - ex;
    const d = narrow.matches ? `M${x} ${y}C${x} ${y - 90} ${ex + 90} ${ey + 70} ${ex} ${ey}`
      : `M${x} ${y}C${x - wide * 0.3} ${y - 34} ${x - wide * 0.36} ${ey + 46} ${x - wide * 0.6} ${ey + 10}S${ex + wide * 0.16} ${ey - 12} ${ex} ${ey}`;
    const stroke = (color, width, more = {}) => svg("path", { d, fill: "none", stroke: color, "stroke-width": width, "stroke-linecap": "round", ...more });
    if (chosen) {
      main = stroke("url(#nacre)", 10);
      drawn.push(stroke("#2f4b82", 13, { "stroke-opacity": 0.6 }), main, stroke("#fff", 2, { "stroke-dasharray": "26 14", transform: "translate(0 -2)" }));
    } else drawn.unshift(stroke("#2f4b82", 2.5, { "stroke-opacity": 0.45 }));
  }
  paths.replaceChildren(...drawn);
  const put = (x, y, back) => snail.setAttribute("transform", `translate(${x} ${y}) scale(${back ? -1 : 1} 1) translate(-37 -50)`);
  snail.style.display = main || (rest && !narrow.matches) ? "" : "none";
  if (!main) { if (rest) put(rest[0] - 48, rest[1] + 12, false); return; }
  const length = main.getTotalLength();
  const at = (share) => { const point = main.getPointAtLength(length * share); put(point.x + 34, point.y + 4, true); };
  if (!moving || still.matches) { at(1); return; }
  const start = performance.now();
  const walk = (now) => {
    const share = Math.min(1, Math.max(0, (now - start) / 900));
    at(1 - (1 - share) ** 3);
    if (share < 1) frame = requestAnimationFrame(walk);
  };
  at(0);
  frame = requestAnimationFrame(walk);
}

// ---------------------------------------------------------------- routes

function render(moved = false) {
  document.documentElement.lang = lang;
  const focus = document.activeElement?.id;
  if (state.run) { document.title = `${state.run.filename} · Snail`; renderTrace(moved); }
  else if (state.loaded) { document.title = "Snail"; renderHome(); }
  else app.replaceChildren(message() ?? "");
  const target = (state.editing && !focus?.startsWith("field") && document.querySelector("#value")) || (focus && document.getElementById(focus));
  if (target) target.focus({ preventScroll: true });
  else if (moved && state.run) app.querySelector(".box.on .fld")?.focus({ preventScroll: true });
}
async function route() {
  const id = location.hash.match(/^#\/document\/([\w-]+)$/)?.[1];
  try {
    if (!state.loaded || !id) await loadDocuments();
    if (id) {
      const run = await api(`runs/${id}`);
      if (location.hash !== `#/document/${id}`) return;
      state.run = run;
      state.page = 1;
      select((run.fields.find(isOpen) ?? run.fields[0])?.name);
      say(null);
    } else if (state.run) { state.run = null; say(null); }
  } catch (error) {
    state.run = null;
    say(error.status === 404 ? t.missing : error.message);
  }
  render(true);
}
addEventListener("hashchange", route);
addEventListener("resize", () => drawTrails(false));
addEventListener("scroll", () => { if (narrow.matches) drawTrails(false); }, { passive: true });
addEventListener("keydown", (event) => {
  if (!state.run) return;
  if (event.key === "Escape" && state.editing) { state.editing = false; state.error = null; render(); return; }
  if (event.target.matches?.("input")) return;
  if ((event.ctrlKey || event.metaKey) && event.key === "z") { event.preventDefault(); undo(); }
});
route();

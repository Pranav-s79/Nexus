// Shared UI helpers: element construction, API access, formatting, tables and status tags.
import { niceNumber, finite } from "./stats.js";

export function h(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs || {})) {
    if (value == null || value === false) continue;
    if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else if (key === "class") node.className = value;
    else if (key === "style" && typeof value === "object") Object.assign(node.style, value);
    else if (key in node && typeof value !== "string") node[key] = value;
    else node.setAttribute(key, value === true ? "" : value);
  }
  append(node, children);
  return node;
}

function append(node, children) {
  for (const child of children.flat(Infinity)) {
    if (child == null || child === false) continue;
    node.append(child instanceof Node ? child : document.createTextNode(String(child)));
  }
}

export function clear(node, ...children) {
  node.replaceChildren();
  append(node, children);
  return node;
}

export async function api(path, { method = "GET", body } = {}) {
  const options = { method, headers: {} };
  if (method !== "GET") {
    options.headers["X-Nexus"] = "1";
    options.headers["Content-Type"] = "application/json";
    options.body = JSON.stringify(body ?? {});
  }
  const response = await fetch(path, options);
  const data = await response.json().catch(() => ({ error: `HTTP ${response.status}` }));
  if (!response.ok) throw new Error(data.error || `HTTP ${response.status}`);
  return data;
}

// ------------------------------------------------------------ shared data

export const store = { fields: new Map(), controlled: [], records: null, status: null };

export async function loadFields() {
  if (store.fields.size) return store.fields;
  const data = await api("/api/fields");
  data.fields.forEach((f) => store.fields.set(f.name, f));
  store.controlled = data.controlled;
  store.matchedBandwidth = data.matched_bandwidth;
  store.rtlDefaults = data.rtl_defaults;
  return store.fields;
}

export async function loadRecords(force = false) {
  if (!store.records || force) store.records = (await api("/api/records")).map(flatten);
  return store.records;
}

// Flatten nested config/stalls/metrics into dotted keys so every quantity is a column.
export function flatten(record) {
  const row = { ...record };
  for (const [prefix, name] of [["stalls", "stall"], ["config", "config"], ["metrics", "metrics"]]) {
    for (const [key, value] of Object.entries(record[prefix] || {})) {
      if (value == null || typeof value !== "object") row[`${name}.${key}`] = value;
    }
  }
  return row;
}

export function field(name) {
  return store.fields.get(name) || { name, label: name, type: "number" };
}

export function axisLabel(name) {
  const f = field(name);
  return f.unit ? `${f.label} (${f.unit})` : f.label;
}

// ------------------------------------------------------------ formatting

export function fmt(value, digits) {
  if (value == null || value === "") return "—";
  if (typeof value === "number") return niceNumber(value, digits);
  if (typeof value === "boolean") return value ? "yes" : "no";
  return String(value);
}

// Parameters that differ from the RTL defaults (mode is shown separately), so variants stand out.
export function overrides(config) {
  const d = { ...store.rtlDefaults, queue_policy: "bypass", shift_units: 1 };  // + cycle-model defaults
  const out = Object.entries(config || {}).filter(([k, v]) => k !== "mode" && !(k in d && d[k] === v))
    .filter(([k]) => k !== "fixed_slices" || config.mode === 3);
  return out.length ? out.map(([k, v]) => `${k}=${v}`).join(" ") : "defaults";
}

export const short = (sha, n = 10) => (sha ? String(sha).slice(0, n) : "—");

const EVIDENCE = {
  simulated: ["SIM", "Simulated: cycle model or RTL simulation"],
  synthesized: ["SYN", "Post-synthesis estimate"],
  estimated: ["EST", "Post-route static analysis or a derived estimate; not a board measurement"],
  measured: ["MEAS", "Measured on hardware with a recorded clock"],
  demo: ["DEMO", "Demonstration data; never a measurement"],
};

export function evidenceTag(evidence) {
  const [label, title] = EVIDENCE[evidence] || ["?", "Unknown evidence class"];
  return h("span", { class: `ev ev-${evidence || "unknown"}`, title }, label);
}

export function statusTag(status, title) {
  const s = status == null ? "unknown" : String(status);
  const cls = { pass: "ok", passed: "ok", fail: "bad", failed: "bad", error: "bad", running: "run",
    queued: "idle", cancelled: "idle", interrupted: "warn", inconclusive: "warn" }[s] || "idle";
  return h("span", { class: `st st-${cls}`, title: title || s }, s);
}

export function timingTag(record) {
  if (record.timing == null) return statusTag("unknown", "No timing analysis");
  return statusTag(record.timing === "pass" ? "pass" : "fail",
    record.wns_ns != null ? `WNS ${record.wns_ns} ns, WHS ${record.whs_ns ?? "n/a"} ns` : undefined);
}

export function qualifiedTag(record) {
  if (record.qualified) return h("span", { class: "st st-ok", title: "Implementation evidence, correct, timing closed" }, "qualified");
  return h("span", { class: "st st-idle", title: (record.qualification || []).join("; ") }, "not qualified");
}

export const recordLink = (id, label) => h("a", { href: `#/record/${encodeURIComponent(id)}`, class: "mono" }, label || id);

export const fileUrl = (path) => `/api/file?path=${encodeURIComponent(path)}`;

export function fileLink(path, label) {
  return h("a", { href: fileUrl(path), target: "_blank", rel: "noopener", class: "mono", title: path },
    label || path.split(/[\\/]/).slice(-2).join("/"));
}

// ------------------------------------------------------------ layout pieces

export function pane(title, { actions, note, cls } = {}, ...body) {
  return h("section", { class: `pane ${cls || ""}` },
    title || actions ? h("header", { class: "pane-head" }, h("h2", {}, title), note ? h("span", { class: "muted" }, note) : null,
      h("div", { class: "pane-actions" }, actions)) : null,
    h("div", { class: "pane-body" }, body));
}

export function kv(pairs) {
  return h("dl", { class: "kv" }, pairs.filter(Boolean).map(([k, v, title]) => [h("dt", { title }, k), h("dd", {}, v instanceof Node || Array.isArray(v) ? v : fmt(v))]));
}

export function message(text, kind = "info") {
  return h("div", { class: `msg msg-${kind}` }, text);
}

export function button(label, onclick, { primary, disabled, title } = {}) {
  return h("button", { class: primary ? "btn primary" : "btn", onclick, disabled, title }, label);
}

export function selectBox(options, value, onchange, attrs = {}) {
  return h("select", { ...attrs, onchange: (e) => onchange(e.target.value) },
    options.map((o) => {
      const [v, label] = Array.isArray(o) ? o : [o, o];
      return h("option", { value: v, selected: String(v) === String(value) }, label);
    }));
}

export function labeled(label, control, hint) {
  return h("label", { class: "field" }, h("span", {}, label), control, hint ? h("small", { class: "muted" }, hint) : null);
}

let toastTimer;
export function toast(text, kind = "info") {
  const node = document.getElementById("toast");
  node.textContent = text;
  node.className = `toast show ${kind}`;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => (node.className = "toast"), kind === "error" ? 8000 : 3500);
}

export async function guard(promise, fallbackNode) {
  try {
    return await promise;
  } catch (error) {
    if (fallbackNode) clear(fallbackNode, message(error.message, "error"));
    else toast(error.message, "error");
    return null;
  }
}

// ------------------------------------------------------------ sortable table

/* columns: [{key, label, unit, align, render(row) -> node|string, value(row) -> sortable, title}] */
export function table(columns, rows, { onRow, empty = "No rows.", limit = 500, selected, rowClass } = {}) {
  let sortKey = null, direction = 1;
  const wrap = h("div", { class: "table-wrap" });
  const valueOf = (col, row) => (col.value ? col.value(row) : row[col.key]);

  function render() {
    let view = rows;
    if (sortKey) {
      const col = columns.find((c) => c.key === sortKey);
      view = [...rows].sort((a, b) => {
        const x = valueOf(col, a), y = valueOf(col, b);
        if (x == null && y == null) return 0;
        if (x == null) return 1;
        if (y == null) return -1;
        return (typeof x === "number" && typeof y === "number" ? x - y : String(x).localeCompare(String(y), undefined, { numeric: true })) * direction;
      });
    }
    const head = h("thead", {}, h("tr", {}, columns.map((col) => h("th", {
      class: `${col.align === "right" ? "num" : ""} ${sortKey === col.key ? "sorted" : ""}`, title: col.title || "",
      onclick: () => { direction = sortKey === col.key ? -direction : 1; sortKey = col.key; render(); },
    }, col.label, col.unit ? h("span", { class: "unit" }, ` ${col.unit}`) : null,
      sortKey === col.key ? (direction > 0 ? " ▲" : " ▼") : ""))));
    const body = h("tbody", {}, view.slice(0, limit).map((row) => h("tr", {
      class: `${onRow ? "clickable" : ""} ${selected && selected(row) ? "selected" : ""} ${rowClass ? rowClass(row) : ""}`,
      onclick: onRow ? () => onRow(row) : null,
    }, columns.map((col) => {
      const content = col.render ? col.render(row) : fmt(row[col.key]);
      return h("td", { class: col.align === "right" ? "num" : "" }, content);
    }))));
    clear(wrap, rows.length ? h("table", { class: "grid" }, head, body) : h("p", { class: "muted pad" }, empty),
      rows.length > limit ? h("p", { class: "muted pad" }, `Showing ${limit} of ${rows.length} rows.`) : null);
  }
  render();
  wrap.update = (next) => { rows = next; render(); };
  return wrap;
}

export const num = (key, label, unit, extra = {}) => ({ key, label, unit, align: "right", ...extra });

export function download(name, content, type) {
  const blob = content instanceof Blob ? content : new Blob([content], { type });
  const url = URL.createObjectURL(blob);
  const a = h("a", { href: url, download: name });
  document.body.append(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export function toCsv(rows, columns) {
  const cols = columns || [...new Set(rows.flatMap((r) => Object.keys(r)))];
  const cell = (v) => {
    if (v == null) return "";
    const s = typeof v === "object" ? JSON.stringify(v) : String(v);
    return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
  };
  return [cols.join(","), ...rows.map((r) => cols.map((c) => cell(r[c])).join(","))].join("\n");
}

export { finite };

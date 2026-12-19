// Reusable analysis chart: a declarative spec -> filtered, aggregated rows -> Observable Plot figure,
// with integrity warnings, statistics, the plotted data, zoom, point inspection and export.
import * as S from "./stats.js";
import { h, clear, field, axisLabel, download, toCsv, fmt, recordLink, selectBox, button, message, evidenceTag } from "./lib.js";

/* global Plot */

// Categorical slots in validated order (light surface). Status colors are never used for series.
export const SERIES = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"];
const OTHER = "#9a9fa6";
const SYMBOLS = ["circle", "square", "triangle", "diamond", "cross", "star", "wye", "times"];
const INK = { text: "#1b1f23", muted: "#5f6670", grid: "#e7e9ec", axis: "#c2c6cc" };

export const TYPES = [["scatter", "Scatter"], ["line", "Line"], ["bar", "Grouped bars"], ["stacked", "Stacked bars"],
  ["heatmap", "Heatmap"], ["histogram", "Histogram"], ["box", "Box plot"], ["pareto", "Pareto frontier"]];
const AGGREGATED = new Set(["bar", "stacked", "heatmap"]);
const RAW = new Set(["histogram", "box", "pareto"]);
const NUMERIC_X = new Set(["scatter", "pareto"]);

export const DEFAULT_SPEC = { dataset: "records", type: "scatter", x: null, y: [], group: null, agg: "mean",
  xScale: "linear", yScale: "linear", filters: [], baseline: "", regression: false, onlyQualified: true,
  dx: null, dy: null, xDomain: null, yDomain: null, title: "" };

// ------------------------------------------------------------ data pipeline (DOM-free)

export function fieldsIn(rows) {
  const numeric = new Set(), category = new Set();
  const counts = new Map();
  for (const row of rows.slice(0, 2000)) {
    for (const [key, value] of Object.entries(row)) {
      if (["id", "unknown", "qualification", "ids", "artifacts", "notes", "command", "width_histogram"].includes(key)) continue;
      if (S.finite(value)) numeric.add(key);
      else if (typeof value === "string" || typeof value === "boolean") {
        if (!counts.has(key)) counts.set(key, new Set());
        counts.get(key).add(value);
      }
    }
  }
  for (const [key, values] of counts) if (values.size <= 80 && !/sha256|_at$|path|reason|description/.test(key)) category.add(key);
  for (const key of numeric) if (key.startsWith("config.")) category.add(key); // parameters double as categories
  const order = (a, b) => (field(a).label || a).localeCompare(field(b).label || b);
  return { numeric: [...numeric].sort(order), category: [...category].sort(order) };
}

export function applyFilters(rows, filters) {
  const byField = new Map();
  for (const [key, value] of filters || []) {
    if (!byField.has(key)) byField.set(key, new Set());
    byField.get(key).add(String(value));
  }
  return rows.filter((row) => [...byField].every(([key, values]) => values.has(String(row[key]))));
}

// Long format: one row per (record, y field). Series = y field when several, else the group value.
export function longRows(rows, spec) {
  const ys = spec.y.length ? spec.y : [];
  const out = [];
  for (const row of rows) {
    for (const y of ys) {
      out.push({ ...row, __x: spec.x ? row[spec.x] : null, __y: row[y],
        __series: ys.length > 1 ? field(y).label : (spec.group ? String(row[spec.group] ?? "—") : "all") });
    }
  }
  return out;
}

export function prepare(allRows, spec) {
  const filtered = applyFilters(allRows, spec.filters);
  const warnings = S.integrityWarnings(filtered, spec.y.map(field), spec.x);
  let rows = longRows(filtered, spec).filter((r) => S.finite(r.__y));
  if (spec.type === "pareto" && spec.onlyQualified !== false) {
    const qualified = rows.filter((r) => r.qualified);
    if (!qualified.length && rows.length) warnings.push("No configuration qualifies (correct, timing closed, implementation evidence). The frontier below is exploratory.");
  }
  if ((spec.xScale === "log" && rows.some((r) => S.finite(r.__x) && r.__x <= 0)) ||
      (spec.yScale === "log" && rows.some((r) => r.__y <= 0))) {
    warnings.push("Non-positive values are hidden on a log scale.");
    rows = rows.filter((r) => (spec.xScale !== "log" || !S.finite(r.__x) || r.__x > 0) && (spec.yScale !== "log" || r.__y > 0));
  }
  const aggregate = AGGREGATED.has(spec.type) || (!RAW.has(spec.type) && spec.agg !== "none");
  let plotted;
  if (aggregate && !RAW.has(spec.type)) {
    const method = spec.agg === "none" ? "mean" : spec.agg;
    plotted = S.aggregate(rows, ["__x", "__series"], "__y", method).map((r) => ({
      ...r, x: r.__x, series: r.__series, y: r.value,
      lo: r.ci95 ? r.ci95[0] : null, hi: r.ci95 ? r.ci95[1] : null }));
    if (spec.baseline) plotted = S.relativeTo(plotted.map((r) => ({ ...r, value: r.y })), "x", "series", spec.baseline)
      .map((r) => ({ ...r, y: r.value, lo: r.ci95 ? r.ci95[0] : null, hi: r.ci95 ? r.ci95[1] : null }));
  } else {
    plotted = rows.map((r) => ({ x: r.__x, y: r.__y, series: r.__series, ids: [r.id], n: 1, id: r.id,
      evidence: r.evidence, qualified: r.qualified, seed: r.seed }));
  }
  plotted = plotted.filter((r) => S.finite(r.y) || spec.type === "histogram");
  const summaries = [...new Set(rows.map((r) => r.__series))].map((series) => {
    const members = rows.filter((r) => r.__series === series);
    return { series, ...S.summarize(members.map((r) => r.__y), members.map((r) => r.seed ?? null)) };
  });
  return { filtered, rows, plotted, warnings, summaries, aggregated: aggregate && !RAW.has(spec.type) };
}

// ------------------------------------------------------------ rendering

function colorScale(domain) {
  return { domain, range: domain.map((_, i) => SERIES[i] ?? OTHER) };
}

function yLabel(spec) {
  const base = spec.y.length > 1 ? `${spec.y.map((y) => field(y).label).join(", ")}${field(spec.y[0]).unit ? ` (${field(spec.y[0]).unit})` : ""}`
    : spec.y.length ? axisLabel(spec.y[0]) : "";
  if (spec.baseline && AGGREGATED.has(spec.type) || (spec.baseline && spec.agg !== "none" && !RAW.has(spec.type)))
    return `${base} relative to ${spec.baseline} (×)`;
  if (spec.agg && spec.agg !== "none" && !RAW.has(spec.type)) return `${spec.agg} ${base}`;
  return base;
}

function buildPlot(prep, spec, seriesDomain, width) {
  const color = colorScale(seriesDomain);
  const symbol = { domain: seriesDomain, range: seriesDomain.map((_, i) => SYMBOLS[i % SYMBOLS.length]) };
  const data = prep.plotted;
  const xLabel = spec.x ? axisLabel(spec.x) : "";
  const common = { width, height: Math.max(260, Math.min(460, width * 0.5)), marginLeft: 64, marginBottom: 46,
    style: { fontSize: "11px", fontFamily: "system-ui, 'Segoe UI', sans-serif", color: INK.text }, color, symbol };
  const tipChannels = { Series: "series", n: "n", Record: (d) => (d.ids?.length === 1 ? d.ids[0] : `${d.ids?.length ?? 0} records`) };
  const errorBars = data.some((d) => S.finite(d.lo));
  const xQuant = { label: xLabel, type: spec.xScale, grid: true, domain: spec.xDomain || undefined, nice: !spec.xDomain };
  const yQuant = { label: yLabel(spec), type: spec.yScale, grid: true, domain: spec.yDomain || undefined, nice: !spec.yDomain,
    zero: !spec.yDomain && spec.yScale === "linear" && ["bar", "stacked", "histogram"].includes(spec.type) };

  switch (spec.type) {
    case "scatter":
    case "pareto": {
      const dx = spec.dx || field(spec.x).better || "min", dy = spec.dy || field(spec.y[0]).better || "max";
      const eligible = spec.type === "pareto" && spec.onlyQualified !== false && data.some((d) => d.qualified)
        ? data.filter((d) => d.qualified) : data;
      const front = spec.type === "pareto" ? S.paretoFront(eligible, "x", "y", dx, dy).sort((a, b) => a.x - b.x) : [];
      prep.front = front;
      const marks = [
        spec.type === "pareto" ? Plot.line(front, { x: "x", y: "y", stroke: INK.text, strokeDasharray: "4 3", strokeWidth: 1.25,
          curve: dx === "min" ? "step-after" : "step-before" }) : null,
        spec.regression ? Plot.linearRegressionY(data, { x: "x", y: "y", stroke: "series", ci: 0.95, strokeWidth: 1.5 }) : null,
        Plot.dot(data, { x: "x", y: "y", stroke: "series", symbol: "series", r: 4, strokeWidth: 1.5,
          fill: spec.type === "pareto" ? (d) => (d.qualified ? d.series : "white") : "series", fillOpacity: spec.type === "pareto" ? 1 : 0.25,
          tip: true, channels: tipChannels }),
        spec.type === "pareto" ? Plot.dot(front, { x: "x", y: "y", r: 8, stroke: INK.text, strokeWidth: 1 }) : null,
      ];
      return Plot.plot({ ...common, x: xQuant, y: yQuant, marks });
    }
    case "line": {
      const numericX = data.every((d) => S.finite(d.x));
      const sorted = [...data].sort((a, b) => (numericX ? a.x - b.x : String(a.x).localeCompare(String(b.x), undefined, { numeric: true })));
      return Plot.plot({ ...common, x: numericX ? xQuant : { label: xLabel, type: "point", padding: 0.3 }, y: yQuant, marks: [
        errorBars ? Plot.ruleX(sorted, { x: "x", y1: "lo", y2: "hi", stroke: "series", strokeOpacity: 0.6 }) : null,
        spec.regression && numericX ? Plot.linearRegressionY(sorted, { x: "x", y: "y", stroke: "series", ci: 0.95 }) : null,
        Plot.line(sorted, { x: "x", y: "y", stroke: "series", strokeWidth: 2, z: "series" }),
        Plot.dot(sorted, { x: "x", y: "y", fill: "series", symbol: "series", r: 3.5, tip: true, channels: tipChannels }),
      ] });
    }
    case "bar": {
      const many = seriesDomain.length > 1;
      return Plot.plot({ ...common, marginBottom: 64,
        fx: { label: xLabel, tickRotate: data.length > 16 ? -30 : 0, padding: 0.12 },
        x: { axis: many ? null : "bottom", label: null, padding: 0.08 }, y: yQuant,
        marks: [
          Plot.barY(data, { fx: "x", x: "series", y: "y", fill: "series", tip: true, channels: tipChannels, insetLeft: 1, insetRight: 1 }),
          errorBars ? Plot.ruleX(data, { fx: "x", x: "series", y1: "lo", y2: "hi", stroke: INK.text }) : null,
          Plot.ruleY([spec.baseline ? 1 : 0], { stroke: INK.axis }),
        ] });
    }
    case "stacked":
      return Plot.plot({ ...common, marginBottom: 64, x: { label: xLabel, tickRotate: data.length > 16 ? -30 : 0, padding: 0.15 }, y: yQuant,
        marks: [Plot.barY(data, { x: "x", y: "y", fill: "series", tip: true, channels: tipChannels, insetTop: 1 }),
          Plot.ruleY([0], { stroke: INK.axis })] });
    case "heatmap": {
      const values = data.map((d) => d.y).filter(S.finite);
      return Plot.plot({ ...common, marginLeft: 120, color: { type: "linear", range: ["#e8f1fc", "#0f4a96"], legend: false,
        domain: [Math.min(...values), Math.max(...values)] }, x: { label: xLabel, tickRotate: -30 },
        y: { label: spec.y.length > 1 ? "Field" : (spec.group ? field(spec.group).label : "") },
        marks: [Plot.cell(data, { x: "x", y: "series", fill: "y", inset: 1, tip: true, channels: tipChannels }),
          Plot.text(data, { x: "x", y: "series", text: (d) => fmt(d.y), fill: (d) => (d.y > (Math.min(...values) + Math.max(...values)) / 2 ? "white" : INK.text) })] });
    }
    case "histogram":
      return Plot.plot({ ...common, x: { label: yLabel({ ...spec, agg: "none" }), type: spec.yScale === "log" ? "log" : "linear" },
        y: { label: "Records", grid: true, zero: true },
        marks: [Plot.rectY(data, Plot.binX({ y: "count" }, { x: "y", fill: "series", insetLeft: 0.5, insetRight: 0.5, tip: true })),
          Plot.ruleY([0], { stroke: INK.axis })] });
    case "box": {
      const grouped = spec.x && spec.x !== spec.group;
      return Plot.plot({ ...common, marginBottom: 64, fx: grouped ? { label: xLabel } : undefined,
        x: { label: grouped ? null : (spec.group ? field(spec.group).label : ""), axis: grouped && seriesDomain.length > 1 ? null : "bottom" },
        y: { ...yQuant, label: yLabel({ ...spec, agg: "none" }) },
        marks: [Plot.boxY(data, { fx: grouped ? "x" : undefined, x: "series", y: "y", fill: "series", fillOpacity: 0.35, stroke: INK.text })] });
    }
  }
  throw new Error(`unknown chart type ${spec.type}`);
}

// Single SVG for screen and export: title, plot, legend and provenance footnote.
function compose(plot, spec, seriesDomain, footnote, plotted) {
  const ns = "http://www.w3.org/2000/svg";
  const width = Number(plot.getAttribute("width"));
  const plotHeight = Number(plot.getAttribute("height"));
  const shown = new Set(plotted.map((d) => d.series));
  const legendItems = spec.type === "heatmap" || shown.size < 2 ? [] : seriesDomain.filter((s) => shown.has(s));
  const perRow = Math.max(1, Math.floor((width - 64) / 150));
  const legendHeight = legendItems.length ? Math.ceil(legendItems.length / perRow) * 18 + 6 : 0;
  const titleHeight = spec.title ? 24 : 0;
  const height = titleHeight + legendHeight + plotHeight + 20;
  const svg = document.createElementNS(ns, "svg");
  for (const [k, v] of Object.entries({ xmlns: ns, width, height, viewBox: `0 0 ${width} ${height}`,
    "font-family": "system-ui, 'Segoe UI', Helvetica, Arial, sans-serif", "font-size": 11 })) svg.setAttribute(k, v);
  const el = (tag, attrs, text) => {
    const n = document.createElementNS(ns, tag);
    for (const [k, v] of Object.entries(attrs)) n.setAttribute(k, v);
    if (text != null) n.textContent = text;
    svg.append(n);
    return n;
  };
  el("rect", { width, height, fill: "white" });
  if (spec.title) el("text", { x: 4, y: 16, "font-size": 13, "font-weight": 600, fill: INK.text }, spec.title);
  legendItems.forEach((name, i) => {
    const x = 64 + (i % perRow) * 150, y = titleHeight + 4 + Math.floor(i / perRow) * 18;
    const slot = seriesDomain.indexOf(name);  // colour and symbol follow the entity, not the legend position
    const fill = SERIES[slot] ?? OTHER;
    if (spec.type === "scatter" || spec.type === "pareto" || spec.type === "line") {
      const sym = document.createElementNS(ns, "path");
      sym.setAttribute("d", d3.symbol(d3[`symbol${SYMBOLS[slot % SYMBOLS.length][0].toUpperCase()}${SYMBOLS[slot % SYMBOLS.length].slice(1)}`] || d3.symbolCircle, 64)());
      sym.setAttribute("transform", `translate(${x + 5},${y + 6})`);
      sym.setAttribute("fill", fill);
      sym.setAttribute("stroke", fill);
      svg.append(sym);
    } else el("rect", { x, y: y + 1, width: 10, height: 10, fill });
    el("text", { x: x + 15, y: y + 10, fill: INK.text }, name.length > 22 ? `${name.slice(0, 21)}…` : name);
  });
  const group = document.createElementNS(ns, "g");
  group.setAttribute("transform", `translate(0,${titleHeight + legendHeight})`);
  group.append(plot);
  svg.append(group);
  el("text", { x: 4, y: height - 5, fill: INK.muted, "font-size": 10 }, footnote);
  return svg;
}

// ------------------------------------------------------------ the panel

/* datasets: { name: { label, load: () => Promise<rows> } } */
export function chartPanel({ datasets, spec: initial, onSpec, height }) {
  const spec = { ...DEFAULT_SPEC, ...initial, filters: [...(initial?.filters || [])], y: [...(initial?.y || [])] };
  const cache = new Map();
  const root = h("div", { class: "chart-panel" });
  const toolbar = h("div", { class: "chart-toolbar" });
  const filterBar = h("div", { class: "chart-filters" });
  const notes = h("div", { class: "chart-notes" });
  const figure = h("div", { class: "chart-figure", style: height ? { minHeight: `${height}px` } : null });
  const inspector = h("div", { class: "chart-inspector muted" }, "Hover a mark for values; click it to inspect the records behind it.");
  const tabs = h("div", { class: "chart-tabs" });
  const detail = h("div", { class: "chart-detail" });
  root.append(toolbar, filterBar, notes, figure, inspector, tabs, detail);
  let rows = [], prep = null, svg = null, tab = "summary";

  async function data() {
    if (!cache.has(spec.dataset)) cache.set(spec.dataset, await datasets[spec.dataset].load());
    return cache.get(spec.dataset);
  }

  function set(changes) {
    Object.assign(spec, changes);
    if ("x" in changes || "y" in changes || "type" in changes || "xScale" in changes || "yScale" in changes || "filters" in changes) {
      spec.xDomain = null; spec.yDomain = null;
    }
    onSpec?.({ ...spec });
    draw();
  }

  function controls(fields) {
    const numericOrCat = [...fields.numeric, ...fields.category.filter((c) => !fields.numeric.includes(c))];
    const xOptions = NUMERIC_X.has(spec.type) ? fields.numeric : numericOrCat;
    const opt = (list) => [["", "—"], ...list.map((f) => [f, field(f).label + (field(f).unit ? ` (${field(f).unit})` : "")])];
    const ySelect = multiSelect(fields.numeric, spec.y, (y) => set({ y }), spec.type === "pareto" || spec.type === "scatter" ? 1 : 6);
    const groupValues = spec.group ? [...new Set(rows.map((r) => String(r[spec.group] ?? "—")))].sort() : [];
    clear(toolbar,
      Object.keys(datasets).length > 1 ? ctl("Dataset", selectBox(Object.entries(datasets).map(([k, d]) => [k, d.label]), spec.dataset,
        (dataset) => set({ dataset, x: null, y: [], group: null, filters: [] }))) : null,
      ctl("Chart", selectBox(TYPES, spec.type, (type) => set({ type }))),
      spec.type !== "histogram" ? ctl("X", selectBox(opt(xOptions), spec.x || "", (x) => set({ x: x || null }))) : null,
      ctl(spec.type === "histogram" ? "Value" : "Y", ySelect),
      spec.y.length <= 1 ? ctl("Group / color", selectBox(opt(fields.category), spec.group || "", (group) => set({ group: group || null, baseline: "" }))) : null,
      !RAW.has(spec.type) && spec.type !== "scatter" ? ctl("Aggregate", selectBox(
        (AGGREGATED.has(spec.type) ? [] : [["none", "none"]]).concat(["mean", "median", "min", "max", "sum", "count"].map((a) => [a, a])),
        spec.agg, (agg) => set({ agg }))) : null,
      (AGGREGATED.has(spec.type) || spec.type === "line") && groupValues.length > 1 ? ctl("Relative to", selectBox(
        [["", "absolute"], ...groupValues.map((g) => [g, g])], spec.baseline, (baseline) => set({ baseline }))) : null,
      ["scatter", "line", "pareto"].includes(spec.type) ? ctl("X scale", selectBox(["linear", "log"], spec.xScale, (xScale) => set({ xScale }))) : null,
      spec.type !== "heatmap" ? ctl("Y scale", selectBox(["linear", "log"], spec.yScale, (yScale) => set({ yScale }))) : null,
      spec.type === "pareto" ? ctl("X goal", selectBox([["min", "minimize"], ["max", "maximize"]], spec.dx || field(spec.x).better || "min", (dx) => set({ dx }))) : null,
      spec.type === "pareto" ? ctl("Y goal", selectBox([["max", "maximize"], ["min", "minimize"]], spec.dy || field(spec.y[0]).better || "max", (dy) => set({ dy }))) : null,
      spec.type === "pareto" ? check("Qualified only", spec.onlyQualified !== false, (onlyQualified) => set({ onlyQualified }),
        "Frontier over correct, timing-closed implementation results only") : null,
      ["scatter", "line"].includes(spec.type) ? check("Regression", spec.regression, (regression) => set({ regression }),
        "Least-squares fit with 95% band; assumes independent observations") : null,
      spec.xDomain || spec.yDomain ? button("Reset zoom", () => set({ xDomain: null, yDomain: null })) : null,
    );
    const addField = selectBox([["", "+ filter…"], ...fields.category.map((f) => [f, field(f).label])], "", (key) => {
      if (!key) return;
      const values = [...new Set(rows.map((r) => r[key]).filter((v) => v != null).map(String))].sort((a, b) => a.localeCompare(b, undefined, { numeric: true }));
      clear(addSlot, selectBox([["", `${field(key).label} =`], ...values.map((v) => [v, v])], "", (value) => {
        if (value) set({ filters: [...spec.filters, [key, value]] });
      }));
    });
    const addSlot = h("span", {});
    clear(filterBar, h("span", { class: "muted" }, "Filters"),
      spec.filters.map(([key, value], i) => h("span", { class: "chip" }, `${field(key).label} = ${value}`,
        h("button", { title: "Remove filter", onclick: () => set({ filters: spec.filters.filter((_, j) => j !== i) }) }, "×"))),
      addField, addSlot, h("span", { class: "muted right" }, `${rows.length} rows in dataset`));
  }

  async function draw() {
    clear(figure, h("p", { class: "muted pad" }, "Loading…"));
    try {
      rows = await data();
    } catch (error) {
      clear(figure, message(error.message, "error"));
      return;
    }
    const fields = fieldsIn(rows);
    controls(fields);
    if (!spec.y.length || (spec.type !== "histogram" && !spec.x && spec.type !== "box")) {
      clear(notes); clear(figure, h("p", { class: "muted pad" }, "Choose X and Y fields to plot."));
      clear(detail); clear(tabs); svg = null;
      return;
    }
    if (NUMERIC_X.has(spec.type) && !fields.numeric.includes(spec.x)) {
      clear(figure, message("This chart needs a numeric X field.", "warn"));
      return;
    }
    if (spec.y.length > 1 && new Set(spec.y.map((y) => field(y).unit)).size > 1) {
      clear(notes); clear(figure, message("These fields have different units and cannot share one axis. Plot them separately.", "warn"));
      return;
    }
    prep = prepare(rows, spec);
    const seriesDomain = spec.y.length > 1 ? spec.y.map((y) => field(y).label)
      : spec.group ? [...new Set(rows.map((r) => String(r[spec.group] ?? "—")))]  // whole dataset: colour follows the entity across filters
          .sort((a, b) => (a === "—") - (b === "—") || a.localeCompare(b, undefined, { numeric: true }))
        : ["all"];
    const shownSeries = new Set(prep.plotted.map((d) => d.series)).size;
    if (seriesDomain.length > SERIES.length) prep.warnings.push(`${seriesDomain.length} series; only the first ${SERIES.length} have distinct colors. Filter or regroup.`);
    if (["scatter", "pareto"].includes(spec.type) && shownSeries > 3) prep.warnings.push("More than three series on a scatter: identity is carried by symbol shape as well as color.");
    clear(notes, prep.warnings.map((w) => message(w, "warn")));
    if (!prep.plotted.length) {
      clear(figure, h("p", { class: "muted pad" }, "No plottable values after filtering. Missing values are unknown, not zero."));
      clear(detail); svg = null;
      return;
    }
    const width = Math.max(420, (figure.clientWidth || 824) - 24);
    let plot;
    try {
      plot = buildPlot(prep, spec, seriesDomain, width);
    } catch (error) {
      clear(figure, message(`Cannot draw this combination: ${error.message}`, "error"));
      return;
    }
    const evidence = [...new Set(prep.filtered.map((r) => r.evidence).filter(Boolean))].join(", ") || "unknown";
    svg = compose(plot, spec, seriesDomain,
      `n = ${prep.rows.length} values from ${new Set(prep.rows.map((r) => r.id)).size} records · evidence: ${evidence} · NEXUS ${new Date().toISOString().slice(0, 10)}`, prep.plotted);
    clear(figure, svg);
    plot.addEventListener("input", () => inspect(plot.value));
    plot.addEventListener("click", () => inspect(plot.value, true));
    if (["scatter", "line", "pareto"].includes(spec.type)) enableZoom(plot);
    renderTabs();
  }

  function inspect(datum, pinned) {
    if (!datum) return;
    const ids = datum.ids || (datum.id ? [datum.id] : []);
    clear(inspector, h("strong", {}, String(datum.series ?? "")), " ",
      spec.x ? `${field(spec.x).label} = ${fmt(datum.x)} · ` : "", `${spec.y.length ? field(spec.y[0]).label : "value"} = ${fmt(datum.y)}`,
      S.finite(datum.lo) ? ` (95% CI ${fmt(datum.lo)} – ${fmt(datum.hi)})` : "", datum.n > 1 ? ` · n = ${datum.n}` : "",
      ids.length ? [" · ", ids.slice(0, pinned ? 50 : 4).map((id, i) => [i ? ", " : "", recordLink(id)]), ids.length > 4 && !pinned ? ` +${ids.length - 4}` : ""] : "");
    inspector.classList.toggle("pinned", !!pinned);
  }

  // Shift-drag zooms quantitative axes; double-click or "Reset zoom" restores them.
  let zoomPlot = null, zoomStart = null;
  const band = h("div", { class: "zoom-band" });
  const local = (event) => {
    const box = zoomPlot.getBoundingClientRect();
    return [event.clientX - box.left, event.clientY - box.top];
  };
  window.addEventListener("pointermove", (event) => {
    if (!zoomStart || !zoomPlot?.isConnected) return;
    const [x, y] = local(event);
    const box = zoomPlot.getBoundingClientRect(), outer = figure.getBoundingClientRect();
    Object.assign(band.style, { display: "block", left: `${Math.min(x, zoomStart[0]) + box.left - outer.left}px`,
      top: `${Math.min(y, zoomStart[1]) + box.top - outer.top}px`, width: `${Math.abs(x - zoomStart[0])}px`,
      height: `${Math.abs(y - zoomStart[1])}px` });
  });
  window.addEventListener("pointerup", (event) => {
    if (!zoomStart || !zoomPlot?.isConnected) return;
    const [x, y] = local(event), [x0, y0] = zoomStart;
    zoomStart = null;
    band.style.display = "none";
    if (Math.abs(x - x0) < 6 || Math.abs(y - y0) < 6) return;
    const sx = zoomPlot.scale("x"), sy = zoomPlot.scale("y");
    if (!sx?.invert || !sy?.invert) return;
    spec.xDomain = [sx.invert(x0), sx.invert(x)].sort((a, b) => a - b);
    spec.yDomain = [sy.invert(y0), sy.invert(y)].sort((a, b) => a - b);
    onSpec?.({ ...spec });
    draw();
  });

  function enableZoom(plot) {
    zoomPlot = plot;
    figure.style.position = "relative";
    figure.append(band);
    plot.addEventListener("pointerdown", (event) => {
      if (event.button === 0 && event.shiftKey) { zoomStart = local(event); event.preventDefault(); }
    });
    plot.addEventListener("dblclick", () => { if (spec.xDomain) set({ xDomain: null, yDomain: null }); });
  }

  function renderTabs() {
    const items = [["summary", "Statistics"], ["data", `Plotted data (${prep.plotted.length})`], ["spec", "Spec"]];
    if (prep.front) items.splice(1, 0, ["front", `Pareto set (${prep.front.length})`]);
    clear(tabs, items.map(([key, label]) => h("button", { class: `tab ${tab === key ? "active" : ""}`, onclick: () => { tab = key; renderTabs(); } }, label)),
      h("span", { class: "right" }, button("SVG", exportSvg, { title: "Publication SVG" }), button("PNG", exportPng, { title: "3× PNG" }),
        button("CSV", () => download(`${slug()}.csv`, toCsv(exportRows()), "text/csv")),
        button("JSON", () => download(`${slug()}.json`, JSON.stringify({ spec, generated_at: new Date().toISOString(), warnings: prep.warnings, rows: exportRows() }, null, 2), "application/json")),
        button("Copy link", copyLink, { title: "Link that reopens this exact chart" })));
    if (tab === "summary") {
      const fits = ["scatter", "line"].includes(spec.type) && spec.regression
        ? prep.summaries.map((s) => ({ series: s.series, ...(S.linearFit(prep.rows.filter((r) => r.__series === s.series).map((r) => [r.__x, r.__y])) || {}) })) : [];
      clear(detail, statsTable(prep.summaries),
        h("p", { class: "muted small" }, "95% CI uses Student t over independent repeats. Rows that share a seed are deterministic re-runs and are not counted as independent; no interval is shown for them."),
        fits.length ? statsTableFit(fits) : null);
    } else if (tab === "data") {
      clear(detail, dataTable(prep.plotted));
    } else if (tab === "front") {
      clear(detail, dataTable(prep.front));
    } else {
      clear(detail, h("pre", { class: "code" }, JSON.stringify(spec, null, 2)));
    }
  }

  function exportRows() {
    return prep.plotted.map((r) => ({ series: r.series, x: r.x, y: r.y, n: r.n, ci95_low: r.lo ?? null, ci95_high: r.hi ?? null,
      sd: r.sd ?? null, records: (r.ids || []).join(" ") }));
  }

  const slug = () => (spec.title || `${spec.type}-${spec.y.join("+")}-vs-${spec.x || ""}`).replace(/[^A-Za-z0-9._-]+/g, "_").slice(0, 80);

  function exportSvg() {
    const clone = svg.cloneNode(true);
    clone.querySelectorAll("[aria-label=tip]").forEach((n) => n.remove());
    download(`${slug()}.svg`, new XMLSerializer().serializeToString(clone), "image/svg+xml");
  }

  function exportPng() {
    const clone = svg.cloneNode(true);
    clone.querySelectorAll("[aria-label=tip]").forEach((n) => n.remove());
    const scale = 3, width = Number(clone.getAttribute("width")), height = Number(clone.getAttribute("height"));
    const image = new Image();
    image.onload = () => {
      const canvas = h("canvas", { width: width * scale, height: height * scale });
      const ctx = canvas.getContext("2d");
      ctx.scale(scale, scale);
      ctx.drawImage(image, 0, 0);
      canvas.toBlob((blob) => download(`${slug()}.png`, blob));
    };
    image.src = `data:image/svg+xml;charset=utf-8,${encodeURIComponent(new XMLSerializer().serializeToString(clone))}`;
  }

  function copyLink() {
    const base = location.hash.split("?")[0] || "#/analysis";
    const link = `${location.origin}/${base}?chart=${encodeURIComponent(JSON.stringify(spec))}`;
    navigator.clipboard?.writeText(link);
    history.replaceState(null, "", `${base}?chart=${encodeURIComponent(JSON.stringify(spec))}`);
  }

  root.redraw = draw;
  root.spec = spec;
  draw();
  return root;
}

function ctl(label, control) {
  return h("label", { class: "ctl" }, h("span", {}, label), control);
}

function check(label, value, onchange, title) {
  return h("label", { class: "ctl check", title }, h("input", { type: "checkbox", checked: !!value, onchange: (e) => onchange(e.target.checked) }), label);
}

function multiSelect(options, selected, onchange, max) {
  const summary = selected.length ? selected.map((s) => field(s).label).join(", ") : "—";
  const details = h("details", { class: "multi" }, h("summary", { title: summary }, summary));
  const search = h("input", { type: "search", placeholder: "Search fields", oninput: () => list.update() });
  const list = h("div", { class: "multi-list" });
  list.update = () => {
    const q = search.value.toLowerCase();
    clear(list, options.filter((o) => !q || o.toLowerCase().includes(q) || field(o).label.toLowerCase().includes(q)).map((o) =>
      h("label", { title: field(o).desc || o }, h("input", { type: max === 1 ? "radio" : "checkbox", name: "y", checked: selected.includes(o),
        onchange: (e) => {
          const next = max === 1 ? [o] : e.target.checked ? [...selected, o].slice(-max) : selected.filter((s) => s !== o);
          details.open = false;
          onchange(next);
        } }), field(o).label, field(o).unit ? h("span", { class: "unit" }, ` ${field(o).unit}`) : "")));
  };
  list.update();
  details.append(h("div", { class: "multi-pop" }, search, list));
  return details;
}

function statsTable(summaries) {
  const t = h("table", { class: "grid compact" }, h("thead", {}, h("tr", {}, ["Series", "n", "indep.", "mean", "sd", "min", "median", "max", "95% CI"].map((c, i) => h("th", { class: i ? "num" : "" }, c)))),
    h("tbody", {}, summaries.map((s) => h("tr", {}, h("td", {}, s.series), [s.n, s.independent, s.mean, s.sd, s.min, s.median, s.max].map((v) => h("td", { class: "num" }, fmt(v))),
      h("td", { class: "num" }, s.ci95 ? `${fmt(s.ci95[0])} – ${fmt(s.ci95[1])}` : "—")))));
  return h("div", { class: "table-wrap" }, t);
}

function statsTableFit(fits) {
  return h("div", { class: "table-wrap" }, h("table", { class: "grid compact" },
    h("thead", {}, h("tr", {}, ["Series", "n", "slope", "intercept", "R²"].map((c, i) => h("th", { class: i ? "num" : "" }, c)))),
    h("tbody", {}, fits.map((f) => h("tr", {}, h("td", {}, f.series), [f.n, f.slope, f.intercept, f.r2].map((v) => h("td", { class: "num" }, fmt(v))))))));
}

function dataTable(rows) {
  return h("div", { class: "table-wrap tall" }, h("table", { class: "grid compact" },
    h("thead", {}, h("tr", {}, ["Series", "X", "Y", "n", "95% CI", "Records"].map((c, i) => h("th", { class: i && i < 5 ? "num" : "" }, c)))),
    h("tbody", {}, rows.slice(0, 1000).map((r) => h("tr", {}, h("td", {}, r.series), h("td", { class: "num" }, fmt(r.x)), h("td", { class: "num" }, fmt(r.y)),
      h("td", { class: "num" }, fmt(r.n)), h("td", { class: "num" }, S.finite(r.lo) ? `${fmt(r.lo)} – ${fmt(r.hi)}` : "—"),
      h("td", {}, (r.ids || []).slice(0, 6).map((id, i) => [i ? " " : "", recordLink(id, id.slice(0, 22))]), (r.ids || []).length > 6 ? ` +${r.ids.length - 6}` : ""))))));
}

export { evidenceTag };

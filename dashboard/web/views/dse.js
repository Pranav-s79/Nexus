import { h, clear, api, pane, table, num, fmt, field, recordLink, evidenceTag, selectBox, labeled, message, loadRecords, loadFields, store, overrides } from "../lib.js";
import { chartPanel } from "../chart.js";
import { DATASETS } from "./performance.js";

const FRONTIERS = {
  "IPC vs LUTs": { dataset: "perf_area", type: "pareto", x: "lut", y: ["ipc"], group: "mode", dx: "min", dy: "max", onlyQualified: true, filters: [["workload", "mixed"]],
    title: "Pareto frontier: model IPC against post-route LUTs" },
  "Estimated MOPS vs LUTs": { dataset: "perf_area", type: "pareto", x: "lut", y: ["est_mops"], group: "mode", dx: "min", dy: "max", onlyQualified: true, filters: [["workload", "mixed"]],
    title: "Pareto frontier: estimated throughput (IPC × Fmax estimate) against LUTs" },
};

export async function render(view) {
  await loadFields();
  const records = await loadRecords();
  const frontier = h("div");
  const mount = (key) => frontier.replaceChildren(chartPanel({ datasets: DATASETS, spec: FRONTIERS[key] }));
  view.append(
    h("div", { class: "page-head" }, h("div", {}, h("h1", {}, "Design-space exploration"),
      h("p", {}, "The frontier counts only qualified points (implementation evidence, correct results, timing closed); untick ",
        "“Qualified only” to see the exploratory frontier. Sensitivity and ablation compare records against one baseline inside a single comparison group."))),
    pane("Pareto frontier", { actions: labeled("Objective", selectBox(Object.keys(FRONTIERS), "", mount)) }, frontier),
    ablation(records));
  mount(Object.keys(FRONTIERS)[0]);
}

function ablation(records) {
  const groups = new Map();
  for (const r of records) if (r.comparison_group && !r.demo && r.kind !== "verification") (groups.get(r.comparison_group) || groups.set(r.comparison_group, []).get(r.comparison_group)).push(r);
  // Cycle-model groups first (the main comparison), then by size.
  const choices = [...groups].filter(([, rows]) => rows.length > 1)
    .sort((a, b) => b[0].startsWith("cycle-model") - a[0].startsWith("cycle-model") || b[1].length - a[1].length);
  if (!choices.length) return pane("Sensitivity and ablation", {}, message("No comparison group has more than one record yet.", "info"));
  const state = { group: choices[0][0], metric: "ipc", baseline: null };
  const out = h("div"), controls = h("div", { class: "toolbar" });

  function drawControls() {
    const rows = groups.get(state.group);
    const metrics = [...store.fields.values()].filter((f) => f.type === "number" && rows.some((r) => r[f.name] != null));
    if (!metrics.some((f) => f.name === state.metric)) state.metric = metrics[0]?.name;
    if (!rows.some((r) => r.id === state.baseline)) state.baseline = (rows.find((r) => r.mode === "scalar") || rows[0]).id;
    clear(controls,
      labeled("Comparison group", selectBox(choices.map(([g, rs]) => [g, `${g} (${rs.length})`]), state.group, (v) => { state.group = v; drawControls(); draw(); })),
      labeled("Metric", selectBox(metrics.map((f) => [f.name, f.label]), state.metric, (v) => { state.metric = v; draw(); })),
      labeled("Baseline", selectBox(rows.map((r) => [r.id, describe(r)]), state.baseline, (v) => { state.baseline = v; draw(); })));
  }

  async function draw() {
    const rows = groups.get(state.group);
    const base = rows.find((r) => r.id === state.baseline);
    const result = await api("/api/compare", { method: "POST", body: { baseline: base.id, ids: rows.map((r) => r.id), metric: state.metric } })
      .catch((e) => ({ error: e.message }));
    if (result.error) return clear(out, message(result.error, "error"));
    const byId = new Map(rows.map((r) => [r.id, r]));
    const f = field(state.metric);
    clear(out,
      h("h3", { class: "pad" }, "Ablation against the baseline"),
      table([{ key: "id", label: "Record", render: (c) => recordLink(c.id, describe(byId.get(c.id))) },
        { key: "evidence", label: "Ev.", render: (c) => evidenceTag(byId.get(c.id).evidence) },
        num("value", f.label, f.unit), num("delta", "Δ", f.unit), num("ratio", "Ratio", "×"),
        num("improvement_pct", "Better by", "%", { render: (c) => (c.improvement_pct == null ? "—" : h("span", { class: c.improvement_pct >= 0 ? "st-ok" : "st-bad" }, fmt(c.improvement_pct))) }),
        { key: "reasons", label: "Not comparable because", render: (c) => h("span", { class: "small muted" }, c.reasons.join("; ")) }],
      result, { selected: (c) => c.id === base.id }),
      h("h3", { class: "pad" }, "One-at-a-time sensitivity around the baseline"),
      sensitivity(rows, base, state.metric));
  }

  drawControls();
  draw();
  return pane("Sensitivity and ablation", {}, controls, out);
}

// config.mode and config.fixed_slices are part of the allocation mode, which is varied as one factor.
const configOf = (r) => Object.fromEntries(Object.entries(r).filter(([k]) => k.startsWith("config.") && k !== "config.mode" && k !== "config.fixed_slices"));
const describe = (r) => [r.mode || r.architecture, r.workload, overrides(r.config), r.campaign]
  .filter(Boolean).join(" · ");

// Vary one parameter while every other parameter (and the mode) stays at the baseline's value.
function sensitivity(rows, base, metric) {
  const params = [...new Set(rows.flatMap((r) => Object.keys(configOf(r))))].concat("mode");
  const out = [];
  for (const p of params) {
    const others = params.filter((q) => q !== p);
    const peers = rows.filter((r) => others.every((q) => String(r[q]) === String(base[q])) && r[metric] != null);
    const values = [...new Set(peers.map((r) => r[p]))];
    if (values.length < 2) continue;
    const means = values.map((v) => {
      const xs = peers.filter((r) => r[p] === v).map((r) => r[metric]);
      return { v, mean: xs.reduce((a, b) => a + b, 0) / xs.length };
    }).sort((a, b) => String(a.v).localeCompare(String(b.v), undefined, { numeric: true }));
    const lo = Math.min(...means.map((m) => m.mean)), hi = Math.max(...means.map((m) => m.mean));
    out.push({ param: p, levels: means.map((m) => `${m.v}: ${fmt(m.mean)}`).join("   "), spread: hi - lo,
      relative: base[metric] ? (100 * (hi - lo)) / Math.abs(base[metric]) : null });
  }
  if (!out.length) return h("p", { class: "muted pad" }, "No parameter varies on its own around this baseline in this group. Launch a one-factor sweep from Experiments.");
  return table([{ key: "param", label: "Parameter", render: (r) => h("span", { class: "mono" }, r.param) },
    { key: "levels", label: "Level: mean", render: (r) => h("span", { class: "mono small" }, r.levels) },
    num("spread", "Spread"), num("relative", "Spread / baseline", "%")], out.sort((a, b) => b.spread - a.spread));
}

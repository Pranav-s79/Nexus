import { h, clear, api, store, pane, kv, table, num, fmt, field, statusTag, evidenceTag, recordLink, button, selectBox, labeled,
  message, toast, guard, loadRecords } from "../lib.js";

export async function render(view, args) {
  const [templates, experiments, notes] = await Promise.all([api("/api/templates"), api("/api/experiments"), api("/api/notebook")]);
  const list = h("div"), editor = h("div");
  const hypotheses = notes.filter((n) => n.type === "hypothesis");
  let current = args[0] ? experiments.find((e) => e.id === args[0]) : null;

  clear(list, table([
    { key: "title", label: "Experiment", render: (e) => h("a", { href: `#/experiments/${e.id}` }, e.title) },
    { key: "template", label: "Template" }, { key: "independent", label: "Independent", render: (e) => e.independent.join(", ") || "—" },
    num("points", "Runs"), { key: "progress", label: "Progress", render: progress },
  ], experiments, { empty: "No experiments defined yet.", selected: (e) => e.id === current?.id }));

  view.append(
    h("div", { class: "page-head" }, h("div", {}, h("h1", {}, "Experiments"),
      h("p", {}, "An experiment fixes a hypothesis, a command template, the swept independent variables, a baseline and the primary metric before any run. ",
        "Launching freezes the definition; every run keeps its command, commit and tool versions.")),
      h("div", { class: "actions" }, button("New experiment", () => { location.hash = "#/experiments"; }, { primary: true }))),
    h("div", { class: "split wide-side" }, h("div", { class: "stack" }, pane("Defined experiments", {}, list),
      current?.launched_at ? h("div", { id: "results" }) : null), editor));

  if (current?.launched_at) {
    clear(editor, launchedPane(current));
    await resultsPane(view.querySelector("#results"), current);
  } else {
    clear(editor, editorPane(templates, hypotheses, current));
  }
}

function progress(e) {
  if (!e.launched_at) return h("span", { class: "muted" }, "not launched");
  const total = e.jobs.length, done = (e.progress.passed || 0) + (e.progress.failed || 0) + (e.progress.cancelled || 0) + (e.progress.error || 0) + (e.progress.interrupted || 0);
  return h("span", {}, h("span", { class: "bar-track", style: { display: "inline-block", width: "70px", verticalAlign: "middle" } },
    h("span", { class: `bar-fill ${e.progress.failed || e.progress.error ? "hot" : ""}`, style: { width: `${(100 * done) / total}%` } })),
  ` ${done}/${total}`, e.progress.failed ? h("span", { class: "st st-bad" }, ` ${e.progress.failed} failed`) : "");
}

// Parameter grid: each parameter is either fixed to one value or swept over a list.
export function paramGrid(template, state) {
  const body = h("tbody");
  for (const p of template.params) {
    if (!(p.name in state)) state[p.name] = { mode: "fixed", value: p.default, values: String(p.default) };
    const s = state[p.name];
    const valueCell = h("td");
    const drawValue = () => clear(valueCell, s.mode === "fixed"
      ? (p.kind === "choice" ? selectBox(p.choices.map(String), String(s.value), (v) => { s.value = v; })
        : h("input", { value: s.value, oninput: (e) => { s.value = e.target.value; }, style: { width: "130px" } }))
      : h("input", { value: s.values, placeholder: p.kind === "choice" ? p.choices.join(", ") : "e.g. 2, 4, 8",
        oninput: (e) => { s.values = e.target.value; }, style: { width: "100%" } }));
    drawValue();
    body.append(h("tr", {}, h("td", { class: "mono" }, p.name),
      h("td", {}, selectBox([["fixed", "fixed"], ["sweep", "sweep"]], s.mode, (m) => { s.mode = m; drawValue(); })),
      valueCell, h("td", { class: "muted small" }, p.help || (p.kind === "int" ? `${p.minimum ?? ""}…${p.maximum ?? ""}` : p.choices.join(" / ")))));
  }
  return h("div", { class: "table-wrap" }, h("table", { class: "grid compact" },
    h("thead", {}, h("tr", {}, ["Parameter", "Role", "Value(s)", "Range"].map((c) => h("th", {}, c)))), body));
}

export function collect(state) {
  const fixed = {}, sweep = {};
  for (const [name, s] of Object.entries(state)) {
    if (s.mode === "sweep") sweep[name] = String(s.values).split(",").map((v) => v.trim()).filter(Boolean);
    else fixed[name] = s.value;
  }
  return { fixed, sweep };
}

function editorPane(templates, hypotheses, existing) {
  const form = { id: existing?.id, title: existing?.title || "", hypothesis: existing?.hypothesis || "", notes: existing?.notes || "",
    template: existing?.template || "cycle-model", primary_metric: existing?.primary_metric || "ipc",
    controlled: existing?.controlled || [...store.controlled, ...store.matchedBandwidth] };
  let state = {};
  if (existing) {
    for (const [k, v] of Object.entries(existing.fixed)) state[k] = { mode: "fixed", value: v, values: String(v) };
    for (const [k, v] of Object.entries(existing.sweep)) state[k] = { mode: "sweep", value: v[0], values: v.join(", ") };
  }
  const gridSlot = h("div"), baselineSlot = h("div"), result = h("div");
  const template = () => templates.find((t) => t.name === form.template);
  const drawGrid = () => {
    const t = template();
    clear(gridSlot, !t.available ? message(`Unavailable here: ${t.availability}`, "warn") : null,
      h("p", { class: "muted small pad" }, t.description, " Evidence: ", t.evidence, "."),
      t.params.length ? paramGrid(t, state) : h("p", { class: "muted pad" }, "This template has no parameters."));
  };
  drawGrid();
  const baseline = existing?.baseline || {};
  const drawBaseline = () => {
    const { sweep } = collect(state);
    clear(baselineSlot, Object.keys(sweep).length
      ? h("div", { class: "form" }, Object.entries(sweep).map(([name, values]) => labeled(`Baseline ${name}`,
        selectBox(values, baseline[name] ?? values[0], (v) => { baseline[name] = v; }))))
      : h("p", { class: "muted small" }, "Mark a parameter as swept to choose a baseline point."));
  };
  drawBaseline();

  async function save(launch) {
    const { fixed, sweep } = collect(state);
    const chosen = Object.keys(sweep).length ? Object.fromEntries(Object.keys(sweep).map((k) => [k, baseline[k] ?? sweep[k][0]])) : null;
    const saved = await guard(api("/api/experiments", { method: "POST", body: { ...form, fixed, sweep, baseline: chosen } }), result);
    if (!saved) return;
    if (launch) {
      const launched = await guard(api(`/api/experiments/${saved.id}/launch`, { method: "POST" }), result);
      if (!launched) return;
      toast(`Launched ${launched.jobs.length} jobs`);
    } else toast(`Saved ${saved.points} run definition${saved.points === 1 ? "" : "s"}`);
    location.hash = `#/experiments/${saved.id}`;
  }

  const hypBox = h("textarea", { rows: 2, class: "full", placeholder: "What result would support or refute it?",
    oninput: (e) => { form.hypothesis = e.target.value; } }, form.hypothesis);
  const metricOptions = [...store.fields.values()].filter((f) => f.type === "number").map((f) => [f.name, `${f.label}${f.unit ? ` (${f.unit})` : ""}`]);
  return pane(existing ? `Edit: ${existing.title}` : "New experiment", { note: "saved to research/experiments" },
    h("div", { class: "form", style: { margin: "10px 12px" } },
      labeled("Title", h("input", { value: form.title, oninput: (e) => { form.title = e.target.value; } })),
      labeled("Template", selectBox(templates.map((t) => [t.name, t.label + (t.available ? "" : " (unavailable)")]), form.template,
        (v) => { form.template = v; state = {}; drawGrid(); drawBaseline(); })),
      labeled("Primary metric", selectBox(metricOptions, form.primary_metric, (v) => { form.primary_metric = v; }), "Predeclared; decides promotion"),
      h("label", { class: "field full" }, h("span", {}, "Hypothesis"),
        hypotheses.length ? selectBox([["", "— free text below —"], ...hypotheses.map((n) => [n.id, n.title])], "", (v) => {
          const n = hypotheses.find((x) => x.id === v);
          if (n) { form.hypothesis = `${n.title} [${n.id}]`; hypBox.value = form.hypothesis; }
        }) : null),
      hypBox),
    gridSlot,
    h("div", { style: { margin: "10px 12px" } }, h("h3", {}, "Baseline"), button("Refresh from sweep", drawBaseline), baselineSlot),
    h("details", { style: { margin: "10px 12px" } }, h("summary", {}, "Controlled fields (must match the baseline for a delta)"),
      h("div", { class: "form" }, [...store.controlled, ...store.matchedBandwidth].map((name) => h("label", { class: "ctl check" },
        h("input", { type: "checkbox", checked: form.controlled.includes(name), onchange: (e) => {
          form.controlled = e.target.checked ? [...form.controlled, name] : form.controlled.filter((c) => c !== name);
        } }), name)))),
    h("div", { class: "toolbar" }, button("Save", () => save(false)), button("Save and launch", () => save(true), { primary: true }),
      h("span", { class: "muted small" }, "Long Vivado runs queue one at a time."), result));
}


function launchedPane(e) {
  return pane(e.title, { note: `launched ${e.launched_at}`, actions: button("Duplicate", async () => {
    const copy = await guard(api("/api/experiments", { method: "POST", body: { ...e, id: null, title: `${e.title} (copy)` } }));
    if (copy) location.hash = `#/experiments/${copy.id}`;
  }) },
  kv([["Template", e.template], ["Hypothesis", e.hypothesis || "—"], ["Independent", e.independent.join(", ") || "—"],
    ["Fixed", Object.entries(e.fixed).map(([k, v]) => `${k}=${v}`).join(", ") || "—"],
    ["Swept", Object.entries(e.sweep).map(([k, v]) => `${k} ∈ {${v.join(", ")}}`).join("; ") || "—"],
    ["Baseline", e.baseline ? Object.entries(e.baseline).filter(([k]) => k in e.sweep).map(([k, v]) => `${k}=${v}`).join(", ") : "—"],
    ["Primary metric", field(e.primary_metric).label], ["Commit at launch", h("span", { class: "mono" }, (e.launch_provenance?.commit || "—").slice(0, 12))],
    ["Tree at launch", e.launch_provenance?.dirty ? "modified (uncommitted changes)" : "clean"], ["Progress", progress(e)]]),
  h("div", { class: "toolbar" }, h("a", { href: analysisLink(e) }, "Plot results"), h("a", { href: "#/jobs" }, "Open job queue")));
}

function analysisLink(e) {
  const x = e.independent[0] ? `config.${e.independent[0]}` : null;
  const spec = { dataset: "records", type: "line", x, y: [e.primary_metric], group: "workload", agg: "mean", filters: [["experiment", e.id]],
    title: e.title };
  return `#/performance?chart=${encodeURIComponent(JSON.stringify(spec))}`;
}

async function resultsPane(slot, e) {
  const [jobs, records] = await Promise.all([api("/api/jobs?limit=2000"), loadRecords(true)]);
  const mine = jobs.filter((j) => j.experiment === e.id);
  const byId = new Map(records.map((r) => [r.id, r]));
  const baselineJob = mine.find((j) => e.baseline && Object.entries(e.baseline).every(([k, v]) => String(j.params[k]) === String(v)));
  const baselineRecords = (baselineJob?.records || []).map((id) => byId.get(id)).filter(Boolean);
  const rows = [];
  for (const job of mine) {
    for (const id of job.records) {
      const r = byId.get(id);
      if (!r) continue;
      const base = baselineRecords.find((b) => b.workload_sha256 === r.workload_sha256 && b.regime === r.regime && b.block === r.block) || null;
      rows.push({ job, r, base });
    }
  }
  const compared = new Map();
  for (const base of new Set(rows.map((x) => x.base).filter(Boolean))) {
    const ids = rows.filter((x) => x.base === base).map((x) => x.r.id);
    const out = await guard(api("/api/compare", { method: "POST", body: { baseline: base.id, ids, metric: e.primary_metric, controlled: e.controlled } }));
    for (const c of out || []) compared.set(`${base.id}|${c.id}`, c);
  }
  const metric = field(e.primary_metric);
  clear(slot, pane("Results", { note: `${metric.label}${metric.unit ? ` (${metric.unit})` : ""} against the baseline run of the same workload` },
    table([
      { key: "point", label: "Point", render: (x) => e.independent.map((k) => `${k}=${x.job.params[k]}`).join(", ") || "—", value: (x) => e.independent.map((k) => x.job.params[k]).join() },
      { key: "workload", label: "Workload", render: (x) => x.r.workload || x.r.block },
      { key: "record", label: "Record", render: (x) => recordLink(x.r.id, x.r.id.slice(0, 20)) },
      { key: "ev", label: "Ev.", render: (x) => evidenceTag(x.r.evidence) },
      { key: "status", label: "Status", render: (x) => statusTag(x.r.status) },
      num("value", metric.label, metric.unit, { value: (x) => x.r[e.primary_metric], render: (x) => fmt(x.r[e.primary_metric]) }),
      num("delta", "vs baseline", "%", { value: (x) => compared.get(`${x.base?.id}|${x.r.id}`)?.improvement_pct, render: (x) => {
        if (!x.base) return h("span", { class: "muted" }, "no baseline");
        if (x.base.id === x.r.id) return h("span", { class: "muted" }, "baseline");
        const c = compared.get(`${x.base.id}|${x.r.id}`);
        if (!c?.compatible) return h("span", { class: "st st-warn", title: (c?.reasons || []).join("; ") }, "not comparable");
        return c.improvement_pct == null ? "—" : `${c.improvement_pct >= 0 ? "+" : ""}${fmt(c.improvement_pct)}`;
      } }),
    ], rows, { empty: "No records yet. Results appear as jobs finish." }),
    h("p", { class: "muted small pad" }, "Positive values are improvements in the metric's preferred direction. Hover \"not comparable\" for the controlled fields that differ.")));
}

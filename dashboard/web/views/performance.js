import { h, api, pane, loadRecords, loadFields } from "../lib.js";
import { chartPanel } from "../chart.js";

const MODEL = ["source", "python_model"];
const STALLS = ["lane", "credit", "shift", "ingress", "output", "dependency"].map((k) => `stall.${k}`);

// Starting points; every control stays editable after a preset is applied.
export const PRESETS = [
  ["IPC by allocation policy", { type: "bar", x: "workload", y: ["ipc"], group: "mode", agg: "mean", filters: [MODEL],
    title: "Retired operations per cycle (cycle model, simulated)" }],
  ["IPC relative to scalar", { type: "bar", x: "workload", y: ["ipc"], group: "mode", agg: "mean", baseline: "scalar", filters: [MODEL],
    title: "IPC relative to the two-lane scalar baseline" }],
  ["Packing efficiency", { type: "bar", x: "workload", y: ["packing_efficiency"], group: "mode", agg: "mean", filters: [MODEL],
    title: "Allocated slices per offered slice (simulated)" }],
  ["Stall counters", { type: "bar", x: "mode", y: STALLS, agg: "mean", filters: [MODEL, ["workload", "mixed"]],
    title: "Stall counters, mixed workload (overlapping: a cycle may count in several)" }],
  ["Area vs timing", { type: "scatter", x: "lut", y: ["wns_ns"], group: "campaign", filters: [["source", "implementation"]],
    title: "Post-route WNS against LUTs (estimated)" }],
  ["IPC per kLUT", { dataset: "perf_area", type: "bar", x: "workload", y: ["ipc_per_klut"], group: "mode", agg: "mean",
    title: "Model IPC per post-route kLUT (composite: simulated × estimated)" }],
];

export const DATASETS = {
  records: { label: "All records", load: () => loadRecords() },
  perf_area: { label: "Performance × area (joined)", load: () => api("/api/datasets/perf_area") },
};

export async function render(view, args, query) {
  await loadFields();
  let initial = PRESETS[0][1];
  if (query.chart) {
    try { initial = JSON.parse(query.chart); } catch { /* fall back to the first preset */ }
  }
  const slot = h("div");
  const mount = (spec) => slot.replaceChildren(chartPanel({ datasets: DATASETS, spec }));
  view.append(
    h("div", { class: "page-head" }, h("div", {}, h("h1", {}, "Performance analysis"),
      h("p", {}, "Every chart is built from ingested records. Rows with different workloads, units or evidence classes are flagged rather than silently mixed; ",
        "CI bars appear only where independent seeds exist."))),
    h("div", { class: "toolbar pane", style: { marginBottom: "12px" } }, h("span", { class: "muted" }, "Presets:"),
      PRESETS.map(([label, spec]) => h("button", { class: "btn", onclick: () => mount(spec) }, label))),
    pane(null, {}, slot));
  mount(initial);
}

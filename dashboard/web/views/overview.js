import { h, api, loadRecords, pane, table, num, fmt, evidenceTag, statusTag, timingTag, qualifiedTag, recordLink, guard, overrides, loadFields } from "../lib.js";

export async function render(view) {
  await loadFields();
  const records = await loadRecords(true);
  const jobs = (await guard(api("/api/jobs?limit=8"))) || [];
  const by = (pred) => records.filter(pred);
  const impl = by((r) => r.source === "implementation");
  const model = by((r) => r.source === "python_model" || r.source === "c_model");
  const sims = by((r) => r.source === "rtl_sim");
  const board = by((r) => r.source === "board" && !r.demo);
  const qualified = impl.filter((r) => r.qualified);
  const bestWns = impl.filter((r) => r.block === "nexus_backend").reduce((best, r) => (r.wns_ns != null && (best == null || r.wns_ns > best.wns_ns) ? r : best), null);
  const mixed = model.filter((r) => r.workload === "mixed" && r.regime === "configured");
  const failingSims = sims.filter((r) => r.status !== "pass");

  view.append(
    h("div", { class: "page-head" }, h("div", {}, h("h1", {}, "NEXUS V1 execution backend"),
      h("p", {}, "Dynamically packed mixed-precision integer execution on partitionable lanes. Specification rev 0.2 is a proposed research baseline. ",
        "Every number below comes from an ingested artifact; nothing is typed in."))),
    pane("State of evidence", {},
      h("div", { class: "metrics" },
        metric("Cycle-model runs", model.length, "", `${new Set(model.map((r) => r.workload)).size} workloads × ${new Set(model.map((r) => r.mode)).size} modes`),
        metric("RTL regressions", sims.length, "", failingSims.length ? `${failingSims.length} not passing` : "all passing", failingSims.length ? "bad" : "ok"),
        metric("Post-route builds", impl.length, "", `${impl.filter((r) => r.timing === "pass").length} timing-closed`),
        metric("Best backend post-route WNS", bestWns?.wns_ns, "ns", bestWns ? `${bestWns.campaign} · ${bestWns.architecture} · ${overrides(bestWns.config)}` : "no builds", bestWns?.wns_ns < 0 ? "bad" : "ok"),
        metric("Qualified configurations", qualified.length, "", "correct + timing closed + implemented", qualified.length ? "ok" : "bad"),
        metric("Board measurements", board.length, "", board.length ? "" : impl.some(isBitstream) ? "bitstream built; no run recorded" : "no board image yet"),
      )),
    h("div", { class: "cols", style: { marginTop: "12px" } },
      pane("Implementation results", { note: "post-route; non-default parameters shown", actions: h("a", { href: "#/fpga" }, "Open FPGA view") },
        table([
          { key: "campaign", label: "Build", render: (r) => recordLink(r.id, r.campaign) },
          { key: "architecture", label: "Mode / top", render: (r) => r.architecture || r.block },
          { key: "config_key", label: "Overrides", render: (r) => h("span", { class: "small muted" }, overrides(r.config)) },
          num("lut", "LUT"), num("ff", "FF"), num("wns_ns", "WNS", "ns"), num("fmax_est_mhz", "Fmax est.", "MHz", { render: (r) => fmt(r.fmax_est_mhz) }),
          { key: "timing", label: "Timing", render: timingTag },
          { key: "qualified", label: "Eligibility", render: qualifiedTag },
        ], [...impl].sort((a, b) => b.wns_ns - a.wns_ns), { empty: "No post-route reports ingested." })),
      pane("Cycle model, mixed workload", { note: "2-in/2-out ports, 2,048 instructions", actions: h("a", { href: "#/performance" }, "Open analysis") },
        table([
          { key: "mode", label: "Mode", render: (r) => recordLink(r.id, r.mode) },
          num("cycles", "Cycles"), num("ipc", "IPC"), num("packing_efficiency", "Packing", "%"), num("stall.lane", "Lane stalls", "cycles"),
          { key: "evidence", label: "Evidence", render: (r) => evidenceTag(r.evidence) },
        ], dedupe(mixed, "mode").sort((a, b) => b.ipc - a.ipc), { empty: "No cycle-model runs ingested." }))),
    h("div", { class: "cols", style: { marginTop: "12px" } },
      pane("Immediate engineering gate", { note: "specification §10" }, gateTable(records)),
      pane("Recent jobs", { actions: h("a", { href: "#/jobs" }, "All jobs") },
        table([
          { key: "id", label: "Job", render: (j) => h("a", { href: `#/jobs/${j.id}`, class: "mono" }, j.id) },
          { key: "template", label: "Template" }, { key: "status", label: "Status", render: (j) => statusTag(j.status) },
          num("records", "Records", "", { render: (j) => j.records.length, value: (j) => j.records.length }),
        ], jobs, { empty: "No jobs run from the dashboard yet. Define an experiment to launch one." }))),
  );
}

function metric(label, value, unit, sub, tone) {
  return h("div", { class: "metric" }, h("div", { class: "label" }, label),
    h("div", { class: "value" }, fmt(value), unit ? h("span", { class: "unit" }, ` ${unit}`) : null),
    h("div", { class: `sub ${tone ? `st-${tone}` : ""}` }, sub || " "));
}

const isBitstream = (r) => (r.artifacts || []).some((a) => a.role === "bitstream");

function dedupe(rows, key) {
  const seen = new Map();
  for (const row of rows) if (!seen.has(row[key])) seen.set(row[key], row);
  return [...seen.values()];
}

function gateTable(records) {
  const has = (pred) => records.some(pred);
  const rows = [
    ["Independent C reference arithmetic and explicit/autonomous models", has((r) => r.source === "c_model"), "models/reference.c results for the MAC modes (B2–B5)."],
    ["Static and composable execution baselines characterized (model)", has((r) => r.mode === "scalar") && has((r) => r.mode === "best_fit"), "Cycle model covers scalar, fixed 8/16/24, first-fit and best-fit."],
    ["Post-route characterization of baselines", has((r) => r.source === "implementation" && r.architecture === "scalar"), "Out-of-context builds for all six modes."],
    ["Timing closure at the target clock", has((r) => r.source === "implementation" && r.timing === "pass"), "No configuration meets 100 MHz; see FPGA implementation."],
    ["Registered DUT and reusable FPGA test wrapper", has(isBitstream), "basys_mac with the UART frame protocol (docs/experiments/TRANSPORT.md); evidence is a routed bitstream."],
    ["Hands-on board build meets timing", has((r) => isBitstream(r) && r.timing === "pass"), "Routed board image with non-negative WNS and WHS."],
    ["First genuine board measurement", has((r) => r.source === "board" && !r.demo), "A Hardware lab run with a recorded clock."],
  ];
  return table([
    { key: 0, label: "Gate", render: (r) => r[0] },
    { key: 1, label: "State", render: (r) => statusTag(r[1] ? "pass" : "open", r[1] ? "Evidence present" : "No evidence yet") },
    { key: 2, label: "Basis", render: (r) => h("span", { class: "muted" }, r[2]) },
  ], rows);
}

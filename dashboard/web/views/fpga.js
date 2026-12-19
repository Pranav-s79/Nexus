import { h, clear, api, pane, table, num, fmt, kv, statusTag, timingTag, evidenceTag, recordLink, fileLink, message, loadRecords, loadFields, overrides, selectBox } from "../lib.js";

function ablation(rows) {
  const groups = new Map();
  for (const row of rows) {
    const key = JSON.stringify([row.workload_sha256, row.clock_mhz]);
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push(row);
  }
  const options = Array.from(groups, ([key, [r]]) => [key, `${r.workload} Â· ${r.clock_mhz} MHz`])
    .sort((a, b) => a[1].localeCompare(b[1], undefined, { numeric: true }));
  const body = h("div");
  const draw = key => clear(body, table([
    { key: "architecture", label: "Design", render: r => recordLink(r.id, r.architecture) },
    num("work", "Useful MACs"), num("cycles", "Core cycles"), num("ops_per_cycle", "MACs/cycle"),
    num("lut", "Board LUTs"), num("ff", "FFs"), num("dsp", "DSPs"), num("throughput_per_s", "Core", "MMAC/s"),
    num("throughput_per_klut", "Efficiency", "MMAC/s/kLUT"),
    { key: "linked_implementation", label: "Timing report",
      render: r => h("a", { href: `#/fpga/${encodeURIComponent(r.linked_implementation)}` }, "Open build") },
  ], groups.get(key).slice().sort((a, b) => a.cycles - b.cycles || a.lut - b.lut)));
  draw(options[0][0]);
  return pane("MAC ablation Â· physical replay", {
    actions: selectBox(options, options[0][0], draw, { "aria-label": "Workload and core clock" })
  }, h("p", { class: "muted pad" }, "Same trace and clock. RUN includes drain and excludes serial transfer. Area includes the complete board wrapper."), body);
}

function exploration(points) {
  const body = h("div");
  const draw = scope => {
    const original = scope === "original";
    const rows = points.filter(row => !original || row.schedule === "original");
    clear(body, table([
      { key: "label", label: "Design", render: r => h("a", { href: `#/fpga/${encodeURIComponent(r.build)}` }, r.label) },
      num("mhz", "Clock", "MHz"), { key: "schedule", label: "Order" },
      num("cycles", "Cycles"), num("floor", "Cycle bound"),
      num("rate", "Core", "MMAC/s"), num("efficiency", "Efficiency", "MMAC/s/kLUT"),
      num("latency_ns", "Single MAC model", "ns"),
      num("lut", "LUTs"), num("ff", "FFs"), num("dsp", "DSPs"),
      { key: "pareto", label: "Pareto", render: r => r[original ? "pareto_original" : "pareto_all"] ? "Frontier" : "Dominated" }
    ], rows));
  };
  draw("original");
  return pane("MAC design space ? 384 operations", {
    actions: selectBox([["original", "Original order"], ["all", "Include host schedules"]], "original", draw,
      { "aria-label": "Schedule comparison" })
  }, h("p", { class: "muted pad" }, "Eight physical workloads including drain. W8 and W16 reorder independent matrix updates within a batch. Host time and UART are excluded. The frontier maximizes rate and minimizes modeled single-operation latency, LUTs, FFs and DSPs across tested points."), body);
}

export async function render(view, args) {
  await loadFields();
  const records = await loadRecords(true);
  const points = await api("/mac_dse.json");
  const measured = records.filter(r => ["MAC ablation A1", "MAC exploration D2"].includes(r.campaign) && r.source === "board" &&
    !r.demo && r.status === "pass" && r.mismatches === 0 && r.timing === "pass" &&
    r.workload_sha256 && r.linked_implementation);
  const builds = records.filter((r) => r.kind === "implementation")
    .sort((a, b) => (a.source === "implementation" ? 0 : 1) - (b.source === "implementation" ? 0 : 1) || (b.wns_ns ?? -1e9) - (a.wns_ns ?? -1e9));
  const detail = h("div");
  const pick = (r) => { location.hash = `#/fpga/${encodeURIComponent(r.id)}`; };
  view.append(
    h("div", { class: "page-head" }, h("div", {}, h("h1", {}, "FPGA implementation"),
      h("p", {}, "Vivado reports parsed from fpga/build and job outputs. Post-route numbers are static timing estimates, not board measurements. ",
        "Fmax is estimated as 1000 / (period âˆ’ WNS) for single-clock builds only."))),
    ...(measured.length ? [ablation(measured), exploration(points)] : []),
    pane("Builds", { note: `${builds.length} reports` }, table([
      { key: "campaign", label: "Build" }, { key: "source", label: "Phase", render: (r) => (r.source === "implementation" ? "post-route" : "synthesis") },
      { key: "evidence", label: "Ev.", render: (r) => evidenceTag(r.evidence) },
      { key: "block", label: "Top" }, { key: "architecture", label: "Mode" },
      { key: "config_key", label: "Non-default parameters", render: (r) => h("span", { class: "small" }, overrides(r.config)) },
      num("target_mhz", "Target", "MHz", { render: (r) => fmt(r.target_mhz ?? (r.clocks || []).map((c) => c.mhz).join(" / ")) }),
      num("wns_ns", "WNS", "ns"), num("tns_ns", "TNS", "ns"), num("whs_ns", "WHS", "ns"),
      { key: "timing", label: "Timing", render: timingTag }, num("fmax_est_mhz", "Fmax est.", "MHz"),
      num("lut", "LUT"), num("ff", "FF"), num("carry4", "CARRY4"), num("dsp", "DSP"),
      { key: "status", label: "Route/DRC", render: (r) => statusTag(r.status) },
    ], builds, { onRow: pick, selected: (r) => r.id === args[0], empty: "No Vivado reports found. Run fpga/sweep.ps1 or queue a vivado-ooc job." })),
    detail);
  const chosen = builds.find((r) => r.id === args[0]) || builds.find((r) => r.source === "implementation");
  if (chosen) await showBuild(detail, chosen.id);
}


async function showBuild(slot, id) {
  const r = await api(`/api/records/${encodeURIComponent(id)}`);
  const checkpoint = (r.artifacts || []).find((a) => a.role === "checkpoint");
  const pathsPane = h("div");
  slot.append(h("div", { class: "cols", style: { marginTop: "12px" } },
    pane(`Timing Â· ${r.campaign} (${r.source === "implementation" ? "post-route" : "synthesis"})`, { actions: recordLink(r.id, "record") },
      kv([
        ["Timing", timingTag(r)], ["Part", r.part], ["Vivado", r.tools?.vivado], ["Report date", r.report_date],
        ["WNS (setup)", r.wns_ns != null ? `${fmt(r.wns_ns)} ns` : null], ["TNS", r.tns_ns != null ? `${fmt(r.tns_ns)} ns` : null],
        ["Failing setup endpoints", r.failing_endpoints],
        ["WHS (hold)", r.whs_ns != null ? `${fmt(r.whs_ns)} ns` : "not reported for this phase"],
        ["THS", r.ths_ns != null ? `${fmt(r.ths_ns)} ns` : null], ["Failing hold endpoints", r.hold_failing_endpoints],
        ["Fmax estimate", r.fmax_est_mhz != null ? `${fmt(r.fmax_est_mhz)} MHz` : "needs a single clock and WNS"],
        ["Worst path logic levels", r.critical_logic_levels],
        ...(r.metrics?.registered_data_path_ns != null ? [
          ["Register-to-register setup slack", `${fmt(r.metrics.registered_setup_slack_ns)} ns`],
          ["Register-to-register data path", `${fmt(r.metrics.registered_data_path_ns)} ns`],
          ["Routing on that path", `${fmt(r.metrics.registered_route_ns)} ns`],
        ] : []),
        ["Route share of worst path", r.critical_route_pct != null ? `${fmt(r.critical_route_pct)} %` : null],
      ]),
      (r.clocks || []).length ? table([{ key: "name", label: "Clock" }, num("period_ns", "Period", "ns"), num("mhz", "Frequency", "MHz")], r.clocks) : null,
      checkTiming(r.check_timing, r.scope)),
    pane("Resources", { note: r.part }, utilization(r))),
    pathsPane,
    h("div", { class: "cols", style: { marginTop: "12px" } },
      pane("Design rule checks", {}, (r.drc || []).length
        ? table([{ key: "rule", label: "Rule", render: (d) => h("span", { class: "mono" }, d.rule) },
          { key: "severity", label: "Severity", render: (d) => statusTag(d.severity === "Error" ? "fail" : d.severity === "Advisory" ? "idle" : "inconclusive", d.severity) },
          { key: "description", label: "Description" }, num("checks", "Count")], r.drc)
        : h("p", { class: "muted pad" }, r.source === "implementation" ? "No DRC report or no violations." : "DRC runs after routing.")),
      pane("Raw reports and commands", {},
        h("ul", { class: "tight" }, (r.artifacts || []).map((a) => h("li", {}, h("span", { class: "muted" }, `${a.role}: `), fileLink(a.path)))),
        checkpoint ? h("div", { class: "pad" }, h("p", { class: "small muted" }, "Inspect interactively in the Vivado Tcl console:"),
          h("pre", { class: "code" }, `open_checkpoint {${checkpoint.path.replace(/\\/g, "/")}}\nreport_timing -max_paths 10 -sort_by group\nstart_gui`)) : null,
        r.command ? h("div", { class: "pad" }, h("p", { class: "small muted" }, "Produced by:"), h("pre", { class: "code" }, r.command)) : null)));
  drawPaths(pathsPane, r.paths || []);
}

function checkTiming(checks, scope) {
  const flagged = Object.entries(checks || {}).filter(([, n]) => n > 0);
  if (!flagged.length) return null;
  const list = flagged.map(([k, n]) => `${k.replace(/_/g, " ")} (${n})`).join(", ");
  return message(/out-of-context/.test(scope || "")
    ? `check_timing: ${list}. Out-of-context builds without I/O delays report unconstrained ports; hold on those paths is not meaningful for the board.`
    : `check_timing: ${list}. Unconstrained ports are not timed; confirm they are asynchronous (e.g. UART pins behind synchronizers).`, "warn");
}

function utilization(r) {
  const rows = Object.entries(r.resources || {}).filter(([, v]) => v.available && v.used > 0)
    .map(([name, v]) => ({ name, used: v.used, available: v.available, pct: (100 * v.used) / v.available }));
  if (!rows.length) return h("p", { class: "muted pad" }, "No utilization table.");
  const bar = (pct) => h("div", { class: "util" }, h("div", { class: "util-fill", style: { width: `${Math.min(100, pct)}%` } }));
  return [table([{ key: "name", label: "Site type" }, num("used", "Used"), num("available", "Available"),
    num("pct", "Util.", "%"), { key: "bar", label: "", value: (x) => x.pct, render: (x) => bar(x.pct) }], rows),
    Object.keys(r.primitives || {}).length ? h("details", { class: "pad" }, h("summary", {}, "Primitives"),
      table([{ key: "name", label: "Primitive", render: (p) => h("span", { class: "mono" }, p.name) }, num("count", "Count")],
        Object.entries(r.primitives).map(([name, count]) => ({ name, count })))) : null];
}

// Logic vs routing delay per path, then the hop list of the chosen path.
function drawPaths(slot, paths) {
  if (!paths.length) return;
  let chosen = 0;
  const hops = h("div");
  const ns = "http://www.w3.org/2000/svg";
  const max = Math.max(...paths.map((p) => p.data_path_ns || 0), ...paths.map((p) => p.requirement_ns || 0));
  const width = 640, left = 36, rowH = 20;
  const svg = document.createElementNS(ns, "svg");
  svg.setAttribute("width", width);
  svg.setAttribute("height", paths.length * rowH + 30);
  svg.setAttribute("font-size", "11");
  const x = (v) => left + (v / max) * (width - left - 20);
  const add = (tag, attrs, text) => {
    const n = document.createElementNS(ns, tag);
    for (const [k, v] of Object.entries(attrs)) n.setAttribute(k, v);
    if (text != null) n.textContent = text;
    svg.append(n);
    return n;
  };
  paths.forEach((p, i) => {
    const y = 6 + i * rowH;
    add("text", { x: 4, y: y + 12, fill: "#5b6470" }, `#${i + 1}`);
    if (p.logic_ns != null) {
      add("rect", { x: x(0), y, width: x(p.logic_ns) - x(0), height: 14, fill: "#257de0", rx: 2 }).append(Object.assign(document.createElementNS(ns, "title"), { textContent: `logic ${p.logic_ns} ns` }));
      add("rect", { x: x(p.logic_ns) + 1, y, width: Math.max(0, x(p.logic_ns + p.route_ns) - x(p.logic_ns) - 1), height: 14, fill: "#f47230", rx: 2 })
        .append(Object.assign(document.createElementNS(ns, "title"), { textContent: `route ${p.route_ns} ns` }));
    }
    if (p.requirement_ns) add("line", { x1: x(p.requirement_ns), x2: x(p.requirement_ns), y1: y - 2, y2: y + 16, stroke: "#1b1f23", "stroke-width": 1.5 });
    const hit = add("rect", { x: 0, y: y - 3, width, height: rowH, fill: "transparent", style: "cursor:pointer" });
    hit.addEventListener("click", () => { chosen = i; drawHops(); });
  });
  add("text", { x: left, y: paths.length * rowH + 24, fill: "#5b6470" }, `0 ns`);
  add("text", { x: width - 20, y: paths.length * rowH + 24, fill: "#5b6470", "text-anchor": "end" }, `${fmt(max)} ns`);

  function drawHops() {
    const p = paths[chosen];
    clear(hops, h("div", { class: "pad" }, kv([["Path", `#${chosen + 1}`], ["Slack", `${p.slack_ns} ns`], ["Source", h("span", { class: "mono small" }, p.source)],
      ["Destination", h("span", { class: "mono small" }, p.destination)], ["Requirement", `${p.requirement_ns} ns`],
      ["Data path", `${p.data_path_ns} ns = logic ${p.logic_ns} + route ${p.route_ns}`], ["Logic levels", `${p.logic_levels} ${p.level_mix ? `(${p.level_mix})` : ""}`]])),
    table([{ key: "kind", label: "Hop" }, { key: "type", label: "Cell / net", render: (o) => h("span", { class: "mono small" }, o.kind === "cell" ? `${o.type} ${o.arc}` : `net fo=${o.fanout} ${o.state}`) },
      num("incr_ns", "Incr.", "ns"), num("path_ns", "Cumulative", "ns"),
      { key: "name", label: "Name", render: (o) => h("span", { class: "mono small", title: o.name }, o.name.length > 70 ? `â€¦${o.name.slice(-69)}` : o.name) }], p.hops,
    { rowClass: (o) => (o.kind === "net" && o.incr_ns > 0.8 ? "warn" : ""), empty: "Hop detail is only kept for the post-route path report." }));
  }
  slot.append(pane("Critical setup paths", { note: "click a bar for its hops; the black tick is the requirement" },
    h("div", { class: "legend-row" }, h("span", { class: "sw", style: { background: "#257de0", borderColor: "#257de0" } }), "logic delay",
      h("span", { class: "sw", style: { background: "#f47230", borderColor: "#f47230", marginLeft: "12px" } }), "routing delay"),
    h("div", { class: "pad" }, svg), hops));
  drawHops();
}

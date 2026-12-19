import { h, api, pane, fmt, recordLink, evidenceTag, loadRecords } from "../lib.js";

// Each concept explains one idea with numbers taken from this project's own records.
// A concept whose evidence does not exist yet says so instead of inventing an example.
const CONCEPTS = [
  ["Evidence classes", (rs) => {
    const counts = {};
    rs.forEach((r) => { counts[r.evidence] = (counts[r.evidence] || 0) + 1; });
    return [p("A number is only as strong as the way it was obtained. Every record carries one class, and charts never mix classes silently."),
      h("p", {}, ["simulated", "synthesized", "estimated", "measured", "demo"].map((e) => [evidenceTag(e), ` ${counts[e] || 0}   `])),
      p("Simulation proves functional behaviour and cycle counts; synthesis and post-route reports estimate area and timing; only a board run with a recorded clock is a measurement.")];
  }],
  ["Slack, WNS and the Fmax estimate", (rs) => {
    const r = best(rs.filter((x) => x.source === "implementation" && x.target_mhz && x.wns_ns != null), (x) => x.wns_ns);
    if (!r) return null;
    const period = 1000 / r.target_mhz, achieved = period - r.wns_ns;
    return [p("Slack is required time minus arrival time on a path. WNS is the worst slack over all setup paths; negative means some path is too slow for the requested clock."),
      worked(`${r.campaign}: target ${fmt(r.target_mhz)} MHz → period ${fmt(period)} ns\nWNS ${fmt(r.wns_ns)} ns → slowest path needs ${fmt(achieved)} ns\nFmax estimate = 1000 / ${fmt(achieved)} = ${fmt(1000 / achieved)} MHz`),
      p("This is a static estimate for one routed placement. Re-running at the estimated frequency changes placement, so it is a guide, not a result."), cite(r)];
  }],
  ["Logic delay versus routing delay", (rs) => {
    const r = best(rs.filter((x) => x.source === "implementation" && x.critical_route_pct != null), (x) => x.wns_ns ?? -1e9);
    if (!r) return null;
    return [p("A path delay is the sum of cell delays (LUTs, CARRY4) and net delays (wires between them). On Artix-7, wires often dominate."),
      worked(`${r.campaign}: worst path ${fmt(r.critical_logic_levels)} logic levels, ${fmt(r.critical_route_pct)} % of its delay is routing`),
      p("A high routing share points at placement and fanout (wide multiplexers, global operand routing) rather than at the adder itself. Open the build under FPGA implementation to see each hop."), cite(r)];
  }],
  ["Hold violations in out-of-context builds", (rs) => {
    const r = rs.find((x) => x.source === "implementation" && x.whs_ns != null && x.whs_ns < 0 && /out-of-context/.test(x.scope || ""));
    if (!r) return [p("Hold checks that data does not change too soon after a clock edge. No out-of-context build in the records has a negative WHS.")];
    return [p("Hold checks that data does not change too soon after a clock edge. An out-of-context block has no input delay constraints, so Vivado assumes inputs arrive at time zero; paths from ports can then show hold violations that would not exist inside the board design."),
      worked(`${r.campaign}: WHS ${fmt(r.whs_ns)} ns over ${fmt(r.hold_failing_endpoints)} endpoints`),
      p("Treat these as a constraint gap to close (set_input_delay or a registered wrapper), not as a design flaw, until the board-level build reports the same."), cite(r)];
  }],
  ["Carry chains (CARRY4)", (rs) => {
    const r = rs.find((x) => x.source === "implementation" && x.carry4 > 0);
    if (!r) return null;
    return [p("Artix-7 adders use the dedicated CARRY4 primitive: 4 bits of carry per slice, chained vertically. A 32-bit adder needs 8 in a column; splitting it into 8-bit slices means breaking that chain at configurable boundaries, which is the central FPGA risk of NEXUS."),
      worked(`${r.campaign}: ${fmt(r.carry4)} CARRY4 primitives for ${fmt(r.lut)} LUTs`), cite(r)];
  }],
  ["Why stall counters do not add up", (rs) => {
    const r = rs.find((x) => x.source === "python_model" && x.workload === "mixed" && x.cycles && Object.keys(x).some((k) => k.startsWith("stall.")));
    if (!r) return null;
    const stalls = Object.entries(r).filter(([k, v]) => k.startsWith("stall.") && v > 0);
    const total = stalls.reduce((a, [, v]) => a + v, 0);
    return [p("The counters are overlapping events: in one cycle, the lane can be full and a result credit exhausted, and both counters advance. Their sum can exceed the cycle count, so they rank bottlenecks but must not be stacked into a cycle breakdown."),
      worked(`${r.mode}, mixed: ${stalls.map(([k, v]) => `${k.slice(6)} ${v}`).join(", ")}\nsum ${total} vs ${r.cycles} total cycles`), cite(r)];
  }],
  ["The thread-latency bound on IPC", (rs) => {
    const r = best(rs.filter((x) => x.source === "python_model" && x.latency_mean && x.ipc), (x) => x.ipc);
    if (!r) return null;
    const threads = r["config.threads"] ?? 8;
    return [p("Each thread has at most one operation in the backend. If an operation stays L cycles on average, a thread retires at most 1/L per cycle, so IPC ≤ threads / L however many slices are free."),
      worked(`${r.mode}, ${r.workload}: ${threads} threads / ${fmt(r.latency_mean)} cycles = ${fmt(threads / r.latency_mean)} upper bound\nobserved IPC ${fmt(r.ipc)}`),
      p("When observed IPC sits near this bound, more lanes or better packing cannot help; latency or outstanding operations per thread must change."), cite(r)];
  }],
  ["IPC is not throughput", async () => {
    const rows = await api("/api/datasets/perf_area").catch(() => []);
    const r = best(rows.filter((x) => x.est_mops), (x) => x.est_mops);
    if (!r) return [p("Operations per second = IPC × clock frequency. No configuration has both a model IPC and a single-clock implementation yet, so no throughput can be stated.")];
    return [p("IPC counts operations per cycle. Throughput per second also needs the clock, and a design that packs more per cycle may close timing at a lower frequency."),
      worked(`${r.mode}, ${r.workload}: IPC ${fmt(r.ipc)} × Fmax estimate ${fmt(r.fmax_est_mhz)} MHz = ${fmt(r.est_mops)} MOPS (estimated)`),
      p(r.timing === "pass" ? "This build met timing." : "This build did not meet timing; the Fmax estimate extrapolates and the throughput is not a qualified result."),
      h("p", { class: "small muted" }, "Sources: ", recordLink(r.model_id), " and ", recordLink(r.impl_id))];
  }],
];

const p = (text) => h("p", {}, text);
const worked = (text) => h("div", { class: "worked" }, text);
const cite = (r) => h("p", { class: "small muted" }, "Source: ", recordLink(r.id), " ", evidenceTag(r.evidence));
const best = (rows, key) => rows.reduce((a, b) => (a == null || key(b) > key(a) ? b : a), null);

export async function render(view) {
  const records = await loadRecords();
  const sections = await Promise.all(CONCEPTS.map(async ([title, build]) => {
    const body = await build(records);
    return h("section", { class: "concept" }, h("h2", {}, title),
      body || p("The records needed for this example do not exist yet."));
  }));
  view.append(
    h("div", { class: "page-head" }, h("div", {}, h("h1", {}, "Learning"),
      h("p", {}, "Concepts behind the measurements, worked through with this repository's own results. Numbers update as new records arrive."))),
    pane(null, {}, sections));
}

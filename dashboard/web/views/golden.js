import { h, clear, api, pane, table, num, fmt, short, statusTag, evidenceTag, recordLink, selectBox, labeled, button, message, loadRecords } from "../lib.js";
import { SERIES } from "../chart.js";

const WORKLOADS = ["narrow8", "narrow16", "full32", "mixed", "fragmentation", "shift", "dependent"];
const MODES = ["best_fit", "first_fit", "scalar", "fixed8", "fixed16", "fixed24"];
const TABS = [["vectors", "V1 test vectors"], ["timeline", "Execution timeline"], ["mac", "MAC C model"], ["agreement", "Cross-model agreement"]];

export async function render(view, args, query) {
  const tab = args[0] || "vectors";
  const body = h("div");
  view.append(
    h("div", { class: "page-head" }, h("div", {}, h("h1", {}, "Golden models"),
      h("p", {}, "Reference arithmetic comes from independent oracles (models/nexus.py execute, models/reference.c), never from the placement or issue logic they check. ",
        "Explicit mode supplies width hints; autonomous mode lets the detector decide."))),
    h("div", { class: "chart-tabs", style: { background: "#fff", border: "1px solid var(--line)", borderBottom: 0 } },
      TABS.map(([key, label]) => h("a", { class: `tab ${key === tab ? "active" : ""}`, href: `#/golden/${key}` }, label))),
    body);
  if (tab === "vectors") await vectors(body, query);
  else if (tab === "timeline") await timeline(body, query);
  else if (tab === "mac") await mac(body);
  else await agreement(body);
}

async function vectors(slot, query) {
  const state = { workload: query.workload || "mixed", offset: Number(query.offset || 0), mode: "best_fit" };
  const out = h("div");
  async function draw() {
    const data = await api(`/api/golden/vectors?workload=${state.workload}&offset=${state.offset}&limit=100`);
    const width = (n) => (n === 0 ? "shifter" : `${n * data.slice_width}b`);
    clear(out,
      h("div", { class: "metrics" },
        metricBox("Workload digest", short(data.workload_sha256, 16), "SHA-256 of the generated operations"),
        metricBox("Operations", fmt(data.operations), `seed ${data.seed}`),
        metricBox("Full-width under best-fit", fmt(data.summary.full_width), "comparisons, wide operands or failed proof"),
        metricBox("Explicit wider than autonomous", fmt(data.summary.explicit_wider), "a hint forced a wider lane")),
      table([
        num("index", "#"), num("thread", "Thr"), { key: "op", label: "Op", render: (r) => h("span", { class: "mono" }, r.op) },
        num("a_signed", "A", "", { render: (r) => h("span", { class: "mono", title: `0x${r.a.toString(16).padStart(8, "0")}` }, r.a_signed) }),
        num("b_signed", "B", "", { render: (r) => h("span", { class: "mono", title: `0x${r.b.toString(16).padStart(8, "0")}` }, r.b_signed) }),
        num("hint_bits", "Hint", "bits"),
        { key: "explicit", label: `Explicit (${state.mode})`, render: (r) => width(r.lengths[state.mode].explicit), value: (r) => r.lengths[state.mode].explicit },
        { key: "autonomous", label: `Autonomous (${state.mode})`, render: (r) => {
          const l = r.lengths[state.mode];
          return h("span", { class: l.autonomous !== l.explicit ? "st-warn" : "" }, width(l.autonomous));
        }, value: (r) => r.lengths[state.mode].autonomous },
        num("expected_signed", "Expected", "", { render: (r) => h("span", { class: "mono", title: `0x${r.expected.toString(16).padStart(8, "0")}` }, r.expected_signed) }),
        { key: "dependent", label: "Dep.", render: (r) => (r.dependent ? "yes" : "") },
      ], data.rows, { limit: 100 }),
      h("div", { class: "toolbar" },
        button("◀ Previous 100", () => { state.offset = Math.max(0, state.offset - 100); draw(); }, { disabled: state.offset === 0 }),
        h("span", { class: "muted" }, `${state.offset}–${Math.min(state.offset + 100, data.operations) - 1} of ${data.operations}`),
        button("Next 100 ▶", () => { state.offset += 100; draw(); }, { disabled: state.offset + 100 >= data.operations })));
  }
  slot.append(pane("Generated operations and expected results", { note: "benchmarks/backend.py workload(), seed 0x4E45585553" },
    h("div", { class: "toolbar" },
      labeled("Workload", selectBox(WORKLOADS, state.workload, (v) => { state.workload = v; state.offset = 0; draw(); })),
      labeled("Width decision for", selectBox(MODES, state.mode, (v) => { state.mode = v; draw(); }))),
    out));
  await draw();
}

function metricBox(label, value, sub) {
  return h("div", { class: "metric" }, h("div", { class: "label" }, label), h("div", { class: "value mono", style: { fontSize: "14px" } }, value), h("div", { class: "sub" }, sub));
}

// ------------------------------------------------------------ cycle-level timeline

async function timeline(slot, query) {
  const state = { workload: query.workload || "mixed", mode: query.mode || "best_fit", start: Number(query.start || 0), cycles: 48, operations: 512 };
  const out = h("div");
  async function draw() {
    clear(out, h("p", { class: "muted pad" }, "Running the cycle model…"));
    const data = await api(`/api/golden/timeline?workload=${state.workload}&mode=${state.mode}&start=${state.start}&cycles=${state.cycles}&operations=${state.operations}`)
      .catch((e) => ({ error: e.message }));
    if (data.error) return clear(out, message(data.error, "error"));
    clear(out, h("p", { class: "muted small pad" },
      `${data.operations} operations, ${data.total_cycles} cycles through drain, IPC ${fmt(data.ipc)} (simulated). `,
      `Each cell is one ${data.config.slice_width}-bit slice in one cycle; colour is the thread. Rows below mark the cycles in which a stall counter advanced.`),
    drawTimeline(data), h("div", { class: "toolbar" },
      button("◀ Earlier", () => { state.start = Math.max(0, state.start - state.cycles); draw(); }, { disabled: state.start === 0 }),
      h("span", { class: "muted" }, `cycles ${state.start}–${state.start + data.rows.length - 1}`),
      button("Later ▶", () => { state.start += state.cycles; draw(); }, { disabled: state.start + state.cycles >= data.total_cycles })));
  }
  slot.append(pane("Slice occupancy by cycle", { note: "Python cycle model replayed with the benchmark driver" },
    h("div", { class: "toolbar" },
      labeled("Workload", selectBox(WORKLOADS, state.workload, (v) => { state.workload = v; state.start = 0; draw(); })),
      labeled("Mode", selectBox(MODES, state.mode, (v) => { state.mode = v; draw(); })),
      labeled("Window", selectBox([24, 48, 96, 192], state.cycles, (v) => { state.cycles = Number(v); draw(); })),
      labeled("Operations", selectBox([128, 512, 2048], state.operations, (v) => { state.operations = Number(v); state.start = 0; draw(); }))),
    out));
  await draw();
}

function drawTimeline(data) {
  const ns = "http://www.w3.org/2000/svg";
  const { lanes, slices } = data.config;
  const stallKinds = ["lane", "credit", "shift", "ingress", "output"];
  const rowH = 16, label = 96, cw = Math.max(10, Math.min(26, Math.floor(1100 / Math.max(1, data.rows.length))));
  const sliceRows = lanes * slices, shiftRow = sliceRows, stallTop = sliceRows + 1.6;
  const width = label + data.rows.length * cw + 10, height = (stallTop + stallKinds.length) * rowH + 30;
  const svg = document.createElementNS(ns, "svg");
  svg.setAttribute("width", width);
  svg.setAttribute("height", height);
  svg.setAttribute("font-family", "system-ui, 'Segoe UI', sans-serif");
  const add = (tag, attrs, text) => {
    const n = document.createElementNS(ns, tag);
    for (const [k, v] of Object.entries(attrs)) n.setAttribute(k, v);
    if (text != null) n.textContent = text;
    svg.append(n);
    return n;
  };
  const y = (row) => 18 + row * rowH;
  for (let l = 0; l < lanes; l++) for (let s = 0; s < slices; s++) {
    const row = l * slices + s;
    add("text", { x: 4, y: y(row) + 11, "font-size": 10.5, fill: "#5f6670" }, `lane ${l} · slice ${s}`);
    add("rect", { x: label, y: y(row), width: data.rows.length * cw, height: rowH, fill: s % 2 ? "#fafbfc" : "#fff" });
  }
  add("text", { x: 4, y: y(shiftRow) + 11, "font-size": 10.5, fill: "#5f6670" }, "shifter");
  stallKinds.forEach((kind, i) => add("text", { x: 4, y: y(stallTop + i) + 11, "font-size": 10.5, fill: "#5f6670" }, `${kind} stall`));
  data.rows.forEach((row, i) => {
    const x = label + i * cw;
    if (row.cycle % 8 === 0) {
      add("line", { x1: x, x2: x, y1: 14, y2: y(stallTop + stallKinds.length), stroke: "#e7e9ec" });
      add("text", { x: x + 2, y: 11, "font-size": 10, fill: "#8b9199" }, row.cycle);
    }
    let shifts = 0;
    for (const p of row.issued) {
      const top = p.length === 0 ? y(shiftRow) + shifts++ * 3 : y(p.lane * slices + p.start);
      const rect = add("rect", { x: x + 0.5, y: top + 0.5, width: cw - 1, height: (p.length || 1) * rowH - 1, rx: 1,
        fill: SERIES[p.thread % SERIES.length], "fill-opacity": 0.85 });
      const title = document.createElementNS(ns, "title");
      title.textContent = `cycle ${row.cycle}: ${p.op} thread ${p.thread} tag ${p.tag}, ${p.length ? `${p.length} slice(s) at lane ${p.lane} slice ${p.start}` : "shifter"}`;
      rect.append(title);
      if (cw >= 22 && p.length) add("text", { x: x + 3, y: top + 11, "font-size": 9, fill: "#fff" }, p.op.slice(0, 3));
    }
    row.stalls.forEach((kind) => {
      const k = stallKinds.indexOf(kind);
      if (k >= 0) add("rect", { x: x + 1, y: y(stallTop + k) + 4, width: cw - 2, height: rowH - 8, fill: "#c62828", "fill-opacity": 0.7 });
    });
  });
  const legend = h("div", { class: "legend-row" }, "Thread colour:", Array.from({ length: 8 }, (_, t) =>
    h("span", {}, h("span", { class: "sw", style: { background: SERIES[t], borderColor: SERIES[t] } }), `T${t}`)));
  return h("div", {}, h("div", { class: "wave pad" }, svg), legend);
}

// ------------------------------------------------------------ MAC C model

async function mac(slot) {
  const records = (await loadRecords()).filter((r) => r.source === "c_model" && r.block === "MAC");
  if (!records.length) {
    slot.append(pane("MAC C-model records", {}, message("No MAC C-model records ingested. Run the MAC C-model template or `python -m benchmarks.mac <dir>` in WSL.", "info")));
    return;
  }
  const order = ["B2", "B3", "B3b", "B4", "B4d", "B5"];
  const archs = order.filter((a) => records.some((r) => r.architecture === a));
  const workloads = [...new Set(records.map((r) => r.workload))].sort((a, b) => a.localeCompare(b, undefined, { numeric: true }));
  const rows = workloads.map((w) => ({ workload: w, cells: Object.fromEntries(archs.map((a) => [a, records.find((r) => r.workload === w && r.architecture === a)])) }));
  slot.append(pane("Cycles including drain, per MAC configuration", { note: `${records.length} records · 2,048 MACs each, all responses and 32 final sums checked` },
    table([{ key: "workload", label: "Workload" }, ...archs.map((a) => num(a, a, "", {
      value: (r) => r.cells[a]?.cycles, render: (r) => (r.cells[a] ? recordLink(r.cells[a].id, fmt(r.cells[a].cycles)) : h("span", { class: "muted", title: "Configuration does not support this workload; excluded, not zero" }, "unsupported")),
    }))], rows),
    h("p", { class: "muted small pad" }, "B2 four fixed 4×4 · B3 one fixed 8×8 · B3b four 8×8 · B4 explicit legal plan · B4d width hints · B5 autonomous. ",
      "Identical cycle counts for B4/B4d/B5 mean equal grouping, not equal hardware cost.")));
}

// ------------------------------------------------------------ agreement

async function agreement(slot) {
  const [manifest, records] = await Promise.all([api("/api/golden/manifest"), loadRecords()]);
  const sims = records.filter((r) => r.source === "rtl_sim");
  const failing = sims.filter((r) => r.status !== "pass");
  const board = records.filter((r) => r.source === "board");
  slot.append(
    pane("Frozen V1 manifest", { note: `benchmarks/v1_manifest.json · seed ${manifest.seed} · ${manifest.operations} operations` },
      table([
        { key: "workload", label: "Workload" },
        { key: "generator_matches", label: "Generator", render: (r) => statusTag(r.generator_matches ? "pass" : "fail", r.generator_matches ? "Regenerated workload matches the frozen digest" : `now ${r.regenerated_sha256}`) },
        { key: "workload_sha256", label: "Workload digest", render: (r) => h("span", { class: "mono", title: r.workload_sha256 }, short(r.workload_sha256, 12)) },
        num("records", "Records"), num("result_matches", "Result digest matches"),
        { key: "discrepancies", label: "Discrepancies", render: (r) => (r.discrepancies.length
          ? h("span", { class: "st st-bad" }, r.discrepancies.map((d) => recordLink(d.id, d.id.slice(0, 18)))) : h("span", { class: "muted" }, "none")) },
      ], manifest.workloads)),
    pane("RTL simulation against the reference", { note: "cocotb compares every response and counter with the Python or C model" },
      failing.length ? table([{ key: "id", label: "Record", render: (r) => recordLink(r.id) }, { key: "block", label: "Block" }, { key: "campaign", label: "Campaign" },
        { key: "status", label: "Status", render: (r) => statusTag(r.status) }, num("failures", "Failed tests")], failing)
        : message(`All ${sims.length} ingested RTL regressions pass. A failure would list its test cases and replay seed here.`, "info")),
    pane("Board against the reference", { note: "MAC lab runs: every response compared with the dashboard reference" },
      board.length ? table([{ key: "id", label: "Record", render: (r) => recordLink(r.id) }, { key: "ev", label: "Ev.", render: (r) => evidenceTag(r.evidence) },
        { key: "build_id", label: "Build ID" }, { key: "status", label: "Status", render: (r) => statusTag(r.status) }, num("mismatches", "Mismatches"), num("cycles", "Cycles")], board)
        : message("No board runs recorded yet. Use the Hardware lab once an image is programmed.", "info")));
}

import { h, clear, api, pane, table, num, fmt, statusTag, recordLink, selectBox, labeled, button, message, loadRecords, guard } from "../lib.js";

export async function render(view, args, query) {
  const records = (await loadRecords(true)).filter((r) => r.source === "rtl_sim" || (r.kind === "hwflow" && r.tests != null));
  const campaigns = [...new Set(records.map((r) => r.campaign))].sort();
  const state = { campaign: query.campaign || campaigns.find((c) => c === "v1") || campaigns[0] || "" };
  const matrix = h("div"), cases = h("div"), waves = h("div");

  function draw() {
    const rows = records.filter((r) => r.campaign === state.campaign);
    const passed = rows.filter((r) => r.status === "pass").length;
    clear(matrix, h("div", { class: "metrics" },
      metric("Configurations", rows.length), metric("Passing", passed, passed === rows.length ? "ok" : "bad"),
      metric("Test cases", rows.reduce((a, r) => a + (r.tests || 0), 0)), metric("Failed cases", rows.reduce((a, r) => a + (r.failures || 0), 0), rows.some((r) => r.failures) ? "bad" : "ok"),
      metric("Simulated time", `${fmt(rows.reduce((a, r) => a + (r.sim_time_ns || 0), 0) / 1000)} µs`)),
    table([
      { key: "block", label: "Block" }, { key: "build_dir", label: "Configuration", render: (r) => h("span", { class: "mono" }, r.build_dir || "—") },
      { key: "config", label: "Parameters", render: (r) => h("span", { class: "small muted" }, Object.entries(r.config || {}).map(([k, v]) => `${k}=${v}`).join(" ")) },
      { key: "status", label: "Status", render: (r) => statusTag(r.status) }, num("tests", "Tests"), num("failures", "Failed"),
      num("seed", "Seed", "", { render: (r) => h("span", { class: "mono" }, r.seed ?? "—") }), num("sim_time_ns", "Sim time", "ns"), num("wall_s", "Wall", "s"),
      { key: "id", label: "", render: (r) => recordLink(r.id, "details") },
    ], rows, { onRow: (r) => showCases(r), rowClass: (r) => (r.status === "pass" ? "" : "bad") }));
  }

  async function showCases(r) {
    const full = await api(`/api/records/${encodeURIComponent(r.id)}`);
    clear(cases, pane(`Test cases · ${full.build_dir || full.block}`, { note: `campaign ${full.campaign} · random seed ${full.seed ?? "unknown"}` },
      table([{ key: "name", label: "Test" }, { key: "status", label: "Status", render: (t) => statusTag(t.status) },
        num("sim_time_ns", "Sim time", "ns"), num("time_s", "Wall", "s"),
        { key: "file", label: "Source", render: (t) => (t.file ? h("span", { class: "mono small" }, `${t.file.split("/").pop()}:${t.line}`) : "—") },
        { key: "message", label: "Failure message", render: (t) => (t.message ? h("pre", { class: "code" }, t.message) : "") }], full.testcases || []),
      h("p", { class: "muted small pad" }, "Replay with the same seed: COCOTB_RANDOM_SEED=", h("span", { class: "mono" }, full.seed ?? "?"),
        " make -C sim TARGET=… (parameters as above).")));
  }

  view.append(
    h("div", { class: "page-head" }, h("div", {}, h("h1", {}, "Regression"),
      h("p", {}, "cocotb + Verilator results ingested from JUnit files, one record per RTL configuration. Each campaign is one regression build root.")),
      h("div", { class: "actions" }, h("a", { class: "btn", href: "#/jobs", style: { lineHeight: "24px" } }, "Run a simulation…"))),
    pane("Regression by configuration", { actions: labeled("Campaign", selectBox(campaigns, state.campaign, (v) => { state.campaign = v; draw(); })) }, matrix),
    cases,
    h("div", { class: "cols", style: { marginTop: "12px" } },
      pane("Functional coverage", {}, coverage(records)),
      pane("Assertions", {}, message("No SystemVerilog assertions in rtl/. Checking happens in the cocotb scoreboards against the reference models. Candidate properties from the specification: partition isolation, no duplicate grant, tagged commit, credit safety.", "info"))),
    waves);
  draw();
  await waveforms(waves);
}

function metric(label, value, tone) {
  return h("div", { class: "metric" }, h("div", { class: "label" }, label), h("div", { class: `value ${tone ? `st-${tone}` : ""}` }, fmt(value)));
}

function coverage(records) {
  const withCoverage = records.filter((r) => r.metrics && r.metrics["coverage.line_percent"] != null);
  if (withCoverage.length) {
    return table([{ key: "id", label: "Record", render: (r) => recordLink(r.id) }, num("cov", "Line coverage", "%", { value: (r) => r.metrics["coverage.line_percent"], render: (r) => fmt(r.metrics["coverage.line_percent"]) })], withCoverage);
  }
  return message("No coverage database has been ingested. The tests are directed, exhaustive for small widths and seeded random, but no covergroups or Verilator line coverage are collected. Enable coverage in an hwflow stage to populate this.", "info");
}

// ------------------------------------------------------------ waveform viewer

async function waveforms(slot) {
  const found = (await guard(api("/api/waveforms"))) || [];
  const state = { path: found.find((f) => f.exists)?.path || "", signals: [], selected: [], data: null, t0: 0, t1: null, cursor: null };
  const picker = h("div"), plot = h("div", { class: "wave" }), readout = h("div", { class: "chart-inspector" });

  async function open() {
    if (!state.path) return;
    hint.remove();
    const meta = await api(`/api/vcd?path=${encodeURIComponent(state.path)}`).catch((e) => ({ error: e.message }));
    if (meta.error) return clear(picker, message(meta.error, "error"));
    state.signals = meta.signals;
    state.selected = meta.signals.filter((s) => !/^[A-Z_]+(\[|$)/.test(s.name.split(".").pop())).slice(0, 8).map((s) => s.name);
    drawPicker();
    await load();
  }

  function drawPicker() {
    const search = h("input", { type: "search", placeholder: "Filter signals", style: { width: "100%" }, oninput: () => list.update() });
    const list = h("div", { class: "multi-list", style: { maxHeight: "320px" } });
    list.update = () => clear(list, state.signals.filter((s) => s.name.toLowerCase().includes(search.value.toLowerCase())).map((s) =>
      h("label", {}, h("input", { type: "checkbox", checked: state.selected.includes(s.name), onchange: (e) => {
        state.selected = e.target.checked ? [...state.selected, s.name] : state.selected.filter((n) => n !== s.name);
        load();
      } }), h("span", { class: "mono small" }, s.name), h("span", { class: "unit" }, ` ${s.width}b`))));
    list.update();
    clear(picker, search, list);
  }

  async function load() {
    if (!state.selected.length) { clear(plot, h("p", { class: "muted pad" }, "Select signals.")); return; }
    const data = await api(`/api/vcd?path=${encodeURIComponent(state.path)}&signals=${encodeURIComponent(state.selected.join(","))}`)
      .catch((e) => ({ error: e.message }));
    if (data.error) return clear(plot, message(data.error, "error"));
    state.data = data;
    if (state.t1 == null || state.t1 > data.end) { state.t0 = 0; state.t1 = Math.min(data.end, Math.max(1, data.end / 16)); }
    draw();
  }

  function draw() {
    const { data } = state;
    const ns = "http://www.w3.org/2000/svg";
    const label = 220, rowH = 26, width = Math.max(700, plot.clientWidth - 24 || 900), span = Math.max(1, state.t1 - state.t0);
    const x = (t) => label + ((t - state.t0) / span) * (width - label - 8);
    const svg = document.createElementNS(ns, "svg");
    svg.setAttribute("width", width);
    svg.setAttribute("height", state.selected.length * rowH + 26);
    svg.setAttribute("font-family", "ui-monospace, Consolas, monospace");
    const add = (tag, attrs, text) => {
      const n = document.createElementNS(ns, tag);
      for (const [k, v] of Object.entries(attrs)) n.setAttribute(k, v);
      if (text != null) n.textContent = text;
      svg.append(n);
      return n;
    };
    for (let i = 0; i <= 8; i++) {
      const t = state.t0 + (span * i) / 8;
      add("line", { x1: x(t), x2: x(t), y1: 14, y2: state.selected.length * rowH + 20, stroke: "#eceef1" });
      add("text", { x: x(t) + 2, y: 10, "font-size": 9.5, fill: "#8b9199" }, `${fmt(t)}`);
    }
    state.selected.forEach((name, i) => {
      const sig = data.signals.find((s) => s.name === name);
      const top = 18 + i * rowH, mid = top + rowH / 2 - 2, hi = top + 4, lo = top + rowH - 8;
      add("text", { x: 4, y: mid + 4, "font-size": 11, fill: "#1b1f23" }, name.length > 30 ? `…${name.slice(-29)}` : name);
      const changes = data.changes[name];
      const visible = [];
      for (let k = 0; k < changes.length; k++) {
        const [t, v] = changes[k], next = k + 1 < changes.length ? changes[k + 1][0] : data.end;
        if (next < state.t0 || t > state.t1) continue;
        visible.push([Math.max(t, state.t0), Math.min(next, state.t1), v]);
      }
      for (const [a, b, v] of visible) {
        const xa = x(a), xb = x(b), unknown = /[xz]/i.test(v);
        const color = unknown ? "#c62828" : "#1f5fbf";
        if (sig.width === 1) {
          const yv = v === "1" ? hi : v === "0" ? lo : mid;
          add("line", { x1: xa, x2: xb, y1: yv, y2: yv, stroke: color, "stroke-width": 1.5 });
          add("line", { x1: xa, x2: xa, y1: hi, y2: lo, stroke: color, "stroke-width": 0.8, "stroke-opacity": 0.5 });
        } else {
          add("path", { d: `M${xa},${mid} L${xa + 3},${hi} L${xb - 3},${hi} L${xb},${mid} L${xb - 3},${lo} L${xa + 3},${lo} Z`,
            fill: unknown ? "#fdecec" : "#eef4fc", stroke: color, "stroke-width": 1 });
          const text = busValue(v, sig.width);
          if (xb - xa > text.length * 6.5 + 8) add("text", { x: xa + 5, y: mid + 4, "font-size": 10.5, fill: "#1b1f23" }, text);
        }
      }
    });
    if (state.cursor != null) add("line", { x1: x(state.cursor), x2: x(state.cursor), y1: 14, y2: state.selected.length * rowH + 20, stroke: "#c62828" });
    svg.addEventListener("mousemove", (event) => {
      const box = svg.getBoundingClientRect();
      const px = event.clientX - box.left;
      if (px < label) return;
      const t = state.t0 + ((px - label) / (width - label - 8)) * span;
      clear(readout, h("strong", {}, `t = ${fmt(Math.round(t))} ${data.timescale}`), " · ",
        state.selected.map((name, i) => {
          const changes = data.changes[name];
          let value = "?";
          for (const [ct, v] of changes) { if (ct <= t) value = v; else break; }
          const sig = data.signals.find((s) => s.name === name);
          return [i ? " · " : "", h("span", { class: "mono" }, `${name.split(".").pop()}=${sig.width === 1 ? value : busValue(value, sig.width)}`)];
        }));
    });
    svg.addEventListener("click", (event) => {
      const box = svg.getBoundingClientRect();
      state.cursor = state.t0 + ((event.clientX - box.left - label) / (width - label - 8)) * span;
      draw();
    });
    clear(plot, svg);
  }

  const zoom = (factor) => {
    if (!state.data) return;
    const center = state.cursor ?? (state.t0 + state.t1) / 2, span = Math.max(1, (state.t1 - state.t0) * factor);
    state.t0 = Math.max(0, center - span / 2);
    state.t1 = Math.min(state.data.end, state.t0 + span);
    draw();
  };
  const pan = (fraction) => {
    if (!state.data) return;
    const span = state.t1 - state.t0;
    state.t0 = Math.min(Math.max(0, state.t0 + span * fraction), Math.max(0, state.data.end - span));
    state.t1 = state.t0 + span;
    draw();
  };

  const hint = found.length ? h("span") : message("No waveform has been captured yet. Queue an rtl-sim job with trace = 1; its VCD is attached to the resulting record.", "info");
  const pathInput = h("input", { value: state.path, placeholder: "Absolute path to a .vcd inside the repository or a scan root", style: { width: "520px" } });
  slot.append(pane("Waveforms", { note: "VCD from Verilator (rtl-sim template with trace = 1)" },
    h("div", { class: "toolbar" },
      found.length ? labeled("Recorded", selectBox([["", "—"], ...found.map((f) => [f.path, `${f.block} · ${f.path.split(/[\\/]/).slice(-3).join("/")}${f.exists ? "" : " (missing)"}`])],
        state.path, (v) => { state.path = v; pathInput.value = v; open(); })) : null,
      labeled("File", pathInput), button("Open", () => { state.path = pathInput.value.trim(); open(); }),
      button("Zoom in", () => zoom(0.5)), button("Zoom out", () => zoom(2)), button("◀", () => pan(-0.5)), button("▶", () => pan(0.5)),
      button("Fit", () => { if (state.data) { state.t0 = 0; state.t1 = state.data.end; draw(); } })),
    hint,
    h("div", { class: "split", style: { gridTemplateColumns: "280px minmax(0,1fr)", gap: "0" } }, h("div", { style: { borderRight: "1px solid var(--line-soft)", padding: "6px" } }, picker), h("div", {}, plot, readout))));
  if (state.path) await open();
}

function busValue(value, width) {
  if (/[xz]/i.test(value)) return value.length > 8 ? `${value.slice(0, 8)}…` : value;
  const n = BigInt(`0b${value || "0"}`);
  return width > 4 ? `0x${n.toString(16)}` : n.toString(2).padStart(width, "0");
}

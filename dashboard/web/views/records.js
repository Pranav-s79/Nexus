import { h, clear, api, loadRecords, pane, table, num, fmt, evidenceTag, statusTag, timingTag, recordLink, selectBox, button, toast, guard } from "../lib.js";

export async function render(view, args, query) {
  let records = await loadRecords(true);
  const state = { q: query.q || "", source: query.source || "", status: query.status || "", campaign: query.campaign || "" };
  const results = h("div");
  const fileInput = h("input", { type: "file", accept: ".json", style: { display: "none" }, onchange: importFile });

  async function importFile() {
    const file = fileInput.files[0];
    if (!file) return;
    const content = JSON.parse(await file.text());
    const result = await guard(api("/api/import", { method: "POST", body: content }));
    if (result) {
      toast(`Imported ${result.added.length} records${result.errors.length ? `; ${result.errors.length} rejected: ${result.errors[0]}` : ""}`,
        result.errors.length ? "error" : "info");
      records = await loadRecords(true);
      draw();
    }
    fileInput.value = "";
  }

  async function ingest() {
    const result = await guard(api("/api/ingest", { method: "POST" }));
    if (result) {
      toast(`Scan finished: ${result.added} new, ${result.unchanged} unchanged, ${result.duplicates} duplicates, ${result.errors.length} errors`);
      records = await loadRecords(true);
      draw();
    }
  }

  const values = (key) => ["", ...new Set(records.map((r) => r[key]).filter(Boolean))].sort();
  function draw() {
    const q = state.q.toLowerCase();
    const rows = records.filter((r) => (!state.source || r.source === state.source) && (!state.status || r.status === state.status)
      && (!state.campaign || r.campaign === state.campaign)
      && (!q || [r.id, r.block, r.workload, r.architecture, r.campaign, r.mode].some((v) => v && String(v).toLowerCase().includes(q))));
    clear(results, table([
      { key: "id", label: "Record", render: (r) => recordLink(r.id) },
      { key: "evidence", label: "Ev.", render: (r) => evidenceTag(r.evidence) },
      { key: "source", label: "Source" }, { key: "block", label: "Block" }, { key: "workload", label: "Workload" },
      { key: "architecture", label: "Config" }, { key: "campaign", label: "Campaign" },
      { key: "status", label: "Status", render: (r) => statusTag(r.status) },
      { key: "timing", label: "Timing", render: (r) => (r.timing == null ? h("span", { class: "muted" }, "—") : timingTag(r)) },
      num("ipc", "IPC"), num("lut", "LUT"), num("wns_ns", "WNS", "ns"), num("tests", "Tests"),
    ], rows, { empty: "No records match.", limit: 1000 }));
  }

  view.append(
    h("div", { class: "page-head" }, h("div", {}, h("h1", {}, "Records"),
      h("p", {}, "One record is one workload measured by one evidence source. Records are immutable JSON files under results/records; raw artifacts stay where the tools wrote them.")),
      h("div", { class: "actions" }, button("Scan for new artifacts", ingest, { title: "Parse configured scan roots" }),
        button("Import run file…", () => fileInput.click(), { title: "Schema-v1 run file from a C model, board run or other tool" }), fileInput)),
    pane(null, {},
      h("div", { class: "toolbar" },
        h("input", { type: "search", value: state.q, placeholder: "Filter by id, block, workload, config, campaign", style: { width: "320px" },
          oninput: (e) => { state.q = e.target.value; draw(); } }),
        selectBox(values("source").map((v) => [v, v || "all sources"]), state.source, (v) => { state.source = v; draw(); }),
        selectBox(values("status").map((v) => [v, v || "all statuses"]), state.status, (v) => { state.status = v; draw(); }),
        selectBox(values("campaign").map((v) => [v, v || "all campaigns"]), state.campaign, (v) => { state.campaign = v; draw(); })),
      results));
  draw();
}

import { h, clear, api, pane, table, num, fmt, kv, statusTag, timingTag, recordLink, fileLink, selectBox, labeled, button, message, toast, guard } from "../lib.js";

// The FIRST_LAB single-operation example; the spec §4 MAC example is the second preset.
const EXAMPLES = {
  "First lab (one MAC)": { schema_version: 1, name: "first-lab", signedness: "unsigned", mode: "autonomous",
    operations: [{ tag: 1, op: "mac", thread: 0, acc: 0, a: 19, b: 35 }] },
  "Mixed 4×4 and 8×8": { schema_version: 1, name: "mixed-mac", signedness: "signed", mode: "autonomous",
    operations: [
      { tag: 1, op: "mac", thread: 0, acc: 0, a: 4, b: 8 }, { tag: 2, op: "mac", thread: 1, acc: 0, a: -2, b: -2 },
      { tag: 3, op: "mac", thread: 2, acc: 1, a: 3, b: 1 }, { tag: 4, op: "mac", thread: 3, acc: 0, a: 1, b: 3 },
      { tag: 5, op: "mac", thread: 0, acc: 1, a: 19, b: 35 }] },
};

export async function render(view) {
  const status = await api("/api/lab");
  const editor = h("textarea", { class: "mono", rows: 18, spellcheck: false, style: { width: "100%" } },
    JSON.stringify(EXAMPLES["First lab (one MAC)"], null, 2));
  const check = h("div"), frames = h("div"), outcome = h("div");
  const parse = () => {
    try { return JSON.parse(editor.value); } catch (e) { clear(check, message(`Not valid JSON: ${e.message}`, "error")); return null; }
  };

  async function validate(save) {
    const content = parse();
    if (!content) return null;
    const result = await guard(api("/api/lab/validate", { method: "POST", body: { content, save, name: content.name } }));
    if (!result) return null;
    clear(check, result.valid
      ? message(`Valid: ${result.operations} operations.${result.saved_as ? ` Saved as ${result.saved_as}` : ""}`, "info")
      : message(result.errors.join("\n"), "error"),
    result.valid ? table([num("tag", "Tag"), { key: "op", label: "Op" }, { key: "key", label: "Accumulator", render: (r) => h("span", { class: "mono" }, r.key || "—") },
      num("product", "Product"), num("state", "Expected state", "", { render: (r) => (r.error ? statusTag("fail", r.error) : h("span", { class: "mono" }, fmt(r.state_signed ?? r.result_signed ?? r.state))) }),
      { key: "min_mode", label: "Narrowest mode" }], result.results) : null,
    result.valid ? h("p", { class: "muted small pad" }, `Expected values from the ${result.oracle}.`) : null);
    return result.valid ? content : null;
  }

  async function preview() {
    const content = await validate(false);
    if (!content) return;
    const data = await guard(api("/api/lab/frames", { method: "POST", body: { content } }));
    if (!data) return;
    clear(frames, h("p", { class: "muted small pad" }, data.note),
      h("pre", { class: "code" }, [`RESET  ${data.reset}`, ...data.batches.flatMap((b, i) => [
        i ? "NEXT   (sent between batches)" : null, ...b.load.map((f, k) => `LOAD   ${f}   # entry ${b.first + k}`), `RUN    ${b.run}`, "GET    × completions"])]
        .filter(Boolean).join("\n")));
  }

  // Run controls
  const port = selectBox([["", status.ports.length ? "— choose —" : "no ports detected"], ...status.ports.map((p) => [p.port, `${p.port} (${p.device})`])], "", () => {});
  const image = selectBox([["", "— not recorded —"], ...status.images.map((r) => [r.id, `${r.campaign} · ${r.timing === "pass" ? "timing met" : "timing failed"}`])], "", () => {});
  const buildId = h("input", { placeholder: "e.g. 4E580001", size: 10, class: "mono" });
  const clock = h("input", { type: "number", step: "any", min: 0, placeholder: "MHz", style: { width: "90px" } });
  const basis = h("input", { placeholder: "e.g. 100 MHz board oscillator, routed build met timing", style: { width: "340px" } });

  async function run() {
    const content = await validate(false);
    if (!content) return;
    clear(outcome, h("p", { class: "muted pad" }, "Running on the board…"));
    const data = await api("/api/lab/run", { method: "POST", body: { content, port: port.value, implementation: image.value || null,
      build_id: buildId.value.trim() || null, clock_mhz: Number(clock.value), clock_basis: basis.value } }).catch((e) => ({ error: e.message }));
    if (data.error) return clear(outcome, message(data.error, "error"));
    const r = data.result;
    toast(`Board record ${data.record} saved`);
    clear(outcome, kv([["Record", recordLink(data.record)], ["Build ID", `0x${r.build_id.toString(16).padStart(8, "0")}`],
      ["Core cycles", r.cycles], ["Mismatches", r.mismatches.length], ["Missing tags", r.missing_tags.join(", ") || "none"]]),
    r.mismatches.length ? table([num("tag", "Tag"), num("result", "Board"), { key: "problem", label: "Problem" }], r.mismatches) : null,
    table([num("index", "#"), num("tag", "Tag"), num("context", "Ctx"), num("result", "Result"),
      { key: "flags", label: "Flags", render: (x) => [x.error ? "error" : "", x.wide ? "wide" : ""].filter(Boolean).join(" ") || "—" }], r.responses),
    h("details", { class: "pad" }, h("summary", {}, `Transcript (${r.transcript.length} frames)`),
      h("pre", { class: "code" }, r.transcript.map((t) => `> ${t.tx}\n< ${t.rx}`).join("\n"))));
  }

  const linkProblem = status.link_unavailable || (status.ports.length ? null : "No USB-UART port is visible. Connect the Basys 3 and reload.");
  view.append(
    h("div", { class: "page-head" }, h("div", {}, h("h1", {}, "Hardware lab"),
      h("p", {}, "Upload a MAC workload, check it against the reference, preview the exact frames, then replay it on the Basys 3 over protocol v1 (115200 8N1). ",
        "Board runs become measured records only with a recorded clock and its basis."))),
    h("div", { class: "split wide-side" },
      pane("Workload", { actions: [labeled("Example", selectBox(Object.keys(EXAMPLES), "", (v) => { editor.value = JSON.stringify(EXAMPLES[v], null, 2); })),
        status.workloads.length ? labeled("Saved", selectBox(["", ...status.workloads], "", async (v) => {
          if (v) editor.value = JSON.stringify(await api(`/api/lab/workload?name=${encodeURIComponent(v)}`), null, 2);
        })) : null,
        h("label", { class: "btn" }, "Open file…", h("input", { type: "file", accept: ".json", hidden: true, onchange: async (e) => {
          const file = e.target.files[0];
          if (file) editor.value = await file.text();
        } }))] },
        h("div", { class: "pad" }, editor),
        h("div", { class: "toolbar" }, button("Validate", () => validate(false)), button("Validate and save", () => validate(true)), button("Preview frames", preview)),
        check, frames),
      h("div", {},
        pane("Link", {},
          linkProblem ? message(linkProblem, "warn") : null,
          h("div", { class: "form pad" },
            labeled("Serial port", port), labeled("Programmed image", image, "The routed build whose bitstream is on the board; its timing is attached to the record."),
            labeled("Expected build ID", buildId, "Optional; RESET returns it and the run stops on a mismatch."),
            labeled("Core clock", clock), labeled("Clock basis", basis, "How the clock was established. Required.")),
          h("div", { class: "toolbar" }, button("Run on board", run, { primary: true, disabled: Boolean(status.link_unavailable) }))),
        pane("Protocol", {}, h("ul", { class: "tight" }, h("li", {}, fileLink(status.protocol, "TRANSPORT.md (frame format and commands)")),
          h("li", {}, fileLink(status.lab_guide, "FIRST_LAB.md (hands-on procedure)"))),
          h("p", { class: "small muted" }, "18-byte frames: A5 01 0C cmd seq payload[12] xor. RESET 0, LOAD 1, RUN 2, GET 3, NEXT 4; FF rejects. One frame outstanding.")),
        pane("Bitstream images", {}, table([{ key: "campaign", label: "Build", render: (r) => recordLink(r.id, r.campaign) },
          { key: "timing", label: "Timing", render: timingTag }, num("wns_ns", "WNS", "ns"), num("whs_ns", "WHS", "ns")], status.images,
        { empty: "No bitstream has been ingested. Build one with fpga/mac_board.tcl." })))),
    pane("Run result", {}, outcome));
  clear(outcome, h("p", { class: "muted pad" }, "No run in this session. Board records appear under Records with evidence MEAS."));
}

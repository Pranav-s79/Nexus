import { h, clear, api, pane, kv, table, num, fmt, field, short, evidenceTag, statusTag, timingTag, qualifiedTag, recordLink, fileLink, message, button, download } from "../lib.js";

const SKIP = new Set(["id", "unknown", "qualification", "artifacts", "paths", "testcases", "resources", "primitives", "drc", "config",
  "stalls", "metrics", "tools", "commands", "command", "check_timing", "width_histogram", "metric_units", "host", "notes"]);

export async function render(view, [id]) {
  const record = await api(`/api/records/${encodeURIComponent(id)}`);
  const numbers = Object.entries(record).filter(([k, v]) => !SKIP.has(k) && typeof v === "number" && field(k).type === "number");
  const identity = Object.entries(record).filter(([k, v]) => !SKIP.has(k) && (typeof v !== "number" || field(k).type !== "number") && typeof v !== "object");
  const unknown = Object.entries(record.unknown || {});
  const artifactBox = h("div", {}, h("p", { class: "muted pad" }, "Checking artifact hashes…"));

  view.append(
    h("div", { class: "page-head" }, h("div", {},
      h("h1", { class: "mono" }, record.id),
      h("p", {}, evidenceTag(record.evidence), " ", statusTag(record.status), " ",
        record.timing != null ? ["timing ", timingTag(record), " "] : null, qualifiedTag(record), " ",
        h("span", { class: "muted" }, [record.block, record.workload, record.architecture, record.campaign].filter(Boolean).join(" · ")))),
      h("div", { class: "actions" }, button("Download JSON", () => download(`${record.id}.json`, JSON.stringify(record, null, 2), "application/json")))),
    record.demo ? message("Demonstration record: never treated as a measurement.", "warn") : null,
    h("div", { class: "cols" },
      pane("Measurements and derived values", { note: "units from the field catalog; unknown is not zero" },
        table([{ key: 0, label: "Quantity", render: ([k]) => h("span", { title: field(k).desc || k }, field(k).label) },
          num(1, "Value", "", { render: ([, v]) => fmt(v), value: ([, v]) => v }), { key: 2, label: "Unit", render: ([k]) => h("span", { class: "muted" }, field(k).unit || "") }],
        numbers),
        unknown.length ? h("div", { class: "pad" }, h("h3", {}, "Not computed"), kv(unknown.map(([k, why]) => [field(k).label, why]))) : null),
      pane("Identity and provenance", {},
        kv([...identity.map(([k, v]) => [field(k).label || k, k.endsWith("sha256") || k === "commit" ? h("span", { class: "mono", title: v }, short(v, 16)) : v]),
          ...Object.entries(record.tools || {}).map(([k, v]) => [`tool: ${k}`, v]),
          record.host ? ["host", `${record.host.os} ${record.host.release} · Python ${record.host.python}`] : null]),
        record.notes ? h("p", { class: "muted" }, record.notes) : null),
    ),
    h("div", { class: "cols", style: { marginTop: "12px" } },
      pane("Qualification", { note: "a successful hardware configuration needs all of these" },
        record.qualified ? message("Qualified: implementation evidence, correct and timing closed.", "info")
          : h("ul", {}, (record.qualification || []).map((reason) => h("li", {}, reason))),
        record.linked_verification ? kv([["linked verification", recordLink(record.linked_verification)]]) : null),
      record.config ? pane("Configuration", {}, kv(Object.entries(record.config).map(([k, v]) => [k, v]))) : null,
      record.stalls ? pane("Stall counters", { note: "overlapping: one cycle can count in several" },
        kv(Object.entries(record.stalls).map(([k, v]) => [k, v == null ? "unknown" : `${fmt(v)} cycles${record.cycles ? ` (${fmt(100 * v / record.cycles)} % of cycles)` : ""}`]))) : null,
    ),
    record.command ? pane("Reproduce", { note: `job ${record.job}` }, h("div", { class: "pad cmd" }, h("pre", { class: "code" }, record.command.map(quote).join(" ")))) : null,
    pane("Artifacts", { note: "SHA-256 recorded at ingestion, rechecked now" }, artifactBox),
    record.paths?.length ? pane("Critical paths", { actions: h("a", { href: `#/fpga/${record.id}` }, "Inspect in FPGA view") },
      table([num("slack_ns", "Slack", "ns"), { key: "source", label: "Source", render: (p) => h("span", { class: "mono" }, p.source) },
        { key: "destination", label: "Destination", render: (p) => h("span", { class: "mono" }, p.destination) },
        num("data_path_ns", "Data path", "ns"), num("route_ns", "Route", "ns"), num("logic_levels", "Levels")], record.paths)) : null,
    record.testcases?.length ? pane("Test cases", { note: `seed ${record.seed ?? "unknown"}` },
      table([{ key: "name", label: "Test" }, { key: "status", label: "Status", render: (t) => statusTag(t.status) }, num("sim_time_ns", "Sim time", "ns"),
        num("time_s", "Wall", "s"), { key: "file", label: "Source", render: (t) => (t.file ? h("span", { class: "mono small" }, `${t.file.split("/").pop()}:${t.line}`) : "—") },
        { key: "message", label: "Failure", render: (t) => (t.message ? h("pre", { class: "code" }, t.message) : "") }], record.testcases)) : null,
    pane("Raw record", {}, h("details", { class: "pad" }, h("summary", {}, "JSON"), h("pre", { class: "code" }, JSON.stringify(record, null, 2)))),
  );

  const artifacts = await api(`/api/records/${encodeURIComponent(id)}/artifacts`).catch((e) => ({ error: e.message }));
  if (artifacts.error) clear(artifactBox, message(artifacts.error, "error"));
  else clear(artifactBox, table([{ key: "role", label: "Role" }, { key: "path", label: "File", render: (a) => (a.state === "missing" ? h("span", { class: "mono muted" }, a.path) : fileLink(a.path, a.path)) },
    { key: "sha256", label: "SHA-256", render: (a) => h("span", { class: "mono", title: a.sha256 }, short(a.sha256, 12)) },
    { key: "state", label: "State", render: (a) => statusTag(a.state === "intact" ? "pass" : a.state === "modified" ? "fail" : "unknown", a.state) }],
  artifacts, { empty: "No artifacts recorded." }));
}

const quote = (arg) => (/[\s"'$;&|<>]/.test(arg) ? `'${arg.replace(/'/g, "'\\''")}'` : arg);

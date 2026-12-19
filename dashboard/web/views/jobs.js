import { h, clear, api, pane, kv, table, fmt, statusTag, recordLink, button, selectBox, labeled, message, toast, guard } from "../lib.js";
import { paramGrid, collect } from "./experiments.js";

export async function render(view, args) {
  const [jobs, templates] = await Promise.all([api("/api/jobs?limit=500"), api("/api/templates")]);
  const selected = args[0];
  const side = h("div");
  view.append(
    h("div", { class: "page-head" }, h("div", {}, h("h1", {}, "Jobs"),
      h("p", {}, "Every command the dashboard runs, in order. Logs and raw outputs live under results/jobs/<id>; the command line is shown verbatim so you can run it yourself."))),
    h("div", { class: "split wide-side" },
      pane("Queue and history", {}, table([
        { key: "id", label: "Job", render: (j) => h("a", { href: `#/jobs/${j.id}`, class: "mono" }, j.id) },
        { key: "template", label: "Template" },
        { key: "experiment", label: "Experiment", render: (j) => (j.experiment ? h("a", { href: `#/experiments/${j.experiment}` }, j.experiment) : "—") },
        { key: "status", label: "Status", render: (j) => statusTag(j.status, j.message || undefined) },
        { key: "duration", label: "Duration", align: "right", value: duration, render: (j) => (duration(j) == null ? "—" : `${fmt(duration(j))} s`) },
        { key: "records", label: "Records", align: "right", value: (j) => j.records.length, render: (j) => j.records.length },
      ], jobs, { empty: "No jobs yet.", selected: (j) => j.id === selected })),
      side));
  if (selected) await jobDetail(side, selected);
  else clear(side, runOnce(templates));
}

const duration = (j) => (j.started_at && j.ended_at ? (Date.parse(j.ended_at) - Date.parse(j.started_at)) / 1000 : null);

function runOnce(templates) {
  let name = templates.find((t) => t.available)?.name || templates[0].name;
  let state = {};
  const slot = h("div"), out = h("div");
  const draw = () => {
    const t = templates.find((x) => x.name === name);
    state = {};
    clear(slot, !t.available ? message(`Unavailable here: ${t.availability}`, "warn") : null,
      h("p", { class: "muted small pad" }, t.description), t.params.length ? paramGrid(t, state) : null);
  };
  draw();
  return pane("Run a single command", { note: "use Experiments for sweeps" },
    h("div", { class: "toolbar" }, labeled("Template", selectBox(templates.map((t) => [t.name, t.label]), name, (v) => { name = v; draw(); }))),
    slot,
    h("div", { class: "toolbar" }, button("Queue", async () => {
      const { fixed, sweep } = collect(state);
      if (Object.keys(sweep).length) return clear(out, message("Swept parameters need an experiment.", "warn"));
      const job = await guard(api("/api/jobs", { method: "POST", body: { template: name, params: fixed } }), out);
      if (job) { toast(`Queued ${job.id}`); location.hash = `#/jobs/${job.id}`; }
    }, { primary: true }), out));
}

async function jobDetail(side, id) {
  const logBox = h("pre", { class: "log" }, "");
  const head = h("div");
  let offset = 0, timer = null;
  async function poll() {
    const data = await api(`/api/jobs/${id}/log?offset=${offset}`).catch((e) => ({ error: e.message }));
    if (data.error) { clear(head, message(data.error, "error")); return; }
    const job = data.job;
    const log = data.parts.find(([name]) => name === "log.txt");
    if (log) { logBox.textContent += log[1]; offset = data.size; logBox.scrollTop = logBox.scrollHeight; }
    const stderr = data.parts.find(([name]) => name === "stderr.txt");
    clear(head, kv([
      ["Status", h("span", {}, statusTag(job.status), job.message ? h("span", { class: "muted" }, ` ${job.message}`) : null)],
      ["Template", job.template], ["Created", job.created_at], ["Started", job.started_at || "—"], ["Ended", job.ended_at || "—"],
      ["Exit code", job.returncode ?? "—"], ["Commit", h("span", { class: "mono" }, (job.provenance.commit || "—").slice(0, 12))],
      ["Working tree", job.provenance.dirty == null ? "—" : job.provenance.dirty ? "modified" : "clean"],
      ["RTL digest", h("span", { class: "mono" }, (job.provenance.rtl_sha256 || "—").slice(0, 16))],
      ["Output", h("span", { class: "mono small" }, data.directory)],
      ["Records", job.records.length ? h("div", {}, job.records.map((r) => h("div", {}, recordLink(r)))) : "—"],
      job.ingest_errors.length ? ["Ingest errors", h("div", { class: "st-bad" }, job.ingest_errors.join("; "))] : null,
    ]), h("div", { class: "pad cmd" }, h("pre", { class: "code" }, job.command.join(" ")),
      button("Copy", () => navigator.clipboard?.writeText(job.command.join(" ")))),
    stderr ? h("details", { class: "pad" }, h("summary", {}, "stderr"), h("pre", { class: "code" }, stderr[1])) : null);
    if (["queued", "running"].includes(job.status)) timer = setTimeout(() => document.body.contains(logBox) && poll(), 1500);
    else clearTimeout(timer);
    cancel.disabled = !["queued", "running"].includes(job.status);
  }
  const cancel = button("Cancel", async () => {
    const job = await guard(api(`/api/jobs/${id}/cancel`, { method: "POST" }));
    if (job) toast(`Cancellation requested for ${id}`);
  });
  clear(side, pane(id, { actions: cancel }, head), pane("Log", { note: "live while running" }, logBox));
  await poll();
}

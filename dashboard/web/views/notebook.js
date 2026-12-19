import { h, clear, api, pane, selectBox, labeled, button, recordLink, statusTag, short, toast, guard } from "../lib.js";

const TYPES = ["hypothesis", "method", "decision", "observation", "conclusion", "note"];
const STATES = ["open", "supported", "rejected", "revised"];
const STATE_TONE = { open: "queued", supported: "pass", rejected: "fail", revised: "interrupted" };

export async function render(view, args) {
  const notes = await api("/api/notebook");
  const state = { type: "", selected: args[0] || null };
  const list = h("div"), side = h("div");

  function drawList() {
    const shown = notes.filter((n) => !state.type || n.type === state.type);
    clear(list, shown.length ? shown.map((n) => h("article", { class: `note ${n.id === state.selected ? "selected" : ""}` },
      h("header", { class: "note-head" }, h("span", { class: "note-type" }, n.type), n.state ? statusTag(STATE_TONE[n.state], n.state) : null,
        h("a", { href: `#/notebook/${n.id}`, class: "note-title" }, n.title),
        h("span", { class: "muted small", style: { marginLeft: "auto" } }, `${n.updated_at.slice(0, 16).replace("T", " ")} · ${short(n.commit, 8)}`)),
      n.body ? h("div", { class: "note-body" }, n.body) : null,
      n.links.length ? h("div", { class: "small" }, "Evidence: ", n.links.map((l, i) => [i ? ", " : "", linkFor(l)])) : null))
      : h("p", { class: "muted pad" }, "No entries yet. Record a hypothesis before running the experiment that tests it."));
  }

  function editor(note) {
    const n = note || { type: "hypothesis", title: "", body: "", state: "open", links: [], tags: [] };
    const type = selectBox(TYPES, n.type, (v) => { stateBox.disabled = v !== "hypothesis"; });
    const stateBox = selectBox(STATES, n.state || "open", () => {});
    stateBox.disabled = n.type !== "hypothesis";
    const title = h("input", { value: n.title, style: { width: "100%" } });
    const body = h("textarea", { rows: 10 }, n.body);
    const links = h("textarea", { rows: 3, class: "mono", placeholder: "One per line: a record id, a #/ dashboard link (charts, experiments) or a URL" }, n.links.join("\n"));
    const tags = h("input", { value: n.tags.join(", "), placeholder: "comma separated" });
    async function save() {
      const saved = await guard(api("/api/notebook", { method: "POST", body: { id: note?.id, type: type.value, title: title.value,
        body: body.value, state: type.value === "hypothesis" ? stateBox.value : null,
        links: links.value.split("\n").map((s) => s.trim()).filter(Boolean), tags: tags.value.split(",").map((s) => s.trim()).filter(Boolean) } }));
      if (!saved) return;
      toast("Saved");
      location.hash = `#/notebook/${saved.id}`;
    }
    clear(side, pane(note ? "Edit entry" : "New entry", { actions: note ? h("a", { href: "#/notebook" }, "New") : null },
      h("div", { class: "form pad" }, labeled("Type", type), labeled("Hypothesis state", stateBox),
        h("div", { class: "full" }, labeled("Title", title)), h("div", { class: "full" }, labeled("Text", body)),
        h("div", { class: "full" }, labeled("Evidence links", links)), h("div", { class: "full" }, labeled("Tags", tags))),
      h("div", { class: "toolbar" }, button("Save", save, { primary: true }),
        h("span", { class: "muted small" }, "Entries are JSON files in research/notebook, stamped with the commit they were written at."))));
  }

  view.append(
    h("div", { class: "page-head" }, h("div", {}, h("h1", {}, "Research notebook"),
      h("p", {}, "Hypotheses, methods, decisions and conclusions, each linked to the records or charts that support it."))),
    h("div", { class: "split wide-side" },
      pane("Entries", { actions: labeled("Type", selectBox([["", "all"], ...TYPES.map((t) => [t, t])], "", (v) => { state.type = v; drawList(); })) }, list),
      side));
  drawList();
  editor(notes.find((n) => n.id === state.selected));
}

function linkFor(link) {
  if (link.startsWith("#/")) return h("a", { href: link }, decodeURIComponent(link).slice(0, 60));
  if (/^https?:\/\//.test(link)) return h("a", { href: link, target: "_blank", rel: "noopener" }, link);
  if (/^[A-Za-z0-9._-]+$/.test(link)) return recordLink(link);
  return h("span", { class: "mono" }, link);
}


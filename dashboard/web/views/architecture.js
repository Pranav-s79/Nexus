import { h, clear, api, pane, kv, fileLink, statusTag, message } from "../lib.js";

const BOX = { w: 156, h: 40 }, GAP = { x: 44, y: 16 }, PAD = { x: 12, top: 30 };
const STATUS_TONE = { verified: "pass", rtl: "running", modeled: "queued", proposed: "open", deferred: "cancelled" };

export async function render(view, args) {
  const data = await api("/api/architecture");
  const byId = new Map(data.components.map((c) => [c.id, c]));
  let selected = args[0] && byId.has(args[0]) ? args[0] : "alloc";
  const diagram = h("div", { class: "diagram" });
  const side = h("div");

  const pos = (c) => ({ x: PAD.x + c.col * (BOX.w + GAP.x), y: PAD.top + c.row * (BOX.h + GAP.y) });
  const cols = Math.max(...data.components.map((c) => c.col)) + 1;
  const rows = Math.max(...data.components.map((c) => c.row)) + 1;
  const width = PAD.x * 2 + cols * BOX.w + (cols - 1) * GAP.x;
  const height = PAD.top + rows * (BOX.h + GAP.y) + 4;

  function draw() {
    const ns = "http://www.w3.org/2000/svg";
    const svg = document.createElementNS(ns, "svg");
    svg.setAttribute("width", width);
    svg.setAttribute("height", height);
    svg.setAttribute("role", "img");
    svg.setAttribute("aria-label", "NEXUS block diagram");
    const add = (parent, tag, attrs, text) => {
      const n = document.createElementNS(ns, tag);
      for (const [k, v] of Object.entries(attrs)) n.setAttribute(k, v);
      if (text != null) n.textContent = text;
      parent.append(n);
      return n;
    };
    const defs = add(svg, "defs", {});
    for (const [id, color] of [["arrow", "#c1c6cc"], ["arrow-hot", "#1f5fbf"]]) {
      const marker = add(defs, "marker", { id, viewBox: "0 0 8 8", refX: 7, refY: 4, markerWidth: 6, markerHeight: 6, orient: "auto" });
      add(marker, "path", { d: "M0,0 L8,4 L0,8 z", fill: color });
    }
    data.columns.forEach((name, i) => add(svg, "text", { x: PAD.x + i * (BOX.w + GAP.x), y: 14, "font-size": 10.5, fill: "#8b9199",
      "letter-spacing": "0.05em" }, name.toUpperCase()));
    const neighbours = new Set();
    for (const [a, b] of data.edges) {
      const hot = a === selected || b === selected;
      if (hot) neighbours.add(a === selected ? b : a);
      const s = pos(byId.get(a)), t = pos(byId.get(b));
      let d;
      if (s.x === t.x) {
        const down = t.y > s.y;
        const x = s.x + BOX.w / 2 + (down ? 0 : 18);
        d = `M${x},${down ? s.y + BOX.h : s.y} L${x},${down ? t.y : t.y + BOX.h}`;
      } else if (t.x > s.x) {
        const x1 = s.x + BOX.w, y1 = s.y + BOX.h / 2, x2 = t.x, y2 = t.y + BOX.h / 2, mid = (x1 + x2) / 2;
        d = `M${x1},${y1} C${mid},${y1} ${mid},${y2} ${x2},${y2}`;
      } else {
        // Feedback edges (writeback, credits) run back along the top of the target column.
        const x1 = s.x + BOX.w / 2, y1 = s.y, x2 = t.x + BOX.w / 2 + 24, y2 = t.y;
        const lift = Math.min(y1, y2) - 10;
        d = `M${x1},${y1} C${x1},${lift} ${x2},${lift} ${x2},${y2}`;
      }
      add(svg, "path", { d, class: `edge ${hot ? "hot" : ""}`, "marker-end": `url(#${hot ? "arrow-hot" : "arrow"})` });
    }
    for (const c of data.components) {
      const { x, y } = pos(c);
      const g = add(svg, "g", { class: `node s-${c.status} ${c.id === selected ? "selected" : ""} ${neighbours.has(c.id) ? "related" : ""}`,
        transform: `translate(${x},${y})`, tabindex: 0, role: "button", "aria-label": `${c.name}, ${c.status}` });
      add(g, "rect", { width: BOX.w, height: BOX.h, rx: 2 });
      add(g, "text", { x: 8, y: 16 }, c.name.length > 25 ? `${c.name.slice(0, 24)}…` : c.name);
      add(g, "text", { x: 8, y: 31, class: "stat" }, c.status);
      const select = () => { selected = c.id; history.replaceState(null, "", `#/architecture/${c.id}`); draw(); };
      g.addEventListener("click", select);
      g.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); select(); } });
    }
    clear(diagram, svg);
    details();
  }

  function details() {
    const c = byId.get(selected);
    const upstream = data.edges.filter(([, b]) => b === c.id).map(([a]) => byId.get(a));
    const downstream = data.edges.filter(([a]) => a === c.id).map(([, b]) => byId.get(b));
    const link = (x) => h("a", { href: `#/architecture/${x.id}`, onclick: (e) => { e.preventDefault(); selected = x.id; draw(); } }, x.name);
    const evidence = Object.entries(c.evidence || {});
    clear(side, pane(c.name, { actions: statusTag(STATUS_TONE[c.status] || c.status, data.statuses[c.status]) },
      h("div", { class: "prose" }, h("p", {}, c.summary), h("p", { class: "muted small" }, data.statuses[c.status])),
      kv([
        ["Interfaces", c.interfaces.length ? h("ul", { class: "tight" }, c.interfaces.map((i) => h("li", {}, i))) : "—"],
        ["Decisions", c.decisions.join(", ") || "—", "Decision history, specification §9"],
        ["Inputs from", upstream.length ? h("span", {}, upstream.map((x, i) => [i ? ", " : "", link(x)])) : "—"],
        ["Outputs to", downstream.length ? h("span", {}, downstream.map((x, i) => [i ? ", " : "", link(x)])) : "—"],
        ["Source", c.file_state.length ? h("div", {}, c.file_state.map((f) => h("div", {}, f.exists ? fileLink(f.path, f.path) : h("span", { class: "mono muted" }, `${f.path} (missing)`)))) : "none yet"],
        ["Evidence", evidence.length ? h("div", {}, evidence.map(([source, n]) => h("div", {},
          h("a", { href: `#/records?q=${encodeURIComponent(c.blocks[0] || "")}&source=${source}` }, source), ` · ${n.pass} pass`,
          n.fail ? ` · ${n.fail} fail` : "", n.other ? ` · ${n.other} other` : ""))) : "no ingested records"],
      ])));
  }

  view.append(
    h("div", { class: "page-head" }, h("div", {}, h("h1", {}, "Architecture"),
      h("p", {}, "Working architecture from ", h("span", { class: "mono" }, data.source),
        ". Status reflects what exists in the repository, not what is planned. Select a block for its contract, decisions and evidence."))),
    h("div", { class: "split wide-side" },
      pane("Block diagram", { note: "clock, reset, arbitration and pipeline registers abstracted" }, diagram,
        h("div", { class: "legend-row" }, Object.entries(data.statuses).map(([key, text]) =>
          h("span", { title: text }, h("span", { class: `sw sw-${key}` }), key)))),
      side));
  draw();
}

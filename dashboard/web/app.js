// Shell: navigation, routing, status strip. Each page lives in views/<name>.js and exports render().
import { h, clear, api, loadFields, message, store } from "./lib.js";

const ROUTES = [
  { path: "overview", title: "Overview", group: "Project" },
  { path: "architecture", title: "Architecture", group: "Design" },
  { path: "experiments", title: "Experiments", group: "Experiments" },
  { path: "jobs", title: "Jobs", group: "Experiments" },
  { path: "golden", title: "Golden models", group: "Verification" },
  { path: "verification", title: "Regression", group: "Verification" },
  { path: "fpga", title: "FPGA implementation", group: "Hardware" },
  { path: "lab", title: "Hardware lab", group: "Hardware" },
  { path: "performance", title: "Performance", group: "Analysis" },
  { path: "dse", title: "Design space", group: "Analysis" },
  { path: "records", title: "Records", group: "Analysis" },
  { path: "notebook", title: "Notebook", group: "Knowledge" },
  { path: "learn", title: "Learning", group: "Knowledge" },
  { path: "record", title: "Record", group: "Analysis", hidden: true },
];

function nav() {
  const groups = [...new Set(ROUTES.filter((r) => !r.hidden).map((r) => r.group))];
  clear(document.getElementById("nav"), groups.map((group) => h("div", { class: "nav-group" }, h("span", {}, group),
    ROUTES.filter((r) => r.group === group && !r.hidden).map((r) => h("a", { href: `#/${r.path}`, "data-path": r.path }, r.title)))));
}

export function parseHash() {
  const [path, query] = location.hash.replace(/^#\/?/, "").split("?");
  const [page, ...args] = path.split("/").map(decodeURIComponent);
  return { page: page || "overview", args, query: Object.fromEntries(new URLSearchParams(query || "")) };
}

let renderToken = 0;
async function route() {
  const { page, args, query } = parseHash();
  const entry = ROUTES.find((r) => r.path === page) || ROUTES[0];
  const active = entry.hidden ? "records" : entry.path;
  document.querySelectorAll("#nav a").forEach((a) => a.classList.toggle("active", a.dataset.path === active));
  document.getElementById("page-group").textContent = entry.group;
  document.getElementById("page-title").textContent = entry.title;
  document.title = `${entry.title} · NEXUS`;
  const view = document.getElementById("view");
  const token = ++renderToken;
  clear(view, h("p", { class: "muted" }, "Loading…"));
  try {
    await loadFields();
    const module = await import(`./views/${entry.path}.js`);
    if (token !== renderToken) return;
    clear(view);
    await module.render(view, args, query);
  } catch (error) {
    if (token === renderToken) clear(view, message(`${entry.title} failed to load: ${error.message}`, "error"));
    console.error(error);
  }
  view.focus({ preventScroll: true });
}

async function status() {
  try {
    const s = await api("/api/status");
    store.status = s;
    const tool = (name, label) => h("span", { title: s.tools[name].detail }, h("span", { class: `dot ${s.tools[name].available ? "on" : ""}` }), label);
    clear(document.getElementById("status"),
      s.jobs_running || s.jobs_queued ? h("a", { href: "#/jobs" }, `${s.jobs_running} running · ${s.jobs_queued} queued`) : null,
      h("span", {}, `${s.records} records`), tool("wsl", "Verilator/WSL"), tool("vivado", "Vivado"), tool("hwflow", "hwflow"));
    clear(document.getElementById("sidebar-foot"), h("div", {}, "commit ", h("span", { class: "mono" }, s.commit || "none")),
      s.dirty ? h("div", { title: "Uncommitted changes in the working tree" }, "working tree modified") : null);
  } catch {
    clear(document.getElementById("status"), h("span", { class: "st st-bad" }, "server unreachable"));
  }
}

document.getElementById("search").addEventListener("submit", (event) => {
  event.preventDefault();
  const q = new FormData(event.target).get("q").trim();
  location.hash = `#/records?q=${encodeURIComponent(q)}`;
});
document.addEventListener("keydown", (event) => {
  if (event.key === "/" && !/INPUT|TEXTAREA|SELECT/.test(document.activeElement.tagName)) {
    event.preventDefault();
    document.querySelector("#search input").focus();
  }
});

nav();
window.addEventListener("hashchange", route);
route();
status();
setInterval(status, 10000);

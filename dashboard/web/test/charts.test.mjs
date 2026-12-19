// node --test dashboard/web/test  — statistics and the DOM-free chart data pipeline.
import test from "node:test";
import assert from "node:assert/strict";
import * as S from "../stats.js";
import { prepare, applyFilters, DEFAULT_SPEC } from "../chart.js";

test("summary statistics and CI only for independent seeds", () => {
  const s = S.summarize([1, 2, 3, 4], [1, 2, 3, 4]);
  assert.equal(s.mean, 2.5);
  assert.equal(s.median, 2.5);
  assert.ok(Math.abs(s.sd - 1.2909944) < 1e-6);
  const half = 3.182 * s.sd / 2; // t(0.975, 3)
  assert.ok(Math.abs(s.ci95[1] - (2.5 + half)) < 1e-3);
  assert.equal(S.summarize([1, 2, 3, 4], [7, 7, 7, 7]).ci95, null, "deterministic repeats");
  assert.equal(S.summarize([1, 2], [null, null]).ci95, null, "unknown seeds");
  assert.equal(S.summarize([5], [1]).ci95, null);
});

test("linear fit", () => {
  const fit = S.linearFit([[0, 1], [1, 3], [2, 5]]);
  assert.equal(fit.slope, 2);
  assert.equal(fit.intercept, 1);
  assert.equal(fit.r2, 1);
  assert.equal(S.linearFit([[1, 1]]), null);
});

test("pareto frontier honours objective directions", () => {
  const rows = [{ id: "a", lut: 100, ipc: 1 }, { id: "b", lut: 200, ipc: 2 }, { id: "c", lut: 250, ipc: 1.5 }, { id: "d", lut: 100, ipc: 0.5 }];
  assert.deepEqual(S.paretoFront(rows, "lut", "ipc").map((r) => r.id), ["a", "b"]);
  assert.deepEqual(S.paretoFront(rows, "lut", "ipc", "max", "min").map((r) => r.id), ["c", "d"]);
});

test("aggregate, relative baseline and warnings", () => {
  const rows = [{ id: 1, w: "x", m: "scalar", v: 2 }, { id: 2, w: "x", m: "scalar", v: 4 }, { id: 3, w: "x", m: "best", v: 6 }, { id: 4, w: "y", m: "best", v: 1 }];
  const agg = S.aggregate(rows, ["w", "m"], "v");
  assert.deepEqual(agg.map((r) => [r.w, r.m, r.value, r.n]), [["x", "scalar", 3, 2], ["x", "best", 6, 1], ["y", "best", 1, 1]]);
  const rel = S.relativeTo(agg, "w", "m", "scalar");
  assert.deepEqual(rel.map((r) => r.value), [1, 2, null], "no baseline at y: null, never 0");
  const warn = S.integrityWarnings([{ evidence: "simulated", comparison_group: "a" }, { evidence: "demo", comparison_group: "b" }],
    [{ unit: "cycles", overlapping: true }, { unit: "ns" }]);
  assert.equal(warn.length, 5);
  const twoWorkloads = [{ comparison_group: "a", w: 1 }, { comparison_group: "b", w: 2 }];
  assert.deepEqual(S.integrityWarnings(twoWorkloads, [], "w"), [], "different x, different group: fine");
  assert.equal(S.integrityWarnings(twoWorkloads).length, 1);
});

test("chart pipeline filters, aggregates and keeps provenance", () => {
  const records = [
    { id: "r1", workload: "mixed", mode: "scalar", ipc: 1, evidence: "simulated", comparison_group: "g", seed: 1 },
    { id: "r2", workload: "mixed", mode: "best_fit", ipc: 1.9, evidence: "simulated", comparison_group: "g", seed: 1 },
    { id: "r3", workload: "narrow8", mode: "best_fit", ipc: 3, evidence: "simulated", comparison_group: "g", seed: 1 },
    { id: "r4", workload: "mixed", mode: "best_fit", ipc: 9, evidence: "estimated", comparison_group: "h", seed: 1 },
  ];
  assert.equal(applyFilters(records, [["workload", "mixed"], ["mode", "scalar"], ["mode", "best_fit"]]).length, 3);
  const spec = { ...DEFAULT_SPEC, type: "bar", x: "workload", y: ["ipc"], group: "mode", filters: [["evidence", "simulated"]], baseline: "scalar" };
  const prep = prepare(records, spec);
  assert.deepEqual(prep.warnings, []);
  const mixedBest = prep.plotted.find((r) => r.x === "mixed" && r.series === "best_fit");
  assert.ok(Math.abs(mixedBest.y - 1.9) < 1e-12);
  assert.deepEqual(mixedBest.ids, ["r2"]);
  assert.equal(prep.plotted.find((r) => r.x === "narrow8"), undefined, "no scalar baseline there: not plotted");
  const mixed = prepare(records, { ...spec, filters: [], baseline: "" });
  assert.ok(mixed.warnings.some((w) => w.includes("evidence classes")));
  const pareto = prepare(records, { ...DEFAULT_SPEC, type: "pareto", x: "ipc", y: ["ipc"] });
  assert.ok(pareto.warnings.some((w) => w.includes("No configuration qualifies")));
});

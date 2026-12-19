// Pure numeric helpers for the analysis views. No DOM access: tested with `node --test`.

export const finite = (v) => typeof v === "number" && Number.isFinite(v);

export function mean(xs) {
  return xs.length ? xs.reduce((a, b) => a + b, 0) / xs.length : null;
}

export function sd(xs) {
  if (xs.length < 2) return null;
  const m = mean(xs);
  return Math.sqrt(xs.reduce((a, x) => a + (x - m) ** 2, 0) / (xs.length - 1));
}

// Linear interpolation between order statistics (R type 7, as numpy's default).
export function quantile(sorted, p) {
  if (!sorted.length) return null;
  const h = (sorted.length - 1) * p;
  const lo = Math.floor(h);
  return sorted[lo] + (h - lo) * ((sorted[Math.min(lo + 1, sorted.length - 1)]) - sorted[lo]);
}

// Two-sided 95% Student t critical values; between table rows the smaller df is used (wider interval).
const T95 = [[1, 12.706], [2, 4.303], [3, 3.182], [4, 2.776], [5, 2.571], [6, 2.447], [7, 2.365], [8, 2.306],
  [9, 2.262], [10, 2.228], [12, 2.179], [15, 2.131], [20, 2.086], [25, 2.06], [30, 2.042], [40, 2.021],
  [60, 2.0], [120, 1.98]];
export function t95(df) {
  if (df < 1) return null;
  if (df > 120) return 1.96;
  let value = T95[0][1];
  for (const [d, t] of T95) if (df >= d) value = t;
  return value;
}

// Summary statistics. The confidence interval is only reported for independent repeats: rows that
// share a seed are deterministic re-runs of the same experiment and are not independent evidence.
export function summarize(values, seeds = null) {
  const xs = values.filter(finite).sort((a, b) => a - b);
  const n = xs.length;
  const out = { n, mean: mean(xs), sd: sd(xs), min: n ? xs[0] : null, q1: quantile(xs, 0.25),
    median: quantile(xs, 0.5), q3: quantile(xs, 0.75), max: n ? xs[n - 1] : null, ci95: null, independent: n };
  // A CI needs every observation from its own known seed; deterministic repeats add no information.
  if (seeds) out.independent = new Set(seeds.filter((s) => s != null).map(String)).size;
  if (n >= 2 && out.independent === n) {
    const half = t95(n - 1) * out.sd / Math.sqrt(n);
    out.ci95 = [out.mean - half, out.mean + half];
  }
  return out;
}

// Ordinary least squares y = a + b x with coefficient of determination.
export function linearFit(points) {
  const ps = points.filter(([x, y]) => finite(x) && finite(y));
  const n = ps.length;
  if (n < 2) return null;
  const mx = mean(ps.map((p) => p[0])), my = mean(ps.map((p) => p[1]));
  let sxx = 0, sxy = 0, syy = 0;
  for (const [x, y] of ps) { sxx += (x - mx) ** 2; sxy += (x - mx) * (y - my); syy += (y - my) ** 2; }
  if (sxx === 0) return null;
  const slope = sxy / sxx;
  return { n, slope, intercept: my - slope * mx, r2: syy === 0 ? 1 : (sxy * sxy) / (sxx * syy) };
}

// Pareto frontier: a point dominates another if it is no worse in both objectives and strictly
// better in at least one. `dx`/`dy` are "min" or "max". Returns the non-dominated rows.
export function paretoFront(rows, x, y, dx = "min", dy = "max") {
  const better = (a, b, d) => (d === "min" ? a < b : a > b);
  const noWorse = (a, b, d) => (d === "min" ? a <= b : a >= b);
  const ps = rows.filter((r) => finite(r[x]) && finite(r[y]));
  return ps.filter((p) => !ps.some((q) => q !== p && noWorse(q[x], p[x], dx) && noWorse(q[y], p[y], dy)
    && (better(q[x], p[x], dx) || better(q[y], p[y], dy))));
}

// Group rows by the given keys and reduce one numeric field. Keeps the contributing record ids.
export function aggregate(rows, keys, field, method = "mean") {
  const groups = new Map();
  for (const row of rows) {
    const k = JSON.stringify(keys.map((key) => row[key] ?? null));
    if (!groups.has(k)) groups.set(k, []);
    groups.get(k).push(row);
  }
  const out = [];
  for (const [k, members] of groups) {
    const values = members.map((m) => m[field]).filter(finite);
    const s = summarize(values, members.filter((m) => finite(m[field])).map((m) => m.seed ?? null));
    let value = null;
    if (method === "count") value = members.length;
    else if (values.length) value = { mean: s.mean, median: s.median, min: s.min, max: s.max,
      sum: values.reduce((a, b) => a + b, 0) }[method];
    const row = Object.fromEntries(keys.map((key, i) => [key, JSON.parse(k)[i]]));
    out.push({ ...row, value, n: values.length, sd: s.sd, ci95: s.ci95, ids: members.map((m) => m.id) });
  }
  return out;
}

// Divide each value by the baseline group's value at the same x. Missing baselines give null.
export function relativeTo(rows, xKey, groupKey, baseline) {
  const base = new Map(rows.filter((r) => String(r[groupKey]) === String(baseline)).map((r) => [String(r[xKey]), r.value]));
  return rows.map((r) => {
    const b = base.get(String(r[xKey]));
    const ok = finite(b) && b !== 0 && finite(r.value);
    return { ...r, value: ok ? r.value / b : null, ci95: ok && r.ci95 ? r.ci95.map((v) => v / b) : null };
  });
}

// Reasons a set of plotted rows should not be read as one comparison.
// With xKey, comparison groups are only required to agree within each x value (e.g. x = workload).
export function integrityWarnings(rows, fields = [], xKey = null) {
  const warn = [];
  const distinct = (key) => [...new Set(rows.map((r) => r[key]).filter((v) => v != null))];
  const evidence = distinct("evidence");
  if (evidence.length > 1) warn.push(`Mixes evidence classes (${evidence.join(", ")}). Compare within one class.`);
  if (evidence.includes("demo")) warn.push("Includes demonstration data, which is not a measurement.");
  const groups = distinct("comparison_group");
  const perX = new Map();
  for (const r of rows) if (r.comparison_group != null) (perX.get(xKey ? r[xKey] : 0) || perX.set(xKey ? r[xKey] : 0, new Set()).get(xKey ? r[xKey] : 0)).add(r.comparison_group);
  if ([...perX.values()].some((g) => g.size > 1))
    warn.push(`Spans ${groups.length} comparison groups${xKey ? " at the same x" : ""}; workloads, tools or targets differ.`);
  const units = [...new Set(fields.map((f) => f?.unit).filter(Boolean))];
  if (units.length > 1) warn.push(`Fields have different units (${units.join(", ")}).`);
  if (fields.some((f) => f?.overlapping) && fields.length > 1)
    warn.push("Stall counters overlap: one cycle can count in several, so they do not partition total cycles.");
  return warn;
}

export function niceNumber(value) {
  if (!finite(value)) return "—";
  const abs = Math.abs(value);
  if (abs !== 0 && (abs >= 1e7 || abs < 1e-3)) return value.toExponential(2);
  if (Number.isInteger(value)) return value.toLocaleString("en-US");
  const digits = abs >= 1000 ? 0 : abs >= 100 ? 1 : abs >= 1 ? 3 : 4;
  return value.toLocaleString("en-US", { maximumFractionDigits: digits });
}

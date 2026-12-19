"""Result records: schema v1 validation, evidence classes, derived metrics, eligibility and comparison.

A record describes one workload measured by one evidence source. Records are immutable JSON files;
everything computed here is derived on load and never written back.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from pathlib import Path

SCHEMA_VERSION = 1

# Where a number came from decides what it may claim. Post-route timing is static analysis of a
# model of the silicon, so it is an estimate; only a board run with a recorded clock is measured.
SOURCES = {
    "c_model": "simulated",
    "python_model": "simulated",
    "rtl_sim": "simulated",
    "synthesis": "synthesized",
    "implementation": "estimated",
    "board": "measured",
}
EVIDENCE = ("simulated", "synthesized", "estimated", "measured", "demo")
STATUSES = ("pass", "fail", "error", "inconclusive", "unknown")
ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")

# RTL parameters that identify one physical backend configuration (nexus_backend.sv defaults).
RTL_DEFAULTS = {"mode": 0, "lanes": 2, "slice_width": 8, "fixed_slices": 2, "threads": 8,
                "issue_depth": 8, "result_depth": 8, "input_ports": 2, "output_ports": 2, "tag_width": 16}
MODE_NAMES = {0: "best_fit", 1: "first_fit", 2: "scalar", 3: "fixed"}

# Field catalog: every plottable quantity with its unit and preferred direction. Graphs, tables and
# Pareto analysis read units and directions from here so labels stay consistent.
FIELDS = [
    # identity / categorical
    {"name": "architecture", "label": "Architecture", "type": "category"},
    {"name": "mode", "label": "Allocation mode", "type": "category"},
    {"name": "workload", "label": "Workload", "type": "category"},
    {"name": "block", "label": "Block", "type": "category"},
    {"name": "scope", "label": "Scope", "type": "category"},
    {"name": "source", "label": "Evidence source", "type": "category"},
    {"name": "evidence", "label": "Evidence class", "type": "category"},
    {"name": "status", "label": "Status", "type": "category"},
    {"name": "timing", "label": "Timing closure", "type": "category"},
    {"name": "campaign", "label": "Campaign", "type": "category"},
    {"name": "experiment", "label": "Experiment", "type": "category"},
    {"name": "comparison_group", "label": "Comparison group", "type": "category"},
    # execution
    {"name": "work", "label": "Useful work", "unit": "ops", "type": "number", "better": "max"},
    {"name": "cycles", "label": "Cycles", "unit": "cycles", "type": "number", "better": "min"},
    {"name": "ipc", "label": "IPC", "unit": "instr/cycle", "type": "number", "better": "max"},
    {"name": "ops_per_cycle", "label": "Throughput per cycle", "unit": "work/cycle", "type": "number", "better": "max"},
    {"name": "slice_utilization", "label": "Slice utilization", "unit": "%", "type": "number", "better": "max",
     "desc": "Slices assigned / (lanes × slices × cycles)."},
    {"name": "packing_efficiency", "label": "Packing efficiency", "unit": "%", "type": "number", "better": "max",
     "desc": "Slices assigned / slice capacity of lanes that received a grant."},
    {"name": "preloaded_issue", "label": "Preloaded dispatch", "unit": "ops/cycle", "type": "number", "better": "max",
     "desc": "Execution-only peak: one dispatch from a full ready window. Not sustained IPC."},
    {"name": "throughput_per_s", "label": "Throughput", "unit": "Mops/s", "type": "number", "better": "max",
     "desc": "Only computed with a timing-closed or board-measured clock."},
    {"name": "throughput_per_klut", "label": "Throughput per kLUT", "unit": "Mops/s/kLUT", "type": "number", "better": "max"},
    {"name": "ipc_per_klut", "label": "IPC per kLUT", "unit": "instr/cycle/kLUT", "type": "number", "better": "max"},
    {"name": "est_mops", "label": "Estimated throughput (IPC × Fmax est.)", "unit": "Mops/s", "type": "number",
     "better": "max", "desc": "Composite estimate; the clock is not timing-closed."},
    {"name": "est_mops_per_klut", "label": "Estimated throughput per kLUT", "unit": "Mops/s/kLUT", "type": "number",
     "better": "max"},
    {"name": "latency_mean", "label": "Mean latency", "unit": "cycles", "type": "number", "better": "min"},
    # stalls (overlapping counters: one cycle can count in several)
    *[{"name": f"stall.{key}", "label": f"{label} stall cycles", "unit": "cycles", "type": "number",
       "better": "min", "overlapping": True} for key, label in
      (("lane", "Lane capacity"), ("credit", "Result credit"), ("shift", "Shifter"),
       ("ingress", "Ingress"), ("output", "Output backpressure"), ("dependency", "Dependency"),
       ("memory", "Memory"), ("allocation", "Allocation"), ("writeback", "Writeback"))],
    {"name": "issue_occupancy_mean", "label": "Mean issue-queue occupancy", "unit": "entries", "type": "number"},
    {"name": "result_occupancy_mean", "label": "Mean result-queue occupancy", "unit": "entries", "type": "number"},
    # implementation
    {"name": "lut", "label": "LUTs", "unit": "LUT", "type": "number", "better": "min"},
    {"name": "ff", "label": "Flip-flops", "unit": "FF", "type": "number", "better": "min"},
    {"name": "carry4", "label": "CARRY4", "unit": "cells", "type": "number", "better": "min"},
    {"name": "dsp", "label": "DSP48E1", "unit": "DSP", "type": "number", "better": "min"},
    {"name": "bram", "label": "Block RAM tiles", "unit": "RAMB36", "type": "number", "better": "min"},
    {"name": "wns_ns", "label": "WNS (setup)", "unit": "ns", "type": "number", "better": "max"},
    {"name": "tns_ns", "label": "TNS (setup)", "unit": "ns", "type": "number", "better": "max"},
    {"name": "whs_ns", "label": "WHS (hold)", "unit": "ns", "type": "number", "better": "max"},
    {"name": "ths_ns", "label": "THS (hold)", "unit": "ns", "type": "number", "better": "max"},
    {"name": "failing_endpoints", "label": "Failing setup endpoints", "unit": "endpoints", "type": "number", "better": "min"},
    {"name": "target_mhz", "label": "Target clock", "unit": "MHz", "type": "number"},
    {"name": "clock_mhz", "label": "Operating clock", "unit": "MHz", "type": "number", "better": "max"},
    {"name": "fmax_est_mhz", "label": "Fmax estimate (from WNS)", "unit": "MHz", "type": "number", "better": "max",
     "desc": "1000 / (period − WNS). An estimate from one corner; not a timing-closed frequency."},
    {"name": "critical_logic_levels", "label": "Critical-path logic levels", "unit": "levels", "type": "number", "better": "min"},
    {"name": "critical_route_pct", "label": "Critical-path routing share", "unit": "%", "type": "number"},
    # verification
    {"name": "tests", "label": "Tests executed", "unit": "tests", "type": "number"},
    {"name": "failures", "label": "Failed tests", "unit": "tests", "type": "number", "better": "min"},
    {"name": "mismatches", "label": "Mismatches", "unit": "results", "type": "number", "better": "min"},
    {"name": "sim_time_ns", "label": "Simulated time", "unit": "ns", "type": "number"},
    {"name": "wall_s", "label": "Wall time", "unit": "s", "type": "number", "better": "min"},
]
FIELD_INDEX = {field["name"]: field for field in FIELDS}

# Fields that must be equal for a delta against a baseline to mean anything. Configuration
# parameters are the independent variables and are deliberately absent, except the bandwidth
# parameters that the architecture document requires to be matched.
CONTROLLED = ("comparison_group", "workload_sha256", "unit", "scope", "clock_policy", "evidence")
MATCHED_BANDWIDTH = ("config.input_ports", "config.output_ports", "config.threads")


class RecordError(ValueError):
    pass


class RecordConflict(RecordError):
    """A record with this id exists with different content."""


def number(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if math.isfinite(value) else None


def get(record: dict, dotted: str) -> object:
    value: object = record
    for part in dotted.split("."):
        if not isinstance(value, dict):
            return None
        value = value.get(part)
    return value


def content_id(prefix: str, *parts: object) -> str:
    digest = hashlib.sha256(json.dumps(parts, sort_keys=True, default=str).encode()).hexdigest()
    return f"{prefix}-{digest[:16]}"


def evidence_of(record: dict) -> str:
    return "demo" if record.get("demo") else SOURCES[record["source"]]


def validate(record: dict) -> list[str]:
    """Return every reason the record violates the v1 contract (empty list when valid)."""
    errors: list[str] = []
    if not isinstance(record, dict):
        return ["record must be a JSON object"]
    if record.get("schema_version") != SCHEMA_VERSION:
        errors.append(f"schema_version must be {SCHEMA_VERSION}")
    if not isinstance(record.get("id"), str) or not ID_PATTERN.match(record["id"]):
        errors.append("id must be 1–128 characters of letters, digits, '.', '_' or '-'")
    source = record.get("source")
    if source not in SOURCES:
        errors.append(f"source must be one of {', '.join(SOURCES)}")
    if not isinstance(record.get("demo"), bool):
        errors.append("demo must be true or false")
    if record.get("status") not in STATUSES:
        errors.append(f"status must be one of {', '.join(STATUSES)}")
    if record.get("timing") not in (None, "pass", "fail"):
        errors.append("timing must be pass, fail or null")
    if "evidence" in record and source in SOURCES and isinstance(record.get("demo"), bool) \
            and record["evidence"] != evidence_of(record):
        errors.append(f"evidence '{record['evidence']}' contradicts source '{source}'")
    for key in ("work", "cycles", "tests", "failures", "mismatches", "lut", "ff", "dsp", "bram", "carry4",
                "clock_mhz", "target_mhz"):
        value = record.get(key)
        if value is not None and (number(value) is None or value < 0):
            errors.append(f"{key} must be a non-negative number or null")
    for key in ("wns_ns", "tns_ns", "whs_ns", "ths_ns"):
        if record.get(key) is not None and number(record[key]) is None:
            errors.append(f"{key} must be a number or null")
    if source == "board" and not record.get("demo") and not number(record.get("clock_mhz")):
        errors.append("a board measurement needs the recorded operating clock (clock_mhz)")
    for key in ("stalls", "config", "metrics"):
        if record.get(key) is not None and not isinstance(record[key], dict):
            errors.append(f"{key} must be an object")
    if not isinstance(record.get("artifacts", []), list):
        errors.append("artifacts must be a list")
    return errors


def config_key(config: dict | None) -> str | None:
    """Canonical RTL configuration, or None when the configuration has no RTL equivalent."""
    if not isinstance(config, dict):
        return None
    if config.get("queue_policy", "bypass") != "bypass" or config.get("shift_units", 1) != 1:
        return None
    merged = {key: config.get(key, default) for key, default in RTL_DEFAULTS.items()}
    if not all(isinstance(value, int) for value in merged.values()):
        return None
    return ",".join(f"{key}={merged[key]}" for key in RTL_DEFAULTS)


def mode_label(config: dict | None) -> str | None:
    if not isinstance(config, dict) or config.get("mode") not in MODE_NAMES:
        return None
    if config["mode"] == 3:
        return f"fixed{config.get('fixed_slices', 2) * config.get('slice_width', 8)}"
    return MODE_NAMES[config["mode"]]


def derive(record: dict) -> dict:
    """Derived metrics with the reason a value is unknown. Missing inputs give None, never zero."""
    out: dict[str, object] = {"evidence": evidence_of(record), "unknown": {}}
    unknown: dict[str, str] = out["unknown"]  # type: ignore[assignment]
    work, cycles = number(record.get("work")), number(record.get("cycles"))
    config = record.get("config") if isinstance(record.get("config"), dict) else {}
    out["mode"] = record.get("mode") or mode_label(config)
    out["config_key"] = config_key(config) if record.get("block") in (None, "nexus_backend") else None

    if work is not None and cycles:
        out["ops_per_cycle"] = work / cycles
        if record.get("unit") == "instruction":
            out["ipc"] = work / cycles
    else:
        unknown["ops_per_cycle"] = "needs both useful work and cycles"

    lanes, width = config.get("lanes"), config.get("slice_width")
    used = number(get(record, "metrics.used_slices"))
    occupied = number(get(record, "metrics.occupied_lane_slices"))
    if used is not None and cycles and isinstance(lanes, int) and isinstance(width, int) and width:
        out["slice_utilization"] = 100 * used / (lanes * (32 // width) * cycles)
    if used is not None and occupied:
        out["packing_efficiency"] = 100 * used / occupied
    for queue in ("issue", "result"):
        total = number(get(record, f"metrics.{queue}_occupancy_sum"))
        if total is not None and cycles:
            out[f"{queue}_occupancy_mean"] = total / cycles

    target, wns = number(record.get("target_mhz")), number(record.get("wns_ns"))
    if target and wns is not None:
        out["fmax_est_mhz"] = 1000 / (1000 / target - wns)

    # Throughput per second needs a clock that the design actually meets.
    clock = number(record.get("clock_mhz"))
    clock_ok = clock and (out["evidence"] == "measured" or record.get("timing") == "pass")
    if work is not None and cycles and clock_ok:
        out["throughput_per_s"] = work / cycles * clock  # Mops/s since clock is in MHz
        lut = number(record.get("lut"))
        if lut:
            out["throughput_per_klut"] = out["throughput_per_s"] / (lut / 1000)
    elif work is not None and cycles:
        unknown["throughput_per_s"] = ("no clock recorded" if not clock
                                       else "clock is not timing-closed or measured")

    out["qualified"], out["qualification"] = qualification(record, out["evidence"])
    return out


def qualification(record: dict, evidence: str) -> tuple[bool, list[str]]:
    """A successful hardware configuration: real implementation or board evidence that passed
    correctness and closed timing. Anything else stays inspectable but cannot qualify."""
    reasons = []
    if evidence == "demo":
        reasons.append("demonstration data")
    if evidence not in ("estimated", "measured"):
        reasons.append("not post-route or board evidence")
    if record.get("status") != "pass":
        reasons.append(f"run status is {record.get('status')}")
    if record.get("timing") != "pass":
        reasons.append("timing not closed" if record.get("timing") == "fail" else "timing unknown")
    mismatches = record.get("mismatches")
    if mismatches not in (None, 0):
        reasons.append("result mismatches")
    elif mismatches is None and not record.get("linked_verification"):
        reasons.append("no linked correctness evidence")
    return not reasons, reasons


def comparable(baseline: dict, candidate: dict, controlled: tuple[str, ...] = CONTROLLED) -> list[str]:
    """Reasons the candidate cannot be compared against the baseline (empty when it can)."""
    reasons = []
    for key in controlled:
        left, right = get(baseline, key), get(candidate, key)
        if left != right:
            reasons.append(f"{key} differs ({left!r} vs {right!r})")
    return reasons


def compare(baseline: dict, candidates: list[dict], metric: str,
            controlled: tuple[str, ...] = CONTROLLED) -> list[dict]:
    """Delta of one metric against a baseline. Incompatible rows carry reasons, never numbers."""
    field = FIELD_INDEX.get(metric, {})
    base_value = number(get(baseline, metric))
    rows = []
    for record in candidates:
        reasons = comparable(baseline, record, controlled)
        value = number(get(record, metric))
        row: dict[str, object] = {"id": record["id"], "value": value, "compatible": not reasons,
                                  "reasons": reasons, "delta": None, "ratio": None, "improvement_pct": None}
        if not reasons and value is not None and base_value is not None:
            row["delta"] = value - base_value
            if base_value:
                row["ratio"] = value / base_value
                sign = -1 if field.get("better") == "min" else 1
                row["improvement_pct"] = sign * 100 * (value - base_value) / abs(base_value)
        elif not reasons:
            row["reasons"] = [f"{metric} unknown for baseline or candidate"]
        rows.append(row)
    return rows


def flatten(record: dict) -> dict:
    """One flat row for tables and charts: stalls become stall.*, config becomes config.*."""
    row = {key: value for key, value in record.items()
           if not isinstance(value, (dict, list)) or key in ("unknown", "qualification")}
    for prefix in ("stalls", "config", "metrics"):
        for key, value in (record.get(prefix) or {}).items():
            if not isinstance(value, (dict, list)):
                row[f"{'stall' if prefix == 'stalls' else prefix}.{key}"] = value
    return row


class Store:
    """Immutable record files in one directory. Re-adding identical content is a no-op."""

    def __init__(self, directory: Path) -> None:
        self.directory = directory
        self._cache: dict[str, tuple[float, dict]] = {}

    def path(self, record_id: str) -> Path:
        if not ID_PATTERN.match(record_id):
            raise RecordError(f"invalid record id {record_id!r}")
        return self.directory / f"{record_id}.json"

    def add(self, record: dict) -> bool:
        """Write a new record; return False if an identical one exists. Raise if it would change one."""
        record = {"schema_version": SCHEMA_VERSION, **record}
        record.setdefault("evidence", evidence_of(record) if record.get("source") in SOURCES
                          and isinstance(record.get("demo"), bool) else None)
        errors = validate(record)
        if errors:
            raise RecordError("; ".join(errors))
        path = self.path(record["id"])
        text = json.dumps(record, indent=2, sort_keys=True) + "\n"
        if path.exists():
            if json.loads(path.read_text(encoding="utf-8")) == json.loads(text):
                return False
            raise RecordConflict(f"record {record['id']} already exists with different content; records are immutable")
        self.directory.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(".tmp")
        temporary.write_text(text, encoding="utf-8")
        temporary.replace(path)
        return True

    def load(self) -> list[dict]:
        records = []
        seen = set()
        for path in sorted(self.directory.glob("*.json")) if self.directory.is_dir() else []:
            mtime = path.stat().st_mtime
            cached = self._cache.get(path.name)
            if cached is None or cached[0] != mtime:
                cached = (mtime, json.loads(path.read_text(encoding="utf-8")))
                self._cache[path.name] = cached
            records.append(cached[1])
            seen.add(path.name)
        for name in set(self._cache) - seen:
            del self._cache[name]
        return records


def enrich(records: list[dict]) -> list[dict]:
    """Attach derived values and cross-record links (verification evidence for the same RTL)."""
    verified: dict[tuple[str, str | None], str] = {}
    for record in records:
        if record.get("source") == "rtl_sim" and record.get("status") == "pass" and record.get("rtl_sha256"):
            verified[(record["rtl_sha256"], config_key(record.get("config")))] = record["id"]
    result = []
    for record in records:
        record = dict(record)
        if record.get("source") in ("synthesis", "implementation", "board") and record.get("rtl_sha256"):
            link = verified.get((record["rtl_sha256"], config_key(record.get("config"))))
            if link:
                record["linked_verification"] = link
        record.update(derive(record))
        result.append(record)
    return result


def join_perf_area(records: list[dict]) -> list[dict]:
    """Pair cycle-model performance with implementation area for the same RTL configuration.

    The rows are composite evidence: simulated IPC × post-route resources. Estimated throughput
    uses the WNS-derived Fmax estimate and is labelled as such; it never qualifies a design."""
    implementations: dict[str, list[dict]] = {}
    for record in records:
        if record.get("source") == "implementation" and record.get("config_key") and not record.get("demo"):
            implementations.setdefault(record["config_key"], []).append(record)
    rows = []
    for model in records:
        if model.get("source") not in ("python_model", "c_model") or model.get("demo") or not model.get("ipc"):
            continue
        for impl in implementations.get(model.get("config_key") or "", []):
            lut = number(impl.get("lut"))
            fmax = number(impl.get("fmax_est_mhz"))
            row = {
                "id": f"{model['id']}+{impl['id']}", "model_id": model["id"], "impl_id": impl["id"],
                "workload": model.get("workload"), "mode": model.get("mode"), "campaign": impl.get("campaign"),
                "revision": impl.get("revision"), "config_key": model["config_key"],
                "comparison_group": f"{model.get('comparison_group')}|{impl.get('comparison_group')}",
                "evidence": "estimated", "basis": "simulated IPC × post-route resources",
                "ipc": model["ipc"], "lut": lut, "ff": number(impl.get("ff")), "carry4": number(impl.get("carry4")),
                "wns_ns": number(impl.get("wns_ns")), "fmax_est_mhz": fmax, "timing": impl.get("timing"),
                "qualified": impl.get("qualified", False),
                "ipc_per_klut": model["ipc"] / (lut / 1000) if lut else None,
                "est_mops": model["ipc"] * fmax if fmax else None,
            }
            row["est_mops_per_klut"] = row["est_mops"] / (lut / 1000) if row["est_mops"] and lut else None
            rows.append(row)
    return rows

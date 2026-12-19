"""Parsers that turn raw tool artifacts into result records.

Sources: Vivado report files, the Python cycle-model benchmark JSON, cocotb/Verilator JUnit XML,
hwflow run records, schema-v1 run files (C models, board runs) and VCD waveforms. Raw artifacts
stay where the tools wrote them; records keep their path and SHA-256.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import xml.etree.ElementTree as ET
from pathlib import Path

from dashboard.records import RTL_DEFAULTS, SCHEMA_VERSION, RecordConflict, RecordError, Store, content_id, mode_label

SKIP_DIRS = {".git", ".Xil", "__pycache__", "chrome-profile", "node_modules", ".mypy_cache", ".ruff_cache"}
MAX_JSON_BYTES = 32 << 20
FLOAT = r"(-?\d+(?:\.\d+)?)"


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def tree_sha256(root: Path, suffixes: tuple[str, ...] = (".sv", ".v", ".svh")) -> str | None:
    """Digest of a source tree: sorted relative paths and their file digests."""
    files = sorted(path for path in root.rglob("*") if path.is_file() and path.suffix in suffixes)
    if not files:
        return None
    listing = [(path.relative_to(root).as_posix(), file_sha256(path)) for path in files]
    return hashlib.sha256(json.dumps(listing).encode()).hexdigest()


def artifact(path: Path, role: str) -> dict:
    return {"path": str(path.resolve()), "sha256": file_sha256(path), "role": role}


# ---------------------------------------------------------------- Vivado reports

def report_header(text: str) -> dict:
    header = {}
    for key, pattern in (("tool", r"\| Tool Version\s*:\s*Vivado v\.(\S+)"), ("date", r"\| Date\s*:\s*(.+?)\s*$"),
                         ("design", r"\| Design\s*:\s*(\S+)"), ("device", r"\| Device\s*:\s*(\S+)"),
                         ("state", r"\| Design State\s*:\s*(\S+)")):
        match = re.search(pattern, text, re.MULTILINE)
        header[key] = match.group(1) if match else None
    return header


def parse_timing_summary(text: str) -> dict:
    """Design Timing Summary, clock table and check_timing counts of report_timing_summary."""
    result: dict = {**report_header(text), "clocks": [], "check_timing": {}}
    lines = text.splitlines()
    for index, line in enumerate(lines):
        if line.strip().startswith("WNS(ns)") and "TNS(ns)" in line:
            for candidate in lines[index + 2:index + 4]:
                values = candidate.split()
                if values and re.fullmatch(FLOAT, values[0]):
                    names = ("wns_ns", "tns_ns", "tns_failing", "tns_total", "whs_ns", "ths_ns", "ths_failing",
                             "ths_total", "wpws_ns", "tpws_ns", "tpws_failing", "tpws_total")
                    for name, value in zip(names, values):
                        result[name] = float(value) if name.endswith("_ns") else int(value)
                    break
            break
    for match in re.finditer(r"^\s*(\S+)\s+\{[^}]*\}\s+" + FLOAT + r"\s+" + FLOAT + r"\s*$", text, re.MULTILINE):
        result["clocks"].append({"name": match.group(1), "period_ns": float(match.group(2)),
                                 "mhz": float(match.group(3))})
    for match in re.finditer(r"^\d+\. checking (\w+) \((\d+)\)", text, re.MULTILINE):
        result["check_timing"][match.group(1)] = int(match.group(2))
    result["constraints_met"] = "All user specified timing constraints are met" in text
    return result


SEPARATOR = re.compile(r"^\s+-{20,}\s+-{10,}\s*$")
CELL = re.compile(r"^\s+(\S+)\s+(\w+)\s+\((Prop_[^)]*)\)\s+" + FLOAT + r"\s+" + FLOAT + r"\s+[rf]?\s*(\S+)")
NET = re.compile(r"^\s+net \(fo=(\d+), (\w+)\)\s+" + FLOAT + r"\s+" + FLOAT + r"\s+(\S+)")


def parse_paths(text: str, limit: int = 10) -> list[dict]:
    """Max-delay (setup) paths with their hop-by-hop data path."""
    section = text.split("Min Delay Paths")[0]
    blocks = re.split(r"^(?=Slack(?: \(\w+\))?\s*:)", section, flags=re.MULTILINE)[1:]
    paths = []
    for block in blocks[:limit]:
        def field(pattern: str) -> str | None:
            match = re.search(pattern, block, re.MULTILINE)
            return match.group(1) if match else None
        slack = field(r"^Slack(?: \(\w+\))?\s*:\s*" + FLOAT + "ns")
        if slack is None:
            continue
        delay = re.search(r"Data Path Delay:\s*" + FLOAT + r"ns\s+\(logic " + FLOAT + r"ns \(" + FLOAT
                          + r"%\)\s+route " + FLOAT + r"ns", block)
        levels = re.search(r"Logic Levels:\s*(\d+)\s*(?:\(([^)]*)\))?", block)
        lines = block.splitlines()
        separators = [i for i, line in enumerate(lines) if SEPARATOR.match(line)]
        hops = []
        if len(separators) >= 3:
            for line in lines[separators[1] + 1:separators[2]]:
                if (cell := CELL.match(line)):
                    hops.append({"kind": "cell", "site": cell.group(1), "type": cell.group(2), "arc": cell.group(3),
                                 "incr_ns": float(cell.group(4)), "path_ns": float(cell.group(5)),
                                 "name": cell.group(6)})
                elif (net := NET.match(line)):
                    hops.append({"kind": "net", "fanout": int(net.group(1)), "state": net.group(2),
                                 "incr_ns": float(net.group(3)), "path_ns": float(net.group(4)),
                                 "name": net.group(5)})
        paths.append({
            "slack_ns": float(slack), "source": field(r"^\s+Source:\s+(\S+)"),
            "destination": field(r"^\s+Destination:\s+(\S+)"),
            "requirement_ns": float(field(r"^\s+Requirement:\s+" + FLOAT) or "nan"),
            "data_path_ns": float(delay.group(1)) if delay else None,
            "logic_ns": float(delay.group(2)) if delay else None,
            "route_ns": float(delay.group(4)) if delay else None,
            "logic_levels": int(levels.group(1)) if levels else None,
            "level_mix": levels.group(2) if levels else None,
            "hops": hops,
        })
    return paths


def parse_utilization(text: str) -> dict:
    """Every site-type row (used/available) and the primitives table of report_utilization."""
    sites: dict[str, dict] = {}
    primitives: dict[str, int] = {}
    header: list[str] = []
    for line in text.splitlines():
        if not line.startswith("|"):
            continue
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if len(cells) < 2:
            continue
        if not re.fullmatch(r"-?\d+(?:\.\d+)?", cells[1]):
            header = cells
            continue
        name, used = cells[0], float(cells[1])
        if header and header[0] == "Ref Name":
            primitives.setdefault(name, int(used))
        elif header and header[0] == "Site Type" and name not in sites:
            available = None
            if "Available" in header and len(cells) > header.index("Available"):
                raw = cells[header.index("Available")]
                available = float(raw) if re.fullmatch(r"\d+(?:\.\d+)?", raw) else None
            sites[name] = {"used": used, "available": available}
    return {**report_header(text), "sites": sites, "primitives": primitives}


def parse_route_status(text: str) -> dict:
    def count(label: str) -> int | None:
        match = re.search(r"# of " + re.escape(label) + r"\.*\s*:\s*(\d+)", text)
        return int(match.group(1)) if match else None
    return {"routable": count("routable nets"), "fully_routed": count("fully routed nets"),
            "routing_errors": count("nets with routing errors")}


def parse_drc(text: str) -> list[dict]:
    rows = re.findall(r"^\|\s*(\S+)\s*\|\s*(Warning|Critical Warning|Error|Advisory)\s*\|\s*(.*?)\s*\|\s*(\d+)\s*\|",
                      text, re.MULTILINE)
    return [{"rule": rule, "severity": severity, "description": description, "checks": int(checks)}
            for rule, severity, description, checks in rows]


def parse_summary(text: str) -> dict:
    """summary.txt written by fpga/implement_backend.tcl."""
    values: dict[str, str] = {}
    for line in text.splitlines():
        if line.startswith("overrides="):
            values["overrides"] = line.split("=", 1)[1].strip()
            continue
        for token in line.split():
            if "=" in token:
                key, value = token.split("=", 1)
                values[key] = value
    return values


def vivado_config(summary: dict) -> dict | None:
    if "mode" not in summary:
        return None
    config = dict(RTL_DEFAULTS, mode=int(summary["mode"]), fixed_slices=int(summary.get("fixed_slices", 2)))
    tokens = summary.get("overrides", "").split()
    for name, value in zip(tokens[::2], tokens[1::2]):
        if name.lower() in config and value.isdigit():
            config[name.lower()] = int(value)
    return config


def source_snapshot(directory: Path, stop: Path) -> Path | None:
    """An RTL snapshot saved next to a build (source/rtl or rtl), searching up to the build root."""
    for folder in (directory, *directory.parents):
        for candidate in (folder / "source" / "rtl", folder / "rtl"):
            if candidate.is_dir():
                return candidate
        if folder == stop or stop not in folder.parents:
            break
    return None


def classify_reports(directory: Path) -> dict:
    """Identify Vivado reports by their header rather than their file name."""
    found: dict = {"utilization": {}, "timing": {}, "paths": None, "route": None, "drc": None, "clocks": None}
    for path in sorted(directory.glob("*.rpt")):
        with path.open("r", encoding="utf-8", errors="replace") as stream:
            head = stream.read(4000)
        command = re.search(r"\| Command\s*:\s*(\S+)", head)
        command = command.group(1) if command else ""
        state = (re.search(r"\| Design State\s*:\s*(\S+)", head) or [None, None])[1]
        phase = {"Routed": "route", "Synthesized": "synth"}.get(state or "")
        if phase is None:
            phase = "route" if "route" in path.stem else "synth" if "synth" in path.stem else None
        if command == "report_utilization" and phase:
            found["utilization"].setdefault(phase, path)
        elif command == "report_timing_summary" and phase:
            found["timing"].setdefault(phase, path)
        elif command == "report_timing" and path.name == "registered_paths.rpt":
            found["registered"] = path
        elif command == "report_timing":
            found["paths"] = found["paths"] or path
        elif command == "report_route_status" or "Design Route Status" in head:
            found["route"] = found["route"] or path
        elif command == "report_drc":
            found["drc"] = found["drc"] or path
        elif command == "report_clocks":
            found["clocks"] = found["clocks"] or path
    return found


def is_vivado_dir(files: list[str]) -> bool:
    return any(name.endswith(".rpt") and name.startswith(("utilization", "synth", "timing")) for name in files)


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace")


def vivado_records(directory: Path, build_root: Path, extra: dict | None = None) -> list[dict]:
    """Synthesis and post-route records from one Vivado output directory."""
    summary_path = directory / "summary.txt"
    summary = parse_summary(read(summary_path)) if summary_path.exists() else {}
    config = vivado_config(summary)
    campaign = directory.parent.name if directory.name in ("route", "synth") else directory.name
    snapshot = source_snapshot(directory, build_root)
    rtl_sha = tree_sha256(snapshot) if snapshot else None
    reports = classify_reports(directory)
    records = []
    for phase, source in (("synth", "synthesis"), ("route", "implementation")):
        util_path = reports["utilization"].get(phase)
        timing_path = reports["timing"].get(phase)
        if util_path is None:
            continue
        util = parse_utilization(read(util_path))
        timing = parse_timing_summary(read(timing_path)) if timing_path else {"clocks": [], "check_timing": {}}
        artifacts = [artifact(util_path, "utilization")]
        if timing_path:
            artifacts.append(artifact(timing_path, "timing summary"))
        if summary_path.exists():
            artifacts.append(artifact(summary_path, "flow summary"))
        paths: list[dict] = []
        registered: dict[str, float] = {}
        route: dict = {}
        drc: list[dict] = []
        if phase == "route":
            for key, role in (("paths", "critical paths"), ("route", "route status"), ("drc", "DRC"), ("clocks", "clocks")):
                if reports[key]:
                    artifacts.append(artifact(reports[key], role))
            for name, role in (("route.log", "Vivado log"), ("route.dcp", "checkpoint")):
                if (directory / name).exists():
                    artifacts.append(artifact(directory / name, role))
            for bit in sorted(directory.glob("*.bit")):
                artifacts.append(artifact(bit, "bitstream"))
            source_of_paths = reports["paths"] or timing_path
            paths = parse_paths(read(source_of_paths)) if source_of_paths else []
            if reports.get("registered"):
                report = reports["registered"]
                internal = parse_paths(read(report), limit=1)
                if not internal or internal[0].get("data_path_ns") is None:
                    raise ValueError(f"No registered setup path with timing breakdown in {report}")
                registered = {
                    "registered_setup_slack_ns": internal[0]["slack_ns"],
                    "registered_data_path_ns": internal[0]["data_path_ns"],
                    "registered_route_ns": internal[0]["route_ns"],
                }
                artifacts.append(artifact(report, "register-to-register paths"))
            route = parse_route_status(read(reports["route"])) if reports["route"] else {}
            drc = parse_drc(read(reports["drc"])) if reports["drc"] else []
        else:
            paths = parse_paths(read(timing_path), limit=1) if timing_path else []
            if (directory / "synth.dcp").exists():
                artifacts.append(artifact(directory / "synth.dcp", "checkpoint"))
        sites, primitives = util["sites"], util["primitives"]
        clocks = timing["clocks"]
        primary = next((clock for clock in clocks if clock["name"] == "core"), clocks[0] if clocks else None)
        wns, whs = timing.get("wns_ns"), timing.get("whs_ns")
        if wns is None:
            timing_state = None
        elif phase == "route":
            timing_state = "pass" if wns >= 0 and (whs is None or whs >= 0) else "fail"
        else:
            timing_state = "pass" if wns >= 0 else "fail"
        if phase == "route":
            drc_errors = sum(row["checks"] for row in drc if row["severity"] == "Error")
            routed = route.get("routing_errors") == 0 and route.get("routable") == route.get("fully_routed")
            status = "pass" if routed and not drc_errors else ("fail" if route else "unknown")
        else:
            status = "pass"
        worst = paths[0] if paths else {}
        part = summary.get("part") or util.get("device")
        design = util.get("design") or timing.get("design")
        record = {
            "id": content_id(f"vivado-{phase}", [item["sha256"] for item in artifacts]),
            "kind": "implementation", "source": source, "demo": False,
            "block": design, "scope": "board top" if any(a["role"] == "bitstream" for a in artifacts)
            or design and design.startswith("basys") else "block (out-of-context)",
            "architecture": mode_label(config), "revision": campaign, "campaign": campaign,
            "comparison_group": f"vivado|{design}|{part}|{primary['mhz'] if primary else '?'}MHz|{util.get('tool')}|{phase}",
            "clock_policy": "fixed target", "unit": None, "workload": None,
            "status": status, "timing": timing_state, "mismatches": None,
            # One clock: WNS refers to it. Several clocks: WNS is the worst over all of them.
            "target_mhz": primary["mhz"] if primary and len(clocks) == 1 else None,
            "clocks": clocks, "clock_mhz": None,
            "lut": sites.get("Slice LUTs", sites.get("Slice LUTs*", {})).get("used"),
            "ff": sites.get("Slice Registers", {}).get("used"),
            "dsp": sites.get("DSPs", {}).get("used"),
            "bram": sites.get("Block RAM Tile", {}).get("used"),
            "carry4": primitives.get("CARRY4", 0) if primitives else None,
            "wns_ns": wns, "tns_ns": timing.get("tns_ns"), "whs_ns": whs if phase == "route" else None,
            "ths_ns": timing.get("ths_ns") if phase == "route" else None,
            "failing_endpoints": timing.get("tns_failing"),
            "hold_failing_endpoints": timing.get("ths_failing") if phase == "route" else None,
            "critical_logic_levels": worst.get("logic_levels"),
            "critical_route_pct": 100 * worst["route_ns"] / worst["data_path_ns"]
                if worst.get("route_ns") is not None and worst.get("data_path_ns") else None,
            "config": config, "part": part, "rtl_sha256": rtl_sha,
            "rtl_snapshot": str(snapshot) if snapshot else None,
            "tools": {"vivado": util.get("tool")}, "report_date": util.get("date"),
            "design_state": util.get("state"), "check_timing": timing["check_timing"],
            "metrics": {"routable_nets": route.get("routable"), "routing_errors": route.get("routing_errors"),
                        **registered},
            "resources": sites, "primitives": primitives, "paths": paths, "drc": drc,
            "artifacts": artifacts,
            "notes": None if timing_path else "No timing summary for this phase.",
            **(extra or {}),
        }
        records.append(record)
    return records


# ---------------------------------------------------------------- cycle-model benchmarks

def is_benchmark(data: object) -> bool:
    return (isinstance(data, dict) and isinstance(data.get("runs"), list) and "operations" in data
            and all(isinstance(run, dict) and "workload_sha256" in run and "cycles" in run for run in data["runs"]))


def benchmark_records(data: dict, path: Path | None, extra: dict | None = None) -> list[dict]:
    """Records from `python -m benchmarks.backend` output. A row exists only if the run retired every
    operation with results identical to the architectural reference, so mismatches are zero."""
    campaign = path.parent.name if path else None
    stall_every = data.get("stall_every", 0)
    records = []
    for row in data["runs"]:
        config = row.get("configuration") or {}
        sha = row["workload_sha256"]
        stall_keys = ("lane", "credit", "shift", "ingress", "output")
        record = {
            "id": content_id("model", data.get("seed"), data.get("operations"), stall_every, row),
            "kind": "benchmark", "source": "python_model", "demo": False,
            "block": "nexus_backend", "scope": "backend (predecoded, cycle model)",
            "architecture": row.get("mode"), "mode": row.get("mode"), "revision": campaign, "campaign": campaign,
            "workload": row.get("workload"), "workload_id": f"{row.get('workload')}-{sha[:8]}",
            "workload_sha256": sha, "comparison_group": f"cycle-model|{sha[:12]}|stall{stall_every}",
            "clock_policy": "cycles only", "unit": "instruction", "seed": data.get("seed"),
            "status": "pass", "timing": None, "mismatches": 0, "tests": None,
            "work": row.get("retired"), "cycles": row.get("cycles"), "clock_mhz": None, "target_mhz": None,
            "preloaded_issue": row.get("preloaded_issue"), "regime": row.get("regime"),
            "stalls": {key: row.get(f"{key}_stall") for key in stall_keys},
            "config": config,
            "metrics": {key: row.get(key) for key in (
                "used_slices", "occupied_lane_slices", "issue_occupancy_sum", "result_occupancy_sum",
                "issue_occupancy_peak", "result_occupancy_peak", "peak_issue_in_run", "result_sha256")},
            "width_histogram": row.get("width_histogram"),
            "operations": data.get("operations"), "stall_every": stall_every,
            "artifacts": [artifact(path, "benchmark JSON")] if path else [],
            **(extra or {}),
        }
        records.append(record)
    return records


# ---------------------------------------------------------------- cocotb / JUnit

MAKE_PARAMETERS = ("mode", "lanes", "slice_width", "fixed_slices", "threads", "issue_depth", "result_depth",
                   "input_ports", "output_ports", "tag_width")


def sim_config(name: str) -> tuple[str | None, dict | None]:
    """Decode the SIM_BUILD directory name produced by sim/Makefile."""
    parts = name.split("_")
    if parts[0] == "width" and len(parts) == 2 and parts[1].isdigit():
        return "alu_slice", {"width": int(parts[1])}
    if parts[0] == "lane" and len(parts) == 3 and all(part.isdigit() for part in parts[1:]):
        return "partitionable_lane", {"slice_width": int(parts[1]), "slices": int(parts[2])}
    if name in ("lab", "tiles"):
        return {"lab": "mac_lab", "tiles": "mac_tiles"}[name], {}
    if parts[0] == "mac" and len(parts) == 3 and all(part.isdigit() for part in parts[1:]):
        return "nexus_mac", {"mac_mode": int(parts[1]), "contexts": int(parts[2])}
    if parts[0] == "backend" and len(parts) == 11 and all(part.isdigit() for part in parts[1:]):
        return "nexus_backend", dict(zip(MAKE_PARAMETERS, map(int, parts[1:])))
    return None, None


def parse_junit(text: str) -> dict:
    root = ET.fromstring(text)
    seed = None
    for prop in root.iter("property"):
        if prop.get("name") == "random_seed":
            seed = int(prop.get("value", "0"))
    cases = []
    for case in root.iter("testcase"):
        failure = case.find("failure") if case.find("failure") is not None else case.find("error")
        skipped = case.find("skipped") is not None
        cases.append({
            "name": case.get("name"), "classname": case.get("classname"), "file": case.get("file"),
            "line": int(case.get("lineno")) if (case.get("lineno") or "").isdigit() else None,
            "time_s": float(case.get("time") or 0), "sim_time_ns": float(case.get("sim_time_ns") or 0),
            "status": "skipped" if skipped else ("fail" if failure is not None else "pass"),
            "message": (failure.get("message") or (failure.text or "").strip()[:4000]) if failure is not None else None,
        })
    return {"seed": seed, "cases": cases}


def junit_records(path: Path, extra: dict | None = None) -> list[dict]:
    parsed = parse_junit(path.read_text(encoding="utf-8", errors="replace"))
    block, config = sim_config(path.parent.name)
    cases = parsed["cases"]
    executed = [case for case in cases if case["status"] != "skipped"]
    failures = sum(case["status"] == "fail" for case in cases)
    status = "inconclusive" if not executed else ("fail" if failures else "pass")
    sha = file_sha256(path)
    campaign = path.parent.parent.name
    vcds = sorted(path.parent.glob("*.vcd")) + sorted(path.parent.parent.glob(f"{path.parent.name}*.vcd"))
    return [{
        "id": content_id("cocotb", sha), "kind": "verification", "source": "rtl_sim", "demo": False,
        "block": block or path.parent.name, "scope": "unit testbench (cocotb + Verilator)",
        "architecture": mode_label(config) if block == "nexus_backend" else None,
        "revision": campaign, "campaign": campaign, "workload": "cocotb regression",
        "comparison_group": f"cocotb|{block}", "clock_policy": "simulation", "unit": None,
        "status": status, "timing": None, "tests": len(executed), "failures": failures,
        "mismatches": 0 if status == "pass" else None, "seed": parsed["seed"],
        "sim_time_ns": sum(case["sim_time_ns"] for case in cases), "wall_s": sum(case["time_s"] for case in cases),
        "config": config, "testcases": cases, "build_dir": path.parent.name,
        "artifacts": [artifact(path, "JUnit results")] + [artifact(vcd, "waveform") for vcd in vcds],
        **(extra or {}),
    }]


# ---------------------------------------------------------------- hwflow

HWFLOW_SOURCES = {"verilator-sim": "rtl_sim", "iverilog-sim": "rtl_sim", "cocotb": "rtl_sim",
                  "yosys": "synthesis", "verilator-lint": "rtl_sim", "slang": "rtl_sim", "sby": "rtl_sim",
                  "eqy": "rtl_sim"}


def is_hwflow(data: object) -> bool:
    return isinstance(data, dict) and data.get("version") == 1 and "adapter" in data and "outcome" in data


def hwflow_records(data: dict, path: Path) -> list[dict]:
    """hwflow run records. Metrics keep hwflow's own names, units and quality."""
    metrics = data.get("metrics") or {}
    flat = {key: entry.get("value") for key, entry in metrics.items() if isinstance(entry, dict)}
    qualities = {entry.get("quality") for entry in metrics.values() if isinstance(entry, dict)}
    measurement = data.get("measurement_stage") or ""
    source = HWFLOW_SOURCES.get(data["adapter"], "implementation" if "route" in measurement or "pnr" in measurement
                                else "rtl_sim")
    outcome = data.get("outcome")
    run_dir = path.parent
    artifacts = [artifact(path, "hwflow record")]
    for name, digest in (data.get("artifacts") or {}).items():
        artifacts.append({"path": str((run_dir / name).resolve()), "sha256": digest, "role": "hwflow artifact"})
    return [{
        "id": f"hwflow-{data['id']}"[:128] if re.fullmatch(r"[A-Za-z0-9._-]+", str(data.get("id"))) else
        content_id("hwflow", file_sha256(path)),
        "kind": "hwflow", "source": source, "demo": False,
        "block": data.get("project"), "scope": f"hwflow stage {data.get('stage')}",
        "architecture": None, "revision": (data.get("source") or {}).get("revision"),
        "campaign": "hwflow", "workload": data.get("stage"),
        "comparison_group": f"hwflow|{data.get('context')}", "clock_policy": None, "unit": None,
        "status": outcome if outcome in ("pass", "fail", "error", "inconclusive") else "unknown",
        "timing": None, "tests": flat.get("tests.executed"), "failures": flat.get("tests.failed"),
        "mismatches": None, "seed": data.get("seed"),
        "commit": (data.get("source") or {}).get("revision"), "dirty": (data.get("source") or {}).get("dirty"),
        "tools": {key: (tool or {}).get("version") if isinstance(tool, dict) else tool
                  for key, tool in (data.get("tools") or {}).items()},
        "metrics": flat, "metric_units": {key: entry.get("unit") for key, entry in metrics.items()
                                          if isinstance(entry, dict)},
        "metric_quality": sorted(quality for quality in qualities if quality),
        "reason": data.get("reason"), "commands": data.get("commands"), "started_at": data.get("started_at"),
        "wall_s": data.get("seconds"), "artifacts": artifacts,
    }]


# ---------------------------------------------------------------- schema-v1 run files

def is_run_file(data: object) -> bool:
    return isinstance(data, dict) and data.get("schema_version") == SCHEMA_VERSION and isinstance(data.get("runs"), list) \
        and not is_benchmark(data)


def run_file_records(data: dict, path: Path | None) -> list[dict]:
    """Records already in the v1 contract (C models, board runs, imports). Taken as written."""
    records = []
    for run in data["runs"]:
        record = dict(run)
        record.setdefault("kind", "import")
        if path is not None:
            record["artifacts"] = list(record.get("artifacts") or []) + [artifact(path, "imported run file")]
        records.append(record)
    return records


def is_single_record(data: object) -> bool:
    return (isinstance(data, dict) and data.get("schema_version") == SCHEMA_VERSION and "runs" not in data
            and isinstance(data.get("id"), str) and isinstance(data.get("source"), str))


def single_record(data: dict, path: Path) -> list[dict]:
    """One record per file (benchmarks/mac.py). Artifact names resolve next to the record file."""
    record = dict(data)
    record.setdefault("kind", "benchmark" if record.get("source") in ("c_model", "python_model") else "import")
    record.setdefault("campaign", path.parent.name)
    artifacts = []
    for item in record.get("artifacts") or []:
        if isinstance(item, str):
            target = path.parent / item
            artifacts.append(artifact(target, "input trace") if target.is_file()
                             else {"path": str(target.resolve()), "sha256": None, "role": "missing at ingestion"})
        elif isinstance(item, dict):
            artifacts.append(item)
    record["artifacts"] = artifacts + [artifact(path, "record file")]
    return [record]


# ---------------------------------------------------------------- scanning

def scan(roots: list[Path], store: Store) -> dict:
    """Parse every recognized artifact below the roots into the store. Idempotent."""
    summary = {"added": 0, "unchanged": 0, "duplicates": 0, "errors": []}

    def keep(records: list[dict], origin: Path) -> None:
        for record in records:
            try:
                summary["added" if store.add(record) else "unchanged"] += 1
            except RecordConflict:
                # Ids are content-derived: the same measurement found at another path.
                summary["duplicates"] += 1
            except (RecordError, OSError) as exc:
                summary["errors"].append(f"{origin}: {exc}")

    for root in roots:
        if not root.is_dir():
            continue
        for directory, folders, files in os.walk(root):
            folders[:] = sorted(name for name in folders if name not in SKIP_DIRS)
            folder = Path(directory)
            try:
                if is_vivado_dir(files):
                    keep(vivado_records(folder, root), folder)
                if "results.xml" in files:
                    keep(junit_records(folder / "results.xml"), folder)
                for name in sorted(files):
                    if not name.endswith(".json") or name.startswith("."):
                        continue
                    path = folder / name
                    if path.stat().st_size > MAX_JSON_BYTES:
                        continue
                    try:
                        data = json.loads(path.read_text(encoding="utf-8-sig"))
                    except (ValueError, UnicodeDecodeError):
                        continue
                    if is_benchmark(data):
                        keep(benchmark_records(data, path), path)
                    elif is_hwflow(data):
                        keep(hwflow_records(data, path), path)
                    elif is_run_file(data):
                        keep(run_file_records(data, path), path)
                    elif is_single_record(data):
                        keep(single_record(data, path), path)
            except (OSError, ValueError, ET.ParseError, KeyError) as exc:
                summary["errors"].append(f"{folder}: {exc}")
    return summary


# ---------------------------------------------------------------- VCD waveforms

def parse_vcd(path: Path, signals: list[str] | None = None, max_changes: int = 200_000) -> dict:
    """Value-change dump: signal table and, for the selected signals, their changes.

    Values are strings ('0', '1', 'x', binary vectors or reals). Without a selection only the
    signal list is returned. Raises ValueError when the selection exceeds max_changes."""
    wanted = set(signals or [])
    timescale, scope, defs = "1ns", [], []
    by_code: dict[str, list[str]] = {}
    changes: dict[str, list[list]] = {name: [] for name in wanted}
    time, end, total = 0, 0, 0
    with path.open("r", encoding="utf-8", errors="replace") as stream:
        tokens = iter_vcd_tokens(stream)
        for token in tokens:
            if token == "$timescale":
                timescale = " ".join(take_until_end(tokens))
            elif token == "$scope":
                body = take_until_end(tokens)
                scope.append(body[1] if len(body) > 1 else "?")
            elif token == "$upscope":
                take_until_end(tokens)
                scope.pop() if scope else None
            elif token == "$var":
                body = take_until_end(tokens)
                if len(body) >= 4:
                    kind, width, code, name = body[0], int(body[1]), body[2], body[3]
                    full = ".".join([*scope, name + (body[4] if len(body) > 4 and body[4].startswith("[") else "")])
                    defs.append({"name": full, "width": width, "kind": kind, "code": code})
                    by_code.setdefault(code, []).append(full)
            elif token in ("$enddefinitions", "$comment", "$date", "$version", "$dumpvars", "$dumpall",
                           "$dumpon", "$dumpoff", "$end"):
                if token in ("$comment", "$date", "$version", "$enddefinitions"):
                    take_until_end(tokens)
                if not wanted and token == "$enddefinitions":
                    break
            elif token.startswith("#"):
                time = int(token[1:])
                end = max(end, time)
            elif token[0] in "bBrR":
                code = next(tokens)
                total = record_change(by_code.get(code, ()), wanted, changes, time, token[1:], total, max_changes)
            elif token[0] in "01xXzZ":
                total = record_change(by_code.get(token[1:], ()), wanted, changes, time, token[0].lower(),
                                      total, max_changes)
    unknown = wanted - {item["name"] for item in defs}
    if unknown:
        raise ValueError(f"unknown signals: {', '.join(sorted(unknown))}")
    return {"timescale": timescale, "end": end, "signals": defs, "changes": changes}


def record_change(names, wanted, changes, time, value, total, limit) -> int:
    for name in names:
        if name in wanted:
            series = changes[name]
            if not series or series[-1][1] != value:
                series.append([time, value])
                total += 1
                if total > limit:
                    raise ValueError(f"waveform selection exceeds {limit} value changes; select fewer signals")
    return total


def iter_vcd_tokens(stream):
    for line in stream:
        yield from line.split()


def take_until_end(tokens) -> list[str]:
    body = []
    for token in tokens:
        if token == "$end":
            break
        body.append(token)
    return body

"""Verify an already loaded ablation image against C schedules and Python arithmetic."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys

from benchmarks.mac_lab import ARCHITECTURES, CAPTURES, reorder
from dashboard.hardware import board_record, open_port, run_workload
from dashboard.ingest import file_sha256, vivado_records
from dashboard.records import Store


def implementation(directory: Path, mode: int, revision: str, variant: str) -> dict:
    build = directory.resolve()
    records = vivado_records(build, build.parent, {
        "architecture": ARCHITECTURES[mode] + "-" + variant,
        "config": {"mac_mode": mode, "contexts": 32, "storage": "LVT", "variant": variant, "depth": 2 if variant.startswith("P2") else 1},
        "commit": revision, "campaign": "MAC exploration D2",
    })
    routed, = [row for row in records if row["source"] == "implementation"]
    core, = [clk for clk in routed["clocks"] if clk["name"] == "core"]
    if (routed["block"] != "basys_mac" or routed["timing"] != "pass" or
            routed["status"] != "pass" or routed["whs_ns"] is None or
            core["mhz"] != 75 or routed["dsp"] != (4 if "DSP" in variant else 0) or not (build / "mac.bit").is_file()):
        raise ValueError(f"Unqualified implementation: {directory}")
    for row in records:
        for item in row["artifacts"]:
            item["path"] = Path(item["path"]).relative_to(Path.cwd()).as_posix()
        Store(Path("results/records")).add(row)
    return routed


def measure(port_name: str, directory: Path, variant: str, build: str, plans: Path) -> None:
    if variant not in ("P1-LUT", "P1-DSP", "P2-LUT", "P2-DSP") or len(build) != 8 or build[-1] not in "589":
        raise ValueError("Supply variant type and seven commit digits followed by mode")
    mode = int(build[-1])
    if mode != 9 and variant != "P1-LUT":
        raise ValueError("Only Direct8 has pipeline and DSP variants")
    revision = subprocess.check_output(["git", "rev-parse", "--verify", build[:7]+"^{commit}"],
                                       text=True).strip()
    if variant == "P1-LUT":
        routed, = [r for r in Store(Path("results/records")).load()
                   if r["source"] == "implementation" and r.get("commit") == revision
                   and r["architecture"] == ARCHITECTURES[mode] + "-LVT" and r["timing"] == "pass"]
        bit, = [a for a in routed["artifacts"] if a["role"] == "bitstream"]
        if file_sha256(directory / "mac.bit") != bit["sha256"]:
            raise ValueError("Baseline image changed")
    else:
        routed = implementation(directory, mode, revision, variant)
    clock, = [clk["mhz"] for clk in routed["clocks"] if clk["name"] == "core"]
    cases = json.loads(plans.read_text())
    expected_cases = {p.stem for p in CAPTURES.glob("*.json") if p.name != "manifest.json"}
    expected_cases.update({f"{n}-w{w}" for n in expected_cases if n.endswith("-ijk") for w in (8,16)})
    if set(cases) != expected_cases or not cases:
        raise ValueError("Missing or extra reference workload")
    output = Path("results/evidence/d2") / build
    output.mkdir(parents=True, exist_ok=False)
    with open_port(port_name, 2) as port:
        for name, by_mode in sorted(cases.items()):
            plan = by_mode[str(mode)]
            base, _, suffix = name.partition("-w")
            workload = json.loads((CAPTURES / f"{base}.json").read_text())["workload"]
            if suffix:
                workload = reorder(workload, int(suffix))
            if workload != plan["workload"]:
                raise ValueError("Wrong C plan")
            if variant == "P1-LUT" and not suffix:
                continue
            flags = {row["tag"]: row["wide"] for row in plan["responses"]}
            result = run_workload(port, workload, int(build, 16), wide_by_tag=flags)
            cycles = [batch["cycles"] for batch in result["batches"]]
            path = output / f"{name}.json"
            capture = dict(workload=workload, result=result, c_issue_groups=plan["groups"])
            path.write_bytes((json.dumps(capture, separators=(",", ":"))+"\n").encode())
            digest = hashlib.sha256(json.dumps(workload, sort_keys=True).encode()).hexdigest()
            record = board_record(result, workload, digest, clock, "100 MHz MMCM x9 /12" if clock == 75 else "100 MHz divided by four",
                                  path.as_posix(), file_sha256(path), routed)
            record["clock_policy"] = f"{clock:g} MHz configured board clock"
            for key in ("architecture", "config", "campaign", "commit", "lut", "ff", "bram", "dsp"):
                record[key] = routed[key]
            record.update(campaign="MAC exploration D2", architecture=routed["architecture"])
            if plan["responses"] != result["responses"] or cycles != [n + int(variant.startswith("P2")) for n in plan["cycles"]]:
                record.update(status="fail", notes="C response or batch cycle mismatch")
            if name == "signed":
                # Invalid operands exercise recovery but are not useful MACs.
                record.update(work=sum(not row["error"] for row in result["responses"]),
                              comparison_group="a1-signed-error-recovery")
            Store(Path("results/records")).add(record)
            print(build, name, cycles, record["status"], flush=True)
            if record["status"] != "pass":
                raise ValueError(f"Check {path}")


if __name__ == "__main__":
    measure(sys.argv[1], Path(sys.argv[2]), sys.argv[3], sys.argv[4], Path(sys.argv[5]))

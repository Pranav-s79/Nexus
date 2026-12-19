"""Summarize measurements on the same eight original workloads and optional schedules."""
from collections import defaultdict
import json
from pathlib import Path

from benchmarks.mac_dse import Design, frontier, run, traces
from dashboard.records import Store


def report() -> list[dict]:
    benchmarks = traces()
    total = sum(map(len, benchmarks.values()))
    records = {r["id"]: r for r in Store(Path("results/records")).load()}
    groups: dict[str, dict[str, dict]] = defaultdict(dict)
    for r in records.values():
        if r.get("campaign") not in ("MAC ablation A1", "MAC exploration D2") or r["source"] != "board":
            continue
        impl = records[r["linked_implementation"]]
        if impl["timing"] != "pass" or r["status"] != "pass" or r["mismatches"] != 0:
            raise ValueError(r["id"])
        name = Path(r["artifacts"][0]["path"]).stem
        group = groups[impl["id"]]
        if name in group:
            raise ValueError(f"Duplicate {name}")
        group[name] = r

    reference = next(g for g in groups.values() if g["mixed"]["build_id"] == "0x2ac4b289")
    points: list[dict] = []
    for key, group in sorted(groups.items()):
        impl = records[key]
        config = impl["config"]
        depth = config.get("depth", 1)
        mode = config["mac_mode"]
        policy = {5: "dynamic", 8: "hybrid"}.get(mode, "fixed")
        d = Design(policy=policy, lanes=1 if mode == 3 else 4, depth=depth)
        mhz = group["mixed"]["clock_mhz"]
        for name, ops in benchmarks.items():
            r = group[name]
            if (r["workload_sha256"] != reference[name]["workload_sha256"] or
                    r["cycles"] != run(ops, d)[0] or r["clock_mhz"] != mhz or r["work"] != len(ops)):
                raise ValueError((key, name))
        floor = sum(run(ops, d)[1] for ops in benchmarks.values())
        for schedule in ("original", "w8", "w16"):
            names = [n + "-" + schedule if schedule != "original" and n.endswith("-ijk") else n
                     for n in benchmarks]
            if any(n not in group for n in names):
                continue
            cycles = sum(group[n]["cycles"] for n in names)
            rate = total * mhz / cycles
            points.append(dict(build=key, label=impl["architecture"], mhz=mhz, schedule=schedule,
                               cycles=cycles, floor=floor, rate=rate, efficiency=rate*1000/impl["lut"],
                               latency_ns=(depth+1)*1000/mhz, lut=impl["lut"], ff=impl["ff"], dsp=impl["dsp"]))
    for scope in ("original", "all"):
        costs = {str(i): (-r["rate"], r["latency_ns"], r["lut"], r["ff"], r["dsp"])
                 for i, r in enumerate(points) if scope == "all" or r["schedule"] == scope}
        best = frontier(costs)
        for i, row in enumerate(points):
            row["pareto_" + scope] = str(i) in best
    return sorted(points, key=lambda row: -row["rate"])


if __name__ == "__main__":
    data = report()
    Path("dashboard/web/mac_dse.json").write_bytes((json.dumps(data, indent=2)+"\n").encode())
    for row in data:
        print(row["label"], row["mhz"], row["schedule"], row["cycles"], row["floor"],
              round(row["rate"], 2), row["pareto_original"], row["pareto_all"])

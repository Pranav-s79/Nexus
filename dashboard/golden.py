"""Golden-model views over the existing Python reference: test vectors, explicit versus autonomous
width decisions, frozen-manifest checks, cycle-level timelines and uploaded workload files.

The arithmetic always comes from models.nexus.execute (the architectural oracle), never from the
placement logic it is used to check.
"""

from __future__ import annotations

import json
import os
from dataclasses import replace
from pathlib import Path

from benchmarks.backend import V1_OPERATIONS, V1_SEED, WORKLOADS, request_for, run, workload, workload_sha256
from models.nexus import WORD_MASK, Backend, Config, Mode, Op, Request, execute, execution_length, signed_word

MODES = {"best_fit": (Mode.BEST_FIT, 2), "first_fit": (Mode.FIRST_FIT, 2), "scalar": (Mode.SCALAR, 2),
         "fixed8": (Mode.FIXED, 1), "fixed16": (Mode.FIXED, 2), "fixed24": (Mode.FIXED, 3)}


def config_for(mode: str, **overrides) -> Config:
    if mode not in MODES:
        raise ValueError(f"mode must be one of {', '.join(MODES)}")
    selected, fixed = MODES[mode]
    return Config(mode=selected, fixed_slices=fixed, **overrides)


def vectors(name: str, operations: int = V1_OPERATIONS, seed: int = V1_SEED, threads: int = 8,
            offset: int = 0, limit: int = 200) -> dict:
    """Operations of a benchmark workload with expected results and per-mode lane widths.

    'explicit' uses the workload's width hint as the minimum slice count; 'autonomous' gives the
    detector no hint. Both are the lengths the allocator would request in that mode."""
    if name not in WORKLOADS:
        raise ValueError(f"workload must be one of {', '.join(WORKLOADS)}")
    if not 1 <= operations <= 100_000:
        raise ValueError("operations must be 1..100000")
    program = workload(name, operations, threads, seed)
    base = Config(threads=threads)
    previous = [0] * threads
    rows, summary = [], {"explicit_wider": 0, "autonomous_narrower_than_hint": 0, "full_width": 0}
    for index, item in enumerate(program):
        request = request_for(base, item, index, previous[item.thread])
        expected = execute(request, base.slices)
        previous[item.thread] = expected.value
        autonomous = replace(request, min_slices=0)
        lengths = {mode: {"explicit": execution_length(config_for(mode, threads=threads), request),
                          "autonomous": execution_length(config_for(mode, threads=threads), autonomous)}
                   for mode in MODES}
        best = lengths["best_fit"]
        summary["explicit_wider"] += best["explicit"] > best["autonomous"]
        summary["autonomous_narrower_than_hint"] += 0 < best["autonomous"] < request.min_slices
        summary["full_width"] += best["autonomous"] == base.slices
        if offset <= index < offset + limit:
            rows.append({
                "index": index, "thread": item.thread, "op": Op(item.opcode).name, "dependent": item.dependent,
                "a": request.a, "b": request.b, "a_signed": signed_word(request.a), "b_signed": signed_word(request.b),
                "hint_bits": item.width_hint, "hint_slices": request.min_slices,
                "expected": expected.value, "expected_signed": signed_word(expected.value), "lengths": lengths,
            })
    return {"workload": name, "operations": operations, "seed": seed, "threads": threads,
            "workload_sha256": workload_sha256(program), "offset": offset, "rows": rows, "summary": summary,
            "slices": base.slices, "slice_width": base.slice_width}


def manifest_check(repo: Path, records: list[dict]) -> dict:
    """Compare regenerated workloads and every ingested model result digest with the frozen manifest."""
    manifest = json.loads((repo / "benchmarks" / "v1_manifest.json").read_text(encoding="utf-8"))
    seed = int(manifest["seed"], 0) if isinstance(manifest["seed"], str) else manifest["seed"]
    rows = []
    for name, frozen in manifest["workloads"].items():
        regenerated = workload_sha256(workload(name, manifest["operations"], manifest["threads"], seed))
        matching = [record for record in records
                    if record.get("workload_sha256") == frozen["workload_sha256"]
                    and record.get("source") in ("python_model", "c_model", "rtl_sim", "board")]
        digests = [(record["id"], (record.get("metrics") or {}).get("result_sha256")) for record in matching]
        rows.append({
            "workload": name, "workload_sha256": frozen["workload_sha256"],
            "generator_matches": regenerated == frozen["workload_sha256"], "regenerated_sha256": regenerated,
            "result_sha256": frozen["result_sha256"], "records": len(digests),
            "result_matches": sum(digest == frozen["result_sha256"] for _, digest in digests),
            "discrepancies": [{"id": record_id, "result_sha256": digest} for record_id, digest in digests
                              if digest is not None and digest != frozen["result_sha256"]],
            "without_digest": sum(digest is None for _, digest in digests),
        })
    return {"seed": seed, "operations": manifest["operations"], "threads": manifest["threads"], "workloads": rows}


STALL_FIELDS = ("lane_stall", "credit_stall", "shift_stall", "ingress_stall", "output_stall")


def timeline(name: str, mode: str, operations: int = 256, seed: int = V1_SEED, start: int = 0, cycles: int = 64,
             **overrides) -> dict:
    """Cycle-by-cycle slice placements of the cycle model on a benchmark workload.

    The workload is driven exactly as the benchmark does, then replayed on a fresh model while
    recording each cycle's grants, retirements, queue occupancy and stall events."""
    if not 1 <= operations <= 20_000 or not 1 <= cycles <= 2048 or start < 0:
        raise ValueError("operations 1..20000, cycles 1..2048, start ≥ 0")
    config = config_for(mode, **overrides)
    program = workload(name, operations, config.threads, seed)
    trace: list = []
    summary = run(config, program, trace=trace)
    backend = Backend(config)
    rows = []
    for cycle, (inputs, ready) in enumerate(trace):
        before = {key: getattr(backend.metrics, key) for key in STALL_FIELDS}
        occupancy = (len(backend.issue), len(backend.results))
        step = backend.step(inputs, out_ready=ready)
        if cycle < start:
            continue
        if cycle >= start + cycles:
            break
        rows.append({
            "cycle": cycle, "issue_occupancy": occupancy[0], "result_occupancy": occupancy[1],
            "admitted": sum(1 for request, accepted in zip(inputs, step.ready) if request is not None and accepted),
            "retired": len(step.retired),
            "stalls": [key[:-6] for key in STALL_FIELDS if getattr(backend.metrics, key) > before[key]],
            "issued": [{"lane": p.lane, "start": p.start, "length": p.length, "thread": p.request.thread,
                        "tag": p.request.tag, "op": Op(p.request.opcode).name if p.request.opcode <= Op.SRA else "ERR"}
                       for p in step.issued],
        })
    return {"workload": name, "mode": mode, "operations": operations, "seed": seed,
            "config": {"lanes": config.lanes, "slices": config.slices, "slice_width": config.slice_width,
                       "threads": config.threads, "shift_units": config.shift_units},
            "total_cycles": summary["cycles"], "ipc": summary["ipc"], "start": start, "rows": rows}


# ---------------------------------------------------------------- uploaded workload files

ALU_OPS = {op.name.lower(): op for op in Op}
PLAN_FIELDS = {"precision", "allocation", "lane", "lanes", "slice", "slices", "tile", "tiles", "mode", "width"}
RANGES = {"signed": {4: (-8, 7), 8: (-128, 127)}, "unsigned": {4: (0, 15), 8: (0, 255)}}


def validate_workload(data: object) -> dict:
    """Validate a human-readable test-vector file (architecture spec §4) and compute reference results.

    MAC follows the proposed numerical contract (§3.4): operands must fit INT8 of the declared
    signedness or the operation is an out-of-range error that leaves the accumulator unchanged;
    accumulators wrap modulo 2^32. ALU operations use the architectural oracle."""
    errors: list[str] = []
    if not isinstance(data, dict):
        return {"valid": False, "errors": ["top level must be an object"]}
    if data.get("schema_version") != 1:
        errors.append("schema_version must be 1")
    signedness = data.get("signedness")
    if signedness not in RANGES:
        errors.append("signedness must be 'signed' or 'unsigned' (declared, never inferred)")
    operations = data.get("operations")
    if not isinstance(operations, list) or not operations:
        errors.append("operations must be a nonempty list")
        operations = []
    explicit = data.get("mode") == "explicit"
    tags: set[int] = set()
    accumulators: dict[str, int] = {}
    results = []
    for position, op in enumerate(operations):
        where = f"operation {position}"
        if not isinstance(op, dict):
            errors.append(f"{where}: must be an object")
            continue
        tag = op.get("tag")
        if not isinstance(tag, int) or tag < 0 or tag in tags:
            errors.append(f"{where}: tag must be a unique non-negative integer")
        else:
            tags.add(tag)
        plan = sorted(PLAN_FIELDS & set(op))
        if plan and not explicit:
            errors.append(f"{where}: execution-plan fields {plan} are not allowed in an autonomous workload")
        thread = op.get("thread")
        if not isinstance(thread, int) or not 0 <= thread < 8:
            errors.append(f"{where}: thread must be 0..7")
        a, b, name = op.get("a"), op.get("b"), op.get("op")
        if not all(isinstance(value, int) and not isinstance(value, bool) for value in (a, b)):
            errors.append(f"{where}: a and b must be integers")
            continue
        if name == "mac":
            acc = op.get("acc")
            if not isinstance(acc, int) or acc < 0:
                errors.append(f"{where}: acc must be a non-negative integer")
                continue
            if signedness not in RANGES:
                continue
            key = f"t{thread}.acc{acc}"
            fits = {bits: all(low <= value <= high for value in (a, b))
                    for bits, (low, high) in RANGES[signedness].items()}
            if not fits[8]:
                results.append({"tag": tag, "op": name, "key": key, "error": "out_of_range",
                                "state": accumulators.get(key, 0)})
                continue
            state = (accumulators.get(key, 0) + a * b) & WORD_MASK
            accumulators[key] = state
            results.append({"tag": tag, "op": name, "key": key, "product": a * b, "state": state,
                            "state_signed": signed_word(state), "min_mode": "4x4" if fits[4] else "8x8"})
        elif name in ALU_OPS:
            response = execute(Request(a & WORD_MASK, b & WORD_MASK, ALU_OPS[name], thread or 0, tag or 0), 4)
            results.append({"tag": tag, "op": name, "result": response.value, "result_signed": signed_word(response.value)})
        else:
            errors.append(f"{where}: op must be 'mac' or one of {', '.join(ALU_OPS)}")
    return {"valid": not errors, "errors": errors, "operations": len(operations), "results": results,
            "final_state": accumulators, "oracle": "dashboard reference (Python); not the C golden model"}


def serial_ports() -> list[dict]:
    """USB-UART devices visible to the host (discovery only; opening a port needs pyserial)."""
    ports = []
    if os.name == "nt":
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DEVICEMAP\SERIALCOMM") as key:
                index = 0
                while True:
                    try:
                        device, port, _ = winreg.EnumValue(key, index)
                    except OSError:
                        break
                    ports.append({"port": port, "device": device})
                    index += 1
        except OSError:
            pass
    else:
        for pattern in ("ttyUSB*", "ttyACM*"):
            ports += [{"port": str(path), "device": path.name} for path in sorted(Path("/dev").glob(pattern))]
    return ports

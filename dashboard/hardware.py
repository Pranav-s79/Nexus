"""Host side of the MAC lab protocol v1 (docs/experiments/TRANSPORT.md).

Frame bytes come only from fpga/frames.py; this module adds the session: RESET and build-ID check,
LOAD/RUN/GET per batch of at most 16 entries, NEXT between batches (accumulators persist), response
verification against the reference results, and a byte-level transcript. Scheduling and width
decisions stay in the hardware: nothing here sends a precision or an allocation.
"""

from __future__ import annotations

import struct
from datetime import datetime, timezone

from dashboard.golden import validate_workload
from dashboard.records import content_id
from fpga.frames import decode, encode_batch, frame

RESET, LOAD, RUN, GET, NEXT = 0, 1, 2, 3, 4
BATCH = 16
FRAME_BYTES = 18


class LinkError(RuntimeError):
    pass


def open_port(name: str, timeout: float = 1.0):
    """115200 8N1 serial port. pyserial is optional: install it to enable the live link."""
    try:
        import serial  # type: ignore[import-not-found]
    except ImportError as exc:
        raise LinkError("pyserial is not installed in the dashboard's Python (python -m pip install pyserial)") from exc
    return serial.Serial(name, 115200, bytesize=8, parity="N", stopbits=1, timeout=timeout)


class Session:
    """One outstanding frame at a time over a byte stream with read(n) and write(bytes)."""

    def __init__(self, port) -> None:
        self.port = port
        self.sequence = 0
        self.transcript: list[dict] = []

    def call(self, command: int, payload: bytes = b"") -> bytes:
        sequence = self.sequence
        request = frame(command, sequence, payload)
        self.port.write(request)
        reply = self.port.read(FRAME_BYTES)
        self.transcript.append({"tx": request.hex(" "), "rx": reply.hex(" ")})
        if len(reply) != FRAME_BYTES:
            raise LinkError(f"timeout after {len(reply)} of {FRAME_BYTES} bytes (command {command}); "
                            "restart the experiment with RESET")
        if reply[3] == 0xFF:
            raise LinkError(f"board rejected command {command} sequence {sequence}")
        try:
            body = decode(reply, command, sequence)
        except ValueError as exc:
            raise LinkError(str(exc)) from exc
        self.sequence = (sequence + 1) % 256
        return body


def run_workload(port, workload: dict, expected_build: int | None = None, *,
                 wide_by_tag: dict[int, bool] | None = None) -> dict:
    """Replay a validated MAC workload and compare every response with the reference."""
    check = validate_workload(workload)
    if not check["valid"]:
        raise LinkError("; ".join(check["errors"]))
    operations = workload["operations"]
    if any(op.get("op") != "mac" for op in operations):
        raise LinkError("the MAC lab accepts mac operations only")
    expected = {result["tag"]: result for result in check["results"]}
    if wide_by_tag is None:
        wide_by_tag = {tag: ref.get("min_mode") == "8x8" for tag, ref in expected.items()}
    elif wide_by_tag.keys() != expected.keys() or any(type(flag) is not bool for flag in wide_by_tag.values()):
        raise LinkError("Expected a boolean width flag for every workload tag")
    session = Session(port)
    build_id = struct.unpack_from("<I", session.call(RESET))[0]
    if expected_build is not None and build_id != expected_build:
        raise LinkError(f"build ID 0x{build_id:08x} does not match the expected 0x{expected_build:08x}")

    batches, responses = [], []
    for start in range(0, len(operations), BATCH):
        chunk = operations[start:start + BATCH]
        if start:
            session.call(NEXT)
        for fill, prepared in enumerate(encode_batch({**workload, "operations": chunk}), 1):
            loaded = session.call(LOAD, prepared[5:17])
            if loaded[0] != fill:
                raise LinkError(f"batch at {start}: LOAD returned {loaded[0]}, expected {fill}")
        reply = session.call(RUN)
        cycles, count = struct.unpack_from("<IB", reply)
        batches.append({"first": start, "entries": len(chunk), "cycles": cycles, "completions": count})
        if count != len(chunk):
            raise LinkError(f"batch at {start}: {count} completions for {len(chunk)} entries")
        for index in range(count):
            result, tag, context, flags = struct.unpack_from("<IHBB", session.call(GET, bytes([index])))
            responses.append({"index": start + index, "tag": tag, "context": context, "result": result,
                              "error": bool(flags & 1), "wide": bool(flags & 2)})

    mismatches = []
    seen = set()
    for op, response in zip(operations, responses, strict=True):
        reference = expected.get(response["tag"])
        problem = None
        if reference is None or response["tag"] in seen:
            problem = "unknown or duplicate tag"
        elif response["tag"] != op["tag"]:
            problem = "unexpected completion order"
        elif response["context"] != 4 * op["thread"] + op["acc"]:
            problem = "wrong accumulator context"
        elif response["wide"] != wide_by_tag[response["tag"]]:
            problem = "incorrect width flag"
        elif "error" in reference:
            if not response["error"] or response["result"] != 0:
                problem = "expected an out-of-range error with zero result"
        elif response["error"] or response["result"] != reference["state"]:
            problem = f"expected {reference['state']}"
        seen.add(response["tag"])
        if problem:
            mismatches.append({**response, "problem": problem})
    missing = sorted(set(expected) - seen)
    return {"build_id": build_id, "batches": batches, "responses": responses, "mismatches": mismatches,
            "missing_tags": missing, "cycles": sum(b["cycles"] for b in batches),
            "transcript": session.transcript, "reference": check}


def board_record(result: dict, workload: dict, workload_sha256: str, clock_mhz: float, clock_basis: str,
                 transcript_path: str, transcript_sha256: str, implementation: dict | None) -> dict:
    """A board measurement record. The clock is whatever the operator recorded, with its basis."""
    if not clock_mhz or clock_mhz <= 0:
        raise LinkError("record the core clock (MHz) used for this run")
    ok = not result["mismatches"] and not result["missing_tags"]
    return {
        "id": content_id("board", transcript_sha256),
        "kind": "board", "source": "board", "demo": False,
        "block": "basys_mac", "scope": "board (MAC lab)", "architecture": "B5",
        "workload": workload.get("name") or f"upload-{workload_sha256[:8]}", "workload_id": workload_sha256[:12],
        "workload_sha256": workload_sha256, "comparison_group": f"board-mac|{workload_sha256[:12]}",
        "clock_policy": "board clock as recorded", "unit": "MAC",
        "status": "pass" if ok else "fail",
        # Timing comes from the routed build the operator says was programmed, never assumed.
        "timing": implementation.get("timing") if implementation else None,
        "linked_implementation": implementation.get("id") if implementation else None,
        "mismatches": len(result["mismatches"]) + len(result["missing_tags"]),
        "tests": len(result["responses"]), "work": len(workload["operations"]), "cycles": result["cycles"],
        "clock_mhz": clock_mhz, "clock_basis": clock_basis, "target_mhz": None,
        "build_id": f"0x{result['build_id']:08x}", "batches": result["batches"],
        "measured_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "artifacts": [{"path": transcript_path, "sha256": transcript_sha256, "role": "UART transcript"}]
        + [dict(item, role=f"programmed {item['role']}") for item in (implementation or {}).get("artifacts", [])
           if item.get("role") == "bitstream"],
        "notes": "Cycles are counted on chip from first presentation to final completion; serial time excluded.",
    }

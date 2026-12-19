"""Predict each preloaded issue group, including batch drains, with the C oracle."""
import ctypes as c
import json
from pathlib import Path
import sys

from benchmarks.mac import Word

ARCHITECTURES = {3: "B3", 5: "B5", 6: "B3b", 8: "Hybrid", 9: "Direct8"}
CAPTURES = Path("results/evidence/b5-20261219")


def predict(lib: c.CDLL, workload: dict, mode: int) -> dict:
    if mode not in ARCHITECTURES or workload["signedness"] not in ("signed", "unsigned"):
        raise ValueError("Unsupported lab configuration")
    ptr = c.POINTER(Word)
    lib.issue.argtypes = [ptr, ptr, Word, ptr, c.c_bool, c.c_bool, c.c_int]
    lib.issue.restype = Word
    signed = int(workload["signedness"] == "signed")
    ops = workload["operations"]
    state = (Word*35)()
    responses: list[dict] = []
    batches: list[list[int]] = []
    for start in range(0, len(ops), 16):
        pos = start
        end = min(start + 16, len(ops))
        groups: list[int] = []
        while pos < end:
            rows = [(op["a"], op["b"], 0, signed, op["thread"]*4+op["acc"], op["tag"], 0, 0)
                    for op in ops[pos:min(end, pos+4)]]
            data = (Word*32)(*(v for row in rows for v in row))
            out = (Word*16)()
            n = lib.issue(state, data, len(rows), out, True, True, mode)
            if not 1 <= n <= len(rows):
                raise RuntimeError(f"Invalid issue count {n} at {pos}")
            for i in range(n):
                responses.append(dict(index=pos+i, tag=rows[i][5], context=rows[i][4],
                                      result=out[4*i], error=bool(out[4*i+1]), wide=out[4*i+2] == 8))
            pos += n
            groups.append(n)
        batches.append(groups)
    return dict(responses=responses, groups=batches, cycles=[len(g)+1 for g in batches])


def reorder(workload: dict, window: int) -> dict:
    """Offline list scheduling within existing batches, preserving each context FIFO."""
    if window not in (8, 16):
        raise ValueError(window)
    ops = workload["operations"]
    ordered: list[dict] = []
    for start in range(0, len(ops), 16):
        pending = ops[start:start+16]
        while pending:
            first: dict[tuple[int, int], int] = {}
            counts: dict[tuple[int, int], int] = {}
            for i, op in enumerate(pending[:window]):
                key = (op["thread"], op["acc"])
                first.setdefault(key, i)
                counts[key] = counts.get(key, 0) + 1
            # Full lookahead favors the longest remaining dependence chains.
            keys = list(first)
            if window == 16:
                keys.sort(key=lambda k: -counts[k])
            chosen = [first[k] for k in keys[:4]]
            ordered.extend(pending[i] for i in chosen)
            pending = [op for i, op in enumerate(pending) if i not in chosen]
    return dict(workload, name=f"{workload['name']}-w{window}", operations=ordered)


def suite(library: Path, output: Path) -> None:
    lib = c.CDLL(str(library.resolve()))
    plans: dict[str, dict] = {}
    for path in sorted(CAPTURES.glob("*.json")):
        if path.name == "manifest.json":
            continue
        workload = json.loads(path.read_text())["workload"]
        cases = {path.stem: workload}
        if path.stem.endswith("-ijk"):
            for window in (8, 16):
                cases[f"{path.stem}-w{window}"] = reorder(workload, window)
        for name, case in cases.items():
            plans[name] = {mode: dict(workload=case, **predict(lib, case, mode)) for mode in (5, 8, 9)}
            print(name, {m: sum(r["cycles"]) for m, r in plans[name].items()})
    with output.open("x", encoding="utf-8") as stream:
        json.dump(plans, stream, sort_keys=True)


if __name__ == "__main__":
    suite(Path(sys.argv[1]), Path(sys.argv[2]))

"""Finite, deterministic MAC issue model. All timing here is in core cycles."""
from collections import Counter
from dataclasses import asdict, dataclass
from itertools import product
import json
from pathlib import Path
from random import Random
from typing import Iterable, NamedTuple


class Op(NamedTuple):
    context: int
    wide: bool


@dataclass(frozen=True)
class Design:
    policy: str = "fixed"
    lanes: int = 4
    depth: int = 1
    batch: int = 16
    banks: int = 0  # zero denotes conflict-free multiport storage
    window: int = 0  # zero denotes strict prefix
    gap: int = 1  # minimum spacing for updates to the same context

    def __post_init__(self) -> None:
        if self.policy not in ("fixed", "hybrid", "dynamic"):
            raise ValueError(self.policy)
        if min(self.lanes, self.depth, self.batch, self.gap) < 1 or min(self.banks, self.window) < 0:
            raise ValueError(self)
        if self.gap > self.depth:
            raise ValueError("Dependency delay must fit the drained pipeline")
        if self.policy == "dynamic" and self.lanes != 4:
            raise ValueError("B5 has four coupled tiles")


def traces() -> dict[str, list[Op]]:
    result: dict[str, list[Op]] = {}
    for path in sorted(Path("results/evidence/a1/2ac4b289").glob("*.json")):
        if path.stem == "signed":  # deliberate invalid commands
            continue
        workload = json.loads(path.read_text())["workload"]
        lo, hi = (-8, 7) if workload["signedness"] == "signed" else (0, 15)
        result[path.stem] = [
            Op(row["thread"] * 4 + row["acc"], not (lo <= row["a"] <= hi and lo <= row["b"] <= hi))
            for row in workload["operations"]
        ]
    if len(result) != 8:
        raise ValueError("Missing A1 performance traces")
    return result


def lower_bound(ops: list[Op], d: Design) -> int:
    """Optimistic cycles per nonempty batch including drain."""
    def div(n: int) -> int:
        return (n + d.lanes - 1) // d.lanes

    if not ops:
        return 0
    wide = sum(op.wide for op in ops)
    repeats = max(Counter(op.context for op in ops).values())
    bound = max(div(len(ops)), 1 + (repeats - 1) * d.gap)
    if d.policy == "dynamic":
        bound = max(bound, wide + div(len(ops) - wide))
    if d.policy == "hybrid":
        bound = max(bound, wide)
    if d.banks:
        bound = max(bound, max(Counter(op.context % d.banks for op in ops).values()))
    return bound + d.depth


def run(ops: list[Op], d: Design) -> tuple[int, int]:
    cycles = bound = 0
    for start in range(0, len(ops), d.batch):
        pending = ops[start:start + d.batch]
        bound += lower_bound(pending, d)
        ready: dict[int, int] = {}
        while pending:
            blocked: set[int] = set()
            used: set[int] = set()
            selected: set[int] = set()
            for index, op in enumerate(pending):
                if d.window and index >= d.window:
                    break
                c = op.context
                bank = c % d.banks if d.banks else c
                conflict = (c in blocked or bank in used or ready.get(c, 0) > cycles
                            or (op.wide and d.policy != "fixed" and bool(selected)))
                blocked.add(c)  # even a skipped older update must stay first
                if conflict:
                    if d.window:
                        continue
                    break
                selected.add(index)
                used.add(bank)
                ready[c] = cycles + d.gap
                if len(selected) == d.lanes or (op.wide and d.policy == "dynamic"):
                    break
            pending = [op for i, op in enumerate(pending) if i not in selected]
            cycles += 1
        cycles += d.depth
    return cycles, bound


def bank_stress() -> dict[str, dict[int, int]]:
    """Distinguish suite locality from modulo mapping on less regular inputs."""
    rng = Random(0xD2)
    patterns = {
        "uniform": [Op(rng.randrange(32), True) for _ in range(4096)],
        "stride4": [Op(4*(i % 8), True) for i in range(4096)],
        "contiguous": [Op(i % 32, True) for i in range(4096)],
    }
    return {name: {banks: run(ops, Design(banks=banks))[0] for banks in (0, 2, 4, 8)}
            for name, ops in patterns.items()}


def sweep() -> Iterable[Design]:
    for policy, lanes, depth, batch, banks, window in product(
            ("fixed", "hybrid", "dynamic"), (1, 2, 4, 8), (1, 2, 3, 4),
            (4, 8, 16, 32, 64), (0, 2, 4, 8), (0, 8)):
        if (policy == "dynamic" and lanes != 4) or (policy == "hybrid" and lanes == 1):
            continue
        for gap in sorted({1, depth}):
            yield Design(policy, lanes, depth, batch, banks, window, gap)


def frontier(costs: dict[str, tuple[float, ...]]) -> list[str]:
    """Minimize every coordinate. Tied designs remain visible."""
    return sorted(k for k, a in costs.items() if not any(
        a != b and all(y <= x for x, y in zip(a, b, strict=True)) for b in costs.values()))


if __name__ == "__main__":
    workloads = traces()
    for design in sweep():
        pairs = [run(ops, design) for ops in workloads.values()]
        print(json.dumps(dict(**asdict(design), cycles=sum(c for c, _ in pairs),
                              floor=sum(b for _, b in pairs))))

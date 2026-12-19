"""Generate two legal loop orders for a signed 4x4 matrix product on the MAC lab."""

import json
from random import Random
from typing import TypedDict

from benchmarks.mac import SEED


class Operation(TypedDict):
    op: str
    thread: int
    acc: int
    tag: int
    a: int
    b: int


def matrices(mixed: bool) -> tuple[list[list[int]], list[list[int]]]:
    rng = Random(SEED)
    a = [[rng.randrange(-8, 8) for _ in range(4)] for _ in range(4)]
    b = [[rng.randrange(-8, 8) for _ in range(4)] for _ in range(4)]
    if mixed:
        # One wide reduction channel, identical for both traversals.
        b[3] = [rng.randrange(8, 128) for _ in range(4)]
    return a, b


class Workload(TypedDict):
    schema_version: int
    signedness: str
    name: str
    operations: list[Operation]


def workload(mixed: bool, interleaved: bool) -> Workload:
    a, b = matrices(mixed)
    order = "ikj" if interleaved else "ijk"
    width = "mixed" if mixed else "int4"
    operations: list[Operation] = []
    for i in range(4):
        for outer in range(4):
            for inner in range(4):
                j, k = (inner, outer) if interleaved else (outer, inner)
                operations.append(Operation(op="mac", thread=i, acc=j, tag=16*i+4*j+k,
                                            a=a[i][k], b=b[k][j]))
    return Workload(schema_version=1, signedness="signed", name=f"matmul4-{width}-{order}",
                    operations=operations)


if __name__ == "__main__":
    for wide_channel in (False, True):
        for interleave in (False, True):
            print(json.dumps(workload(wide_channel, interleave)))

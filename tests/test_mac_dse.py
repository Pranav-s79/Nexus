"""Independent checks against real captures and closed-form cycle counts."""
from itertools import product
import json
from pathlib import Path
import unittest

from benchmarks.mac_dse import Design, Op, bank_stress, frontier, run, sweep, traces
from benchmarks.mac_lab import reorder


class Exploration(unittest.TestCase):
    def test_bound(self) -> None:
        for d in sweep():
            for ops in ([Op(i, False) for i in range(17)], [Op(0, True)] * 11,
                        [Op(i % 5, i % 3 == 0) for i in range(24)]):
                cycles, floor = run(ops, d)
                self.assertGreaterEqual(cycles, floor, d)
        self.assertEqual(len(set(sweep())), 2240)
        self.assertEqual(run([], Design()), (0, 0))
        for args in (dict(policy="dynamic", lanes=2), dict(banks=-1), dict(batch=0), dict(gap=2)):
            with self.assertRaises(ValueError):
                Design(**args)

    def test_exact(self) -> None:
        for n, depth in product((1, 4, 15, 16, 17, 32), (1, 2, 4)):
            d = Design(depth=depth)
            drains = ((n+15)//16) * depth
            total = (n+3)//4 + drains
            self.assertEqual(run([Op(i, False) for i in range(n)], d), (total, total))
            self.assertEqual(run([Op(0, True)]*n, d), (n+drains, n+drains))
        self.assertEqual(run([Op(0, True)]*4, Design(depth=3, gap=3)), (13, 13))
        self.assertEqual(run([Op(4*i, False) for i in range(4)], Design(banks=4)), (5, 5))
        self.assertEqual(run([Op(0, False), Op(1, True)], Design(policy="hybrid")), (3, 2))

    def test_a1(self) -> None:
        for name, ops in traces().items():
            for build, policy in (("35abce25", "dynamic"), ("2ac4b288", "hybrid"),
                                  ("2ac4b289", "fixed")):
                row = json.loads(Path(f"results/evidence/a1/{build}/{name}.json").read_text())
                self.assertEqual(run(ops, Design(policy=policy))[0], row["result"]["cycles"])

    def test_schedule(self) -> None:
        for name in traces():
            case = json.loads(Path(f"results/evidence/a1/2ac4b289/{name}.json").read_text())
            before = case["workload"]["operations"]
            for window in (8, 16):
                after = reorder(case["workload"], window)["operations"]
                self.assertEqual(len(before), len(after))
                for i in range(0, len(before), 16):
                    for ctx in range(32):
                        def chain(rows: list[dict]) -> list[dict]:
                            return [op for op in rows[i:i+16] if op["thread"]*4 + op["acc"] == ctx]
                        self.assertEqual(chain(before), chain(after))

    def test_banking(self) -> None:
        stress = bank_stress()
        self.assertEqual(stress["stride4"][4], 256 * 17)
        self.assertEqual(stress["contiguous"][4], 256 * 5)
        self.assertLess(stress["uniform"][0], stress["uniform"][8])
        self.assertLess(stress["uniform"][8], stress["uniform"][4])

    def test_frontier(self) -> None:
        self.assertEqual(frontier({"a": (1,2), "b": (2,1), "c": (2,2), "d": (1,2)}), ["a","b","d"])

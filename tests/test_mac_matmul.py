import unittest

from benchmarks.mac_matmul import matrices, workload


class MatrixProduct(unittest.TestCase):
    def test_matched_traversals(self) -> None:
        for mixed in (False, True):
            a, b = matrices(mixed)
            expected = [[sum(x*y for x, y in zip(row, col, strict=True))
                         for col in zip(*b, strict=True)] for row in a]
            serial, parallel = [workload(mixed, order)["operations"] for order in (False, True)]
            self.assertNotEqual(serial, parallel)
            self.assertEqual(sorted(parallel, key=lambda op: op["tag"]), serial)
            for ops in (serial, parallel):
                self.assertEqual(sorted(op["tag"] for op in ops), list(range(64)))
                self.assertEqual(sum(op["b"] > 7 for op in ops), 16 if mixed else 0)
                actual = [[0]*4 for _ in range(4)]
                for op in ops:
                    actual[op["thread"]][op["acc"]] += op["a"] * op["b"]
                self.assertEqual(actual, expected)
                for i in range(4):
                    for j in range(4):
                        tags = [op["tag"] for op in ops if (op["thread"], op["acc"]) == (i,j)]
                        self.assertEqual(tags, list(range(16*i+4*j, 16*i+4*j+4)))

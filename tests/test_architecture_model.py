import json
import unittest
from dataclasses import replace
from pathlib import Path

from benchmarks.backend import V1_OPERATIONS, V1_SEED, WORKLOADS, preloaded_issue, run, workload, workload_sha256
from models.nexus import Backend, Config, Mode, Op, QueuePolicy, Request, Response, execute, execution_length


def preload(config: Config, lengths: tuple[int, ...]) -> Backend:
    backend = Backend(config)
    requests = [Request(1, 1, Op.ADD, i, i, size) for i, size in enumerate(lengths)]
    assert all(backend.step(requests).ready)
    return backend


class ArchitectureTests(unittest.TestCase):
    def test_best_fit_preserves_large_gap(self) -> None:
        config = Config(input_ports=4)
        best = preload(config, (2, 3, 1, 2)).step([None] * 4)
        first = preload(replace(config, mode=Mode.FIRST_FIT), (2, 3, 1, 2)).step([None] * 4)
        self.assertEqual([(item.lane, item.start) for item in best.issued], [(0, 0), (1, 0), (1, 3), (0, 2)])
        self.assertEqual([(item.lane, item.start) for item in first.issued], [(0, 0), (1, 0), (0, 2)])

    def test_bypass_and_strict_policies(self) -> None:
        config = Config(input_ports=4)
        bypass = preload(config, (3, 3, 2, 1))
        strict = preload(replace(config, queue_policy=QueuePolicy.STRICT), (3, 3, 2, 1))
        self.assertEqual([item.request.tag for item in bypass.step([None] * 4).issued], [0, 1, 3])
        self.assertEqual([item.request.tag for item in strict.step([None] * 4).issued], [0, 1])
        self.assertEqual(bypass.metrics.lane_stall, 1)
        self.assertEqual(strict.metrics.lane_stall, 1)

    def test_width_selection_and_full_width_semantics(self) -> None:
        config = Config()
        cases = [
            (Op.ADD, 127, 1, 0, 1, 128),
            (Op.ADD, 0xFFFFFF80, 0xFFFFFF80, 0, 1, 0xFFFFFF00),
            (Op.SUB, 127, 0xFFFFFF80, 0, 1, 255),
            (Op.SUB, 0xFFFFFF80, 127, 0, 1, 0xFFFFFF01),
            (Op.ADD, 128, 1, 0, 2, 129),
            (Op.ADD, 0x00800000, 1, 0, 4, 0x00800001),
            (Op.ADD, 0x007FFFFF, 1, 0, 3, 0x00800000),
            (Op.XOR, 0xFFFFFFFF, 0, 3, 3, 0xFFFFFFFF),
            (Op.SLT, 0xFFFFFFFF, 0, 0, 4, 1),
            (Op.SLTU, 0xFFFFFFFF, 0, 0, 4, 0),
            (Op.SRA, 0x80000000, 63, 0, 0, 0xFFFFFFFF),
        ]
        for opcode, a, b, minimum, length, value in cases:
            with self.subTest(opcode=opcode, a=a, b=b, minimum=minimum):
                request = Request(a, b, opcode, 0, 1, minimum)
                self.assertEqual(execution_length(config, request), length)
                self.assertEqual(execute(request, config.slices), Response(value, 0, 1))
        for opcode, minimum in ((15, 1), (Op.ADD, 5)):
            request = Request(1, 1, opcode, 0, 0, minimum)
            self.assertEqual(execute(request, config.slices), Response(0, 0, 0, True))
        fixed = replace(config, mode=Mode.FIXED, fixed_slices=2)
        self.assertEqual(execution_length(fixed, Request(0, 0, Op.ADD, 0, 0)), 2)
        self.assertEqual(execution_length(fixed, Request(0, 0, Op.ADD, 0, 0, 3)), 4)

    def test_credits_and_retire_admit_on_same_edge(self) -> None:
        config = Config(result_depth=1, output_ports=1)
        backend = preload(config, (1, 1))
        first = backend.step([None, None], out_ready=False)
        self.assertEqual([item.request.tag for item in first.issued], [0])
        replacement = Request(1, 1, Op.ADD, 0, 2)
        hold = backend.step([replacement, None], out_ready=False)
        self.assertEqual(hold.visible, (Response(2, 0, 0),))
        self.assertFalse(hold.ready[0])
        self.assertEqual(hold.issued, ())
        advance = backend.step([replacement, None])
        self.assertEqual(advance.retired, hold.visible)
        self.assertTrue(advance.ready[0])
        self.assertEqual([item.request.tag for item in advance.issued], [1])
        self.assertEqual(backend.metrics.output_stall, 1)
        self.assertEqual(backend.metrics.credit_stall, 2)
        backend.step([None, None])
        backend.step([None, None])
        self.assertEqual(backend.metrics.retired, 3)
        self.assertTrue(backend.idle)

    def test_shared_shift_bandwidth(self) -> None:
        operands = [Request(8, 1, Op.SRL, 0, 1), Request(8, 1, Op.SLL, 1, 2)]
        for units in (1, 2):
            backend = Backend(Config(shift_units=units))
            backend.step(operands)
            step = backend.step([None, None])
            self.assertEqual(len(step.issued), units)
            self.assertEqual(backend.metrics.shift_stall, 2 - units)
            self.assertEqual(backend.metrics.used_slices, 0)

    def test_configuration_validation(self) -> None:
        for options in ({"slice_width": 7}, {"result_depth": 1}, {"issue_depth": 0},
                        {"mode": Mode.FIXED, "fixed_slices": 0}, {"shift_units": 0}):
            with self.subTest(options=options), self.assertRaises(ValueError):
                Config(**options)
        backend = Backend()
        with self.assertRaises(ValueError):
            backend.step([None])
        with self.assertRaises(ValueError):
            backend.step([Request(-1, 0, Op.ADD, 0, 1), None])
        self.assertTrue(backend.idle)
        self.assertEqual(backend.metrics.cycles, 0)

    def test_benchmark_is_deterministic_and_preserves_values(self) -> None:
        config = Config()
        program = workload("dependent", 160, config.threads, V1_SEED)
        reference = run(config, program, stall_every=7)
        self.assertEqual(reference, run(config, program, stall_every=7))
        for mode in Mode:
            result = run(replace(config, mode=mode), program, stall_every=7)
            self.assertEqual(result["result_sha256"], reference["result_sha256"])
            self.assertEqual(result["retired"], len(program))
        narrow = workload("narrow8", 16, 8, V1_SEED)
        self.assertEqual(preloaded_issue(config, narrow), 8)
        self.assertEqual(preloaded_issue(replace(config, mode=Mode.SCALAR), narrow), 2)

    def test_v1_workload_manifest(self) -> None:
        manifest_path = Path(__file__).resolve().parents[1] / "benchmarks" / "v1_manifest.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        self.assertEqual(int(manifest["seed"], 0), V1_SEED)
        self.assertEqual(manifest["operations"], V1_OPERATIONS)
        self.assertEqual(set(manifest["workloads"]), set(WORKLOADS))
        config = Config(threads=manifest["threads"])
        for name, expected in manifest["workloads"].items():
            with self.subTest(name=name):
                program = workload(name, V1_OPERATIONS, config.threads, V1_SEED)
                self.assertEqual(workload_sha256(program), expected["workload_sha256"])
                self.assertEqual(run(config, program)["result_sha256"], expected["result_sha256"])


if __name__ == "__main__":
    unittest.main()

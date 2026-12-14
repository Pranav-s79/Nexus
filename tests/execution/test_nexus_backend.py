import os
from collections import Counter, deque
from collections.abc import Sequence
from random import Random

import cocotb
from cocotb.handle import HierarchyObject
from cocotb.triggers import Timer

from benchmarks.backend import V1_SEED, run, workload
from models.nexus import Backend, Config, Cycle, Mode, Op, Request, Response, WORD_MASK, execute


def simulation_config() -> Config:
    return Config(
        mode=Mode(int(os.environ["MODE"])),
        **{name: int(os.environ[name.upper()]) for name in (
            "slice_width", "lanes", "fixed_slices", "threads", "issue_depth",
            "result_depth", "input_ports", "output_ports", "tag_width",
        )},
    )


def pack(values: Sequence[int], width: int) -> int:
    return sum(value << (index * width) for index, value in enumerate(values))


def field(packed: int, index: int, width: int) -> int:
    return (packed >> (index * width)) & ((1 << width) - 1)


class Harness:
    def __init__(self, dut: HierarchyObject) -> None:
        self.dut = dut
        self.config = simulation_config()
        self.model = Backend(self.config)
        self.tick = 0

    def drive_inputs(self, inputs: Sequence[Request | None]) -> None:
        cfg = self.config
        self.dut.in_valid.value = pack([int(request is not None) for request in inputs], 1)
        values = [request if request is not None else Request(0, 0, 0, 0, 0) for request in inputs]
        self.dut.in_a.value = pack([request.a for request in values], 32)
        self.dut.in_b.value = pack([request.b for request in values], 32)
        self.dut.in_opcode.value = pack([request.opcode for request in values], 4)
        self.dut.in_thread.value = pack([request.thread for request in values], cfg.thread_bits)
        self.dut.in_tag.value = pack([request.tag for request in values], cfg.tag_width)
        self.dut.in_min_slices.value = pack([request.min_slices for request in values], cfg.size_bits)

    async def reset(self) -> None:
        dut = self.dut
        self.model = Backend(self.config)
        self.drive_inputs([None] * self.config.input_ports)
        dut.clk.value = 0
        dut.reset.value = 1
        dut.out_ready.value = 0
        dut.stats_enable.value = 0
        dut.stats_clear.value = 0
        await Timer(5, unit="ns")
        dut.clk.value = 1
        await Timer(5, unit="ns")
        dut.clk.value = 0
        dut.reset.value = 0

    async def step(
        self, inputs: Sequence[Request | None], *, out_ready: bool = True,
        stats_enable: bool = True, stats_clear: bool = False,
    ) -> Cycle:
        cfg, dut = self.config, self.dut
        self.drive_inputs(inputs)
        dut.out_ready.value = int(out_ready)
        dut.stats_enable.value = int(stats_enable)
        dut.stats_clear.value = int(stats_clear)
        idle = self.model.idle
        expected = self.model.step(inputs, out_ready=out_ready, stats_enable=stats_enable,
                                   stats_clear=stats_clear)
        await Timer(5, unit="ns")
        context = f"cycle={self.tick}, config={cfg}, inputs={inputs}, out_ready={out_ready}"
        assert int(dut.idle.value) == idle, context
        assert int(dut.in_ready.value) == pack([int(ready) for ready in expected.ready], 1), context
        assert int(dut.out_valid.value) == (1 << len(expected.visible)) - 1, context
        actual = tuple(Response(
            field(int(dut.out_result.value), port, 32),
            field(int(dut.out_thread.value), port, cfg.thread_bits),
            field(int(dut.out_tag.value), port, cfg.tag_width),
            bool(field(int(dut.out_error.value), port, 1)),
        ) for port in range(len(expected.visible)))
        assert actual == expected.visible, f"{context}, expected={expected.visible}, actual={actual}"
        dut.clk.value = 1
        await Timer(5, unit="ns")
        dut.clk.value = 0
        self.tick += 1
        metrics = self.model.metrics
        counters = {
            "cycles": metrics.cycles,
            "retired": metrics.retired,
            "used_slices": metrics.used_slices,
            "occupied_lane_slices": metrics.occupied_lane_slices,
            "width_histogram": pack(metrics.width_histogram, 64),
            "stall_cycles": pack([metrics.lane_stall, metrics.credit_stall, metrics.shift_stall,
                                  metrics.ingress_stall, metrics.output_stall], 64),
            "occupancy_sum": pack([metrics.issue_occupancy_sum, metrics.result_occupancy_sum], 64),
            "occupancy_peak": pack([metrics.issue_occupancy_peak, metrics.result_occupancy_peak], 64),
        }
        for name, value in counters.items():
            actual_counter = int(getattr(dut, name).value)
            assert actual_counter == value, f"{context}, {name}: expected {value}, actual {actual_counter}"
        return expected

    async def run(self, requests: Sequence[Request], rng: Random) -> Counter[Response]:
        queues = [deque(requests[port::self.config.input_ports])
                  for port in range(self.config.input_ports)]
        results: Counter[Response] = Counter()
        for tick in range(40 * len(requests) + 100):
            if not any(queues) and self.model.idle:
                return results
            inputs = [queue[0] if queue else None for queue in queues]
            step = await self.step(inputs, out_ready=(tick % 31 >= 9 and rng.randrange(4) != 0))
            for queue, ready in zip(queues, step.ready):
                if queue and ready:
                    queue.popleft()
            results.update(step.retired)
        raise AssertionError("backend failed to drain after finite output stalls")


@cocotb.test()
async def arithmetic_routing_and_backpressure(dut: HierarchyObject) -> None:
    harness = Harness(dut)
    cfg = harness.config
    await harness.reset()
    rng = Random(0x4E45585553)
    vectors: list[tuple[int, int, int, int]] = []

    for length in range(1, cfg.slices + 1):
        bits = length * cfg.slice_width
        bound = 1 << (bits - 1)
        edge = [0, 1, -1, bound - 1, -bound, bound, -bound - 1]
        for opcode in Op:
            for a in edge:
                for b in edge:
                    vectors.append((opcode, a & WORD_MASK, b & WORD_MASK, length))
    for _ in range(1200):
        length = rng.randint(1, cfg.slices)
        bound = 1 << (length * cfg.slice_width - 1)
        a = rng.randrange(-bound, bound) & WORD_MASK
        b = rng.randrange(-bound, bound) & WORD_MASK
        vectors.append((rng.randrange(16), a, b, rng.choice([0, length, cfg.slices])))
    for opcode in range(10, 16):
        vectors.append((opcode, WORD_MASK, WORD_MASK, 0))
    if cfg.slices < (1 << cfg.size_bits) - 1:
        vectors.append((Op.ADD, 1, 2, cfg.slices + 1))
    rng.shuffle(vectors)
    requests = [Request(a, b, opcode, rng.randrange(cfg.threads), tag % (1 << cfg.tag_width), minimum)
                for tag, (opcode, a, b, minimum) in enumerate(vectors)]
    actual = await harness.run(requests, rng)
    assert actual == Counter(execute(request, cfg.slices) for request in requests)
    assert harness.model.metrics.retired == len(requests)
    dut._log.info("%s, slice=%d: %d requests retired with all counters checked over %d cycles",
                  cfg.mode.name, cfg.slice_width, len(requests), harness.tick)


@cocotb.test()
async def reset_and_counter_window(dut: HierarchyObject) -> None:
    harness = Harness(dut)
    cfg = harness.config
    nothing = [None] * cfg.input_ports
    await harness.reset()
    if cfg.threads < (1 << cfg.thread_bits):
        invalid_thread = [Request(0, 0, Op.ADD, cfg.threads, 0), *nothing[1:]]
        assert not (await harness.step(invalid_thread)).ready[0]
    requests = [Request(0x80000000, 31, Op.SRA, 0, 1)] * cfg.input_ports
    assert (await harness.step(requests)).ready == (True,) + (False,) * (cfg.input_ports - 1)
    await harness.step(nothing, out_ready=False, stats_clear=True)
    await harness.step(nothing, out_ready=False, stats_enable=False)
    assert not harness.model.idle
    await harness.reset()
    assert not (await harness.step(nothing)).visible
    await harness.step(requests, stats_enable=False)
    await harness.step(nothing)
    assert (await harness.step(nothing)).retired == (Response(WORD_MASK, 0, 1),)


@cocotb.test()
async def invalid_tail_after_flush(dut: HierarchyObject) -> None:
    """Reset clears occupancy while old shift and lane payloads remain in storage."""
    harness = Harness(dut)
    cfg = harness.config
    empty = [None] * cfg.input_ports
    for opcode in (Op.SLL, Op.SUB):
        await harness.reset()
        count = min(cfg.input_ports, cfg.issue_depth, cfg.threads)
        requests = [Request(9, 2, opcode, i, 0) for i in range(count)]
        await harness.step([*requests, *empty[count:]])
        await harness.reset()
        await harness.step(empty, out_ready=False)
        await harness.step([Request(3, 1, Op.SRL, 0, 0), *empty[1:]])
        await harness.step(empty, out_ready=False)
        assert (await harness.step(empty)).retired == (Response(1, 0, 0),)
        assert harness.model.idle


@cocotb.test()
async def replay_benchmark_workloads(dut: HierarchyObject) -> None:
    harness = Harness(dut)
    cfg = harness.config
    for name in ("fragmentation", "mixed", "dependent", "shift"):
        await harness.reset()
        program = workload(name, 192, cfg.threads, V1_SEED)
        trace: list[tuple[tuple[Request | None, ...], bool]] = []
        result = run(cfg, program, stall_every=7, trace=trace)
        for inputs, ready in trace:
            await harness.step(inputs, out_ready=ready)
        assert harness.model.idle
        assert int(dut.retired.value) == result["retired"] == len(program)
        assert int(dut.cycles.value) == result["cycles"] == len(trace)

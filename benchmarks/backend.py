import argparse
import json
from collections import deque
from collections.abc import Sequence
from dataclasses import asdict, dataclass, replace
from hashlib import sha256
from random import Random

from models.nexus import Backend, Config, Mode, Op, QueuePolicy, Request, WORD_MASK, execute


@dataclass(frozen=True)
class Work:
    a: int
    b: int
    opcode: int
    thread: int
    width_hint: int
    dependent: bool = False


WORKLOADS = ("narrow8", "narrow16", "full32", "mixed", "fragmentation", "shift", "dependent")
PACKED_OPS = (Op.ADD, Op.SUB, Op.AND, Op.OR, Op.XOR)
V1_SEED = 0x4E45585553
V1_OPERATIONS = 2048


def workload(name: str, operations: int, threads: int, seed: int) -> tuple[Work, ...]:
    if name not in WORKLOADS or operations < 1 or threads < 1:
        raise ValueError("provide a known workload and positive operation and thread counts")
    rng = Random(seed)
    result: list[Work] = []
    for index in range(operations):
        match name:
            case "narrow8":
                bits = 8
            case "narrow16":
                bits = 16
            case "full32":
                bits = 32
            case "fragmentation":
                bits = (16, 24, 8, 16, 24, 24, 16, 16)[index % 8]
            case _:
                bits = rng.choice((8, 16, 24, 32))
        bound = 1 << (bits - 1)
        a = rng.randrange(-bound, bound) & WORD_MASK
        b = rng.randrange(-bound, bound) & WORD_MASK
        if name == "shift":
            opcode = rng.choice([Op.SLL, Op.SRL, Op.SRA, Op.ADD, Op.XOR])
        elif name in ("mixed", "dependent") and index % 8 == 0:
            opcode = rng.choice((Op.SLT, Op.SLTU, Op.SLL, Op.SRL, Op.SRA))
        else:
            opcode = rng.choice(PACKED_OPS)
        result.append(Work(a, b, opcode, index % threads, bits, name == "dependent" and index >= threads))
    return tuple(result)


def workload_sha256(program: Sequence[Work]) -> str:
    return sha256(json.dumps([asdict(item) for item in program], sort_keys=True).encode()).hexdigest()


def request_for(config: Config, item: Work, index: int, previous: int) -> Request:
    minimum = (item.width_hint + config.slice_width - 1) // config.slice_width
    tag = index % (1 << config.tag_width)
    return Request(previous if item.dependent else item.a, item.b, item.opcode, item.thread, tag, minimum)


def run(
    config: Config, program: Sequence[Work], stall_every: int = 0,
    *, trace: list[tuple[tuple[Request | None, ...], bool]] | None = None,
) -> dict[str, object]:
    """Drive ready thread heads round-robin and measure from first admission through drain."""
    if stall_every == 1 or stall_every < 0:
        raise ValueError("stall period must be zero or at least two cycles")
    if any(not 0 <= item.thread < config.threads for item in program):
        raise ValueError("workload thread exceeds the configured thread count")
    backend = Backend(config)
    queues: list[deque[tuple[int, Work]]] = [deque() for _ in range(config.threads)]
    for index, item in enumerate(program):
        queues[item.thread].append((index, item))
    previous = [0] * config.threads
    outstanding: dict[int, tuple[int, Request]] = {}
    values = [0] * len(program)
    retired_total = 0
    next_thread = 0
    issue_peak = 0
    for tick in range(16 + len(program) * (4 + stall_every)):
        if retired_total == len(program):
            break
        ready = not stall_every or (tick + 1) % stall_every != 0
        # The visible result can be forwarded to a dependent admission on its retirement edge.
        returning = {response.thread: response.value for response in backend.results[:config.output_ports]} if ready else {}
        inputs: list[Request | None] = []
        selected: list[tuple[int, Request]] = []
        for offset in range(config.threads):
            thread = (next_thread + offset) % config.threads
            if queues[thread] and (thread not in outstanding or thread in returning):
                index, item = queues[thread][0]
                request = request_for(config, item, index, returning.get(thread, previous[thread]))
                inputs.append(request)
                selected.append((index, request))
                if len(inputs) == config.input_ports:
                    break
        inputs.extend([None] * (config.input_ports - len(inputs)))
        if trace is not None:
            trace.append((tuple(inputs), ready))
        step = backend.step(inputs, out_ready=ready)
        issue_peak = max(issue_peak, len(step.issued))
        for response in step.retired:
            index, request = outstanding.pop(response.thread)
            expected = execute(request, config.slices)
            if response != expected or response.error:
                raise RuntimeError(f"incorrect retirement of {request}: {response}")
            previous[response.thread] = response.value
            values[index] = response.value
            retired_total += 1
        for (index, request), accepted in zip(selected, step.ready):
            if accepted:
                queues[request.thread].popleft()
                outstanding[request.thread] = (index, request)
                next_thread = (request.thread + 1) % config.threads
    else:
        raise RuntimeError("benchmark did not drain within the cycle limit")

    if not backend.idle or outstanding or any(queues):
        raise RuntimeError("benchmark finished with pending operations")
    reference_previous = [0] * config.threads
    for index, item in enumerate(program):
        reference = execute(request_for(config, item, index, reference_previous[item.thread]), config.slices)
        if reference.error or values[index] != reference.value:
            raise RuntimeError(f"architectural mismatch at operation {index}: {item}")
        reference_previous[item.thread] = reference.value
    metrics = backend.metrics
    return {
        **asdict(metrics),
        "ipc": metrics.retired / metrics.cycles if metrics.cycles else 0.0,
        "peak_issue_in_run": issue_peak,
        "result_sha256": sha256(b"".join(value.to_bytes(4, "little") for value in values)).hexdigest(),
    }


def preloaded_issue(config: Config, program: Sequence[Work]) -> int:
    """Measure one dispatch with distinct threads and a full window of ready operands."""
    count = min(len(program), config.threads, config.issue_depth, config.result_depth)
    if count == 0:
        return 0
    if len({item.thread for item in program[:count]}) != count:
        raise ValueError("execution-only peak window requires distinct threads")
    backend = Backend(replace(config, input_ports=count))
    requests = [request_for(config, item, index, 0) for index, item in enumerate(program[:count])]
    first = backend.step(requests, stats_enable=False)
    if not all(first.ready):
        raise RuntimeError("failed to preload issue window")
    return len(backend.step([None] * count).issued)


def main() -> None:
    parser = argparse.ArgumentParser(description="NEXUS V1 cycle-level backend benchmarks")
    parser.add_argument("--workload", choices=WORKLOADS, default="mixed")
    parser.add_argument("--operations", type=int, default=V1_OPERATIONS)
    parser.add_argument("--seed", type=lambda value: int(value, 0), default=V1_SEED)
    parser.add_argument("--mode", choices=[mode.name.lower() for mode in Mode], default="best_fit")
    parser.add_argument("--queue-policy", choices=[policy.value for policy in QueuePolicy], default="bypass")
    defaults = Config()
    for option in ("slice_width", "lanes", "fixed_slices", "threads", "issue_depth",
                   "result_depth", "input_ports", "output_ports", "tag_width", "shift_units"):
        parser.add_argument(f"--{option.replace('_', '-')}", type=int, default=getattr(defaults, option))
    parser.add_argument("--stall-every", type=int, default=0)
    parser.add_argument("--suite", action="store_true", help="compare all V1 workloads in matched and wide-port regimes")
    args = parser.parse_args()
    options = vars(args).copy()
    for key in ("workload", "operations", "seed", "stall_every", "suite"):
        del options[key]
    options["mode"] = Mode[args.mode.upper()]
    options["queue_policy"] = QueuePolicy(args.queue_policy)
    config = Config(**options)
    baseline_names = (("scalar", Mode.SCALAR, 2), ("fixed8", Mode.FIXED, 1),
                      ("fixed16", Mode.FIXED, 2), ("fixed24", Mode.FIXED, 3),
                      ("first_fit", Mode.FIRST_FIT, 2), ("best_fit", Mode.BEST_FIT, 2))
    if args.suite and config.slice_width != 8:
        parser.error("the V1 suite fixes slice width at 8 bits")

    rows: list[dict[str, object]] = []
    for name in WORKLOADS if args.suite else (args.workload,):
        program = workload(name, args.operations, config.threads, args.seed)
        workload_digest = workload_sha256(program)
        regimes = (("configured", config), ("wide", replace(config, input_ports=config.threads,
                   output_ports=min(config.threads, config.result_depth)))) if args.suite else (("configured", config),)
        for regime, capacity in regimes:
            configurations = ([(label, replace(capacity, mode=mode, fixed_slices=fixed))
                               for label, mode, fixed in baseline_names] if args.suite else [(args.mode, capacity)])
            for label, variant in configurations:
                rows.append({"workload": name, "workload_sha256": workload_digest, "regime": regime,
                             "mode": label, "configuration": asdict(variant),
                             "preloaded_issue": preloaded_issue(variant, program),
                             **run(variant, program, args.stall_every)})
    print(json.dumps({"seed": args.seed, "operations": args.operations, "stall_every": args.stall_every,
                      "runs": rows}, indent=2))


if __name__ == "__main__":
    main()

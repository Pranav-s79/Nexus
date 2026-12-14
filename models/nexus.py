from collections.abc import Sequence
from dataclasses import dataclass
from enum import Enum, IntEnum


WORD_BITS = 32
WORD_MASK = (1 << WORD_BITS) - 1


class Op(IntEnum):
    ADD = 0
    SUB = 1
    AND = 2
    OR = 3
    XOR = 4
    SLT = 5
    SLTU = 6
    SLL = 7
    SRL = 8
    SRA = 9


class Mode(IntEnum):
    BEST_FIT = 0
    FIRST_FIT = 1
    SCALAR = 2
    FIXED = 3


class QueuePolicy(str, Enum):
    BYPASS = "bypass"
    STRICT = "strict"


@dataclass(frozen=True)
class Config:
    mode: Mode = Mode.BEST_FIT
    slice_width: int = 8
    lanes: int = 2
    fixed_slices: int = 2
    threads: int = 8
    issue_depth: int = 8
    result_depth: int = 8
    input_ports: int = 2
    output_ports: int = 2
    tag_width: int = 16
    queue_policy: QueuePolicy = QueuePolicy.BYPASS
    shift_units: int = 1

    def __post_init__(self) -> None:
        if self.slice_width <= 0 or WORD_BITS % self.slice_width:
            raise ValueError("slice width must divide 32")
        if min(self.lanes, self.threads, self.issue_depth, self.result_depth,
               self.input_ports, self.output_ports, self.tag_width, self.shift_units) <= 0:
            raise ValueError("lanes, threads, depths, port counts, tag width and shifters must be positive")
        if self.output_ports > self.result_depth:
            raise ValueError("output ports cannot exceed result depth")
        if self.mode is Mode.FIXED and not 1 <= self.fixed_slices <= self.slices:
            raise ValueError("fixed width must fit one lane")

    @property
    def slices(self) -> int:
        return WORD_BITS // self.slice_width

    @property
    def size_bits(self) -> int:
        return self.slices.bit_length()

    @property
    def thread_bits(self) -> int:
        return max(1, (self.threads - 1).bit_length())


@dataclass(frozen=True)
class Request:
    a: int
    b: int
    opcode: int
    thread: int
    tag: int
    min_slices: int = 0


@dataclass(frozen=True)
class Response:
    value: int
    thread: int
    tag: int
    error: bool = False


@dataclass(frozen=True)
class Placement:
    request: Request
    length: int
    lane: int | None = None
    start: int = 0


@dataclass(frozen=True)
class Cycle:
    ready: tuple[bool, ...]
    visible: tuple[Response, ...]
    retired: tuple[Response, ...]
    issued: tuple[Placement, ...]


@dataclass
class Metrics:
    width_histogram: list[int]
    cycles: int = 0
    retired: int = 0
    used_slices: int = 0
    occupied_lane_slices: int = 0
    lane_stall: int = 0
    credit_stall: int = 0
    shift_stall: int = 0
    ingress_stall: int = 0
    output_stall: int = 0
    issue_occupancy_sum: int = 0
    result_occupancy_sum: int = 0
    issue_occupancy_peak: int = 0
    result_occupancy_peak: int = 0


def signed_word(value: int) -> int:
    return value if value < (1 << 31) else value - (1 << WORD_BITS)


def execute(request: Request, slices: int) -> Response:
    """Evaluate the architectural result without using placement or slice arithmetic."""
    if not 0 <= request.opcode <= Op.SRA or request.min_slices > slices:
        return Response(0, request.thread, request.tag, error=True)

    a, b = request.a, request.b
    match Op(request.opcode):
        case Op.ADD:
            value = a + b
        case Op.SUB:
            value = a - b
        case Op.AND:
            value = a & b
        case Op.OR:
            value = a | b
        case Op.XOR:
            value = a ^ b
        case Op.SLT:
            value = int(signed_word(a) < signed_word(b))
        case Op.SLTU:
            value = int(a < b)
        case Op.SLL:
            value = a << (b & 31)
        case Op.SRL:
            value = a >> (b & 31)
        case Op.SRA:
            value = signed_word(a) >> (b & 31)
    return Response(value & WORD_MASK, request.thread, request.tag)


def execution_length(config: Config, request: Request) -> int:
    if request.min_slices > config.slices or not 0 <= request.opcode <= Op.SRA:
        return config.slices
    if request.opcode >= Op.SLL:
        return 0
    if request.opcode >= Op.SLT or config.mode is Mode.SCALAR:
        return config.slices

    if config.mode is Mode.FIXED:
        candidates = (config.fixed_slices,)
    else:
        candidates = range(max(1, request.min_slices), config.slices)
    for length in candidates:
        bound = 1 << (length * config.slice_width - 1)
        if length >= request.min_slices and all(
            -bound <= signed_word(value) < bound for value in (request.a, request.b)
        ):
            return length
    return config.slices


class Backend:
    """Cycle model of the ordered issue queue, lane allocator and result queue."""

    def __init__(self, config: Config = Config()) -> None:
        self.config = config
        self.issue: list[Request] = []
        self.results: list[Response] = []
        self.metrics = Metrics([0] * config.slices)

    @property
    def idle(self) -> bool:
        return not (self.issue or self.results)

    def step(
        self,
        inputs: Sequence[Request | None],
        *,
        out_ready: bool = True,
        stats_enable: bool = True,
        stats_clear: bool = False,
    ) -> Cycle:
        cfg = self.config
        if len(inputs) != cfg.input_ports:
            raise ValueError("provide one entry per input port")
        for request in inputs:
            if request is not None and not (
                0 <= request.a <= WORD_MASK and 0 <= request.b <= WORD_MASK
                and 0 <= request.opcode < 16 and 0 <= request.thread < (1 << cfg.thread_bits)
                and 0 <= request.tag < (1 << cfg.tag_width)
                and 0 <= request.min_slices < (1 << cfg.size_bits)
            ):
                raise ValueError(f"request cannot be represented at the interface: {request}")

        visible = tuple(self.results[:cfg.output_ports])
        retired = visible if out_ready else ()
        results = self.results[len(retired):]
        remaining = [cfg.slices] * cfg.lanes
        shifts = cfg.shift_units
        issued: list[Placement] = []
        issue: list[Request] = []
        lane_stall = credit_stall = shift_stall = False

        for index, request in enumerate(self.issue):
            length = execution_length(cfg, request)
            if len(results) == cfg.result_depth:
                credit_stall = True
            elif length == 0:
                if shifts:
                    shifts -= 1
                    issued.append(Placement(request, length))
                    results.append(execute(request, cfg.slices))
                    continue
                shift_stall = True
            else:
                candidates = [lane for lane, free in enumerate(remaining) if length <= free]
                if candidates:
                    lane = (min(candidates, key=remaining.__getitem__)
                            if cfg.mode is Mode.BEST_FIT else candidates[0])
                    start = cfg.slices - remaining[lane]
                    issued.append(Placement(request, length, lane, start))
                    remaining[lane] -= length
                    results.append(execute(request, cfg.slices))
                    continue
                lane_stall = True

            if cfg.queue_policy is QueuePolicy.STRICT:
                issue.extend(self.issue[index:])
                break
            issue.append(request)

        busy = {request.thread for request in issue} | {result.thread for result in results}
        ready: list[bool] = []
        for request in inputs:
            thread = 0 if request is None else request.thread
            accepted = thread < cfg.threads and thread not in busy and len(issue) < cfg.issue_depth
            ready.append(accepted)
            if accepted and request is not None:
                issue.append(request)
                busy.add(thread)

        if stats_clear:
            self.metrics = Metrics([0] * cfg.slices)
        elif stats_enable:
            metrics = self.metrics
            metrics.cycles += 1
            metrics.retired += len(retired)
            metrics.used_slices += sum(cfg.slices - free for free in remaining)
            metrics.occupied_lane_slices += cfg.slices * sum(free < cfg.slices for free in remaining)
            for placement in issued:
                if placement.length:
                    metrics.width_histogram[placement.length - 1] += 1
            metrics.lane_stall += int(lane_stall)
            metrics.credit_stall += int(credit_stall)
            metrics.shift_stall += int(shift_stall)
            metrics.ingress_stall += int(any(req is not None and not accept for req, accept in zip(inputs, ready)))
            metrics.output_stall += int(not out_ready and bool(self.results))
            metrics.issue_occupancy_sum += len(self.issue)
            metrics.result_occupancy_sum += len(self.results)
            metrics.issue_occupancy_peak = max(metrics.issue_occupancy_peak, len(self.issue))
            metrics.result_occupancy_peak = max(metrics.result_occupancy_peak, len(self.results))

        self.issue, self.results = issue, results
        return Cycle(tuple(ready), visible, retired, tuple(issued))

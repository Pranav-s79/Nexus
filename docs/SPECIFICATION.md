# NEXUS — Architecture & Experimental Specification

**Revision:** 0.2 · 2026-12-18  
**Status:** proposed research baseline, not RTL- or FPGA-validated  
**Target:** Digilent Basys 3, Artix-7 XC7A35T; SystemVerilog implementation; independent C references

This is the central engineering context for NEXUS. It supersedes contradictory earlier proposals, but does not freeze optimization choices or prescribe a development timeline. Keep a decision only when it is correct, measurable, and defensible. All benchmark figures in the dashboard's example dataset are synthetic.

## 1. Research question

Can a programmable, multithreaded processor with dynamically composable execution hardware improve **useful throughput per hardware resource** on irregular integer and quantized inference workloads, without requiring the host to schedule or choose arithmetic precision?

Three separable research hypotheses:

- **H1 — composition:** sharing narrow arithmetic slices can deliver higher useful throughput or lower resource cost than fixed-width units under comparable constraints.
- **H2 — autonomy:** hardware width detection and dynamic allocation improve usability and, for suitable workloads, scheduling effectiveness enough to justify their area, latency and timing overhead.
- **H3 — application:** a precision-adaptive MAC and its supporting memory organization improve selected quantized inference kernels, with accuracy held to the same requirement as the baseline.

Reject or revise a hypothesis if the evidence is unfavorable. Neither dynamic narrow-width execution, variable-precision multiplication, nor KV caching is intrinsically novel. The contribution is the architecture and a controlled, reproducible evaluation of its trade-offs. Do not claim superiority or full ISA conformance until demonstrated.

## 2. Design boundary and scope

- **Host software:** parse human-readable inputs, encode commands, load programs/data, start/stop tests, receive and validate results, visualize measurements. Explicit-mode test harnesses may provide precision and allocations solely for controlled experiments.
- **Autonomous hardware:** decode operations, determine lossless operand width, select ready work, allocate slices, route/pack operands, track dependencies, manage accumulator updates and backpressure, execute and retire operations. The host specifies *what* to compute, not *how* to allocate it.
- **V1 execution research:** characterize isolated ALUs and MACs before committing to a complete processor. Then integrate the CPU execution path and accelerator as evidence warrants.
- **Later extensions:** banked scratchpad, attention control, KV-cache organization and quantization. These are conditional on actual workload bottlenecks; do not add them as feature requirements or claim full LLM deployment.

The Basys 3 budget is 20,800 LUTs, 41,600 FFs, 50 × 36-Kbit BRAM blocks (225 KiB nominal), 90 DSP slices, and a 100 MHz board oscillator. Memory usable in a particular configuration is smaller than nominal capacity. The oscillator is not a guaranteed achievable core clock. Use Vivado's target-specific reports for measured fit and timing, and retain implementation headroom; the board has no onboard external DRAM suitable for a large model.

## 3. Working architecture

```mermaid
flowchart TD
  HOST[Host / C reference / dashboard] <-->|UART command and result packets| IO[Transport + command controller]
  IO --> IM[Instruction BRAM]
  IO --> DM[Shared data BRAM / future banked memory]
  IO --> CTRL[Run control and counter snapshot]
  PC[8 thread contexts / PCs] --> FE[2 interleaved fetch-decode frontends]
  IM --> FE --> IQ[Decoded instruction queue]
  IQ --> DEP[Readiness / dependency control]
  RF[8 private RV32 register banks] --> OC[2 operand collectors + staging]
  DEP --> OC --> PD[Lossless width detector / explicit bypass]
  PD --> Q[Ready candidate window]
  Q --> S[Age-aware allocator / explicit bypass]
  S --> R[Byte-aligned operand router]
  R --> ALU[2 x 32-bit partitionable ALUs]
  R --> SH[Shared 32-bit shifter]
  R --> BR[Branch target adder / PC control]
  R --> LSU[Shared load-store unit]
  LSU <--> DM
  S -. tagged MAC request .-> MC[MAC command and allocation path]
  MC --> MUL[4 x 4x4 multiplier tiles]
  MUL --> PP[Partial-product combiner / product routing]
  PP --> ACC[Accumulator update and state bank]
  ACC --> C[Tagged completion / result buffer]
  ALU --> C
  SH --> C
  BR --> C
  LSU --> C
  C --> WB[Reconstruct, writeback, retire]
  WB --> RF
  WB --> PC
  WB --> DEP
  C -. free credits .-> S
  WB -. events .-> CTRL
  CTRL -. results .-> IO
```

The dashed MAC request path is the proposed integration boundary, not a requirement to force MAC and CPU work into one scheduler. Compare shared and separate allocation paths before finalizing it. The MAC can first be exercised through its standalone hardware test wrapper. Host memory access is initially permitted only while the core is halted. The diagram abstracts clock/reset, arbitration, metadata and pipeline registers.

### 3.1 CPU baseline (retained from original NEXUS)

| Subsystem | Working configuration | Rationale / alternative |
|---|---|---|
| ISA | RV32I integer semantics; supported subset explicitly tracked during bring-up | Use standard instructions; compare against independent ISA reference. Custom MAC commands are separate. |
| Thread contexts | 8 independent PCs and register states | Hardware multithreading hides waits; sweep 1/2/4/8. |
| Frontends | 2 single-issue interleaved fetch/decode units; ready-aware round robin, four contexts each | Dual-port instruction BRAM; compare one frontend, 4/8 channels, same-PC broadcast, or wider fetch where justified. |
| Register files | 8 private 32×32-bit banks, x0 hardwired zero; 2R1W each; LUTRAM target | Avoid interthread bank conflicts; compare grouped banks and alternative mappings. No cache initially. |
| Collection | 2 operand-pair channels, staging buffer | Match initial fetch supply; sweep collection and writeback alongside frontend bandwidth. |
| Dependencies | In-order per thread; conservative one in-flight instruction per thread initially | Correctness-first; later scoreboard/forwarding for more outstanding work. |
| Precision | Exact 8/16/24/32-bit classification, extension metadata | Dynamic detection; explicit bypass for experiments; compare width tags and optional hints. |
| Scheduler | Centralized, 8-candidate bounded age-first best-fit | Avoid duplicates and starvation; skip non-fitting work, no waiting just to fill a batch. Compare FIFO, round-robin, throughput-first, exact oracle and distributed arbitration. |
| ALU | 2 physical 32-bit lanes; four composable 8-bit slices per lane | Independent ADD/SUB/AND/OR/XOR and comparisons, arbitrary contiguous byte partitions; shared carry links within an operation. |
| Routing | Global byte-granular packing, tagged unpacking | At two lanes, simple global topology; compare clustered/local-first circular spillover at larger scale. No cross-lane carry. |
| Specialized operations | One shared full-width shifter, one LSU, hybrid branch target generation | Avoid duplicate circuitry; evaluate sharing versus dedicated resources. |
| Branch | Per-thread branch pending; no speculation initially; comparator reused from ALU, target adder separate | Join comparison/target by thread tag; update only affected PC, no global flush; JAL/JALR link handled consistently. |
| Memory | Separate instruction BRAM and 16 KiB shared data BRAM, 32-bit words | Simple Harvard-style scratchpad; one shared LSU, aligned byte/halfword/word accesses, explicit faults, no cache initially. |
| Output | Completion buffer, reserved credits, thread/destination tags and 32-bit reconstruction | Preserve state and absorb bursts; compare direct and bank-local writeback. |
| Host | USB-UART initially 115200 8N1; FIFOs; independent command controller | Load while halted, read snapshots after completion; optional SPI later. |

**Critical throughput bound:** two single-issue frontends and two operand collectors cap sustainable input at two scalar instructions per cycle (before other bottlenecks). Two packed lanes have a theoretical peak of eight independent 8-bit operations per cycle, not a sustained promise. With one in-flight instruction per thread, a round-trip latency of L cycles also bounds throughput near 8/L instructions/cycle. Queue depth alone cannot fix either constraint. Measure isolated backend capacity separately; scale fetch, collector, completion and thread availability together for a fair sustained-performance study.

### 3.2 Adaptive ALU

The same slice circuitry implements ADD and SUB via `A + (B XOR SUB_mask) + Cin`; start a partition with Cin=0 for ADD or 1 for SUB, and chain carry between slices belonging to that partition. Capture carry/borrow at the partition endpoint. Logic is per bit; comparisons reuse subtraction plus the necessary sign/upper-bit checks. A 32-bit shift unit initially handles SLL/SRL/SRA. Never claim an operation is narrow merely because low bits fit: upper bits and result growth must be reconstructable exactly. Use full-width fallback otherwise. Preserve modulo-2^32 RV32I arithmetic and architectural comparison semantics; a carry bit alone is not enough for signed or mixed-extension reconstruction.

### 3.3 Adaptive MAC (new, bounded scope)

**Selected maximum multiplication precision: 8×8.** The initial engine has four physical 4×4 multiplier tiles. No INT16/INT32 multiplication mode or extra dedicated 8×8 multiplier is required.

| Mode | Work performed | Product width | Accumulator |
|---|---|---|---|
| Four-way narrow | Up to four independent 4×4 products | 8 bits per result | Up to four independent 32-bit updates |
| Combined wide | All four tiles form one 8×8 product | 16 bits | One 32-bit update |

Optional asymmetric 8×4/4×8 and mixed groups are deferred experimental alternatives, not part of the initial contract. Four-way mode can leave tiles idle when fewer than four eligible operations are available. The number of products per cycle is structural capacity, conditional on accumulator bandwidth, valid work and timing closure.

For unsigned operands, `A = 16*A_H + A_L`, `B = 16*B_H + B_L`, and

`A*B = (A_H*B_H << 8) + (A_H*B_L << 4) + (A_L*B_H << 4) + A_L*B_L`.

In signed 8-bit mode the high nibble is signed, the low nibble unsigned. Each tile must support the signedness of its individual inputs, or equivalent correct correction logic. A naïve four signed-nibble product sum is incorrect. Use sufficiently wide intermediate partial-product and reduction paths; verify exhaustively across signed and unsigned domains.

```mermaid
flowchart LR
  REQ[Raw operand pairs + command tags] --> DET[Explicit mode OR width check]
  DET --> CTL[Compose / isolate tiles]
  CTL --> M0[4x4 tile 0]
  CTL --> M1[4x4 tile 1]
  CTL --> M2[4x4 tile 2]
  CTL --> M3[4x4 tile 3]
  M0 --> MIX[Independent products OR shift-add reduction]
  M1 --> MIX
  M2 --> MIX
  M3 --> MIX
  MIX --> ADD[Tagged accumulator update adders]
  ACC[Persistent 32-bit accumulator state] --> ADD
  ADD --> ACC
  ADD --> OUT[Completion buffer]
```

The accumulator state is decoupled from the multiplier tiles. In narrow mode four different logical accumulation contexts can advance. In wide mode all tiles form one product and only its selected destination advances; all other accumulators hold. Switching modes does not clear state. Read, add and write capacity must support the number of accepted updates; conflicting requests to the same logical accumulator are ordered or serialized. A proposed bring-up configuration is four private accumulator slots per thread (32 × 32 bits); parameterize and compare a smaller shared tagged bank and dedicated accumulators. This count and port topology remain open until measured.

**Interface:** CPU registers, host operand words and accelerator results are 32 bits. The router extracts operands after validating their width. Do not truncate silently. MAC requests include opcode/action, logical accumulator ID, thread ID, operand values, signedness and sequence tag; clear/read/accumulate are distinct actions. Explicit mode adds precision and optional physical allocation fields; autonomous mode does not. RV32I has no native MAC command, so begin with standalone commands, and later select MMIO command queues or custom instructions after evaluating software accessibility and cost. Do not force a batch of independent input pairs to be one dot product: the request explicitly states whether products are independent or target a common running sum.

### 3.4 Numerical contract for the initial C and RTL MAC

These are proposed engineering defaults to make tests deterministic; finalize them before coding:

- Dataset/command declares signed or unsigned integer semantics (not physical precision). Signed INT4 range −8..7, INT8 −128..127; unsigned INT4 0..15, INT8 0..255. Do not infer signedness from a raw byte or the presence of negative values.
- Autonomous detector uses the minimum supported lossless mode for **both operands**, otherwise returns an out-of-range error without changing accumulator state. Explicit mode rejects inconsistent values, tags and overlapping allocations.
- 32-bit accumulated state uses modulo-2^32 behavior for the initial exact integer contract; report the policy clearly. The C oracle uses fixed-width types and safe wider intermediates, not undefined signed overflow. If a later inference kernel requires an exact non-wrapping sum, enforce its length/range or use a separately specified wider accumulation contract.
- Product and accumulator state updates occur exactly once per accepted operation; tagged completions must survive backpressure. Reset and explicit clear have defined scope. Out-of-order completion across independent contexts is allowed only if tags preserve semantics; ordered per-context updates are mandatory.

Example: unsigned `(4,8), (2,2), (3,1), (1,3)` permit four independent narrow operations; `(19,35)` requires combined mode and returns 665. For signed integers, positive 8 does **not** fit INT4; it must widen. After four previous sums of 6, 12, 5, 4, an unrelated wide operation updates only its own accumulator; the four previous sums remain unchanged.

### 3.5 Memory and inference (conditional extensions)

A banked scratchpad divides capacity into independent banks, rather than increasing capacity by itself. Four independent 32-bit read ports at 100 MHz could supply 1.6 GB/s ideal aggregate bandwidth, provided addresses hit different banks and the interfaces sustain it. Measure accesses, conflicts, useful bytes and stalls; compare interleaved/contiguous mapping, arbitration and local staging. A single 32-bit pair of packed operand words may already feed four INT4 products, so do not add banks without a measured need.

An attention controller is an FSM or software command sequence: retrieve Q/K, compute dot products with MACs, normalize scores, retrieve V, compute weighted sums, finish. Reuse the MAC engine rather than assume separate attention arithmetic is needed. Softmax produces fractional weights; INT4/INT8 storage does not specify an adequate normalized-weights format. Define and validate scaling, rounding, accumulator widths, numerical stability and accuracy before hardware attention is attempted. Evaluate online softmax and tiled reductions only when justified.

KV cache stores previously generated K/V vectors, avoiding repeated projection of old tokens during decoding; attention still reads relevant cached data. Potential manager handles addresses, packing, scales and cache layout. KV quantization is **lossy** and distinct from exact integer width detection. Measure accuracy and metadata overhead, not just bytes saved. Use small attention/KV kernels and public quantized software references rather than promise a complete modern LLM on the Basys 3. Do not make a dedicated attention controller or KV manager mandatory until experiments justify them.

## 4. Golden models and verification strategy

Build the core C models **before the corresponding RTL**, not every hypothetical future model before any hardware. Start with exact scalar reference functions plus the explicit and autonomous execution models; add ISA, memory, attention and KV semantics as the scope reaches them. This protects against scope creep and allows early FPGA experiments.

| Model | Responsibility | Independence rule |
|---|---|---|
| Common arithmetic oracle | Direct RV32I bit-exact semantics, products, accumulation and eventually memory/attention reference | Compute ordinary mathematical results; do not implement tile reconstruction or scheduling in the oracle. |
| C explicit architecture | Consume legal externally supplied mode/allocation, simulate state, interfaces, resource occupancy and cycles | Same numerical oracle; validate user constraints. |
| C autonomous architecture | Detect width, select ready work, choose allocations, model stalls, mode switching and completion | Use same operation stream as explicit mode; separately compare outputs against oracle. |
| ISA reference | Architectural state comparison against Spike/Sail or another independent implementation where applicable | Keep custom accelerator checks separate from standard RV32I tests. |

Use portable fixed-width C, deterministic seeds, unit tests, sanitizer runs and independent expected boundary cases. Expose the C model to cocotb via a compiled shared library or executable; Python orchestrates tests and reporting. Functional correctness is bit-exact for the integer contract; the cycle model predicts only its specified microarchitecture, not physical delay. Avoid duplicating RTL errors in the model. An exact offline packer supplies an upper-bound oracle for small windows, not a cycle-accurate claim about implementable hardware.

### Test vectors and transport

Human-readable source records contain operation intent, values, context IDs and expected results. The host encodes framed binary data for UART with explicit schema version, length, command, sequence number, payload and integrity check. Final framing/endianness and error recovery are to be specified before wrapper RTL. JSON test sequences and binary payloads should represent the same work; never transmit a host-generated execution plan in autonomous mode.

```json
{"schema_version":1,"signedness":"unsigned","operations":[
  {"tag":1,"op":"mac","thread":0,"acc":0,"a":4,"b":8},
  {"tag":2,"op":"mac","thread":1,"acc":0,"a":2,"b":2},
  {"tag":3,"op":"mac","thread":2,"acc":0,"a":3,"b":1},
  {"tag":4,"op":"mac","thread":3,"acc":0,"a":1,"b":3},
  {"tag":5,"op":"mac","thread":4,"acc":0,"a":19,"b":35}
]}
```

Precision and physical allocation are absent. Separate explicit-mode metadata can specify equivalent legal execution plans without changing the arithmetic workload. Reference outputs from zero-initialized state are 32, 4, 3, 3 and 665 by tag, independent of execution order across threads. In simulations and on hardware compare **all outputs and required final state**, not only a checksum. A checksum is useful for transport integrity or supplementary stress runs, not sole correctness evidence.

## 5. Controlled baseline ladder

Compare useful work, not number of wide instructions or multiplier tiles alone. Every baseline must implement equivalent arithmetic, precision and accumulation semantics for the tested workload; document unsupported operations rather than treating them as zero runtime. Report resource-matched and interface-matched comparisons separately.

| ID | Architecture | Question isolated |
|---|---|---|
| B0 | Conventional fixed-width 32-bit scalar ALUs | Cost/benefit versus standard scalar execution. |
| B1 | Fixed narrow parallel ALUs, plus separately accounted full-width support | Does dynamic composition beat static precision partitioning? |
| B2 | Four fixed independent 4×4 MACs | Is adaptivity justified on purely narrow work? |
| B3 | Fixed 8×8 MAC | Is composable arithmetic worthwhile on wide/mixed work? |
| B3b | Parallel fixed 8×8 MACs or fixed INT4/INT8 hybrid | Stronger throughput/resource-matched baseline; fixed hardware may run all small values with same semantics. |
| B4 | Composable arithmetic, explicit width and allocation | Cost of the composable datapath without autonomous control. |
| B4d | Same datapath and scheduling policy, external width metadata | Isolate cost of detection by toggling only its source. |
| B5 | Same datapath, autonomous width detection, scheduling and packing | Measure hardware autonomy including control overhead. |

Retain the same input bandwidth, buffer depths, accumulator contract, timing methodology and memory access capability for an isolated comparison. If a baseline has different capacities, report both the matched-capacity and matched-resource experiments. Explicit schedules may use future knowledge unavailable to hardware; label an offline optimal plan as an upper bound, never as an equal-information baseline. A factorial/ablation comparison of detection and allocation is better than changing both together and attributing the outcome to either one.

## 6. Experimental design

### Independent variables (sweep, not mandatory feature list)

| Factor | Candidate levels / what varies |
|---|---|
| Datapath | fixed scalar, fixed narrow, composable; equivalent supported arithmetic |
| Control | explicit, autonomous detector only, autonomous allocator only, fully autonomous |
| Operand distribution | 0–100% narrow, mixed opcode/precision, signedness, switch rate |
| Thread/accumulator parallelism | 1/2/4/8 threads; 1/2/4 private accumulator slots; shared/dedicated bank |
| Scheduler | FIFO, round robin, age-aware first/best-fit, bounded throughput-first; window 2/4/8/16 |
| Pipeline | combinational core plus registered boundary, additional cuts at detector/router/reduction; measure initiating interval and latency |
| Routing | global byte mux, clustered, local-first circular spillover, hierarchy |
| Arithmetic mapping | inferred LUT/carry logic, DSP when equivalent, explicit partial-product designs |
| Backend & supply widths | 1/2/4 physical ALU lanes; 1/2/4/8 fetch and collect channels; matched completion bandwidth |
| Memory | 1/2/4/8 banks, mapping, port count, arbitration, queue depth |
| Clock/implementation | common constrained clock, sweep feasible frequencies; repeat selected implementation settings/seeds as supported |
| Inference | fixed INT4/INT8, mixed precision; software vs hardware attention control; KV format and layout only in later scope |

### Dependent variables (measure, don't assume)

| Metric | Definition |
|---|---|
| Correctness | mismatches, dropped/duplicate tags, architectural state, protocol errors; zero mismatches required for exact tests |
| Latency | accept-to-complete cycles and time, distribution including queueing where stated |
| Throughput | useful scalar operations or MACs completed / measured execution cycles × actual operating Hz; a MAC is one multiply-accumulate, not two in this metric |
| IPC | retired architectural instructions / core cycles; distinguish from MACs/cycle and matched-work kernel throughput |
| Timing | target MHz, achieved timing-closed configuration, WNS/TNS, WHS/THS, failing/unconstrained paths, critical path and logic/routing delay |
| Resources | LUT, FF, DSP, BRAM individually; measure hierarchy and matching wrapper overhead |
| Efficiency | throughput/LUT plus other resource consumption; do not hide DSP/BRAM shifts in a LUT-only ratio |
| Utilization | active ALU slices / available slice-cycles, committed MAC products and tile occupancy separately |
| Stalls | dependency, input starvation, allocation, completion, memory/bank conflicts, accumulator hazards; state whether counters overlap |
| Bandwidth | useful bytes per cycle and per second, bank conflict rate, memory utilization |
| Inference accuracy | kernel error and chosen application metric versus higher-precision reference, with fixed accuracy threshold |
| Power / energy | activity-based estimate labeled as estimate; measured board/system energy only with instrumentation and stated boundary |

### Controlled variables

Same device/part, tool version and implementation settings; same seeded trace/program, signedness, arithmetic and reset state, work count, correctness requirement, equivalent interface and memory capacity, warm-up/drain convention, wrapper/counters, and measurement scope. Use fixed-clock tests for cycles and efficiency, then separate timing-closed frequency sweeps for throughput; no credit for a failing clock. Repeat timing-sensitive runs with supported implementation variation; repeated identical deterministic runs are not independent evidence. Keep all failures and seeds. Separate development traces from held-out workloads to avoid tuning only to favorite cases.

### Benchmark sets

| Set | Workload and purpose |
|---|---|
| V1 correctness | Exhaustive 16×16 and 256×256 input bit patterns per declared signedness; edge values, zero, mixed-sign high/low nibbles, wrap boundary, invalid range, clear/reset, mode alternation, tags and accumulator ownership. |
| V1 performance | All narrow; all wide; mixed 0/25/50/75/100% narrow randomized and bursty; dependent dot-product chains and independent accumulator streams; backpressure and stalls. Run isolated preloaded backend and sustained input path separately. |
| V2 regressions | Rerun V1 unchanged for every relevant revision; add pipeline hazards, candidate-window pressure, larger thread/queue sweeps, writeback conflicts, branches and memory stress. |
| V2+ applications | Standard RV32I tests, compiled feasible Embench kernels, dot products, reductions, small quantized matmuls and selected inference kernels. Later attention: compare fixed precision and adaptive at matched accuracy; compare KV cache formats with full metadata and bandwidth accounting. |

Prefer fixed trace lengths large enough to amortize fill/drain and report actual repetitions, seed, cycles and measured work. For mixed modes compare identical operand pairs **and destination dependencies**. One independent product is one MAC even if it uses four tiles. Explicit and autonomous must finish the same operation set and final state.

## 7. Build, verify, deploy and optimize

1. **Freeze experiment contract:** define numerical behavior, environment, invariants, compared baseline and intended metric. Make a C test and reference output before RTL changes.
2. **Build C models and RTL incrementally:** begin with ALU slice, partitionable lane, reconstruction, 4×4 multiplier, 8×8 combiner, adaptive MAC and accumulator updates. Run Verilator/cocotb against C continuously; assertions/formal where practical (partition isolation, no duplicate grant, tagged commit, credit safety).
3. **Characterize meaningful blocks:** Yosys for inexpensive early synth sweeps; Vivado out-of-context or test-top synthesis/place/route for target-specific area and timing. Individual block results do not establish integrated timing.
4. **FPGA test wrapper:** clock/reset, input BRAM/FIFO, play-back controller, DUT handshake, output BRAM/FIFO, counters, UART command FSM. A simulation testbench is never the synthesizable top. Use registered test inputs/outputs and comparable harnesses to prevent logic from being optimized away.
5. **Board deployment:** apply actual XDC pin/clock constraints; inspect synth schematic and utilization, place/route device views, then setup/hold, unconstrained paths and DRC reports. Only use a timing-closed configuration for normal benchmarks. Program bitstream over JTAG/USB and verify a build ID. Learn these steps manually once, then automate in Vivado Tcl. Use ILA for real signal debugging; debug cores can alter area/timing, so label builds.
6. **Run both test modes:** a single request for debug and batch preload/replay for performance. Chunk workloads to fit BRAM and return tagged output after run. Compare C, simulated RTL and physical outputs. Count cycles from accepted start through last required completion/drain; separate host transfer time. Measure configured/actual core clock and check MMCM lock/reset when applicable. Hardware stress at compliant frequencies supplements STA; it never substitutes for STA.
7. **Integrate progressively:** verify operand routing and scheduler with ALU/MAC, then memory, then complete core. Re-run the same suite plus subsystem interactions. Early placement/routing at major milestones rather than after every trivial module edit.
8. **Optimize by bottleneck:** profile before changing RTL, implement one primary modification or an explicitly designed factorial experiment, run regression, rebuild and compare unchanged workloads. Revert a regression unless its cost is explicitly justified. Archive both accepted and rejected candidates.

### How to find the best architecture

There is no universal optimum. Freeze B0–B5 (and stronger B3b) as initial measured comparisons; do not redefine the baseline when optimizing. Use C to screen candidate policies for correct schedules/occupancy, Yosys to screen hardware structures, and Vivado+board runs to validate viable candidates. Begin with one-factor sweeps; follow with small factorial experiments for interacting factors (e.g., scheduler window × pipeline depth, banks × collector width). Use exhaustive search for small model windows and bounded search for larger ones; Bayesian optimization only when simple sweeps are insufficient. Compare exact schedules against a small-window packing oracle to quantify allocation loss. Use **Pareto frontiers within the same workload, measurement source, scope, semantics and clock policy**: a design dominates another if it consumes no more selected resources and is no slower, with a strict improvement in at least one dimension. A LUT-only chart is exploratory, not a complete resource Pareto proof.

Only promote a design if it passes correctness, timing and resource fit, meets required semantics/accuracy, and improves the predeclared primary metric or offers an accepted trade-off on the measured frontier. Re-run with matched hardware budgets, unchanged held-out traces, and integrated timing before accepting significant claims. Optimizing each block in isolation can worsen total system latency/throughput; choose system-level winners after subsystem integration. Stop when gains are within experimental variation, costs outweigh benefits, or the experiment budget is exhausted. Claim best *tested* design, never globally optimal.

| Block / symptom | Candidate optimization |
|---|---|
| ALU: carry or reconstruction critical path | gate carry links, use native carry chain, cut result stage |
| MAC: expensive partial products/reduction | compare fixed and composable LUT vs DSP mappings, balanced reduction, pipeline cuts |
| Accumulators: same-destination stalls | private/banked state, forwarding, ordered serialization or wider ports |
| Detector/scheduler: long paths | parallel width checks, narrow window, hierarchical or staged selection |
| Router: high fanout / routing delay | byte mux organization, local affinity, capped spillover, register cuts |
| Frontend/collectors: low sustained supply | scale together; same-PC broadcast only for eligible workload; check retirement bottleneck |
| Memory: conflicts / starvation | interleaved banking, staging, scheduling, packed read efficiency |
| Attention/KV: bandwidth or numeric errors | tiled query/KV access, quantization/layout, stable reduction; validate accuracy |

## 8. Dashboard and experiment contract

Build a local research console on the laptop, initially a Python runner + SQLite-backed Streamlit or equivalent frontend. The supplied standalone HTML is a **navigation and result-import prototype**, not a connected FPGA controller. The executable runner owns commands and cancellation, communicates via UART and Vivado CLI, and records JSON results; the UI reads the same validated records. Never accept demo records as measurements or silently mix evidence sources.

| View | Information / actions |
|---|---|
| Overview | Selected workload, block/system scope, verification/STA status, throughput, resource use, bottleneck and links to runs. |
| Architecture | Component dependencies, selected baseline and open optimization options; drill into relevant experiments. |
| Experiments | Filter by block, baseline/version, workload and evidence source; inspect per-run test outcomes and artifact paths/IDs. |
| Compare / Pareto | Same-workload comparisons, throughput versus LUT plot, resource table, timing-closed eligible candidates, delta from a selected baseline. |
| Run detail | Parameters, exact measurements, useful work, stalls, pass/fail and error trace, resource and timing summaries; link underlying logs and waveforms. |
| Verification | C/RTL/FPGA comparisons, test counts, exact failures and replay seed. |
| Future hardware control | Load program/data, select bitstream, single step/batch, start/cancel, run state and integrity checks; disabled until real integration. |

The dashboard must display **missing data as unknown**, failed runs as failed, distinguish C model/simulation/synthesis/implementation/board results, and only compute throughput/sec when cycles, useful work and a meaningful clock are present. A board result is marked measured only with a board run and recorded clock; a post-route estimate is labeled estimated. Never mix IPC and MMAC/s in a single rank. Use actual report-derived values, not guessed Fmax. Hardware counters attribute time with defined units: overlapping events must not be presented as a partition of total cycles.

### Result record (prototype schema v1)

Each independent run contains this minimum data contract; add richer metadata as the runner evolves, while keeping stable IDs and units. Absent fields are null, not zero. Example below is synthetic, not an experimental result. One record covers one workload and one evidence source; keep raw results and logs separately referenced by artifact location.

```json
{
  "schema_version": 1,
  "runs": [{
    "id":"demo-mac-b4", "architecture":"Explicit adaptive", "revision":"V1",
    "block":"Adaptive MAC", "scope":"Block", "workload":"Mixed INT4/INT8",
    "workload_id":"mix-50-v1", "comparison_group":"mac-mix-demo-closed-frequency", "clock_policy":"timing-closed sweep", "unit":"MAC",
    "source":"FPGA", "demo":true, "seed":42, "commit":null,
    "status":"pass", "timing":"pass", "mismatches":0, "tests":1000,
    "work":100000, "cycles":64000, "clock_mhz":80, "target_mhz":80,
    "lut":520, "ff":400, "dsp":0, "bram":2, "wns_ns":0.2, "whs_ns":0.1,
    "stalls":{"dependency":4500,"memory":0,"allocation":1200,"writeback":400},
    "config":{"tiles":4,"precision":"explicit","pipeline_stages":1},
    "artifacts":[], "notes":"Synthetic illustration; not a physical result."
  }]
}
```

Actual records must additionally preserve tool versions, bitstream/RTL/config and workload hashes, arithmetic mode, seeds, target/actual clock, measurement start/end convention, full verification counts, error state, timing/DRC reports, resource breakdown, trace artifact paths, and implementation settings. Never silently pool different comparison groups. Tag estimates as such; missing timing or correctness does not qualify for a hardware promotion. Keep original records immutable and version the schema.

## 9. Decision history (condensed)

| Decision range | Current standing / superseded idea |
|---|---|
| A01–A07 | Two configurable frontends/lanes, shared queue, byte granularity, carry sideband, 32-bit architectural registers; initial shared-opcode restriction superseded by independent per-partition controls. |
| A08–A10 | Hybrid width hints and register metadata considered; initial dynamic exact detection preferred, explicit reference path now added. Metadata deferred until profiling. |
| A11–A14 | Tagged carry/result capture, completion buffering, correct destination and pipelined completion selected; sizing and precise handshakes open. |
| A15–A24 | Parameterized dispatch, banked registers, dependency control, age-aware allocation, credits, dynamic width, native FPGA logic, comparison baselines and conventional branch/LSU paths selected as initial principles. |
| A25–A32 | Composable 8-bit ALU slices, independent add/sub/logic/compare, separate full-width shifter, local decoding, dynamic width/extension. Fixed DSP SIMD and dedicated-width ALUs remain comparisons. |
| A33–A34 | Centralized age-aware best-fit; global byte routing for two lanes. Distributed allocators and circular spillover remain experiments rather than selected hardware. |
| A35–A39 | Eight private register banks, interleaved two-frontends, shared 16 KiB data BRAM, hybrid branch path, UART-first transport; caching/SPI/greater bandwidth deferred. |
| A40–A43 | Instrumentation, fair scalar/fixed/adaptive baselines, DSE and progressive benchmark sets; V2+ choices driven by measurements, not a timeline. |
| A44–A48 (new) | INT4/INT8 composable MAC bounded at 8×8; 32-bit interfaces/state; accumulator contexts decoupled; explicit and autonomous C models; host transport vs hardware scheduling separation. Provisional accumulator count/ports and integration interface remain open. |
| A49–A51 (new) | Conditional banked memory and inference extensions; research-run schema and dashboard; block/subsystem/system optimization with matched baselines and held-out workloads. |

## 10. Immediate engineering gate

Start with independent C reference arithmetic and both explicit/autonomous models for ALU/MAC; verify boundary and mode-switch sequences. Implement a small registered DUT and reusable FPGA wrapper, take it through a hands-on Vivado placement/routing/STA/board run, and record the first genuine measurement. Characterize static and composable execution baselines before expanding the full CPU or adding attention features. Continue when the exact integer contract, legal issue behavior, completion/backpressure semantics and comparison criteria are clear. Do not claim full-system performance from isolated blocks.

## Reading list and research precedents

These are relevant starting points from the architectural discussion, not evidence that NEXUS is already novel or faster. Review and cite precisely before publication.

- Brooks & Martonosi, dynamic narrow-width operands and operation packing: https://vlsiarch.eecs.harvard.edu/publications/dynamically-exploiting-narrow-width-operands-improve-processor-power-and
- Berkeley BOOM, issue units and scheduling: https://docs.boom-core.org/en/latest/sections/issue-units.html
- Vortex, open-source GPGPU: https://github.com/vortexgpgpu/vortex
- AMD 7-series CLB/carry resources (UG474): https://docs.amd.com/v/u/en-US/ug474_7Series_CLB
- Digilent Basys 3 documentation: https://digilent.com/reference/programmable-logic/basys-3/start
- RISC-V unprivileged ISA: https://docs.riscv.org/reference/isa/unpriv/rv32.html
- Bit Fusion, bit-level composable arithmetic: https://arxiv.org/abs/1712.01507
- FlashAttention: https://arxiv.org/abs/2205.14135
- KIVI, low-bit KV-cache quantization: https://arxiv.org/abs/2402.02750
- PagedAttention: https://arxiv.org/abs/2309.06180
- Embench-IoT: https://github.com/embench/embench-iot

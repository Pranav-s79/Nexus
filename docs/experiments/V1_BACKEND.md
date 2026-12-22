# NEXUS V1 execution backend

This backend accepts ready, predecoded 32-bit operands for eight in-order contexts. The default fabric has two 32-bit lanes, four 8-bit slices per lane, and one shared barrel shifter. The design runs independently of a processor frontend, register file, LSU, or board interface.

[Open the processor block diagram, V1 backend walkthrough, and performance guide](../architecture.html).

## Interface and cycle contract

| Interface | Contract |
|---|---|
| Request | `a`, `b`, four-bit opcode, minimum slices, thread ID, opaque tag. Packed port index zero occupies the low bits of each signal. |
| Admission | A request transfers on `in_valid[p] && in_ready[p]`. Port order assigns age to simultaneous admissions. Present the request independently of ready. An invalid thread ID cannot transfer. |
| Ordering | One outstanding operation per thread across both queues. A retiring thread may admit its next operation on that edge. Cross-thread bypass is permitted. The oldest feasible request is considered first. |
| Execution | Requests admitted on edge N can execute and enter the result queue on edge N+1. Result credits include slots freed by the same edge’s retirement. No request enters execution directly from ingress. |
| Retirement | The oldest queued results appear as a contiguous `out_valid` prefix. One `out_ready` acknowledges the whole visible prefix on the edge. Responses contain the original thread and tag, a 32-bit result and an error bit. Earliest retirement for an admission on N is N+2. |
| Errors and reset | Opcode 10–15 or an encoded width above the lane width produces a tagged zero result with `out_error=1`. Synchronous active-high reset flushes queues, busy flags and counters. `idle` means both queues are empty. |

Opcodes 0–4 are ADD, SUB, AND, OR, XOR. Opcodes 5–9 are SLT, SLTU, SLL, SRL, SRA. Comparisons use full-width subtraction carry with a sign check for SLT. Shifts use the low five bits of `b` and a shared right-shift datapath with bit reversal for SLL. Shifts consume no lane slices. Operations never cross lane boundaries.

A zero width hint asks for automatic selection. A positive value is a lower bound in slices. An operand fits a width when sign-extending its retained bits recreates the full 32-bit operand. Dynamic mode tests each eligible width. Fixed mode tests its configured width and otherwise uses the full lane. Scalar mode always uses the full lane. This rule is conservative for positive values that fit an unsigned subword but exceed its signed range.

For a narrow ADD or SUB with signed-fit operands, the exact mathematical result fits in one additional bit. The first omitted bit is `sign(a) XOR sign(b) XOR carry` for ADD, with `sign(b)` inverted for SUB. The router fills the upper word with that bit, preserving results such as `127 + 1 = 128` and `-128 - 127 = -255`. Logical operations extend the retained result sign. Full-width execution returns RV32I modular results. The underlying ALU slice interface and carry convention are unchanged.

The allocator scans the age-ordered issue queue once per cycle. A grant takes a contiguous region from the next free slice of a lane. Best-fit chooses the tightest lane with room and breaks ties by lane index. First-fit chooses the first lane with room. A blocked request may be bypassed by a younger feasible request. The shared result FIFO appends completions in grant order. Queue compaction and slice routing select each destination with disjoint one-hot enables.

The RTL computes resource-feasible placements before limiting grants to the available result credits. A request of length `L` fits at offset `s` in a lane of `S` slices when `s <= S - L`. The allocator computes `S - L` ahead of the age-ordered scan. Each scan step compares lane occupancy against that limit and supplies the chosen exclusive end slice to routing and lane-usage accounting. In packed lanes, one inferred adder uses guard bits between slices. A guard passes a joined arithmetic carry, forces zero at a new ADD, or forces one at a new SUB. The preceding slice carry can still be recovered from the guard sum for result reconstruction.

| RTL `MODE` | Configuration |
|---|---|
| `0` | Age-aware dynamic best-fit |
| `1` | Age-aware dynamic first-fit |
| `2` | Scalar, one nonpartitioned 32-bit ALU per lane |
| `3` | Fixed-width slots of `FIXED_SLICES`, with full-width fallback taking a whole lane |

Fixed 8-, 16-, and 24-bit modes share the same transport, queue, shifter, instrumentation and architectural results as the other modes. A fixed-24 lane has one 24-bit slot and an unused 8-bit tail for a narrow operation, or one full-width slot. The baseline supports full-width work on one lane while packed work runs on another. Defaults are two ingress ports, two retire ports, eight issue entries, eight result entries, and 16 tag bits. RTL parameters allow alternative lane counts and slice widths that divide 32. A model configuration with strict head-of-line scheduling or multiple shifters explores behavior beyond the V1 RTL.

## Measurement

Assert `stats_clear` before the measurement window and hold `stats_enable` through the final retirement edge. Counters are 64-bit and wrap. Read them once the backend is idle or freeze them by deasserting `stats_enable`. One cycle may contribute to several stall counters.

| Counter | Definition |
|---|---|
| `cycles`, `retired` | Enabled edges, and number of responses accepted on those edges |
| `used_slices`, `occupied_lane_slices` | Actual slices assigned in issue and total slice capacity of lanes with a grant, both summed over measured cycles |
| `width_histogram` | Bin `n-1` counts issued lane operations placed in `n` slices, including fixed padding and full fallback. Shifts are excluded. |
| `stall_cycles` | Low to high index, any operation blocked on lane capacity, result credits, shared shifter, ingress acceptance, or output backpressure |
| `occupancy_sum`, `occupancy_peak` | Issue queue at index zero and result queue at index one. Each samples occupancy before the edge. |

## Reproduction

In Ubuntu 22.04 WSL, from the repository root, with Verilator 5.040 and cocotb 2.0.1 available:

```bash
source ~/.venvs/nexus/bin/activate
BUILD_ROOT="$HOME/.cache/nexus/v1" bash sim/regression.sh
python -m benchmarks.backend --suite > nexus-v1-bench.json
python -m benchmarks.backend --workload mixed --input-ports 4 --output-ports 2 \
  --issue-depth 4 --result-depth 4 --queue-policy strict --stall-every 7
```

The regression lints each RTL configuration with `-Wall` and retains the original ALU and switch suites. It checks every operand, opcode, and join combination in a two-slice, one-bit lane, plus directed carry and borrow chains and seeded traffic in the default lane. Backend co-simulation compares admissibility, visible responses, and every counter on each edge. It exercises signed width boundaries, tagged routing, simultaneous requests for a thread, result backpressure, reset and counter controls, and seeded traffic. It also replays model benchmark traces through RTL for fragmentation, mixed operations, dependencies, and shift pressure.

The simulator uses Python 3.10 or newer and the standard library. The suite fixes the V1 workload generator, seed `0x4E45585553`, and 2,048 instructions per workload. It covers homogeneous widths, full-width work, mixed operations, a fragmentation pattern, shifter pressure, and per-thread result dependencies. It records workload and architectural result SHA-256 digests, alongside cycle count and counters. The sustained driver supplies eligible per-thread heads round-robin and can forward a visible retiring value to its dependent admission. Backend IPC includes admission through drain. Preloaded issue is a separate one-cycle dispatch measurement on the first window of distinct ready threads with result credits. Processor, memory, and branch workloads require later integration.

From Windows PowerShell, using the Vivado installation for the matched Artix-7 flow:

```powershell
& .\fpga\sweep.ps1 -Vivado 'C:/AMDDesignTools/2026.1/Vivado/bin/vivado.bat'
```

The sweep uses `xc7a35tcpg236-1`, a 10 ns clock, and zero external input/output delays as explicit boundary assumptions. It builds each backend out of context, with its counters included, and writes synthesis and post-route utilization, timing and carry count reports under `fpga/build`. Use `-Phase synth` to stop after synthesis, or `-Configurations dynamic,scalar` to select configurations. The interface is wider than the board’s external pins and is intended to connect to other FPGA logic. Board pin assignment, bitstream generation, and measured board throughput require a system wrapper.

For physical resource-budget experiments, call the Tcl script directly with `OUTPUT_DIR MODE FIXED_SLICES route` followed by optional name/value pairs such as `ISSUE_DEPTH 4 RESULT_DEPTH 4`. Supported names are `LANES`, `SLICE_WIDTH`, `THREADS`, `ISSUE_DEPTH`, `RESULT_DEPTH`, `INPUT_PORTS`, `OUTPUT_PORTS`, and `TAG_WIDTH`. Use the same simulator configuration and the same workload when comparing a changed physical configuration.

## RTL optimization measurements

The default best-fit backend was evaluated out of context in Vivado 2026.1 on `xc7a35tcpg236-1`, with counters included and a 10 ns target. The saved pre-change run uses the same setup.

| RTL | Post-synthesis WNS | Post-route WNS | Routed LUTs | Routed FFs | Routed CARRY4 |
|---|---:|---:|---:|---:|---:|
| Original V1 | −29.013 ns | −26.102 ns | 7,707 | 2,129 | 266 |
| Separate placement and credits, guarded lane adder | −20.549 ns | −16.862 ns | 7,586 | 2,128 | 260 |
| Precomputed fit limits and shared end slice | −20.332 ns | −16.744 ns | 7,393 | 2,100 | 260 |

The fit-limit variant improves worst setup slack by 9.358 ns and saves 314 LUTs relative to the original V1 run. A second build from the lint-clean RTL reproduced the fit-limit row with zero routing errors. Its longest routed register path runs from the issue count to the result queue and spends 20.980 ns of its 26.689 ns data delay in routing.

Routing operands from feasible placements before checking credits used 7,794 LUTs at synthesis with −21.700 ns setup slack. The first optimized variant used 7,338 LUTs with −20.549 ns setup slack at the same stage. The placement-driven experiment ended during routing. The 100 MHz target remains open. These are FPGA timing and area results for the standalone backend. Board-level timing and power are unmeasured.

## Cycle-model results

All 84 suite runs retired their 2,048 instructions and agreed on the architectural result digest within each workload. The [V1 manifest](../../benchmarks/v1_manifest.json) freezes workload and result digests, with a stability check in the Python regression. The matched 2-in/2-out runs took 1,026 cycles for each workload and mode except the shift-pressure workload, which took 1,241 cycles in every mode. The table shows the separate 8-in/8-out experiment with eight contexts and eight entries in each queue. Entries are cycles through drain.

| Workload | Scalar | Fixed 8 | Fixed 16 | Fixed 24 | First-fit | Best-fit |
|---|---:|---:|---:|---:|---:|---:|
| Narrow 8 | 1,026 | 513 | 514 | 1,026 | 513 | 513 |
| Narrow 16 | 1,026 | 1,026 | 514 | 1,026 | 514 | 514 |
| Full 32 | 1,026 | 1,026 | 1,026 | 1,026 | 1,026 | 1,026 |
| Mixed | 958 | 839 | 743 | 958 | 676 | 676 |
| Fragmentation | 1,026 | 1,026 | 727 | 1,026 | 674 | 674 |
| Shift pressure | 1,231 | 1,232 | 1,235 | 1,231 | 1,235 | 1,235 |
| Dependent | 958 | 953 | 923 | 958 | 910 | 912 |

- On narrow 8, best-fit and fixed 8 dispatch eight operations from the preloaded window but sustain 3.992 IPC in the wide experiment. The two-edge time from admission to retirement and eight outstanding thread slots bound sustained in-flight throughput to four IPC.
- On mixed, first-fit and best-fit sustain 3.030 IPC versus scalar’s 2.138 and fixed 16’s 2.756. Best-fit dispatches six operations in the first preloaded window versus five for first-fit. It also sees fewer cycles with blocked lane requests (567 versus 584). These allocation changes yield the same drained cycle count on this workload. First-fit finishes the dependent workload two cycles earlier.
- On shift pressure, the default best-fit experiment has 1,203 cycles with shifter conflicts. Wider ports leave more than 1,200 conflict cycles. Adding operand bandwidth alone does little for that workload.
- In separate best-fit sweeps, mixed execution took 1,026 cycles at 4-in/2-out. It took 703 cycles at 4-in/4-out with four entries per queue and 714 with strict head-of-line scheduling at the same depths. Reducing both queues to two entries at 4-in/2-out raised ingress stall cycles from zero to 1,023 at the same drained cycle count. A second modeled shifter reduced the matched shift workload from 1,241 to 1,026 cycles.

These figures describe the predecoded backend model. The wide-port measurements use a different configuration from the 2-in/2-out physical comparison. Physical instructions per second and throughput per LUT use IPC and timing from the same configuration.

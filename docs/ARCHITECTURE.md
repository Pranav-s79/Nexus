# NEXUS V1 — Architecture and engineering context

The [revision 0.2 research specification](SPECIFICATION.md)
adds the [standalone MAC experiment](experiments/MAC.md). The
[development guide](DEVELOPMENT.md) has the build and test commands. The backend described below remains the V1 control.

**Status:** The V1 execution backend, cycle model, and experiment flow are implemented. The processor described below as eventual integration is built and runs on the board: see [CPU](CPU.md) and [the CPU-to-MAC design note](INTEGRATION.md). The [V1 backend record](experiments/V1_BACKEND.md) defines the predecoded interface, measurement contract, and validation status. This document consolidates the broader design decisions. Existing approved architecture records in the repository take precedence over conflicting or missing details here.

## Purpose

NEXUS (Dynamic Subword Execution Architecture) investigates whether dynamically packing independent mixed-precision integer operations into partitionable execution lanes improves hardware efficiency compared with scalar and fixed-width execution. The research outcome is not predetermined. Correctness, area, timing and delivered throughput matter more than theoretical packing capacity.

Implement and evaluate the execution backend independently before integrating a processor. Develop incrementally, with reviewed component boundaries, not a fixed calendar or a one-shot implementation.

## V1 working architecture

| Property | Working configuration |
|---|---|
| ISA target for eventual integration | RV32I; full-width architectural semantics |
| Physical execution lanes | 2, each 32 bits |
| Slice width | 8 bits by default; parameterizable |
| Slices per lane | 4 at default configuration |
| Execution widths | 8, 16, 24, 32 bits |
| Packed operations | ADD, SUB, AND, OR, XOR |
| Other execution | Comparisons reuse subtraction where appropriate; shifts use a separate shared barrel shifter |
| Allocation | Centralized age-aware best-fit; compare with first-fit when evaluating cost |
| Operand routing | Global byte-granular routing; results retain instruction/thread identity |
| Architectural thread contexts | 8, in-order per thread |
| FPGA target | Digilent Basys 3, Artix-7 |

### Execution backend

[Open the processor block diagram, V1 backend walkthrough, and performance guide](architecture.html).

Predecoded operations and operands → width/operand preparation → packing allocator and router → partitionable lanes → result extraction/reconstruction → tagged writeback.

A lane consists of adjacent slices with independent operation control and configurable carry boundaries. Each packed instruction occupies contiguous slices within one lane. Carry may propagate between slices of one arithmetic instruction but must never contaminate another instruction. Each slice belonging to a multi-slice operation receives the same operation control. Do not assume instructions may span lanes.

The V1 backend accepts predecoded operations, ready operands, and an optional minimum-width hint. It checks signed operand representability and reconstructs the complete architectural result. It uses full-width fallback when the proof fails and for comparisons. The backend record documents eligibility, reconstruction, and metadata in detail.

### First component: arithmetic slice

Current local interface convention (subject to existing approved repo definitions): `alu_slice` with positive integer parameter `WIDTH=8`; inputs `a`, `b`, `opcode[2:0]`, `carry_in`; outputs `result`, `carry_out`. Pure combinational RTL. No clock/reset.

Opcode convention: ADD=000, SUB=001, AND=010, OR=011, XOR=100; reserved 101–111 return zero result and carry. ADD computes A+B+Cin; SUB computes A+bitwise_not(B)+Cin. Use a shared, width-extended adder. The caller provides Cin=1 at the start of a subtraction and Cin=0 at the start of an addition; continuation slices receive the preceding carry. Subtraction carry-out means no borrow. Logic operations ignore Cin and return zero carry. Return low WIDTH result bits and the extra arithmetic carry bit. These are slice-level modular results, not a complete RV32I execution contract.

### Eventual processor integration (out of initial backend scope)

Working direction: eight independent 32×32-bit thread register banks (LUTRAM target, 2R1W), two operand-collection channels, two interleaved ready-aware round-robin frontends, shared dual-port instruction BRAM, no initial branch prediction, scoreboarding, instruction/operand/result buffering and credit-based flow control. Shared configurable 16 KiB data BRAM, one LSU and no initial caches. UART/SPI expansion is a later integration concern. Detailed branch handling, pipeline boundaries, queue depths, arbitration and bandwidth contracts must be reviewed before implementation. These are architectural targets, not verified resource or timing claims.

## Evaluation

Compare conventional scalar execution (two 32-bit lanes), fixed 8-, 16-, and 24-bit packed execution with full-width fallback, and dynamic NEXUS. Use identical workloads, architectural results, thread counts and equivalent operand/result bandwidth for matched configurations. Compare physical results under similar resource budgets and explore bandwidth bottlenecks.

Measure LUTs, FFs, relevant carry primitives, post-route timing/Fmax, cycle count, retired IPC, instructions per second, throughput per LUT, packing utilization and stalls. Separate execution-only peak capacity (preloaded independent operations) from sustained end-to-end throughput. Avoid presenting simulation throughput or peak packing count as hardware IPC.

Instrumentation direction: 64-bit cycle and retired instruction counts, retired count incremented by all instructions actually retired in a cycle, active/allocated slices, width histogram, stage stalls and queue occupancy. Count from benchmark start through completion/drain; snapshot and read via UART later. Distinguish exclusive stall attribution from overlapping event counters.

Foundation workloads: homogeneous and heterogeneous width mixes, packing pressure, dependencies, branches, memory and mixed operations, as supported by the corresponding integration level. Preserve V1 workloads unchanged when evaluating V2; add new workloads for new capabilities. V2 performance changes should be driven by measured bottlenecks, not speculative feature accumulation.

## Open questions / risks

- Cost of precision detection and result reconstruction versus packing benefit.
- FPGA carry-chain mapping and timing across dynamically configurable boundaries.
- Best-fit versus simpler first-fit allocation; fairness, backpressure and fragmentation.
- Operand collection, routing and writeback bandwidth versus peak lane capacity.
- Throughput impact of the two-edge backend residence time and one outstanding operation per thread.
- Basys 3 resource feasibility and achievable clock frequency; validate with Vivado, not assumptions.

Processor integration and future architectural changes remain subject to review.

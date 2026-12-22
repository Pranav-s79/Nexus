# B5 study guide and experiment log

## Start with the measurement boundary

The [baseline manifest](../../results/evidence/b5-20261219/manifest.json) identifies
the exact bitstream by SHA-256, the checked-in project at tag
`basys-b5-verified-20261219`, tool build and local report hashes. The GUI
build did not embed a unique revision. The tag captures the sources present
at verification. Build ID 1 alone cannot establish source provenance.
See [UART recovery](UART_DEBUG.md) for what was observed after reconnecting.

The programmed project used 7,987 placed LUTs, 2,671 registers, zero DSPs
and zero BRAM tiles. Overall routed setup/hold slacks were +8.161/+0.101 ns.
The 100 MHz input drives a divide-by-eight counter. The MAC runs at a
configured 12.5 MHz. The earlier standalone board flow in [First lab](../DEVELOPMENT.md)
has different utilization and slack. Keep those reports separate.

```text
COM6 -> UART -> LOAD buffer -> oldest four requests -> B5 -> registered bundle -> GET buffer
                16 entries         ^       |          |        |
                                    |    accepted      |     retired
                                    +--- advance       +-- 32 accumulators
                <-------------- RUN counts presentation through drain ---------->
```

With output ready, a four-operation narrow batch on distinct contexts
issues at edge 1 and drains at edge 2. A 16-entry batch overlaps issue
and retirement. Serial transfer, host processing and time between batches
are excluded. NEXT preserves accumulators and starts a new drain interval.

```text
Core edge         1      2      3      4      5
Issue indices     0-3    4-7    8-11   12-15  -
Retire indices    -      0-3    4-7    8-11   12-15
```

### Physical captures on COM6

Each link contains the exact workload, byte transcript, Python reference,
decoded outputs and batch counts. All 134 completions matched. The signed
case includes two expected range errors. Replay in test_mac.py also checks
the C response and RTL, including per-batch cycles, order and flags.

| Basys 3 capture | Work | Core cycles | Work/cycle | What to check |
|---|---:|---:|---:|---|
| [Independent INT4](../../results/evidence/b5-20261219/narrow.json) | 32 | 10 | 3.200 | Four issue edges and one drain per batch |
| [Dependent INT4](../../results/evidence/b5-20261219/chain.json) | 32 | 34 | 0.941 | Same operands, one context |
| [INT8](../../results/evidence/b5-20261219/wide.json) | 32 | 34 | 0.941 | Four tiles per product |
| [Mixed](../../results/evidence/b5-20261219/mixed.json) | 32 | 29 | 1.103 | 20 wide and 12 narrow |
| [Signed bounds](../../results/evidence/b5-20261219/signed.json) | 6 requests | 6 | n/a | Error returns zero and preserves previous state |

The first four use the first 32 operations of benchmarks.mac.trace at
100%, 100%, 0% and 50% narrow respectively, with burst false and dependency
true only for the chain. The mixed prefix differs from the full trace's
50% distribution. Compared with independent narrow execution, a single
context costs 24 extra cycles (+240%) and reduces throughput by 70.6%.
There is no memory system in this experiment. Bandwidth, banking and
system throughput cannot be inferred.

### M01 / change traversal without changing hardware

The context penalty suggested a controlled kernel experiment. Compute
`C[i,j] += A[i,k] * B[k,j]` for two signed 4x4 matrices. Each output
uses context `4*i+j`. Keep each row in one 16-entry batch. Swap only the
two inner loops. The four additions to any output remain in ascending k
order. Tag `16*i+4*j+k` identifies the same multiply in either traversal.
No precision hint or slot assignment is sent to the FPGA.

```text
One row, context offsets for its 16 MAC requests
ijk   0000 1111 2222 3333    finish one dot product at a time
ikj   0123 0123 0123 0123    advance all four outputs together
```

| Physical workload | ijk cycles | ikj cycles | Reduction | Core throughput ratio |
|---|---:|---:|---:|---:|
| Signed INT4 | [56](../../results/evidence/b5-20261219/matmul4-int4-ijk.json) | [20](../../results/evidence/b5-20261219/matmul4-int4-ikj.json) | 36 (64.3%) | 2.80x |
| Signed mixed | [68](../../results/evidence/b5-20261219/matmul4-mixed-ijk.json) | [32](../../results/evidence/b5-20261219/matmul4-mixed-ikj.json) | 36 (52.9%) | 2.125x |

Predict the counts by hand. With narrow operands the three transitions
between columns in ijk allow two adjacent operations to issue together.
Each row takes 16 minus 3 issue edges plus 1 drain. In ikj each group
of four columns issues together, giving 4 plus 1. The mixed test makes
the final reduction channel wide, so each transition now follows a wide
product. That gives 16 plus 1 for ijk and 3 plus 4 plus 1 for ikj.
Multiply each count by four rows. All four measurements matched.

Keep ikj as a scheduling control. All 256 responses and 64 final output
words matched. The difference is workload order on the same B5 image.
It measures preloaded kernel execution only. Real memory strides, packing
costs, serial transfers and cache behavior could change end-to-end results.
The synthetic matrices use a fixed seed and a deliberately aligned wide
channel. They do not establish a general speedup or autonomous reordering.

Run `python -m benchmarks.mac_matmul` for four JSON workloads, one per
line. To repeat on the verified image use the dashboard lab with one
workload at a time, build ID 1 and 12.5 MHz, or run this from Windows.

```python
from benchmarks.mac_matmul import workload
from dashboard.hardware import open_port, run_workload

with open_port("COM6", 2) as port:
    for mixed in (False, True):
        for interleaved in (False, True):
            case = workload(mixed, interleaved)
            result = run_workload(port, case, expected_build=1)
            assert not result["mismatches"] and not result["missing_tags"]
            print(case["name"], result["cycles"])
```

The offline command `python -m unittest tests.test_mac_matmul tests.test_dashboard.Lab`
checks matrix semantics and replays every archived UART exchange byte by
byte. With the matrix captures, the RTL/C replay covers 390 completions.

### Fixed-width controls and prior art

[Brooks and Martonosi](https://vlsiarch.eecs.harvard.edu/publications/dynamically-exploiting-narrow-width-operands-improve-processor-power-and)
studied value-dependent packing. [Bit Fusion](https://arxiv.org/abs/1712.01507)
describes composing low-precision multipliers. [BOOM's issue unit](https://docs.boom-core.org/en/latest/sections/issue-units.html)
illustrates the cost of selecting requests for compatible ports. B5 has
an in-order prefix, no issue queue search, and a distinct constraint of
one access per context per cycle. The testable question is whether local
width detection and packing pay for their own logic and wiring. No novelty
claim follows from combining those features.

All 93 archived C runs reproduced with matching source, workload and
configuration hashes, cycles, stalls and status. Each row below is one
2,048-operation preloaded trace plus final drain. These are C-model cycles.

| Workload | B3 one wide | B3b four wide | B4 explicit | B4d metadata | B5 automatic |
|---|---:|---:|---:|---:|---:|
| All wide | 2049 | 513 | 2049 | 2049 | 2049 |
| 50% shuffled | 2049 | 513 | 1579 | 1579 | 1579 |
| 50% bursts | 2049 | 513 | 1281 | 1281 | 1281 |
| 50% single context | 2049 | 2049 | 2049 | 2049 | 2049 |
| 50% writeback blocked every seventh edge | 2390 | 598 | 1842 | 1842 | 1842 |
| All narrow | 2049 | 513 | 513 | 513 | 513 |

The shuffled mix costs B5 298 more cycles than bursts (+23.3% relative to
bursts). A wide request behind a narrow one forces a prefix boundary even
if three tiles are free. B3b eliminates this width conflict and wins the
shuffled case by 1,066 cycles. It has four full-width multipliers. Compare
LUTs and DSPs together before judging efficiency. B4 and B4d receive
externally prepared plans or widths. This test charges no host planning time.

## Why change tile routing?

The historic isolated 10 ns B5 run reported a 22.087 ns path from output
occupancy to an accumulator register. Routing accounted for 14.665 ns
(66.4%). Output credit affected the multiplier inputs, so a control change
could propagate through selection, partial products, recombination and the
accumulator adder on one edge. A new pipeline stage would change latency
and require dependency handling. The first experiments keep the registered
interface, all 32 contexts, stall behavior, arithmetic and clock constraints.

```text
B5   credit -> accepted prefix -> first free tile -> multiply -> product mux -> add -> write
R01  credit -> accepted prefix -> port i / wide  -> multiply -> product mux -> add -> write
R02  operands -> first legal MAC width -> fixed narrow tiles or combined wide -> add --+
     credit + context + tile conflicts -> accepted prefix ---------------------------> write enable
```

### R01 / direct narrow tiles

[RTL change](https://github.com/Pranav-s79/Nexus/commit/55f0c51).
Replace the narrow first-free search with `slot[i] = 2'(i)`. A read,
clear or invalid operation can leave a hole. There are four input ports
and four tiles, so each legal narrow operation always has a distinct tile.
A wide multiply still uses all four, beginning at tile zero. Offsets are
internal to B5. This argument would fail if issue width exceeded tile count
or an explicit placement were externally observable. The hypothesis was
a shorter data path at unchanged cycles and zero additional DSPs.

### R02 / early products

[RTL change](https://github.com/Pranav-s79/Nexus/commit/48ece84).
R01 still gates tile inputs on acceptance. R02 uses
`!wide[i] || !seen_mac` for B5 operand selection. A wide request can
only be accepted as the first legal multiply. Later narrow ports cannot
overwrite its low nibble on tile zero. An unused suffix may toggle logic,
but a rejected operation cannot update state. Reads, clears and errors
ignore products. This removes the credit dependency from product formation
and may increase switching. No power benefit was measured. The hypothesis
was a further reduction in path delay with identical batch counts.

### How to reproduce and challenge the design

Use separate checkouts or immutable source snapshots for every revision.
For comparisons use the main test harness including the captures above
and substitute only the candidate nexus_mac.sv in a disposable checkout.
From WSL in the repository root use distinct BUILD_ROOT values per revision.

```bash
source ~/.venvs/nexus/bin/activate
bash sim/reference.sh
python -m unittest tests.test_mac_benchmark tests.test_frames
python -m benchmarks.mac fpga/build/new-model
make -C sim TARGET=mac MODE=5 CONTEXTS=32 BUILD_ROOT=/tmp/b5-32 lint sim
make -C sim TARGET=mac MODE=5 CONTEXTS=8 BUILD_ROOT=/tmp/b5-8 lint sim
make -C sim TARGET=lab DIV=109 BUILD_ROOT=/tmp/b5-lab lint sim
```

Repeat the 32-context command with MODE=3 and MODE=6 for fixed controls.
The Verilator 5.040 and cocotb 2.0.1 B5 comparison includes 625 four-port
patterns and 2,000 seeded random bundles, backpressure, resets, tag and
context conflicts. The reference uses C integer arithmetic. The lab test
uses a separately timed UART host. On Windows run `python -m fpga.test_board`
only with the intended bitstream loaded.

For an independent combinational check, use YoWASP Yosys 0.72 with its
built-in slang frontend in a separate environment. The default frontend
could not infer a packed-array access. Single-threaded slang worked.

```bash
python3 -m venv /tmp/nexus-r02-tools
/tmp/nexus-r02-tools/bin/python -m pip install yowasp-yosys==0.72.0.0.post1310
/tmp/nexus-r02-tools/bin/yowasp-yosys -Q -p 'read_slang -j 1 --top b5_route_proof rtl/execution/mac_tiles.sv rtl/execution/nexus_mac.sv tests/execution/b5_route_proof.sv; prep -top b5_route_proof; sat -seq 1 -verify -prove mismatch 0'
```

The [proof](../../tests/execution/b5_route_proof.sv) leaves output occupancy,
inputs and unused ports unconstrained. It checks accepted prefix, enable
bits, unique tile assignments and operands for accepted MACs, conditional
on the decoder's bad and wide bits. B5, R01 and R02 passed. Inverting the
combine comparison in a temporary copy produced a counterexample. This
proof does not cover arithmetic, decoder correctness or state over time.

From a Vivado 2026.1 shell use a fresh output directory per run.

```powershell
vivado -mode batch -source fpga/mac.tcl -tclargs fpga/build/new-b5 5
python -m dashboard --no-scan
```

Review timing.rpt for both setup and hold, paths.rpt for startpoint,
endpoint and logic versus route delay, utilization.rpt for resource mix,
and route.rpt and drc.rpt for completion. The isolated flow uses the
original 10 ns clock and zero I/O delays. Vivado warned about missing
HD.PARTPIN_LOCS and HD.CLK_SRC. [AMD's context constraints](https://docs.amd.com/r/2022.1-English/ug905-vivado-hierarchical-design/Context-Constraints)
explain why port routing and skew are uncertain. A failing input hold path
cannot be fixed by lowering frequency alone. Do not extrapolate Fmax from
these reports. Require registered boundaries and full board timing before
crediting a clock or estimating throughput per LUT.

### Review exercises

1. Trace READ, narrow MAC, CLEAR, narrow MAC across B5 and R01. Which
   physical slots change, and why do the tags and results stay identical?
2. Predict the accepted prefix for narrow, wide, narrow, narrow on distinct
   contexts. Swap the wide operation to the end and explain the difference.
3. Find the expected error at tag 2 in the signed capture. Use the following
   valid operation to verify that the failing request did not clear state.
4. Explain why four completions in two cycles and 32 in ten are compatible.

## Reading the routed comparisons

For each build directory run the following once after route, before
ingestion. Use separate output directories because each timing report
belongs to one immutable checkpoint.

```powershell
vivado -mode batch -source fpga/mac_internal_paths.tcl -tclargs fpga/build/new-b5
```

The helper opens the existing checkpoint and runs report_timing from
all registers to all registers. It leaves paths.rpt and timing.rpt intact.
The dashboard FPGA details show the internal path separately. The full
setup and hold reports still determine closure. Local raw reports and
checkpoints are under fpga/build in each named directory. The JSON records
contain hashes, source revisions, resources and decoded paths.

### Efficiency screen at equal work

One-wide B3 used 3,991 LUTs. B5 used 441 more (+11.0%). Four-wide B3b
used 4,588, only 156 more than B5 (+3.52%). All three used 1,247 registers
and no DSPs or block RAMs. The shared 32-context storage and interface
cost are included in all three. These counts do not isolate the cost of
any individual multiplier.

For the same 2,048 useful operations, compare C cycles times post-route
LUTs as an analytical screening metric. It does not include frequency.
To equal B3b at 513 cycles, B5 needs at most
`floor(513 * 4588 / 4432) = 531` cycles. It takes 513 on all-narrow
inputs but 1,579 on the 50% shuffled workload. On that mix B3b delivers
2.97 times the modeled operations per cycle per LUT. On the single-context
chain all three need 2,049 cycles, so B3 is the smallest choice.

Considering only modeled cycles and LUTs, B3 and B5 form the frontier
for independent all-narrow input. B3b joins them on the 50% shuffled
trace. For all-wide input B3 dominates B5, and the frontier is B3 and
B3b. This is a two-axis screen with one routed sample per architecture.
It excludes power, clock feasibility and implementation variability.
A repeated deterministic B5 build reproduced the archived timing and LUT
count. That is a reproducibility check, not independent placement samples.

### Reusable tools

The registered-path Tcl report, immutable report hashes and replay of
byte transcripts could be useful outside NEXUS. Keep them local while
hwflow is inactive. The next useful measurement boundary is a matched
registered input/output harness for B3, B3b and B5. Until that exists,
do not rank deployed performance using OOC timing estimates.

### Results and decision, 19 December 2026

All five matched Vivado 2026.1 OOC runs used xc7a35tcpg236-1, the same
10 ns target, 32 contexts and the original fpga/mac.tcl flow. Every route
completed with zero routing errors. All failed setup and hold. Each used
1,247 FFs, zero DSPs and zero BRAM tiles. Delays below are in ns. The final
two columns are for the worst register-to-register setup path only.

| Run and routed record | Mode | LUTs | WNS | WHS | Internal data | Internal routing |
|---|---:|---:|---:|---:|---:|---:|
| [r01-b3](../../results/records/vivado-route-8fa78d38d2c76081.json) | 3 | 3991 | -5.119 | -0.502 | 14.992 | 10.215 |
| [r01-b3b](../../results/records/vivado-route-26650ed30f31423b.json) | 6 | 4588 | -6.149 | -0.502 | 16.097 | 11.213 |
| [r01-b5](../../results/records/vivado-route-04161e7b4165b1ca.json) | 5 | 4432 | -12.092 | -0.441 | 22.087 | 14.665 |
| [r01-direct](../../results/records/vivado-route-43e9c03bf4bfcba5.json) | 5 | 4601 | -13.056 | -0.330 | 22.722 | 15.284 |
| [r02-early](../../results/records/vivado-route-fb6e710c9b016ab7.json) | 5 | 5237 | -9.070 | -0.441 | 15.077 | 13.629 |

**R01 rejected for adoption.** Versus B5, LUTs rose by 169 (+3.81%).
Setup slack worsened by 0.964 ns. The worst path now starts at input
a[0][12]. Even restricting both designs to registered paths, delay
increased by 0.635 ns (+2.87%). A simpler slot equation alone did not
improve the implemented circuit.

**R02 retained for research only.** Versus B5, LUTs rose by 805 (+18.16%).
The setup deficit fell by 3.022 ns (25.0%). Internal data delay fell by
7.010 ns (31.74%), or 7.645 ns (33.65%) relative to R01. The worst internal
path now spans eight logic levels from out_count to the accumulator, with
13.629 of 15.077 ns spent routing. The overall worst path starts at
a[0][13] and takes 20.038 ns. Moving the bottleneck to an input makes
a registered-boundary comparison especially important. Neither revision
improves issue counts. Neither was programmed or used to claim board speed.
Keep B5 on main. Prioritize the matched fixed controls before adding pipeline
stages or changing dependency semantics.

A second physical replay of all nine B5 captures matched all 830 UART
exchanges byte for byte. The lab remains a 12.5 MHz configured baseline.
No maximum closed clock, power estimate, external bandwidth measurement
or placement-variation study was obtained in this pass.

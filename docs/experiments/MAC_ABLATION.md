# MAC ablation A1 | Basys 3

## Decision record, 19 December 2026

Keep the verified B5 release at basys-b5-verified-20261219. For the next mixed
workload experiment use Direct8 with a live value table (LVT). Retain Hybrid
as the lower-area control and B5 as the adaptive control. Adoption remains
open for review. All candidate sources are on research branches.

A signed or unsigned byte multiplier already handles every legal nibble.
Four direct byte multipliers can execute four wide operations concurrently.
B5 must gang all four tiles for one wide operation. Hybrid reserves port
zero for a byte and provides three nibble ports. A later wide operation
stops the prefix and retries at port zero. This saves arithmetic but makes
ordering matter. All variants preserve the conflict rule for one context,
output credit, ordered tags and 32-bit modular accumulation.

## What costs area?

Vivado independent out-of-context synthesis for xc7a35tcpg236-1. Counts
are LUTs. Cuts include their necessary local control. Do not sum them to
predict placement, since shared logic and constant propagation change.

| Cut | LUT |
|---|---:|
| B5 tile arithmetic with reconstruction |446|
| Four directly wired byte multipliers |348|
| One byte plus three nibble multipliers |165|
| Tile operand routing |105|
| Four 32-bit result selectors |128|
| B5 scheduler |241|
| B4d scheduler with explicit width and range checks |241|
| Four byte units with slot selection (B3b) scheduler |138|
| Direct8 scheduler |129|
| Hybrid scheduler |195|

Supplying width did not reduce scheduler LUT count in this cut. The checker
still needs the input ranges. In the complete FF board, removing slot
selection and routing from B3b saved 95 LUTs, while the worst registered
path grew from 28.760 to 31.334 ns. The main opportunity was storage.

| Contexts | FF bank LUT / FF | LVT LUT / FF |
|---:|---:|---:|
|8|1101 / 471|757 / 239|
|16|1955 / 731|856 / 267|
|32|3892 / 1247|1287 / 319|

The accumulator cut starts with selected products and includes completion
registers. The original bank must select each old value and resolve four
possible writers for every word. The alternative gives each writer its
own distributed memory and tracks the latest writer per context.

    context -> valid, owner -> select one of four asynchronous reads -> add
    accepted write -> writer's RAM + owner[context] + valid[context]

For example, port 2 writes 7 to context 6. Port 0 next reads bank 2,
adds 5 and writes 12 into bank 0. Owner 6 now points at bank 0. Reset
invalidates the mapping so stale RAM contents cannot leak. The scheduler
prevents simultaneous writers for a context. The price is replication
for read ports and an owner mux. Each tested LVT cut used 256 memory LUTs.
Capacity and replication can become limiting as port count grows.

Prior art includes [LaForest and Steffan, Efficient Multi-Ported Memories
for FPGAs](https://www.eecg.toronto.edu/~steffan/papers/laforest_fpga10.pdf#page=5)
and [AMD distributed RAM timing](https://docs.amd.com/r/en-US/ug474_7Series_CLB/Distributed-RAM-Timing-Characteristics).

## Matched full boards

Same buffered serial lab, 32 contexts, four input positions and part.
Setup is the worst reported core register path slack. Hold is global
WHS. Values in ns, one implementation per row. LUTs include memory.
A positive margin at one clock does not establish maximum frequency.

| MHz | Architecture | LUT | FF | Setup | Hold | Data path |
|---:|---|---:|---:|---:|---:|---:|
|12.5|B3 single byte FF|7382|2671|48.080|0.043|31.795|
|12.5|B3b FF|7873|2671|51.264|0.066|28.760|
|12.5|Direct8 FF|7778|2672|48.608|0.049|31.334|
|12.5|Hybrid FF|7592|2672|53.473|0.100|26.215|
|12.5|B5 FF|7973|2672|45.664|0.060|34.367|
|12.5|B5 LVT|5657|1750|47.584|0.086|31.558|
|12.5|Hybrid LVT|5320|1750|58.936|0.090|20.487|
|12.5|Direct8 LVT|5593|1750|57.590|0.116|21.905|
|25|B5 LVT|5659|1750|10.355|0.061|29.145|
|25|Hybrid LVT|5316|1750|17.814|0.052|22.075|
|25|Direct8 LVT|5594|1750|20.138|0.063|19.257|
|50|B5 LVT (failed)|5742|1750|-4.954|0.118|24.605|
|50|Hybrid LVT|5319|1750|4.118|0.049|15.382|
|50|Direct8 LVT|5595|1750|4.598|0.083|15.232|
|62.5|Hybrid LVT|5302|1749|1.233|0.102|13.934|
|62.5|Direct8 LVT|5599|1749|1.301|0.073|14.151|
|75|Hybrid LVT|5248|1749|0.427|0.049|12.314|
|75|Direct8 LVT|5555|1749|0.347|0.040|12.405|
|100|Direct8 LVT (failed)|5704|1750|-2.528|0.103|11.934|

At 12.5 MHz B5 saved 2,316 LUTs (29.0%) and 922 FFs (34.5%) by
changing storage alone. Memory LUT usage rose from 240 to 496. The
25 MHz Hybrid critical path runs from retired to outputs with 20.890 ns
routing out of 22.075 ns. The lab can limit frequency independently
of arithmetic. Inspect endpoints before adding multiplier stages.

## What actually ran?

COM6 board cycles include drain per batch of up to 16 entries. Each
column reproduced across all tested storage and closed clock variants.
The signed recovery case contains intentional errors and is excluded
from throughput. Each image exercised 390 completions and 830 exchanges.

| Workload | B3 | B5 | B3b or Direct8 | Hybrid |
|---|---:|---:|---:|---:|
|Dependent chain 32|34|34|34|34|
|Narrow 32|34|10|10|10|
|Wide 32|34|34|10|34|
|Mixed 32|34|29|10|24|
|Signed recovery|6|6|6|6|
|INT4 matrix ijk|68|56|56|56|
|INT4 matrix ikj|68|20|20|20|
|Mixed matrix ijk|68|68|56|56|
|Mixed matrix ikj|68|32|20|32|

At 25 MHz the 32 mixed operations give Direct8 32 x 25 / 10 = 80
MMAC/s, Hybrid 33.33 and B5 27.59. Per thousand full-board LUTs that
is 14.30, 6.27 and 4.87 MMAC/s. For independent narrow work all three
deliver 80 and Hybrid wins on area. The chain removes the benefit of
parallel units. Matrix loop ordering changes context reuse and stalls.
These rates use counted compute cycles and the configured clock, excluding
UART transfer. No power or placement variance study was performed.

## Reproduce the study

Check out research/mac-ablation for the experiment tools. Use a separate
worktree for each board source. The first seven Git digits followed by the
decimal mode identify each image. Modes 3, 5, 6, 8 and 9 are B3, B5, B3b,
Hybrid and Direct8. Build IDs allow the host to reject stale images.

| Git | Branch | Storage | MHz | UART divisor |
|---|---|---|---:|---:|
|644db8e|research/mac-ablation|FF|12.5|109|
|e970bdd|research/mac-lvt|LVT|12.5|109|
|35abce2|research/mac-lvt25|LVT|25|217|
|e3ed801|research/mac-lvt50|LVT|50|434|
|f0a87c1|research/mac-lvt62|LVT|62.5|543|
|2ac4b28|research/mac-lvt75|LVT|75|651|
|8b8eb95|research/mac-lvt100|LVT|100|868|

Example commands from the experiment root, using new output directories.
Run simulation in Ubuntu with the nexus venv and board tools on Windows.

~~~sh
python -m unittest discover -s tests
bash sim/reference.sh
make -C sim TARGET=mac MODE=8 CONTEXTS=32 BUILD_ROOT=/tmp/nexus-ablation lint sim
python -m benchmarks.mac_lab /tmp/nexus-ablation/mac_8_32/reference.so fpga/build/plans.json
git worktree add --detach fpga/build/src25 35abce2
make -C sim TARGET=lab MODE=9 DIV=217 BUILD_ROOT=/tmp/check25 VERILOG_SOURCES="$PWD/rtl/execution/mac_tiles.sv $PWD/fpga/build/src25/rtl/execution/nexus_mac.sv $PWD/rtl/board/uart_frame.sv $PWD/rtl/board/mac_lab.sv" lint sim
python -m fpga.mac_cuts fpga/build/cuts rtl/execution
vivado -mode batch -source fpga/mac_cuts.tcl -tclargs fpga/build/cuts schedule5 schedule6 schedule7 schedule8 schedule9 operand_route result_route mac_tiles multiply8 multiply9 acc8 acc16 acc32
vivado -mode batch -source fpga/build/src25/fpga/mac_board.tcl -tclargs fpga/build/check25 35abce29 9
~~~

Repeat the accumulator cuts using the LVT execution directory and a fresh
output path. Examine timing.rpt, registered_paths.rpt, clocks.rpt and
utilization.rpt. After timing passes, use Hardware Manager to load mac.bit
into volatile FPGA memory and verify DONE. Release COM6 from other programs.

~~~sh
python -E -m fpga.measure_mac COM6 fpga/build/check25 LVT 35abce29 fpga/build/plans.json
python -m unittest tests.test_a1_evidence
~~~

The measurement command writes new records. Use a separate checkout when
repeating a published campaign. The offline test replays archived bytes,
checks workload and capture hashes and matches board cycles to predicted
issue groups plus drain. See results/evidence/a1 and results/records, or
select the workload and clock on the dashboard FPGA page. Generated reports
and route checkpoints reside in local fpga/build. Reload the original
Nexus.runs/impl_1/basys_mac.bit and run python -m fpga.test_board afterward.

## Verification and failed approaches

* Verilator and cocotb exercised 8 and 32 contexts for candidate MACs,
  writer rotation, reset, directed cases, seeded random inputs, C model
  checks and lab replay. UART simulation uses an independent host bit
  period at 115200 baud. A passing simulation cannot establish routed timing.
* The LVT proof in research/mac-lvt (4b4e888) isolates the storage update.
  Yosys SAT checked a watched context with arbitrary write data for modes
  5, 8 and 9. Exposing updated as an input excludes multiplier correctness
  from this proof. Arithmetic is checked separately in simulation and on
  hardware. Use read_slang with the proof top, expose -input w:dut.updated,
  prep, memory_map, opt_clean and sat -seq 2 -prove-skip 1 -verify -prove mismatch 0.
* A Yosys mapping attempt stopped at ABC without usable area data. All
  compared area counts use Vivado. An initial host launch from Vivado
  picked up incompatible Python library settings. Python -E isolates those
  variables. See [UART bring-up](UART_DEBUG.md) and [earlier routing
  experiments](MAC_ROUTING.md) for distinct prior failures.

## Target clock investigation

The hardware goal is 100 MHz. At 50 MHz Hybrid and Direct8 passed all
nine cases. Their 32 mixed operations took 24 and 10 compute cycles,
or 66.67 and 160 MMAC/s. Direct8's worst path was retired to outputs,
with 13.822 ns routing. Hybrid took 11.326 ns routing from issued to
a bank write. B5 missed setup at 538 endpoints. Its worst path starts at
issued, crosses 33 logic levels including 13 CARRY4s and has 16.418 ns
routing. Keep 25 MHz as the matched three-way comparison.

At 100 MHz Direct8 missed setup at 948 endpoints. All five worst reported
paths went from issued into accumulator RAM. The worst slack path had 14
logic levels including six CARRY4s, 4.112 ns logic and 7.822 ns routing.
Clock skew, uncertainty and setup requirements also contribute to slack.
The build script stopped before bitstream generation for both failures.

The next architectural test should separate input selection and multiply
from accumulation. Carry tag, context and control alongside the product.
Keep dependent operations ordered, verify backpressure during pipeline
drain and measure any additional batch cycles. Also investigate the
retirement buffer independently. A faster multiplier alone cannot fix
a path that runs entirely inside the lab.

For intermediate rates the MMCM takes the 100 MHz oscillator through
10/16 or 9/12, with synchronized reset release qualified by lock. These
builds add a clock-management resource relative to the simple divider.
The lab simulator models the core period and UART, excluding MMCM startup.

## Physical result at the highest tested closed clock

Both candidates passed nine cases each at 62.5 and 75 MHz. At 75 MHz
Direct8 took 5 + 5 cycles for mixed32 versus 11 + 13 for Hybrid. This
gives 240 versus 100 MMAC/s, or 43.20 versus 19.05 MMAC/s per thousand
board LUTs. At 62.5 MHz the same counts give 200 versus 83.33 MMAC/s.
On independent INT4 both deliver 240 at 75 MHz and Hybrid saves 307 LUTs.
These measurements establish a working point. The interval above 75 and
below 100 MHz is untested. Both 75 MHz limiting paths again start at
issued and end in a writer bank.

Across 17 physical images, 153 captured workloads replayed successfully.
The original B5 bitstream was restored. Build ID 1 returned 665 for one
operation, [225, 56, 15, 0] for parallel INT4, 231 after NEXT and 65025
for INT8 after RESET. Each check completed in two compute cycles.

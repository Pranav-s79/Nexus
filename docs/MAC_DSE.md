# D2 MAC design space and decision log

## What is being optimized?

A MAC is one useful multiply-accumulate. Measure the same 384 operations
across eight existing workloads, running each once. There are four
32-operation streams and four 64-operation matrices, in 24 batches.
Exclude the malformed-input test. Use total work divided by total counted
RUN time, not a mean of per-test rates. Assume ready outputs and resident
operands. UART transfers, Python scheduling, load and result extraction
are outside RUN. These are finite-batch compute rates. No continuous
external memory system or application throughput has been measured.

[Earlier A1 ablations](MAC_ABLATION.md) showed why a scalar multiplier
count is a poor predictor of a whole FPGA. D2 keeps the same part,
workloads, 32 contexts, LVT state and control protocol for board comparisons.
The default B5 project remains the release. All D2 RTL is experimental.

## Bounds before search

For a batch let N be its size, W its wide count, L the number of issue
positions, D the cycles from accepting a group through drain, and G the
minimum issue spacing for updates to the same context. Let C be the
largest number of accesses to any one context. At least this many cycles
are necessary, even with arbitrary legal reordering.

    D + max(ceil(N/L), 1 + (C-1)*G, arithmetic bound, bank bound)

* Four independent byte ports have the ordinary issue bound. Hybrid also
  requires at least W cycles because only the first position accepts wide
  arithmetic. Dynamic B5 needs W + ceil((N-W)/4) issue cycles. The prefix
  rule may make either bound loose.
* A single-write modulo bank must serve at least its own access count.
  Use the busiest bank. LVT can accept four distinct contexts each cycle.
  One continuously dependent chain caps out at one update every G cycles.
  A new batch begins only after drain. Sum the floors over batches and
  divide useful work by that sum to bound throughput. Reordering across
  batch boundaries would invalidate this particular calculation.
* At 75 MHz a four-position engine has a peak of 300 MMAC/s. Independent
  batches of 16 reach at most 240 with D=1 or 200 with D=2. For one MAC,
  the model gives (1+D)/frequency, 26.67 or 40 ns. End-to-end latency
  includes communication and has a different scale.
* More generally the steady rate in MAC/s is bounded by the minimum of
  arithmetic capacity, issue and retirement width times frequency,
  available bytes/s divided by bytes per MAC for each interface,
  and independent contexts times frequency divided by G. The present
  wrapper fetches four 88-bit entries and writes four 64-bit records at
  peak. This requires 3.30 GB/s read and 2.40 GB/s write locally at
  75 MHz. The logical accumulator traffic adds 1.20 GB/s in each
  direction (four 32-bit reads and writes). These are internal port
  requirements on different arrays. At 200 MMAC/s the corresponding
  average demands are 2.20, 1.60, 0.80 and 0.80 GB/s. Replicated LVT
  RAM can do more physical accesses than these logical counts.
* With 115200 baud 8N1, one direction carries at most 11520 bytes/s.
  The serialized 18-byte request plus 18-byte reply gives 320 exchanges/s.
  LOAD and GET alone cap the host at 160 MAC/s. With reset or NEXT and
  RUN for each full batch the ideal limit falls to 16 x 320 / 34 =
  150.59 MAC/s before software delays. Increasing core clock cannot
  remove this transfer ceiling.

## Capacity and scalability

The part reports 20,800 LUTs, 41,600 FFs, 9,600 memory-capable LUTs,
90 DSPs and 50 block RAM tiles. Memory LUTs are a subset of LUTs.
For identical independent replicas a necessary capacity ceiling is
min over occupied resource types of floor(available / used). It ignores
clock regions, placement, external pins, input delivery and routing.
The A1 75 MHz Direct8 board uses 5,555 LUTs, 1,749 FFs and 496 memory
LUTs, so at most three copies of its logic fit by LUT count alone.
This is a packing bound, not a proposed replication of the serial wrapper.
Four DSP multipliers per tile alone imply at most 22 such arithmetic
tiles. No claim is made about how many complete engines can be routed.

The 32 x 32 architectural state is only 1,024 bits. Four writer copies
already imply 4,096 data bits before additional read replication, plus
96 valid and owner bits. P write ports and P read ports expose P squared
writer-to-reader paths. Doubling to eight positions quadruples these
paths. Each extra pair of simultaneously compared contexts also increases
conflict logic, from six pairs at four ports to 28 at eight.

## Search procedure

Use exhaustive enumeration for the inexpensive categorical grid. It is
small enough to avoid fitting a surrogate on sparse placement samples.
The 2,240 distinct points cover fixed 1/2/4/8 positions, asymmetric 2/4/8,
four-tile B5, D=1..4, G=1 or D, batch sizes 4..64 by powers of two,
conflict-free or 2/4/8 modulo banks, strict prefix or an eight-entry
oldest-ready scan. The scan can skip blocked operations but preserves
per-context FIFO order. It assumes free selection, dispatch and result
reordering. Eight lanes and larger batches require changed interfaces.
The cycle model does not assign these hypothetical points a clock or area.

| Fixed design, vary one axis | Values | Prefix cycles | Lookahead 8 cycles |
|---|---|---|---|
| Positions |1, 2, 4, 8|408, 272, 216, 204|408, 232, 160, 148|
| Batch size |4, 8, 16, 32, 64|312, 248, 216, 200, 194|312, 200, 160, 140, 132|
| Pipeline depth, G=1 |1, 2, 3, 4|216, 240, 264, 288|160, 184, 208, 232|
| Banks |2, 4, 8, LVT|272, 216, 216, 216|232, 160, 160, 160|

Default is 4 positions, D=G=1, 16 entries and LVT. The grid minimum
of 114 cycles occurs twice, with eight fixed positions, 64 entries,
eight-entry scan, D=1 and either eight banks or LVT. This is an
optimistic model result. Four to eight positions saves just 12 cycles
at the original batch size. Going from 32 to 64 entries saves six
prefix cycles. Adding a second stage costs one cycle per batch. If
dependent operations must also wait another cycle, 240 becomes 390.
Keeping the dependency distance at one was therefore a selection criterion.

### Why retain the LVT?

Four modulo banks tie LVT on this suite. A counterexample matters before
changing the architecture. For 4,096 synthetic byte updates at the default
settings, the following are model cycles, using seed 0xD2 for uniform
random contexts. Stride four targets eight distinct contexts.

| Access pattern | LVT | 2 banks | 4 banks | 8 banks |
|---|---:|---:|---:|---:|
|Contiguous|1280|2304|1280|1280|
|Uniform|1434|3057|2216|1768|
|Stride four|1280|4352|4352|2304|

Four banks can serialize every access despite independent contexts.
Retain LVT as the general control. Consider banking only alongside a
workload-specific context assignment or a measured conflict recovery scheme.

## Physical scheduling experiment

Host list scheduling changes only the two ijk matrix input sequences.
At each step take the first pending operation per context among the
next eight entries (W8), or use the full remaining batch and prioritize
the longest chains, breaking ties by original position (W16). Emit up
to four, then repeat. Hardware still applies its normal prefix checks.
These are offline, tagged, independent streams. Each context's input
order, batch boundary and result per tag are invariant. A consumer that
requires global completion order would need to restore it. The same
transformation is unsafe for arbitrary cross-context dependencies.
The physical W8 stream can differ from an on-chip window scheduler
because hardware may combine or split the emitted groups.

| Board | MHz | Original | W8 | W16 | Lower bound | W16 MMAC/s |
|---|---:|---:|---:|---:|---:|---:|
|B5|25|283|227|211|207|45.50|
|Hybrid|25|266|214|206|180|46.60|
|Direct8|25|216|160|144|144|66.67|
|Hybrid|75|266|214|206|180|139.81|
|Direct8|75|216|160|144|144|200.00|

The table combines six unchanged A1 traces and two remeasured ijk
traces for each alternative. On Direct8 both matrices go from 56 to 28
to 20 cycles, matching the existing ikj order at W16. Original order
achieved 144/216 = 66.7% of the suite bound. W16 reaches it, raising
compute rate from 133.33 to 200 MMAC/s on unchanged hardware. The same
comparison gives 207/211 = 98.1% for B5 and 180/206 = 87.4% for Hybrid
after scheduling. Reaching a bound for one fixture and contract says
nothing about global architectural optimality.
## Mapping and pipeline selection

Independent OOC projects in fpga/mac_dse.tcl use the same signed or
unsigned byte convention as the dedicated ports. They measure arithmetic
only, excluding hazard handling, state, tags and board I/O.

| Cut | LUT | Fabric FF | DSP48E1 |
|---|---:|---:|---:|
|Four byte, LUT|348|0|0|
|Four byte, DSP, no added stages|8|0|4|
|Four byte, DSP, output registered|8|0|4|
|Four byte, DSP, inputs and outputs registered|8|0|4|
|Two byte, DSP, both sides registered|4|0|2|
|One byte, DSP, both sides registered|2|0|1|
|Hybrid with all four products forced to DSP|8|0|4|

Zero fabric FFs on an isolated registered DSP can reflect internal DSP
registers. It does not mean zero pipeline latency. Mapping all hybrid
positions to DSP buys no DSP count reduction. A selective wide-only DSP
is a remaining option. Retain Hybrid and dynamic B5 as matched measured
controls. Test a two-by-two factorial on Direct8 at 75 MHz to separate
register insertion from DSP mapping.

    P1  fetch -> schedule and multiply -> accumulate -> completed group
    P2  fetch -> schedule and multiply -> product register
        product register -> read previous state and accumulate -> completed group

In P2 the register carries all tags, contexts, errors, actions, enables
and width flags. A blocked output freezes both stages and suppresses
RAM writes. Reset clears valid mappings and pending enables. Accumulation
stays in the final stage so the next group reads the just-written state.
This keeps G=1. The C oracle checks every group and a second scoreboard
slot accounts for the additional stage. The lab's completion counter
already drains until all loaded commands retire.

At four independent positions a 16-entry batch must run 6/5 times as
fast to offset the extra drain. The crossover relative to 75 MHz P1 is
90 MHz for these batches, 83.33 MHz for the original suite (240/216),
and 87.5 MHz for the scheduled suite (168/144). A one-command batch
needs 112.5 MHz to tie the P1 latency. These are break-even calculations,
not achieved frequencies.

## Reproduction and evidence boundaries

Use research/mac-dse for the scripts and dashboard. The actual board
sources live in separate worktrees. Candidate commit prefixes and mode
nine form the reported build IDs. All board runs use COM6 and volatile
programming. The [A1 reproduction guide](MAC_ABLATION.md) covers the
other fixed, hybrid and dynamic sources.

| Variant | Source | Revision | Change relative to Direct8 LVT |
|---|---|---|---|
|P1 LUT|research/mac-lvt75|2ac4b28|Control|
|P1 DSP|research/mac-dsp|1baaedc|Dedicated multiply mapped to DSP|
|P2 LUT|research/mac-pipe|67036d1|Register selected product and controls|
|P2 DSP|research/mac-pipedsp|21901d4|Both changes|

Use fresh paths for new builds. Run Python modeling from the repository
root. Run make under Ubuntu with the nexus venv. Example for P2 DSP
using a separate source checkout and distinct simulation outputs follows.

~~~sh
python -m benchmarks.mac_dse > grid.jsonl
python -c "from benchmarks.mac_dse import bank_stress; print(bank_stress())"
vivado -mode batch -source fpga/mac_dse.tcl -tclargs fpga/build/cuts2
git worktree add --detach fpga/build/p2src 21901d4
make -C fpga/build/p2src/sim TARGET=mac MODE=9 CONTEXTS=32 BUILD_ROOT=/tmp/p2 lint sim
make -C fpga/build/p2src/sim TARGET=mac MODE=9 CONTEXTS=8 BUILD_ROOT=/tmp/p2 lint sim
make -C fpga/build/p2src/sim TARGET=lab MODE=9 DIV=651 BUILD_ROOT=/tmp/p2 lint sim
python -m benchmarks.mac_lab /tmp/p2/mac_9_32/reference.so fpga/build/d2plans.json
vivado -mode batch -source fpga/build/p2src/fpga/mac_board.tcl -tclargs fpga/build/p2run 21901d49 9
~~~

Inspect timing, route, DRC, clock and utilization reports. Only load the
corresponding mac.bit after setup and hold pass. Use a fresh results
checkout for repeated capture as the published build IDs already have
transcripts. The host checks the expected ID. For preexisting images use
P1-LUT and the original bitstream whose hash matches the A1 record.

~~~sh
python -E -m fpga.measure_mac COM6 fpga/build/p2run P2-DSP 21901d49 fpga/build/d2plans.json
python -m benchmarks.mac_report
python -m unittest discover -s tests
node --test dashboard/web/test/charts.test.mjs
~~~

The offline tests compare predicted cycles against all original suites,
check the generated dashboard snapshot and replay raw requests and replies.
Each scheduled result must equal the original result by tag, context and
error bit. Per-port wide flags are checked separately since changing
ports can legitimately change the selected arithmetic width. The C model
checks accepted prefixes, arithmetic and tags. Python checks scheduling
invariants, response values and counts. The C oracle for D2 must be
built from a candidate checkout with mode 9 support.

## Search and review policy

After filtering for correctness and timing, a point dominates another if
it is at least as good on all five objectives and strictly better on one.
Maximize aggregate compute MMAC/s and minimize isolated MAC latency,
LUTs, FFs and DSP blocks. Show efficiency separately because spending
DSPs can improve MMAC/s per LUT without using fewer total resources.
All compared board points use zero BRAM. Clock-management resources and
power are outside the objective vector. Compare original order first,
then allow scheduled alternatives. Open the FPGA dashboard and switch
the schedule selector. Click a design to inspect its timing report.

The exact pairwise frontier is cheap at this scale. For a larger search,
retain the analytical bound as an optimistic filter, synthesize promising
survivors, route a diverse set including matched controls, then replicate
near-ties across placement seeds. Never prune by modeled cycles alone if
a design could trade area for clock. A learned timing model has too few
independent placement samples here to justify overriding measured slack.

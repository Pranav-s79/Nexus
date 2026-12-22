# First block experiment

## Experiment index

- [Verified B5 baseline, UART recovery and physical checks](UART_DEBUG.md)
- [Board evidence, tool versions and artifact hashes](../results/evidence/b5-20261219/manifest.json)
- [Tile routing experiments, fixed-width controls and study exercises](MAC_ROUTING.md)

## Execution contract

[Revision 0.2](../specs/NEXUS_ARCHITECTURE.md) extends the [V1 backend](V1_BACKEND.md).
Keep V1 timing, queues and workloads as controls. The new C issue experiment
uses a single four-byte ALU lane or four multiplier tiles and a one-entry
registered completion bundle. It does not predict V1 queue timing.

Each cycle present up to four consecutive commands, oldest in low bits.
Advance by the accepted prefix length and replay the suffix. A full output
blocks input unless consumed on that edge. The entire output retires together.
Synchronous reset discards outstanding work and zeros all accumulators.
A unique tag per bundle identifies each result. A later duplicate returns
an error. Match completions by bundle and port as well as tag on malformed input.
One update or access per context per cycle preserves program order.
Context = thread * 4 + slot, initially eight threads with four slots each.

Actions 0/1/2 accumulate, read and clear. Return post-action state.
Signed operands are sign extended to 32 bits, unsigned operands zero extended.
The sum wraps modulo 2^32. Invalid action, allocation or range returns zero
with error and leaves state unchanged. Reads and clears ignore arithmetic fields.
Explicit B4 supplies width in bits and tile offset. Wide uses all tiles at offset
zero. Overlap within an accepted plan is an error. B4d supplies only width.
B5 chooses the smallest legal width. B2 accepts only narrow arithmetic,
B3 uses one wide unit and B3b uses four. Exclude unsupported workloads from comparisons.
For ALU plans, use signed-fit byte widths and byte offsets, full width for
comparisons and shifts. This simple prefix policy can waste slots behind a
conflict. Compare useful accepted work through drain under identical output credit.

See the [MAC ablation study and decision log](MAC_ABLATION.md) for board measurements.

See [D2 design-space exploration](MAC_DSE.md) for throughput bounds, physical scheduling and Pareto comparisons.

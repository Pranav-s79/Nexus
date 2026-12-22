# Design note: CPU + MAC in one image

**Status: approved and built, 2026-12-21, on branch `research/cpu-mac`.** The bridge
runs on the Basys 3. The digit classifier runs on it.

## Goal

Run one program that needs both engines: a small INT8 digit classifier.

| Job | Who does it | Why |
|---|---|---|
| Walk through memory, count loops, branch | CPU | The MAC cannot make decisions |
| `total += a × b` | MAC | RV32I has no multiply instruction |
| Add bias, ReLU, scale down, pick the largest | CPU ALU and shifter | The MAC cannot compare or shift |

"Together" means one chip and one program. The CPU's adders and the MAC's
multipliers stay separate circuits.

## Parts

| Part | Choice | Evidence |
|---|---|---|
| CPU | `research/fpga-cpu` at `bb6a359` + allocator fix | Passes on the board (2026-12-21) |
| MAC | Direct8, `research/mac-lvt75` at `2ac4b28` | Board measured: never more cycles than adaptive B5 ([ablation](MAC_ABLATION.md)) |
| CPU ALUs | Plain 32-bit (`MODE=2`), recommended | Same cycles as packing ALUs, see below |

## Register interface

The CPU reaches the MAC with ordinary loads and stores. Data RAM ends at
`0x3FFF`, so the MAC starts at `0x4000` (`lui x15, 4`).

| Address | Access | Name | Effect |
|---|---|---|---|
| `0x4000` | write | `DOT_A` | Hold four signed bytes for this thread |
| `0x4004` | write | `DOT_B` | For i = 0..3: `ACC[i] += A[i] × B[i]` |
| `0x4008` | write | `CLEAR` | Zero this thread's four accumulators (data ignored) |
| `0x4010` to `0x401C` | read | `ACC0` to `ACC3` | Read one 32-bit accumulator |

Rules:

- Word access only. A byte or halfword access, an unlisted offset, reading a
  write-only register or writing a read-only one faults the thread.
- The hardware adds the thread number. Thread `t` owns MAC contexts `4t` to
  `4t+3`, so threads cannot touch each other's sums. No address carries a thread number.
- Byte 0 (bits 7:0) pairs with `ACC0`, byte 3 with `ACC3`.
- Both operands are signed INT8. Scale unsigned pixels to 0..127 on the host.
  Pad a short vector with zeros.
- Sums wrap at 32 bits. One classifier neuron (196 terms) cannot reach the limit.
- CPU reset and program launch zero the accumulators and `DOT_A`.
- `DOT_A` holds its value until rewritten. The UART host cannot access this window.

Why two write registers: one store carries 32 bits, and a dot step needs 64.
`DOT_A` is per thread because another thread's store can land between the two.

### One step, with real values

Pixels `12, 0, 90, 127` and weights `3, -5, 1, 2`:

```
lw  x5, 0(x10)      # x5 = 0x7F5A000C   four pixels
lw  x6, 0(x11)      # x6 = 0x0201FB03   four weights
sw  x5, 0(x15)      # DOT_A
sw  x6, 4(x15)      # DOT_B: ACC = 36, 0, 90, 254
...
lw  x7, 16(x15)     # read ACC0 = 36, then ACC1..3
                    # CPU adds them: 380, then ReLU and >> 2 gives 95
```

Four sums, because Direct8 runs four products at once only when they go to
different accumulators. The CPU adds the four at the end of the row.

### Timing

A store to `DOT_B` updates the accumulators on the clock edge where the
load/store unit grants it. A later load from the same thread sees the new value.
An accumulator read returns one edge after the grant, the same as data RAM, so
the CPU's existing load path can select it. The MAC never makes the CPU wait.

## RTL changes

1. `rtl/cpu/mac_bridge.sv`: eight 32-bit `DOT_A` registers, address decode, and the
   mapping onto `nexus_mac` (`count`, `ctx`, `action`, signed bytes).
2. `nexus_cpu`: allow word access to the window, keep those accesses out of data
   RAM, and select MAC read data on the load path.

3. `cpu_lab`: use the two plain ALUs (`MODE=2`).

`nexus_mac` is the copy from `2ac4b28`, unmodified. The backend and the UART protocol do not change.

## The bottleneck this creates

Each group of four MACs needs two loads and two stores through **one** load/store
unit. That caps the design at about **1 MAC per cycle**, although Direct8 can do
4. The dot-product loop also spends 8 instructions on 4 MACs, and two fetch paths
deliver those in 4 cycles, the same limit. The classifier unrolls its loop, which
leaves the load/store unit as the main limit.

| Option | Cost | Ceiling |
|---|---|---|
| A. This interface with Direct8 (start here) | Small. Reuses verified RTL | 1 MAC/cycle |
| B. Same interface, one multiplier over 4 cycles | Less area, new RTL | 1 MAC/cycle |
| C. MAC reads weights through its own RAM port | More control logic | Above 1 MAC/cycle |

B shows that four multipliers are more than this interface can feed. Build A,
measure, then choose between B (smaller) and C (faster).

## Result on the board

Eight threads, 64-element INT8 dot products, same operands and sums. Three runs
of each, identical to simulation.

| Version | Cycles | Instructions | Cycles/MAC | Million MACs/s at 12.5 MHz |
|---|---:|---:|---:|---:|
| Software shift-and-add | 14,218 | 26,565 | 27.8 | 0.45 |
| MAC window | 837 | 1,152 | 1.6 | 7.6 |

**17 times fewer cycles.** The image uses 4,921 LUTs (23.7%), 1,900 FFs, 5 BRAMs and
no DSPs: 1,376 LUTs more than the same CPU without the MAC. Routed setup slack is
+43.08 ns and hold +0.103 ns at 12.5 MHz. The longest path grew to about 37 ns, so
a clock much above 25 MHz would need a register in the CPU-to-MAC path.

More board checks on the same image:

- Each of the 32 accumulators holds the right sum, so swapped lanes cannot hide in a total.
- All 7 legal window accesses work. The same accesses with any one higher address
  bit set (119 cases) fault the thread.
- 262,145 steps of (-128) x (-128) wrap every accumulator to `0x00004000`, as 32-bit
  arithmetic requires.

Run them with `python -m benchmarks.cpu_dot COM6` and `python -m fpga.window_check COM6`
from the `research/cpu-mac` checkout. The synthesized netlist of the MAC path has not
been simulated on its own.

## Baseline detail: software multiply

[`benchmarks/cpu_dot.py`](../benchmarks/cpu_dot.py) runs eight threads, each
computing a 64-element INT8 dot product with shift-and-add.

| Verilator simulation, `cpu_lab` | Cycles | Instructions | Cycles/MAC | IPC |
|---|---:|---:|---:|---:|
| Packing ALUs (`MODE=0`) | 14,218 | 26,565 | 27.8 | 1.87 |
| Plain ALUs (`MODE=2`) | 14,218 | 26,565 | 27.8 | 1.87 |

The `MODE=0` image ran three times on the Basys 3 with the same 14,218 cycles.
All eight results matched Python. At 12.5 MHz this is about 0.45 million MACs
per second.

The tie is expected: two fetch paths supply at most two operations per cycle,
and two plain ALUs already take two.

## Fit check before integration

**Result: it fits and meets timing at the current 12.5 MHz clock.** Both
existing labs were placed side by side in one image, then routed. Vivado 2026.1,
`xc7a35tcpg236-1`.

| Image | LUT (of 20,800) | FF | BRAM | DSP | Setup slack | Hold slack |
|---|---:|---:|---:|---:|---:|---:|
| CPU, packing ALUs | 3,939 | 1,520 | 5 | 0 | +53.00 ns | +0.107 ns |
| CPU, plain ALUs | 3,545 | 1,514 | 5 | 0 | +49.24 ns | +0.017 ns |
| CPU, one packing ALU | 3,837 | 1,521 | 5 | 0 | +52.36 ns | +0.109 ns |
| CPU, one plain ALU | 3,459 | 1,514 | 5 | 0 | +52.19 ns | +0.082 ns |
| CPU + MAC, packing ALUs | 9,493 (45.6%) | 3,262 | 5 | 0 | +51.75 ns | +0.033 ns |
| CPU + MAC, plain ALUs | 9,166 (44.1%) | 3,258 | 5 | 0 | +49.58 ns | +0.051 ns |

- With two ALUs, packing costs 394 LUTs (11%) for the same cycle count.
- On the board, the dot program took 14,218 cycles with two ALUs of either kind,
  14,807 with one packing ALU and 21,620 with one plain ALU. A second plain ALU
  costs 86 LUTs; packing one ALU costs 378. **Use two plain ALUs.**
- The bridge is **not** in these images. It adds 256 flip-flops for `DOT_A` plus
  address and data muxes (not measured). The images already carry the MAC lab's
  batch buffers and a second UART, which integration removes.
- The longest paths take 27 to 31 ns, so the 80 ns clock has wide margin. A much
  faster clock would need those paths cut. No faster clock was routed.
- This did not time the CPU-to-MAC path. The built image above does.

Sources: CPU `bb6a359` plus the [allocator fix](blocks/results.html#allocator-bug), MAC `2ac4b28`. Reports are in
`fpga/build/worktrees/memory/fpga/build/fit-check/` (git-ignored). SHA-256
prefixes of the utilization reports, in table order: `3b641dc384d5d136`,
`e9e6dc62cde7e9e5`, `dbbb2b27c303be57`, `f71d9b2713d128ca`.

## The classifier

Layers 196 → 32 → 10 (a 14×14 image in, ten digits out), commit `fcdfda1` on
`research/cpu-mac`. Same FPGA image as above; only software was added.

- [`models/digits.py`](https://github.com/Pranav-s79/Nexus/blob/research/cpu-mac/models/digits.py) trains the network, converts it to
  INT8 and holds the integer reference. [`benchmarks/digits.py`](https://github.com/Pranav-s79/Nexus/blob/research/cpu-mac/benchmarks/digits.py)
  holds the eight-thread program and the board host. Both live on that branch.
- 6,592 MACs per image. The program is 212 instructions. Weights, biases, image,
  results and flags end at byte 7,420 of the 16 KiB data RAM.
- Threads split the rows. Flags in data RAM form a barrier between the layers.
- Hidden values are `clamp((sum + bias) >> 10, 0, 127)`. The shift was chosen on
  5,000 held-back training images, not on test images.

| Same first 100 test images, Basys 3 | Mean cycles | At 12.5 MHz |
|---|---:|---:|
| Software multiply | 31,425 | 2.51 ms |
| MAC window | 8,455 | 0.68 ms |

**3.7 times fewer cycles for the whole job.** The first software loop took 48,933
cycles (5.8 times). Review found it unfair, because only the MAC loop was unrolled, so
the software was improved and measured again. Every hidden value, score and answer
equals the reference. A 1,000-image
run on the board matched the reference on every image and got 961 right (96.1%). On the PC the reference scores 96.38% on all 10,000 test
images; the same network with real-number weights scores 96.36%.

Two estimates in the first version of this note were wrong. Software was predicted at
183,000 cycles by scaling the dot-product result; 76% of the pixels are zero and the
software skips them. It measured 48,933, then 31,425 with a better loop. UART time was predicted at 150 ms per image; it is about 1.2 s,
because each of about 71 exchanges takes roughly 16 ms.

## Acceptance

- Bridge tests against a Python model: all four bytes, extreme values
  (-128, 127), eight threads interleaving `DOT_A` and `DOT_B`, clear, reset, and
  every faulting access.
- Existing CPU and MAC tests still pass.
- The dot benchmark gives the same sums with and without the MAC.
- Routed setup and hold pass, then the same checks run on the board.
- The classifier's outputs match the integer reference for every test image.
- A second agent reviews the RTL, tests and evidence.

## Owner decisions, 2026-12-21

1. The digit classifier is the shared goal.
2. The application image uses two plain ALUs. Packing stays a documented experiment.
3. Option A first: this interface with Direct8.

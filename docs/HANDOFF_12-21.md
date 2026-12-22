# Handoff, 21 December 2026

Written for whoever continues NEXUS next. Read this first, then
[the design note](INTEGRATION.md) and [the review log](blocks/results.html).

## Where it stands

The planned system is finished. An eight-thread RV32I-subset CPU drives a
four-multiplier INT8 MAC through ordinary loads and stores, and together they
classify handwritten digits on a Basys 3 at 12.5 MHz.

| Result | Value | Evidence |
|---|---|---|
| Digits correct | 961 of 1,000 | Board; every hidden value, score and answer equals the integer reference |
| Whole classifier, first 100 images | 31,425 cycles in software, 8,455 with the MAC (3.7 times fewer) | Board, mean |
| 512-MAC dot products | 14,218 cycles in software, 837 with the MAC (17 times fewer) | Board; random data, simple software loop |
| FPGA image | 4,921 LUTs, 1,900 FFs, 5 BRAMs, 0 DSPs | Vivado, routed |
| Timing at 80 ns | setup +43.083 ns, hold +0.103 ns | Vivado, routed |

Quote 3.7 times for the application. The 17 times figure is for the dot product only.

## Branches

| Branch | Commit | Contents |
|---|---|---|
| `research/cpu-mac` | `fcdfda1` | CPU, MAC window, classifier, tests, board scripts. **Build from here.** |
| `research/mac-dse` | this branch | Documentation, evidence, MAC design-space study |
| `research/fpga-cpu` | `63729eb` | CPU before the MAC was attached, with the allocator fix |
| `main` | `2206337` | Does not contain any of this yet |

`research/cpu-mac` is checked out at `fpga/build/worktrees/memory`. Do not delete
that folder: it holds board logs and the Vivado projects read their sources from it.

## Files that exist only on the development PC

All of these are git-ignored.

| Path | What it is |
|---|---|
| `docs/guide.html`, `docs/img/vivado/` | Personal study guide and Vivado screenshots. The committed copy is the local ref `refs/private/guide-12-21`. |
| `fpga/build/vivado-gui/nexus_cpu/nexus_cpu.xpr` | Vivado project for the whole CPU, already built |
| `fpga/build/vivado-gui/backend_sim/backend_sim.xpr` | Vivado project for waveforms and the gate test |
| `fpga/build/worktrees/memory/fpga/build/cpu-mac-01/` | Routed build, reports, `cpu.bit` (SHA-256 `d45bb1aa…`), board logs |

After editing the guide, save it again with a local commit that is not on a pushed
branch. `git push --mirror` would publish the private ref; ordinary pushes do not.

## Run it

In WSL, from `fpga/build/worktrees/memory`:

    source ~/.venvs/nexus/bin/activate
    python -m unittest discover -s tests
    make -C sim TARGET=cpu MODE=2 lint sim      # 8 tests, includes the classifier
    make -C sim TARGET=cpu_lab lint sim         # whole board design over a simulated UART

In Windows, same folder, board on COM6 with the CPU image loaded:

    python -m fpga.cpu_smoke COM6
    python -m benchmarks.cpu_dot COM6
    python -m fpga.window_check COM6
    python -m benchmarks.digits COM6 --images 100
    python -m benchmarks.digits COM6 --images 100 --software

The image is loaded over JTAG and is lost at power-off. Reload `cpu.bit` from the
Vivado Hardware Manager. The board's flash was not changed.

## Decisions already made by the owner

1. The digit classifier is the shared application.
2. The CPU image uses two plain ALUs (`MODE=2`). Packing stays a documented experiment.
3. The MAC is Direct8, reached through a memory-mapped window at `0x4000`.
4. Basys 3 first. ASIC work stays deferred.

## Traps

- **Simulation can pass while the hardware is wrong.** Vivado built the old allocator's
  `next_end` array as zero: 0 wrong in source simulation, 1,746 of 6,000 wrong on the
  netlist. Run `fpga/gate_check.tcl` after touching the backend.
- **Older research branches still have that bug.** Branches with `nexus_allocator.sv` from
  before `63729eb` need the fix before any packing-mode build. Their packing LUT and
  timing figures are withdrawn.
- **Equal threads hide race conditions.** The classifier test delays one thread on purpose.
  Keep that when changing the program.
- **Old answers can look like new ones.** Data RAM survives a CPU reset. Host scripts must
  overwrite result words before each run.
- **Worst slack in Vivado's summary is not the CPU's.** +7.867 ns belongs to the clock
  divider. The CPU clock is listed under `core`.

## Review status

A second agent reviewed the allocator fix and bridge (`0b78e26`, accept with notes),
the classifier (`c9ca433`, accept with notes) and the fixes that followed (`fcdfda1`,
accept). No open finding needs a code change.

## Not verified

- The CPU-to-MAC netlist has not been simulated on its own. It has board evidence only.
- No clock above 12.5 MHz was routed for the CPU image.
- Power was not measured. The RISC-V compliance tests were not run.
- The full `sim/regression.sh` was not run end to end on `research/cpu-mac`. The CPU, board
  lab, MAC, tile and memory targets were run separately. The `alu`, `lane` and `backend`
  targets last ran before the branch split; their RTL has not changed since `63729eb`.

## Possible next steps

None is started, and each needs the owner's approval.

1. Merge `research/cpu-mac` and `research/mac-dse` into `main`.
2. Put a register in the CPU-to-MAC path (36 ns, 71% of it wiring), then route a faster clock.
3. Give the MAC its own memory port. The single load/store unit is now the main limit.
4. Try a one-multiplier MAC. The CPU cannot keep four busy.

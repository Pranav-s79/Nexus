# Development

How to test, build and change NEXUS. For what it is, see the [README](../README.md).

## Tools

| Tool | Version used | Needed for |
|---|---|---|
| Python | 3.10 (Linux), 3.11 (Windows) | Everything |
| Verilator | 5.040 | Simulation, on Linux or WSL |
| cocotb, numpy | 2.0.1, 2.x | Tests |
| Vivado | 2026.1 | FPGA builds |
| pyserial | 3.5 | Talking to the board |
| PyTorch | any recent | Only to retrain the digit network |

## Test

Run from the repository root on Linux or WSL:

    python -m unittest discover -s tests        # models, tools, evidence
    bash sim/reference.sh                       # C reference models
    make -C sim TARGET=cpu MODE=2 lint sim      # CPU programs and random instructions
    make -C sim TARGET=cpu_lab lint sim         # whole design over a simulated serial port
    bash sim/regression.sh                      # every block and size; takes much longer

`MODE` selects the ALU type: 0 packs by best fit, 1 by first fit, 2 uses plain adders, 3 packs at
one fixed width. The board image uses 2.

After changing the ALU backend, also test what Vivado built, not only the source:

    vivado -mode batch -source fpga/gate_check.tcl -tclargs fpga/build/gate

## Build and run on the board

    vivado -mode batch -source fpga/cpu_board.tcl -tclargs fpga/build/cpu

This writes `cpu.bit` and the timing, area and design-rule reports, and stops if setup or hold
fails. Load `cpu.bit` from the Vivado Hardware Manager. The board forgets it at power-off.
Then, with your serial port in place of COM6:

    python -m fpga.cpu_smoke COM6                          # eight threads, 40 instructions
    python -m benchmarks.cpu_dot COM6                      # dot products, software then MAC
    python -m fpga.window_check COM6                       # illegal addresses and overflow
    python -m benchmarks.digits COM6 --images 100          # add --software to skip the MAC
    python -m benchmarks.draw_digit COM6                   # draw a digit

One request and its reply take about 16 ms, of which 3 ms is the wire. The USB adapter holds
short replies for up to 16 ms (`LatencyTimer` in the Windows port settings).

## Retrain the digit network

Download the four MNIST `.gz` files into a folder, then run
`python -m models.digits <folder>`. It replaces `models/digits.npz`. New weights need no new
FPGA build.

## Traps

- **Simulation can pass while the hardware is wrong.** Vivado built an array in the first
  allocator as constant zero: 0 errors in source simulation, 1,746 in 6,000 on the netlist.
- **Equal threads hide race conditions.** The classifier test delays one thread on purpose. Keep
  that when changing the program.
- **Old answers can look like new ones.** Data memory survives a CPU reset, so host programs
  overwrite result words before each run.
- **The worst slack in Vivado's summary is not the CPU's.** +7.867 ns belongs to the clock
  divider. The CPU clock is listed under `core`.

## Not verified

- The CPU-to-MAC netlist has not been simulated on its own. It has board evidence only.
- No clock above 12.5 MHz was routed for the CPU image. The longest path is about 37 ns.
- Power was not measured, and the RISC-V compliance tests were not run.

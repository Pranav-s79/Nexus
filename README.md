# NEXUS

[![tests](https://github.com/Pranav-s79/Nexus/actions/workflows/tests.yml/badge.svg)](https://github.com/Pranav-s79/Nexus/actions/workflows/tests.yml)

An eight-thread RISC-V processor with an 8-bit multiply-accumulate (MAC) unit, written from
scratch in SystemVerilog. It runs on a Basys 3 FPGA board and reads handwritten digits.

![A drawn 3, the 14 by 14 picture sent to the FPGA, ten score bars with 3 the longest, and the answer 3](assets/digit-demo.png)

*Draw a digit on the PC. The FPGA receives 196 pixels, runs a small neural network on eight
threads, shows the answer on its own display and sends back ten scores. Screenshot taken with the board connected.*

| Result | Value |
|---|---|
| **Digits recognized** | 96% of 1,000 test images, run on the board |
| **Time per digit** | 0.68 ms of computing at 12.5 MHz |
| **Gain from the MAC unit** | 3.7x fewer cycles than the same CPU in software |
| **Size** | 4,934 LUTs (24% of the chip), 1,905 flip-flops, 5 block RAMs, 0 DSPs |
| **Checks** | Every hidden value, score and answer from the board matches a Python reference |

## Why it exists

NEXUS asks when hardware that adapts to small numbers is worth its cost. I built two adaptive
units, compared each with a plain one, and kept whichever won.

| Question | Measured answer | Used in the final chip |
|---|---|---|
| Should an ALU pack several small additions into one wide adder? | 11% more LUTs for the same cycle count. Two fetch paths cannot supply more than two operations per cycle. | Two plain ALUs |
| Should multipliers split and join to match operand width? | Over eight test workloads at 75 MHz, four plain 8-bit multipliers did 200 million multiply-adds per second. The best adaptive design did 140, with 6% fewer LUTs. | Four plain multipliers |

Packing does win when many operations arrive at once. In the cycle model with eight input ports,
it cuts a mixed workload from 958 to 676 cycles.

## Architecture

![Block diagram: PC, serial link, instruction memory, fetch, registers, ALUs, load/store unit, data memory and MAC unit](assets/architecture.svg)

- **Eight threads, two fetch paths.** A thread waits for its instruction to finish while others
  use the hardware. No branch prediction or forwarding is needed.
- **RV32I integer instructions.** Arithmetic, branches, jumps, loads and stores. Unsupported
  instructions stop only the thread that issued them.
- **MAC unit in the memory map.** Programs reach four 8-bit multipliers with ordinary loads and
  stores. Each thread has its own four running sums.
- **Display.** The CPU picks the largest score and shows that digit on the board.
- **Serial link.** The PC loads the program and data and reads results in 18-byte checked frames
  at 115,200 baud.

A program reaches the MAC unit and the display through these word addresses:

| Address | Access | Effect |
|---|---|---|
| `0x4000` | write | Hold four signed bytes, `A[0..3]` |
| `0x4004` | write | Take four signed bytes `B[0..3]` and add `A[i] * B[i]` to `SUM[i]` |
| `0x4008` | write | Clear this thread's four sums |
| `0x4010` to `0x401C` | read | `SUM[0]` to `SUM[3]` |
| `0x4020` | write | Show the low four bits as a digit on the seven-segment display |

## Results

All cycle counts below were measured on the Basys 3 at 12.5 MHz and include all eight threads
finishing.

| Program | Software multiply | MAC unit | Fewer cycles |
|---|---:|---:|---:|
| Digit classifier, mean of 100 images | 31,427 | 8,457 | 3.7x |
| Dot products, 512 multiply-adds | 14,218 | 837 | 17x |

The classifier gains less because loading data, not multiplying, now takes most of the time.
Routed timing leaves 43 ns of the 80 ns clock period unused. Faster clocks are untested.

## Try it

**Without a board.** You need Python 3.10 or newer. The window runs the same integer arithmetic
on the PC.

```bash
pip install numpy
python -m benchmarks.draw_digit
```

**Simulate the hardware.** On Linux or WSL with [Verilator](https://verilator.org) 5.040:

```bash
pip install cocotb==2.0.1 numpy
python -m unittest discover -s tests          # reference models and PC tools
make -C sim TARGET=cpu MODE=2 lint sim        # CPU programs, including the classifier
make -C sim TARGET=cpu_lab lint sim           # whole design, driven over its serial port
bash sim/regression.sh                        # every block and size, takes much longer
```

**On a Basys 3.** Vivado 2026.1 builds the image. Load it with the Hardware Manager, then run the
window with your serial port:

```bash
vivado -mode batch -source fpga/cpu_board.tcl -tclargs fpga/build/cpu
pip install pyserial
python -m benchmarks.draw_digit COM6
python -m benchmarks.digits COM6 --images 100
```

## How it was checked

- Each block is compared with an independent Python or C model, using directed edge cases and
  seeded random tests.
- The whole design, serial port included, runs the classifier in simulation.
- GitHub repeats these tests on a clean machine after every push. The badge at the top shows the
  latest result.
- Board runs compare every value with the reference, not only the final digit.
- Synthesis is tested too. Simulation passed while Vivado had built one array as constant zero,
  so the board returned wrong sums. Simulating the synthesized netlist found it, and
  [`fpga/gate_check.tcl`](fpga/gate_check.tcl) now repeats that check for the ALU backend.

Not done: the RISC-V compliance suite, a power measurement, and a netlist simulation of the MAC path.

## Repository

| Folder | Contents |
|---|---|
| [`rtl/`](rtl) | SystemVerilog: `cpu`, `frontend`, `execution`, `memory`, `board` |
| [`tests/`](tests), [`sim/`](sim) | cocotb and Python tests, Verilator makefile |
| [`models/`](models) | Reference models, digit network training and weights |
| [`benchmarks/`](benchmarks) | Programs for the CPU, drawing window, cycle-model workloads |
| [`fpga/`](fpga) | Vivado scripts, constraints, board checks |

New here? Read [`rtl/cpu/nexus_cpu.sv`](rtl/cpu/nexus_cpu.sv), then
[`benchmarks/digits.py`](benchmarks/digits.py), the program it runs.

The full research record, with raw measurements, lab notes and failed experiments, is kept in the
history at [`023ab62`](https://github.com/Pranav-s79/Nexus/tree/023ab62).

## Next steps

1. Give the MAC its own memory port, since loads are now the main limit.
2. Add a register between the CPU and the MAC, then route a faster clock.

## License

[MIT](LICENSE)

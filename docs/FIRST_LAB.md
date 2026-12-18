# NEXUS lab 1 · Follow one result from arithmetic to silicon

You control the tools and the board. Stop after each prediction and compare
it with the evidence. The existing Nexus.xpr belongs to the earlier project.
Use a fresh Vivado session for this lab.

## 1 · Predict the schedule

Start at zero. Issue (4,8), (2,2), (3,1), (1,3), (19,35), (1,1) as unsigned MACs
to contexts 0,1,2,3,4,0. Before simulation, draw four tile columns. Mark the
cycles when each product issues and when its response retires. Which commands
can share a cycle? What changes if you interpret the same values as signed?

Run in Ubuntu WSL at the repository root.

```bash
source ~/.venvs/nexus/bin/activate
bash sim/reference.sh
python -m unittest discover -s tests
export BUILD_ROOT="$HOME/.cache/nexus/mac"
make -C sim TARGET=lab lint
make -C sim TARGET=lab
```

Check your drawing against tests/execution/test_lab.py. The first four
products issue together, the wide product takes cycle two, and the final
update takes cycle three. Drain ends on cycle four. The last result is 33.
Signed positive 8 needs a wide product, so even the first group changes.
Follow the width check in rtl/execution/nexus_mac.sv and the high-nibble
correction in mac_tiles.sv. Explain why 0xff times 2 is either 510 or −2.

## 2 · Compare like with like

`python -m benchmarks.mac fpga/build/my-first-model-run` creates a fresh
directory of 93 C-model records and their input traces. Each run checks all
2,048 responses and 32 final sums. Compare rows with the same workload.
Use MODE 2 for B2, 3 for B3, 4 for B4, 5 for B5, 6 for B3b and 7 for B4d.
For example, `make -C sim TARGET=mac MODE=5` tests autonomous RTL against C.
The full regression is `bash sim/regression.sh`.

| C-model cycles including drain | B2 | B3 | B3b | B4 | B4d | B5 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| All wide | unsupported | 2049 | 513 | 2049 | 2049 | 2049 |
| 50% narrow, random | unsupported | 2049 | 513 | 1579 | 1579 | 1579 |
| All narrow | 513 | 2049 | 513 | 513 | 513 | 513 |

The same four-wide interface feeds all configurations. B3b has four full
multipliers. Can its extra throughput pay for the area? B4 uses an externally
prepared legal prefix, B4d takes width hints, and B5 derives width. All three
choose identical groups here. Their cycle counts cannot tell us the hardware
cost of detection. B5 takes 1,281 cycles for the bursty 50% mix and 2,049 for
a single dependent context. Compare adjacent traces before attributing this
to multiplier speed. The burst and random generators hold the fraction and
destination pattern fixed but can produce different operand values.

## 3 · Read a routed path

Open the Vivado Tcl console in the repository root. The saved checkpoint
opens an existing implementation without launching another build.

```tcl
open_checkpoint fpga/build/mac-auto-01/route.dcp
report_timing_summary
report_timing -from [all_registers] -to [all_registers] -max_paths 5
```

Find the worst setup path in the timing report and select it in the Device
view. Trace the launch register, the logic it controls and the capture
register. Compare routing delay with logic delay. Setup asks whether the
latest data arrives before the next capture deadline. Hold asks whether the
earliest new data arrives too soon after the current edge.

Vivado 2026.1, xc7a35tcpg236-1, standalone MODE 5, 32 contexts, 10 ns,
zero external delays, build sources at 2f6a935. The routed design used
4,432 LUTs, 1,247 registers, zero DSPs and zero BRAMs. Zero routing errors.
WNS −12.092 ns and WHS −0.441 ns both fail. The worst setup path goes from
out_count_reg[0] to acc_reg[4][29]. Its 22.087 ns includes 7.422 ns logic
and 14.665 ns routing. The worst hold path starts at a context input.
Vivado warned about missing OOC port locations and clock source. Boundary
delays and clock skew are provisional. The standalone checkpoint also lacks
board configuration voltage properties. Do not program this checkpoint.

Before proposing another stage, identify which signal carries backpressure
into the datapath. If a pipeline delays a write, what must happen when the
next request reads the same context? Record your hypothesis, one change,
the predicted effect on cycles and slack, and a workload that could refute it.

## 4 · Build and program manually

The offline reference build at bd024290 is in fpga/build/mac-board-01.
It used 7,969 LUTs and 2,672 registers, zero DSP and zero BRAM. Vivado
implemented multiwrite storage in registers. With the 100 MHz divider
and 12.5 MHz core, overall setup/hold slack was +8.161/+0.110 ns.
Core setup slack was +45.243 ns. There were zero routing errors and
zero unconstrained internal endpoints. These are static estimates.
The saved image has SHA-256
`6cd609f9cab5ff581401a75f1d10dfe4a581a0aae6aa41536d85aaaf687eaaa3`.
It predates the CFGBVS and CONFIG_VOLTAGE correction prompted by DRC
warning CFGBVS-1. Use the updated XDC for your own build and verify
that this warning disappears before programming.

Use rtl/board/basys_mac.sv as top with mac_lab.sv, uart_frame.sv,
rtl/execution/nexus_mac.sv and mac_tiles.sv. Select xc7a35tcpg236-1 and
fpga/mac_board.xdc. The same steps are visible in fpga/mac_board.tcl.
Set a distinct BUILD_ID when you create a new image. Synthesize, inspect
the schematic, then run implementation. Check the 10 ns board clock and
80 ns generated clock, unconstrained paths, asynchronous exceptions,
routing, DRC, setup and hold. The divider drives a global buffer. A clock
constraint describes the physical clock, it does not slow down a circuit.

Only after reviewing the reports, generate the bitstream. With the board
connected, you select the matching Artix-7 target in Hardware Manager and
program the volatile FPGA image. Leave flash untouched. Use the
[protocol](TRANSPORT.md) to reset and read the build ID before loading work.
The Python helper only constructs and verifies bytes. It cannot open a port.

```python
from fpga.frames import frame, decode, encode_batch
print(frame(0, 0).hex(" "))
single = {"schema_version": 1, "signedness": "unsigned", "operations": [
    {"tag": 1, "op": "mac", "thread": 0, "acc": 0, "a": 19, "b": 35}
]}
print(encode_batch(single)[0].hex(" "))
print(frame(2, 2).hex(" "))
print(frame(3, 3, bytes([0])).hex(" "))
```

Send one binary frame at a time, checking its response with
`decode(received_bytes, command, sequence)`. Predict two core cycles
and result 665 with wide flag set. Then try the six-command trace.
Save the actual bytes and measured clock before drawing board conclusions.

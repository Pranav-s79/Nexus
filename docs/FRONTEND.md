# Frontend building blocks

[Project guide](project-guide.html#frontend) · [Research branch](https://github.com/Pranav-s79/Nexus/tree/research/frontend-basics)

The standalone RTL at 535cda4 and simulation harness at 48b6305 follow
[specification §3.1](../specs/NEXUS_ARCHITECTURE.md). These blocks have
no MAC dependency. They do not replace the V1 performance control.

## Supported instructions

The [decoder](https://github.com/Pranav-s79/Nexus/blob/535cda4/rtl/frontend/rv32_alu_decode.sv)
uses the existing nexus_ops encodings. The allocation constants in that
package are now a named integer enum with unchanged values, so the decoder
can reuse the opcodes without unused mode parameters.

| Class | Instructions | Second operand |
|---|---|---|
| OP | ADD SUB SLL SLT SLTU XOR SRL SRA OR AND | rs2 |
| OP-IMM | ADDI SLTI SLTIU XORI ORI ANDI | Sign-extended 12-bit immediate, including SLTIU |
| OP-IMM shifts | SLLI SRLI SRAI | Five-bit shift amount after checking the upper bits |

Sources are the RISC-V [integer encoding table](https://github.com/riscv/riscv-opcodes/blob/master/extensions/rv_i)
and [RV32 shift encodings](https://github.com/riscv/riscv-opcodes/blob/master/extensions/rv32_i).
A zero operation field can mean ADD, so always gate issue with supported.
Unsupported instructions return zero fields with supported low. The harness
surfaces them to its driver. No trap or skip policy is implied.

## Interfaces and timing

* [Register bank](https://github.com/Pranav-s79/Nexus/blob/535cda4/rtl/frontend/rv32_register_bank.sv)
  has asynchronous reads and a rising-edge write. Before the edge a
  same-address read sees the old value, after settling it sees the new one.
  x0 ignores writes. Other registers have no guaranteed initial value.
* [Thread picker](https://github.com/Pranav-s79/Nexus/blob/535cda4/rtl/frontend/thread_picker.sv)
  is combinational over the live eligible mask. An empty mask gives valid
  low. A synchronous reset restores priority zero. Otherwise valid and
  accept advance priority past the winner. With changing eligibility this
  is not a holding buffer. A consumer requiring a stable stalled payload
  needs a separate register or stable inputs.
* [Simulation path](https://github.com/Pranav-s79/Nexus/blob/48b6305/tests/frontend/frontend_path.sv)
  uses four contexts, one input and output, two entries per queue and
  destination register as tag. Each context has its own bank. A test-only
  busy mask prevents read on the retiring edge. No forwarding is assumed.
  Reset cancels pending writes and leaves prior committed data intact.
  The test driver supplies words, so this does not implement instruction
  memory, PC updates, branch redirects, loads, stores or exceptions.

## Checks on research/frontend-basics

From the repository root under WSL with Verilator 5.040 and cocotb 2.0.1

~~~bash
source ~/.venvs/nexus/bin/activate
for t in rv32_alu_decode rv32_register_bank frontend_path alu; do
    make -C sim TARGET="$t" lint && make -C sim TARGET="$t"
done
for c in 1 3 4 8; do
    make -C sim TARGET=thread_picker CONTEXTS="$c" lint && make -C sim TARGET=thread_picker CONTEXTS="$c"
done
for m in 0 1 2 3; do
    make -C sim TARGET=backend MODE="$m" lint && make -C sim TARGET=backend MODE="$m"
done
~~~

25 tests passed across 12 configurations. The decoder checked 10,368 words,
including every funct3/funct7 combination in OP and OP-IMM. The bank swept
all address pairs. The picker checked every eligibility mask from each
priority and randomized acceptance and resets. Four programs each retired
547 instructions checked against Python integer semantics. A separate
stalled-write reset test passed. Earlier lint flagged an unnamed generate
and unused package constants, both resolved. An initial shell conversion
stripped letters from the runner, corrected before the regression.

## Synthesis checks

Vivado 2026.1, four threads, synth_design -mode out_of_context on
xc7a35tcpg236-1, one top at a time, default parameters. The separate ALU
check compared WIDTH=8 at 6db9345 and 21f08e8. Both used 18 LUTs and
three CARRY4s. Retain the original. No timing comparison for these cuts.

| Top | LUTs | FFs |
|---|---:|---:|
| rv32_alu_decode | 41 | 0 |
| rv32_register_bank | 113 including 48 memory LUTs | 0 |
| thread_picker | 8 | 2 |

Do not sum standalone counts to predict integrated area. No new FPGA image
was produced. Physical board results in the guide apply only to the MAC lab.

SHA-256 under fpga/build/alu-check-6db9345 in the original checkout and
fpga/build/frontend-535cda4 in the frontend worktree

    8F497907E4FE52ABB2B948DE60BBD37B1F2F71FF17D56C41E17D372EDA3CA4A3  base.rpt
    1B939898B9E86EECC23BD827FECD91CE5C5F5F8468A586AD89B4FF8199FD79C7  candidate.rpt
    6F587BBA2F8A83355B87FF14944B05B8B8E6C81A93BC4E2B01A40C1542AF38A3  rv32_alu_decode.rpt
    481EBCE8BA1FF8E677F4D1645849500636ED1A1EABB1351D4FA6BCCD06154619  rv32_register_bank.rpt
    8BADEBC325246482047262D01DEFE9B58EE03F7A00C5F17BB6B025661A6BABA2  thread_picker.rpt
    4F9BECB3A91936247B6B3163750CDECB9F6A93C213EFCBDB86022179B73530EE  nexus-final.log
    B9A167A8A021D66C164BFE1E4B702750D1416EFB848323280913425413B215EB  nexus-path-final.log

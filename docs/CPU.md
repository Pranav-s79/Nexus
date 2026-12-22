# First CPU on Basys 3

Owner selected eight threads in two groups of four, two fetch paths, one outstanding instruction per thread, no speculation, 16 KiB shared data and a separate MAC lab. First experimental implementation uses 4 KiB instruction space. Preserve V1 backend, use two input and output ports, parameter MODE=0 and QUEUE_DEPTH=2 on CPU (both queue depths). Each path has a round-robin picker, synchronous fetch and a held instruction until accepted. Reserve the thread until completion. Each thread has its own register bank. No reset contents except x0. Arbitrate a single LSU fairly. Software initializes memory and registers before reading them. Disjoint instruction and data byte addresses each start at zero. Little endian. Reject range and natural alignment errors before any write. Control transfers do not speculate.

First program contract covers OP, OP-IMM, LUI, AUIPC, branches, JAL/JALR, loads/stores, EBREAK. Other words fault. EBREAK stops one thread. A fault stops just that thread with fault bit set. Neither event retires. Check 4-byte instruction alignment and range, including taken targets before link writes. Count successful instructions, including branches and stores. On reset cancel all work, clear status, leave storage contents unspecified. Allow repeated runs while idle. On start replace PCs with start_pcs and active bits with mask, clear fault and counters. Count cycles after start until all selected threads stop. No selected threads means idle. Halted host access uses a word index. Enabled host writes replace a whole word. Host data reads return synchronously after the enabled edge. Commands while running cannot modify the processor.

## Ports

rtl/cpu/nexus_cpu.sv module nexus_cpu parameters int MODE=0, QUEUE_DEPTH=2.
Inputs clk, reset, start, start_mask[7:0], packed start_pcs[7:0][31:0], host_en, host_imem, host_write, host_addr[11:0] (word index, checked by caller for IMEM), host_wdata[31:0].
Outputs host_rdata[31:0] (data RAM only), running, active[7:0], fault[7:0], cycles[63:0], retired[63:0].
rtl/board/cpu_lab.sv module cpu_lab parameters int DIV=109, MODE=2 (two plain ALUs, owner decision 21 December 2026), inputs clk, reset, rx, output tx. Reuse uart_frame. Synchronous core reset.

## CPU lab protocol

Use existing 18-byte envelope in TRANSPORT.md, one command at a time. Echo command and sequence, zero unused reply bytes, reject with FF and echoed sequence for unknown or illegal commands or nonzero unused request bytes. Little endian payloads. Reset and status always allowed, everything else only while idle. Button reset clears configured start PCs. 0x10 reset core and configured PCs, 0x11 write instruction, 0x12 write data, 0x13 read data, 0x14 set PC, 0x15 run, 0x16 status, 0x17 retired.
For writes payload bytes 0..3 = byte address and 4..7 = value, for read bytes 0..3 = byte address, reply low word = data. Require aligned in-range addresses. For PC byte 0 = thread 0..7, bytes 1..4 = aligned instruction byte address in range. Run byte 0 = thread mask. Status byte 0 = running, 1 = active, 2 = fault, 3..10 = cycles. Retired bytes 0..7 = retired count. Reset other than button must preserve ability to send a reply. No other response fields.

## MAC window

The owner approved a memory-mapped Direct8 MAC on 21 December 2026. rtl/cpu/mac_bridge.sv connects it to the shared LSU. Word accesses only; anything else in 0x4000-0x401F, and every address above it, faults the thread. The host cannot reach the window.

| Address | Access | Effect |
|---|---|---|
| 0x4000 | write | DOT_A: hold four signed bytes for this thread |
| 0x4004 | write | DOT_B: ACC[i] += A[i] * B[i], i = 0..3 |
| 0x4008 | write | CLEAR: zero this thread's four accumulators |
| 0x4010 + 4i | read | ACC[i], modulo 2^32 |

Each thread owns MAC contexts 4t to 4t+3. Reset and start zero every accumulator and DOT_A. A MAC store takes effect on its LSU grant edge. A read returns one edge later, like data RAM. Both count as retired instructions.

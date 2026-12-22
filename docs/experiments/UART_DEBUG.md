# UART investigation, 19 December 2026

**Resolved on hardware.** Reprogramming the existing bitstream restored COM6.
See the recovery procedure and measurements below.

## Initial symptom and evidence

`python -m fpga.test_board` wrote a RESET frame and read zero response bytes.
The board was reported programmed, with post-route setup, hold and DRC checks
passing at a 12.5 MHz core clock. A two-second raw probe of COM6 wrote all
18 bytes of `a5 01 0c 00 00 00 00 00 00 00 00 00 00 00 00 00 00 a8`
and received zero bytes. A five-second probe wrote 99 such frames and received
zero bytes. The user saw neither UART activity LED flash.

Digilent's Basys 3 constraints map W5 to the board clock, U18 to the center
button, B18 to FPGA UART receive, and A18 to FPGA UART transmit. The project
XDC and top-level ports match. The board manual says the J4 USB-UART bridge
drives B18 and reads A18. The generated core clock has an 80 ns period.
See the [official master XDC](https://github.com/Digilent/digilent-xdc/blob/master/Basys-3-Master.xdc)
and [Basys 3 reference manual, section 5](https://digilent.com/reference/_media/basys3%3Abasys3_rm.pdf#page=7).
`100 MHz / 8 / 109 = 114,679 baud`, approximately 0.45% below 115,200.
The host uses pyserial's 115200 8N1 defaults, and its RESET frame matches
the simulated packet. The RTL reset is active high. Releasing the center
button lets its three-stage synchronizer deassert reset.

Windows initially showed COM3 as USB VID:PID 291A:8355, a USB-C adapter
billboard device, and COM6 as an FTDI 0403:6010 channel B. Unplugging only
the board's J4 micro-USB cable made COM6 disappear while COM3 remained. This
confirms that COM6 was the board's serial port. After J4 was reconnected,
Windows still showed only COM3 at the last check, despite power and DONE LEDs
being lit. Testing paused until the FTDI device enumerated again.
The DONE LED after a power interruption does not establish which bitstream
is loaded. Reprogram `Nexus.runs/impl_1/basys_mac.bit` through Vivado before
repeating the experiment.

The original UART simulation used eight clocks per bit. Extending it to the
board's 109 clocks per bit exposed a testbench receive race. The testbench
waited until the host stop bit ended, although the FPGA began replying shortly
after sampling its midpoint. The test now begins listening during the last
half of that stop bit. The 109-cycle test passes, including RESET, a corrupt
frame, LOAD, RUN, GET and preserved accumulation. This correction changes
simulation only. It does not explain the missing physical response.

## Recovery and likely cause

COM6 returned. Its FTDI serial number and the Vivado Digilent target shared
the same base serial, with B for serial and A for JTAG. The original Python
test still timed out. Vivado reported DONE and end of startup high before
reprogramming, but USERCODE was FFFFFFFF and USR_ACCESS was 00000000.
Neither identified a unique image. The mode pins read M[2:0] = 001,
consistent with SPI boot.

After the earlier USB disconnect, the board likely booted a different image
from flash. JTAG loads volatile configuration memory. DONE indicates that
configuration completed, while a valid RESET reply tests the running lab.
The previous image was never uniquely identified. Reprogramming also
reinitializes logic, so a stuck state cannot be excluded. See the
[Digilent manual, sections 2 and 5](https://digilent.com/reference/_media/basys3:basys3_rm.pdf).

I programmed the existing project bitstream through JTAG. Vivado 2026.1
reported startup HIGH and DONE=1. The unchanged host immediately passed
19 x 35. No flash write, resynthesis, ILA insertion, RTL or XDC edit was
needed. The bitstream SHA-256 was
`F2F88324755A4BD99281C9068F331714D752F76D85BCE2A9137F1DF7570484F0`.
Build ID 1 is a default and cannot distinguish all revisions.

## Repeat the diagnosis

From the Windows repository root run `python -m serial.tools.list_ports -v`
and `python -m fpga.test_board`. If RESET times out after power loss,
use a fresh Vivado Tcl session from that directory with this board attached.
Close any other session holding the target first.

```tcl
open_hw_manager
connect_hw_server
open_hw_target
set d [get_hw_devices xc7a35t*]
if {[llength $d] != 1 || [llength [get_hw_targets]] != 1} {error "Unexpected target"}
refresh_hw_device $d
report_property $d
set_property PROGRAM.FILE [file normalize Nexus.runs/impl_1/basys_mac.bit] $d
program_hw_devices $d
refresh_hw_device $d
puts [get_property REGISTER.CONFIG_STATUS.BIT14_DONE_PIN $d]
close_hw_target
```

Run `python -m fpga.test_board` again. The measured RESET reply was
`a5 01 0c 00 00 01 00 00 00 00 00 00 00 00 00 00 00 a9`.
The first payload word is little-endian 1. The final XOR changed from A8
to A9. The expanded host checks short transfers, frame integrity, counts,
tags, contexts, flags and results. Restart from RESET on timeout to avoid
applying an accumulation twice.

## Physical results on COM6

All operands were unsigned. RUN counts core edges including drain and
excludes serial time. Each row matched its independent arithmetic expectation.

| Test | Measured results | Completed | Cycles | Wide |
| --- | --- | ---: | ---: | --- |
| Single 19 x 35 | 665 | 1 | 2 | Yes |
| INT4 in contexts 0-3 after RESET, 15 x 15, 8 x 7, 3 x 5, 0 x 12 | 225, 56, 15, 0 | 4 | 2 | No |
| NEXT then 2 x 3 in context 0 | 225 + 6 = 231 | 1 | 2 | No |
| RESET then INT8 255 x 255 | 65025 | 1 | 2 | Yes |

Four completions in the same two cycles as one operation demonstrate
parallel issue. NEXT preserved context 0, while RESET cleared it. All error
flags were clear. A separate COM6 loop saw no reply within 250 ms for a
RESET with its checksum low bit flipped, then verified 256/256 RESET echoes
with sequence bytes from Python Random(109). Ten consecutive calls to
`fpga.test_board.verify` passed on the same open port.

## Timing and isolation

The placed I/O report matched all four XDC assignments. The existing routed
timing summary reports an 80 ns core period with core setup slack +45.091 ns
and hold slack +0.101 ns. These are static timing results. Divider bit 2
feeds a BUFG. The button pipeline starts asserted and releases after three
core edges with btnC low. RX passes through two synchronizer stages before
start validation, data sampling and stop checking.

The revised cocotb test drives and samples host bits every 8,680,556 ps
at DIV=109 while the FPGA uses 109 x 80 ns = 8,720 ns. Relative phase
therefore moves between bytes. Lint and serial replay passed at both
settings with Verilator 5.040 and cocotb 2.0.1. Run in WSL from the repo.

```bash
source ~/.venvs/nexus/bin/activate
cd sim
make TARGET=lab DIV=109 BUILD_ROOT=/tmp/nexus_uart_dec19 lint sim
make TARGET=lab DIV=8 BUILD_ROOT=/tmp/nexus_uart_dec19 lint sim
```

If a known reload ever fails, trigger an ILA on synchronized RX falling
and follow reset, RX byte index, valid, send and TX. Missing RX activity
points upstream. Bytes without valid suggest framing, gaps or checksum.
A complete TX waveform shifts attention to the bridge and host.

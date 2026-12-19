# UART investigation, 19 December 2026

## Symptom and evidence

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
being lit. Serial testing is blocked until the FTDI device enumerates again.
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

## Next physical checks

1. Confirm Windows again lists the FTDI channel B as a COM port after J4 is
   seated. If absent, inspect the hub, cable and Device Manager before
   investigating FPGA logic.
2. Reprogram the intended bitstream through Vivado and verify DONE. Keep the
   J4 cable connected for the rest of the test.
3. Send repeated RESET frames to the confirmed board COM port while observing
   LD17 and LD18. Look for host-to-board activity first, then a reply.
4. If host-to-board activity appears without a response, use a logic analyzer
   or ILA to observe B18, synchronized RX, frame-valid, send and A18 in order.
   Check the 18-byte frame and its checksum before changing RTL.
5. Capture the raw response bytes and decode the build ID before testing MAC
   commands. A zero-byte read is a transport failure and proves no MAC result.

**Current root-cause status.** The physical failure is localized to the
USB-to-FPGA receive/reply path. Its exact cause is unresolved. COM6 ownership,
pin mapping, baud calculation, protocol bytes and RTL simulation have been
checked. No physical UART or MAC result has been verified.

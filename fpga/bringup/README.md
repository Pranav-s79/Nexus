# Basys 3 Bring-up — Windows + Vivado

This is a simple **16-switch -> 16-LED** Verilog project with a self-checking testbench and a Tcl script to create a Vivado project automatically.

## Install

1. Install **Vivado 2025.2 Standard**, including **7 Series / Artix-7** device support and **Digilent cable drivers**. AMD download: https://www.amd.com/en/support/downloads/adaptive-socs-and-fpgas/development-tools/2025-2.html
2. Unzip this project to a normal, short folder such as `C:\fpga\basys3-bringup` (avoid OneDrive-synced paths for Vivado builds).
3. Start Vivado 2025.2, and from the welcome screen choose **Tools > Run Tcl Script**. Select `scripts\create_project.tcl`. This creates/opens `vivado\basys3_bringup.xpr` using the precise device `xc7a35tcpg236-1`, so no board-files download is required.

## Simulation (before programming)

1. In Flow Navigator, click **Run Simulation > Run Behavioral Simulation**.
2. Look for `PASS: 37 switch patterns matched all 16 LEDs` in the Vivado simulation Tcl console/transcript. No hardware is required for this step.

## Connect the Basys 3

1. Turn board power OFF. Connect a **data-capable USB-A to Micro-USB** cable from the laptop to the Basys 3 **J4 / PROG** port (NOT the larger USB host port).
2. Check the **JP2 power-source jumper is set to USB** (not external), and turn the board ON. Power indicator should illuminate. The board can have its original demo loaded; that's fine.
3. The programming-mode jumper can remain at its existing setting for JTAG programming via Vivado's Hardware Manager.

## Program hardware

1. In Flow Navigator, click **Generate Bitstream**. Approve running synthesis/implementation if prompted.
2. After success, click **Open Hardware Manager > Open Target > Auto Connect**.
3. Select the discovered `xc7a35t` device, right-click **Program Device**, and point to the generated `.bit` file (usually preselected by Vivado).
4. Flip SW0–SW15: the corresponding LED0–LED15 should track each switch.
5. `DONE` means a bitstream loaded, but to verify this design also check the 16 switches/LEDs respond together.

## What each file does

- `rtl/top.v`: synthesizable hardware description.
- `constraints/basys3.xdc`: maps Verilog `sw` and `led` ports to real Artix-7 package pins.
- `sim/tb_top.v`: behavioral simulation testbench.
- `scripts/create_project.tcl`: reproducible Vivado project generator, explicitly sets the device part.

## Important

Loading a `.bit` through JTAG is temporary. Power cycling usually reloads the original configuration from nonvolatile QSPI flash. We can program flash later once the hardware flow works.

The next stage is to add an actual clocked pipeline, Verilator + cocotb checks, and FPGA debug metrics (utilization/timing/ILA/UART), but this starter stays deliberately small.

## Sources

- Basys 3: https://digilent.com/reference/programmable-logic/basys-3/reference-manual
- Pin constraints: https://github.com/Digilent/digilent-xdc/blob/master/Basys-3-Master.xdc

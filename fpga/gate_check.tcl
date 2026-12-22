# Synthesize nexus_backend, then run 6,000 random operations on the netlist.
# Source simulation cannot see a synthesis mismatch; this does.
#   vivado -mode batch -source fpga/gate_check.tcl -tclargs <new output directory>
if {$argc != 1 || [file exists [lindex $argv 0]]} { error "Supply a new output directory" }
set out [file normalize [lindex $argv 0]]
file mkdir $out
set root [file normalize [file join [file dirname [info script]] ..]]
foreach f {nexus_ops alu_slice partitionable_lane nexus_allocator nexus_backend} {
    read_verilog -sv [file join $root rtl execution $f.sv]
}
# Depth two and the 18-bit tag match the CPU's backend.
synth_design -top nexus_backend -part xc7a35tcpg236-1 -mode out_of_context \
    -generic ISSUE_DEPTH=2 -generic RESULT_DEPTH=2 -generic TAG_WIDTH=18
write_verilog -mode funcsim $out/netlist.v
cd $out
set ext [expr {$tcl_platform(platform) eq "windows" ? ".bat" : ""}]
set bin [file join $::env(XILINX_VIVADO) bin]
exec [file join $bin xvlog$ext] -sv [file join $root tests execution gate_backend.sv] netlist.v \
    [file join $::env(XILINX_VIVADO) data verilog src glbl.v]
exec [file join $bin xelab$ext] -L unisims_ver tb glbl -s gate
set log [exec [file join $bin xsim$ext] gate -R]
puts $log
if {![regexp {ok +random: 6000 results, 0 wrong} $log]} { error "Gate check failed" }

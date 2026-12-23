if {$argc != 1 || [file exists [lindex $argv 0]]} {
    error "Supply a new directory for the CPU implementation"
}
set dir [file normalize [lindex $argv 0]]
file mkdir $dir
set root [file normalize [file join [file dirname [info script]] ..]]
set_param general.maxThreads 4
foreach src {
    execution/nexus_ops execution/alu_slice execution/partitionable_lane
    execution/nexus_allocator execution/nexus_backend frontend/thread_picker
    frontend/rv32_alu_decode frontend/rv32_register_bank memory/nexus_imem
    memory/nexus_dmem execution/mac_tiles execution/nexus_mac cpu/mac_bridge
    cpu/nexus_cpu board/uart_frame board/cpu_lab board/basys_cpu
} {
    read_verilog -sv [file join $root rtl $src.sv]
}
# Both labs use the same pins, divider and external synchronizers.
read_xdc [file join $root fpga mac_board.xdc]
read_xdc [file join $root fpga display.xdc]
synth_design -top basys_cpu -part xc7a35tcpg236-1
report_utilization -file $dir/synth.rpt
opt_design
place_design
route_design
write_checkpoint $dir/route.dcp
report_utilization -file $dir/utilization.rpt
report_utilization -hierarchical -file $dir/hierarchy.rpt
report_timing_summary -report_unconstrained -file $dir/timing.rpt
report_clocks -file $dir/clocks.rpt
report_route_status -file $dir/route.rpt
report_drc -file $dir/drc.rpt
report_power -file $dir/power.rpt
foreach delay {min max} {
    set path [get_timing_paths -delay_type $delay -max_paths 1]
    if {![llength $path] || [get_property SLACK $path] < 0} {error "Check $delay timing"}
}
set core [get_clocks core]
if {[llength $core] != 1 || [get_property PERIOD $core] != 80.0} {
    error "Expected the 12.5 MHz divided core clock"
}
write_bitstream $dir/cpu.bit

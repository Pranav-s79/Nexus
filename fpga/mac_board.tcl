lassign $argv dir id
if {![regexp {^[0-9a-f]{8}$} $id] || [file exists $dir]} {
    error "Supply a new directory and eight lowercase hex digits of the build revision"
}
file mkdir $dir
set root [file normalize [file join [file dirname [info script]] ..]]
foreach src {execution/mac_tiles execution/nexus_mac board/uart_frame board/mac_lab board/basys_mac} {
    read_verilog -sv [file join $root rtl $src.sv]
}
read_xdc [file join $root fpga mac_board.xdc]
synth_design -top basys_mac -part xc7a35tcpg236-1 -generic BUILD_ID=32'h$id
opt_design
place_design
route_design
write_checkpoint $dir/route.dcp
report_utilization -file $dir/utilization.rpt
report_timing_summary -report_unconstrained -file $dir/timing.rpt
report_clocks -file $dir/clocks.rpt
report_route_status -file $dir/route.rpt
report_drc -file $dir/drc.rpt
foreach delay {min max} {
    set path [get_timing_paths -delay_type $delay -max_paths 1]
    if {![llength $path] || [get_property SLACK $path] < 0} {error "Check $delay timing"}
}
if {[llength [get_clocks core]] != 1} {error "Missing core clock"}
write_bitstream $dir/mac.bit

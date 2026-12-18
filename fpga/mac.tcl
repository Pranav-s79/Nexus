lassign $argv dir mode
if {$mode ni {2 3 4 5 6 7} || [file exists $dir]} {
    error "Supply a new output directory and a MAC mode from 2 through 7"
}
file mkdir $dir
set root [file normalize [file join [file dirname [info script]] ..]]
foreach src {mac_tiles nexus_mac} {
    read_verilog -sv [file join $root rtl execution $src.sv]
}
read_xdc [file join $root fpga backend_clock.xdc]
synth_design -top nexus_mac -mode out_of_context -part xc7a35tcpg236-1 -generic MODE=$mode
report_utilization -file $dir/synth.rpt
opt_design
place_design
route_design
report_utilization -file $dir/utilization.rpt
report_timing_summary -report_unconstrained -file $dir/timing.rpt
report_timing -max_paths 5 -file $dir/paths.rpt
report_route_status -file $dir/route.rpt
report_drc -file $dir/drc.rpt
write_checkpoint $dir/route.dcp

# Compare standalone memory inference and timing at the board oscillator period.
if {$argc != 1} { error "Usage: memory.tcl NEW_OUTPUT_DIRECTORY" }
set root [file normalize [file join [file dirname [info script]] ..]]
set output [file normalize [lindex $argv 0]]
if {[file exists $output]} { error "Choose a new output directory" }
file mkdir $output
set_param general.maxThreads 4
foreach {top depth} {nexus_imem 1024 nexus_imem 4096 nexus_dmem 4096} {
    set dir [file join $output ${top}_$depth]
    file mkdir $dir
    create_project -in_memory -part xc7a35tcpg236-1
    read_verilog -sv [file join $root rtl memory $top.sv]
    read_xdc [file join $root fpga backend_clock.xdc]
    synth_design -top $top -mode out_of_context -generic WORDS=$depth
    opt_design
    place_design
    route_design
    report_utilization -file [file join $dir utilization.rpt]
    report_timing_summary -report_unconstrained -file [file join $dir timing.rpt]
    report_route_status -file [file join $dir route.rpt]
    report_drc -file [file join $dir drc.rpt]
    write_checkpoint [file join $dir route.dcp]
    close_project
}

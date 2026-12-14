if {$argc < 3 || ($argc > 4 && ($argc - 4) % 2 != 0)} {
    error "Usage: implement_backend.tcl OUTPUT_DIR MODE FIXED_SLICES ?synth|route? ?PARAMETER VALUE ...?"
}
lassign $argv output_dir mode fixed_slices phase
if {$phase eq ""} { set phase route }
if {$mode ni {0 1 2 3} || $fixed_slices ni {1 2 3 4} || $phase ni {synth route}} {
    error "MODE must be 0–3, FIXED_SLICES must be 1–4, and phase must be synth or route"
}
set root [file normalize [file join [file dirname [info script]] ..]]
set part xc7a35tcpg236-1
set generic_args [list -generic MODE=$mode -generic FIXED_SLICES=$fixed_slices]
set overrides [lrange $argv 4 end]
set parameter_names [list]
foreach {parameter value} $overrides {
    if {$parameter ni {LANES SLICE_WIDTH THREADS TAG_WIDTH ISSUE_DEPTH RESULT_DEPTH INPUT_PORTS OUTPUT_PORTS} ||
        ![regexp {^[1-9][0-9]*$} $value]} {
        error "Invalid backend parameter override: $parameter $value"
    }
    if {$parameter in $parameter_names} { error "Duplicate backend parameter: $parameter" }
    lappend parameter_names $parameter
    lappend generic_args -generic $parameter=$value
}
file mkdir $output_dir
set_param general.maxThreads 4

foreach source {nexus_ops alu_slice partitionable_lane nexus_allocator nexus_backend} {
    read_verilog -sv [file join $root rtl execution $source.sv]
}
read_xdc [file join $root fpga backend_clock.xdc]
synth_design -mode out_of_context -top nexus_backend -part $part {*}$generic_args
report_utilization -file [file join $output_dir utilization_synth.rpt]
report_timing_summary -file [file join $output_dir timing_synth.rpt]
write_checkpoint -force [file join $output_dir synth.dcp]

if {$phase eq "route"} {
    opt_design
    place_design
    route_design
    report_utilization -file [file join $output_dir utilization_route.rpt]
    report_timing_summary -report_unconstrained -file [file join $output_dir timing_route.rpt]
    report_timing -from [all_registers] -to [all_registers] -max_paths 10 \
        -file [file join $output_dir paths_route.rpt]
    report_route_status -file [file join $output_dir route_status.rpt]
    report_drc -file [file join $output_dir drc_route.rpt]
    write_checkpoint -force [file join $output_dir route.dcp]
}

set summary [open [file join $output_dir summary.txt] w]
puts $summary "vivado=[version -short]"
puts $summary "part=$part mode=$mode fixed_slices=$fixed_slices phase=$phase"
puts $summary "overrides=$overrides"
puts $summary "carry4=[llength [get_cells -hier -quiet -filter {REF_NAME == CARRY4}]]"
set path [get_timing_paths -delay_type max -max_paths 1]
if {[llength $path] != 1} {
    close $summary
    error "No maximum-delay path is constrained"
}
puts $summary "worst_setup_slack_ns=[get_property SLACK $path]"
puts $summary "startpoint=[get_property STARTPOINT_PIN $path]"
puts $summary "endpoint=[get_property ENDPOINT_PIN $path]"
close $summary

# Compare only registered endpoints. Preserve the original all-path reports.
if {![llength $argv]} {error "Supply one or more MAC run directories"}
foreach dir $argv {
    set checkpoint [file join $dir route.dcp]
    set output [file join $dir registered_paths.rpt]
    if {![file exists $checkpoint] || [file exists $output]} {
        error "Expected a routed checkpoint and a new report path in $dir"
    }
    open_checkpoint $checkpoint
    if {![llength [get_ports -quiet accepted*]] || ![llength [get_ports -quiet out_count*]]} {
        error "Missing MAC issue or completion ports in $dir"
    }
    set regs [all_registers]
    if {![llength $regs]} {error "No registers in $dir"}
    report_timing -from $regs -to $regs -delay_type max -max_paths 5 -file $output
    close_project
}

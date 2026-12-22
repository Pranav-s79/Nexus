# Launch this file in Vivado GUI using Tools > Run Tcl Script.
# You do NOT need to install Digilent board files: the exact FPGA part is selected.
set root [file normalize [file join [file dirname [info script]] ..]]
set proj_dir [file join $root vivado]
create_project basys3_bringup $proj_dir -part xc7a35tcpg236-1 -force
set_property target_language Verilog [current_project]
add_files -norecurse [file join $root rtl top.v]
set_property top top [get_filesets sources_1]
add_files -fileset constrs_1 -norecurse [file join $root constraints basys3.xdc]
add_files -fileset sim_1 -norecurse [file join $root sim tb_top.v]
set_property top tb_top [get_filesets sim_1]
update_compile_order -fileset sources_1
update_compile_order -fileset sim_1
puts "CREATED: $proj_dir/basys3_bringup.xpr"
puts "NEXT: Run Simulation, then Generate Bitstream, then Open Hardware Manager."

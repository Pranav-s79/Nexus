create_clock -name nexus_clk -period 10.000 [get_ports clk]
set_input_delay -clock nexus_clk 0.000 [get_ports -filter {DIRECTION == IN && NAME != clk}]
set_output_delay -clock nexus_clk 0.000 [all_outputs]

# https://github.com/Digilent/digilent-xdc/blob/master/Basys-3-Master.xdc
set_property CONFIG_VOLTAGE 3.3 [current_design]
set_property CFGBVS VCCO [current_design]
set_property PACKAGE_PIN W5 [get_ports clk]
set_property PACKAGE_PIN U18 [get_ports btnC]
set_property PACKAGE_PIN B18 [get_ports RsRx]
set_property PACKAGE_PIN A18 [get_ports RsTx]
set_property IOSTANDARD LVCMOS33 [get_ports {clk btnC RsRx RsTx}]
create_clock -period 10 -name board [get_ports clk]
create_generated_clock -name core -source [get_ports clk] -divide_by 8 [get_pins buffer_clock/O]
# Asynchronous external signals terminate in synchronizers. TX is registered.
set_false_path -from [get_ports {btnC RsRx}]
set_false_path -to [get_ports RsTx]

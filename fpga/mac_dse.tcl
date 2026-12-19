# Independent arithmetic cuts. Each top has the same input and output widths per port.
set root [lindex $argv 0]
if {[llength $argv] != 1 || [file exists $root]} {error "Expected a fresh output directory"}
foreach name {lut4 dsp4 reg4 pipe4 pipe2 pipe1 hybrid4} {
    set dir [file join $root $name]
    file mkdir $dir
    set n [string index $name end]
    set wide [expr {$name eq "hybrid4" ? 1 : $n}]
    set depth [expr {[string match pipe* $name] ? 2 : ($name eq "reg4" ? 1 : 0)}]
    set tech [expr {$name eq "lut4" ? "no" : "yes"}]
    set fd [open $dir/$name.sv w]
    puts $fd [string map [list TOP $name LANES $n WIDE $wide TECH $tech DEPTH $depth] {
module TOP(input logic clk, input logic [LANES-1:0][7:0] a,b,
           input logic [LANES-1:0] signs, output logic [LANES-1:0][31:0] products);
    for (genvar i=0; i<LANES; i++) begin : lane
        localparam int W = i < WIDE ? 8 : 4;
        logic signed [W:0] x,y;
        wire signed [W:0] ax = {signs[i] && a[i][W-1], a[i][W-1:0]};
        wire signed [W:0] by = {signs[i] && b[i][W-1], b[i][W-1:0]};
        if (DEPTH == 2) begin : capture
            always_ff @(posedge clk) begin
                x <= ax;
                y <= by;
            end
        end else begin : direct
            assign x = ax;
            assign y = by;
        end
        (* use_dsp = "TECH" *) wire signed [31:0] product = 32'(x*y);
        if (DEPTH > 0) begin : registered
            always_ff @(posedge clk) products[i] <= product;
        end else begin : bypass
            assign products[i] = product;
        end
    end
endmodule
}]
    close $fd
    read_verilog -sv $dir/$name.sv
    synth_design -mode out_of_context -part xc7a35tcpg236-1 -top $name
    report_utilization -file $dir/synth.rpt
    close_project
}

`timescale 1ns / 1ps
// Basys 3 bring-up: each physical switch controls the matching LED.
// Pure combinational logic: no FPGA clock is required for this test.
module top (
    input  wire [15:0] sw,
    output wire [15:0] led
);
    assign led = sw;
endmodule

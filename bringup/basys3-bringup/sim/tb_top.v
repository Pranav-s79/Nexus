`timescale 1ns / 1ps
module tb_top;
    reg  [15:0] sw;
    wire [15:0] led;
    integer i;

    top dut (.sw(sw), .led(led));

    task check;
        input [15:0] pattern;
        begin
            sw = pattern;
            #10;
            if (led !== pattern) begin
                $display("FAIL: sw=%h led=%h", pattern, led);
                $fatal(1, "Switch-to-LED mismatch");
            end
        end
    endtask

    initial begin
        check(16'h0000);
        check(16'h0001);
        check(16'h8000);
        check(16'hA5A5);
        check(16'hFFFF);
        for (i = 0; i < 32; i = i + 1)
            check($random);
        $display("PASS: 37 switch patterns matched all 16 LEDs");
        $finish;
    end
endmodule

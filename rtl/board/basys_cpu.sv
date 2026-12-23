module basys_cpu (
    input logic clk, btnC, RsRx,
    output logic RsTx, dp,
    output logic [6:0] seg,
    output logic [3:0] an
);
    // The board constraint names buffer_clock/O as the divide-by-eight clock.
    logic [2:0] divider;
    initial divider = 0;
    always @(posedge clk) divider <= divider + 1;
    logic core;
    BUFG buffer_clock(.I(divider[2]), .O(core));

    (* ASYNC_REG = "TRUE" *) logic [2:0] buttons;
    initial buttons = '1;
    always @(posedge core) buttons <= {buttons[1:0], btnC};
    cpu_lab lab(.clk(core), .reset(buttons[2]), .rx(RsRx), .tx(RsTx), .seg, .an);
    assign dp = 1;      // active low: decimal point off
endmodule

module basys_mac #(parameter logic [31:0] BUILD_ID = 1) (
    input logic clk, btnC, RsRx,
    output logic RsTx
);
    logic [2:0] divider;
    initial divider = 0;
    always @(posedge clk) divider <= divider + 1;
    logic core;
    BUFG buffer_clock(.I(divider[2]), .O(core));
    (* ASYNC_REG = "TRUE" *) logic [2:0] buttons;
    initial buttons = '1;
    always @(posedge core) buttons <= {buttons[1:0],btnC};
    mac_lab #(.BUILD_ID(BUILD_ID)) lab(.clk(core), .reset(buttons[2]), .rx(RsRx), .tx(RsTx));
endmodule

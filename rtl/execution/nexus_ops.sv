package nexus_ops;
    localparam logic [3:0] ADD  = 4'd0;
    localparam logic [3:0] SUB  = 4'd1;
    localparam logic [3:0] AND_ = 4'd2;
    localparam logic [3:0] OR_  = 4'd3;
    localparam logic [3:0] XOR_ = 4'd4;
    localparam logic [3:0] SLT  = 4'd5;
    localparam logic [3:0] SLTU = 4'd6;
    localparam logic [3:0] SLL  = 4'd7;
    localparam logic [3:0] SRL  = 4'd8;
    localparam logic [3:0] SRA  = 4'd9;

    localparam int DYNAMIC = 0;
    localparam int FIRST_FIT = 1;
    localparam int SCALAR = 2;
    localparam int FIXED = 3;
endpackage

module alu_slice #(
    parameter int WIDTH = 8
)(
    input  logic [WIDTH-1:0] a,
    input  logic [WIDTH-1:0] b,
    input  logic [2:0]       opcode,
    input  logic             carry_in,

    output logic [WIDTH-1:0] result,
    output logic             carry_out
);
    localparam logic [2:0] OP_ADD = 3'b000;
    localparam logic [2:0] OP_SUB = 3'b001;
    localparam logic [2:0] OP_AND = 3'b010;
    localparam logic [2:0] OP_OR  = 3'b011;
    localparam logic [2:0] OP_XOR = 3'b100;

    logic [WIDTH-1:0] arithmetic_b;
    logic [WIDTH:0]   arithmetic_sum;

    assign arithmetic_b = (opcode == OP_SUB) ? ~b : b;
    assign arithmetic_sum = {1'b0, a} + {1'b0, arithmetic_b}
                          + {{WIDTH{1'b0}}, carry_in};

    always_comb begin
        case (opcode)
            OP_ADD, OP_SUB: {carry_out, result} = arithmetic_sum;
            OP_AND:         {carry_out, result} = {1'b0, a & b};
            OP_OR:          {carry_out, result} = {1'b0, a | b};
            OP_XOR:         {carry_out, result} = {1'b0, a ^ b};
            default:        {carry_out, result} = '0;
        endcase
    end
endmodule

module partitionable_lane #(
    parameter int SLICE_WIDTH = 8,
    parameter int SLICES = 4
)(
    input  logic [SLICES-1:0][SLICE_WIDTH-1:0] a, b,
    input  logic [SLICES-1:0][2:0]             opcode,
    input  logic [SLICES-1:0]                  join_previous,
    output logic [SLICES-1:0][SLICE_WIDTH-1:0] result,
    output logic [SLICES-1:0]                  carry
);
    localparam logic [2:0] OP_ADD = 3'b000;
    localparam logic [2:0] OP_SUB = 3'b001;
    localparam logic [2:0] OP_AND = 3'b010;
    localparam logic [2:0] OP_OR  = 3'b011;
    localparam logic [2:0] OP_XOR = 3'b100;
    localparam int STRIDE = SLICE_WIDTH + 1;
    localparam int ADDER_WIDTH = SLICES * STRIDE;
    logic [ADDER_WIDTH-1:0] adder_a, adder_b;
    logic [ADDER_WIDTH:1] sum;
    logic [SLICES-1:0] arithmetic, pass_carry;

    // Each slice has a guard bit below its data. The lowest guard sum is unused.
    assign sum = ADDER_WIDTH'(({1'b0, adder_a} + {1'b0, adder_b}) >> 1);

    for (genvar slice = 0; slice < SLICES; ++slice) begin : gen_slice
        localparam int GUARD = slice * STRIDE;
        logic subtract, seed_one;

        assign subtract = opcode[slice] == OP_SUB;
        assign arithmetic[slice] = subtract || (opcode[slice] == OP_ADD);
        assign seed_one = !join_previous[slice] && subtract;
        if (slice == 0) begin : gen_first
            assign pass_carry[slice] = 0;
        end else begin : gen_join
            assign pass_carry[slice] = join_previous[slice] && arithmetic[slice-1];
        end

        // Guard operands 10 pass the incoming carry, 00 clear it, and 11 set it.
        assign adder_a[GUARD +: STRIDE] = {a[slice], seed_one || pass_carry[slice]};
        assign adder_b[GUARD +: STRIDE] = {b[slice] ^ {SLICE_WIDTH{subtract}}, seed_one};

        if (slice + 1 == SLICES) begin : gen_last_carry
            assign carry[slice] = arithmetic[slice] && sum[ADDER_WIDTH];
        end else begin : gen_guard_carry
            // Undo the guard operand parity to recover the preceding data carry.
            assign carry[slice] = arithmetic[slice] &&
                                  (sum[GUARD + STRIDE] ^ pass_carry[slice+1]);
        end

        always_comb begin
            case (opcode[slice])
                OP_ADD, OP_SUB: result[slice] = sum[GUARD + 1 +: SLICE_WIDTH];
                OP_AND:         result[slice] = a[slice] & b[slice];
                OP_OR:          result[slice] = a[slice] | b[slice];
                OP_XOR:         result[slice] = a[slice] ^ b[slice];
                default:        result[slice] = '0;
            endcase
        end
    end
endmodule

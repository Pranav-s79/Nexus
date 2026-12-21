module rv32_alu_decode (
    input  logic [31:0] instruction,
    output logic        supported,
    output logic [3:0]  operation,
    output logic [4:0]  rs1, rs2, rd,
    output logic        use_immediate,
    output logic [31:0] immediate
);
    import nexus_ops::*;

    logic [2:0] funct3;
    logic [6:0] funct7;
    logic is_reg, is_imm, is_shift;

    assign funct3 = instruction[14:12];
    assign funct7 = instruction[31:25];
    assign is_reg = instruction[6:0] == 7'h33;
    assign is_imm = instruction[6:0] == 7'h13;
    assign is_shift = funct3 == 3'b001 || funct3 == 3'b101;

    always_comb begin
        // Only shifts constrain the upper immediate bits in OP-IMM.
        supported = (is_imm && !is_shift) ||
                    ((is_reg || is_imm) && (funct7 == 0 ||
                     (funct7 == 7'h20 && (funct3 == 5 || (is_reg && funct3 == 0)))));
        use_immediate = supported && is_imm;
        rs1 = supported ? instruction[19:15] : '0;
        rs2 = supported && is_reg ? instruction[24:20] : '0;
        rd = supported ? instruction[11:7] : '0;
        immediate = '0;
        if (use_immediate)
            immediate = is_shift ? {27'b0, instruction[24:20]} :
                                   {{20{instruction[31]}}, instruction[31:20]};

        operation = '0;
        if (supported) begin
            case (funct3)
                3'd0: operation = is_reg && instruction[30] ? SUB : ADD;
                3'd1: operation = SLL;
                3'd2: operation = SLT;
                3'd3: operation = SLTU;
                3'd4: operation = XOR_;
                3'd5: operation = instruction[30] ? SRA : SRL;
                3'd6: operation = OR_;
                3'd7: operation = AND_;
            endcase
        end
    end
endmodule

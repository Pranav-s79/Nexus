module rv32_register_bank (
    input  logic        clk,
    input  logic [4:0]  rs1, rs2,
    output logic [31:0] value1, value2,
    input  logic        write_enable,
    input  logic [4:0]  rd,
    input  logic [31:0] write_data
);
    // One bank per context. Software must initialize registers other than x0.
    logic [31:0] registers [0:31];

    always_ff @(posedge clk)
        if (write_enable && rd != 0)
            registers[rd] <= write_data;

    assign value1 = rs1 == 0 ? '0 : registers[rs1];
    assign value2 = rs2 == 0 ? '0 : registers[rs2];
endmodule

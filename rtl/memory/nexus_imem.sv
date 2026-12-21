module nexus_imem #(
    parameter int WORDS = 1024,
    localparam int ADDR_BITS = (WORDS > 1) ? $clog2(WORDS) : 1
) (
    input  logic clk, en_a, en_b, we_a,
    input  logic [ADDR_BITS-1:0] addr_a, addr_b,
    input  logic [31:0] wdata_a,
    output logic [31:0] rdata_a, rdata_b
);
    if (WORDS < 2 || (WORDS & (WORDS - 1)) != 0) begin : gen_invalid_configuration
        initial $fatal(1, "Instruction memory requires a power of two WORDS >= 2");
    end

    logic [31:0] mem [0:WORDS-1];

    // Word addresses. The host loads port A only while the core is halted.
    always_ff @(posedge clk) begin
        if (en_a) begin
            rdata_a <= mem[addr_a];
            if (we_a) mem[addr_a] <= wdata_a;
        end
        // Freeze B during host writes, including same-address collisions.
        if (en_b && !(en_a && we_a)) rdata_b <= mem[addr_b];
    end
endmodule

module nexus_dmem #(
    parameter int WORDS = 4096
)(
    input  logic                     clk,
    input  logic                     en,
    input  logic [$clog2(WORDS)-1:0] addr,
    input  logic [3:0]               wstrb,
    input  logic [31:0]              wdata,
    output logic [31:0]              rdata
);
    if (WORDS < 2 || (WORDS & (WORDS - 1)) != 0) begin : gen_invalid_depth
        initial $fatal(1, "WORDS must be a power of two of at least 2");
    end

    // The caller supplies a checked word index and initializes memory before use.
    logic [31:0] mem [0:WORDS-1];

    always_ff @(posedge clk) begin
        if (en) begin
            // Read first, even when replacing selected bytes of this word.
            rdata <= mem[addr];
            for (int lane = 0; lane < 4; ++lane) begin
                if (wstrb[lane])
                    mem[addr][8*lane +: 8] <= wdata[8*lane +: 8];
            end
        end
    end
endmodule

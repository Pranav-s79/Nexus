module thread_picker #(
    parameter int CONTEXTS = 4,
    localparam int INDEX_BITS = CONTEXTS > 1 ? $clog2(CONTEXTS) : 1
) (
    input  logic clk, reset,
    input  logic [CONTEXTS-1:0] eligible,
    input  logic accept,
    output logic valid,
    output logic [INDEX_BITS-1:0] selected
);
    if (CONTEXTS < 1) begin : gen_invalid_contexts
        initial $fatal(1, "CONTEXTS must be positive");
    end

    logic [INDEX_BITS-1:0] first;
    // Selection follows live eligibility. Only an accepted pick rotates priority.
    always_comb begin
        valid = 0;
        selected = '0;
        for (int offset = 0; offset < CONTEXTS; offset++) begin
            int index;
            index = int'(first) + offset;
            if (index >= CONTEXTS) index -= CONTEXTS;
            if (!valid && eligible[index]) begin
                valid = 1;
                selected = INDEX_BITS'(index);
            end
        end
    end

    always_ff @(posedge clk) begin
        if (reset)
            first <= '0;
        else if (valid && accept)
            first <= int'(selected) == CONTEXTS - 1 ? '0 : selected + 1'b1;
    end
endmodule

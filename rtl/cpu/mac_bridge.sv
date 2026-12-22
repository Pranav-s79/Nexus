// Memory-mapped access to four signed INT8 MACs. The README lists the addresses.
// The CPU checks the address, access size and direction before asserting en.
module mac_bridge (
    input  logic        clk, reset, en, write,
    input  logic [2:0]  thread_id,
    input  logic [1:0]  index,   // write: 0 DOT_A, 1 DOT_B, 2 CLEAR. read: accumulator
    input  logic [31:0] wdata,
    output logic [31:0] rdata    // valid for the one cycle after a read
);
    logic [7:0][31:0] held;
    logic [3:0][7:0]  left, right;
    logic [3:0][31:0] a, b, result;
    logic [3:0][4:0]  ctx;
    logic [2:0]       count;
    logic [1:0]       action;

    assign left = held[thread_id];
    assign right = wdata;
    assign action = !write ? 2'd1 : index == 1 ? 2'd0 : 2'd2;
    assign count = !en || (write && index == 0) ? 3'd0 : write ? 3'd4 : 3'd1;

    // Lane i owns accumulator i, so four products never share a context.
    for (genvar i = 0; i < 4; ++i) begin : gen_lane
        assign a[i] = {{24{left[i][7]}}, left[i]};
        assign b[i] = {{24{right[i][7]}}, right[i]};
        assign ctx[i] = {thread_id, write ? 2'(i) : index};
    end
    assign rdata = result[0];

    always_ff @(posedge clk) begin
        if (reset) held <= '0;
        else if (en && write && index == 0) held[thread_id] <= wdata;
    end

    // Every request is legal and conflict free, so it is accepted at once.
    logic unused;
    logic [2:0] accepted, out_count;
    logic [3:0][15:0] out_tag;
    logic [3:0][4:0] out_ctx;
    logic [3:0] error, out_wide;
    assign unused = &{1'b0, accepted, out_count, out_tag, out_ctx, error, out_wide, result[3:1]};
    nexus_mac #(.MODE(9)) mac (
        .clk, .reset, .out_ready(1'b1), .count, .a, .b, .action({4{action}}), .offset('0),
        .signs('1), .wide_hint('0), .ctx, .tag({16'd3, 16'd2, 16'd1, 16'd0}),
        .accepted, .out_count, .result, .out_tag, .out_ctx, .error, .out_wide
    );
endmodule

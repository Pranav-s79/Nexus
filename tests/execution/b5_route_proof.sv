// One arbitrary B5 issue edge. Leave initial output occupancy and unused ports unconstrained.
module b5_route_proof (
    input logic clk, reset, out_ready,
    input logic [2:0] count,
    input logic [3:0][31:0] a, b,
    input logic [3:0][1:0] action,
    input logic [3:0] signs,
    input logic [3:0][4:0] ctx,
    input logic [3:0][15:0] tag,
    output logic mismatch
);
    logic [2:0] accepted, out_count;
    nexus_mac #(.MODE(5)) dut (
        .clk, .reset, .out_ready, .count, .a, .b, .action, .signs, .ctx, .tag,
        .offset('0), .wide_hint('0), .accepted, .out_count,
        .result(), .out_tag(), .out_ctx(), .error(), .out_wide()
    );

    always_comb begin
        logic blocked, any_mac, has_wide;
        logic [2:0] expected;
        blocked = reset || (out_count != 0 && !out_ready);
        any_mac = 0;
        has_wide = 0;
        expected = 0;
        mismatch = 0;
        for (int i = 0; i < 4; i++) begin
            logic valid_mac;
            logic [1:0] t;
            // Treat range, tag and width decoding as given. Check allocation and routing.
            valid_mac = action[i] == 0 && !dut.bad[i];
            t = dut.slot[i];
            for (int j = 0; j < i; j++)
                if (ctx[i] == ctx[j]) blocked = 1;
            if (valid_mac && (has_wide || (any_mac && dut.wide[i]))) blocked = 1;
            if (i < count && !blocked) begin
                expected = expected + 1;
                if (valid_mac) begin
                    any_mac = 1;
                    has_wide = dut.wide[i];
                    mismatch |= dut.composed.combine != has_wide ||
                                dut.composed.tile_a[t] != a[i][3:0] ||
                                dut.composed.tile_b[t] != b[i][3:0] ||
                                dut.composed.tile_sign[t] != signs[i];
                    if (has_wide)
                        mismatch |= t != 0 || dut.composed.high_a != a[i][7:4] ||
                                    dut.composed.high_b != b[i][7:4];
                    for (int j = 0; j < i; j++)
                        if (action[j] == 0 && !dut.bad[j] && t == dut.slot[j]) mismatch = 1;
                end
            end
            mismatch |= dut.enable_op[i] != (i < count && !blocked);
        end
        mismatch |= accepted != expected;
    end
endmodule

module nexus_mac #(
    parameter int MODE = 5, CONTEXTS = 32,
    localparam int ID = $clog2(CONTEXTS)
) (
    input logic clk, reset, out_ready,
    input logic [2:0] count,
    input logic [3:0][31:0] a, b,
    input logic [3:0][1:0] action, offset,
    input logic [3:0] signs, wide_hint,
    input logic [3:0][ID-1:0] ctx,
    input logic [3:0][15:0] tag,
    output logic [2:0] accepted, out_count,
    output logic [3:0][31:0] result,
    output logic [3:0][15:0] out_tag,
    output logic [3:0][ID-1:0] out_ctx,
    output logic [3:0] error, out_wide
);
    initial begin
        if (CONTEXTS < 2 || (CONTEXTS & (CONTEXTS-1)) != 0) $fatal(1,"Use power of two contexts");
        if (MODE < 2 || MODE > 9) $fatal(1,"Unknown MAC mode");
    end

    logic [CONTEXTS-1:0] valid;
    logic [1:0] owner [CONTEXTS];
    logic [3:0][3:0][31:0] reads;
    logic [3:0] bad, wide, enable_op;
    logic [3:0][1:0] slot;
    logic [3:0][31:0] products, updated;

    always_comb begin : schedule
        logic stop;
        logic [3:0] used, mask;
        stop = reset || (out_count != 0 && !out_ready);
        accepted = 0;
        used = 0;

        for (int i=0; i<4; i++) begin
            logic fits4, fits8;
            fits4 = a[i][31:4] == {28{signs[i] && a[i][3]}} &&
                    b[i][31:4] == {28{signs[i] && b[i][3]}};
            fits8 = a[i][31:8] == {24{signs[i] && a[i][7]}} &&
                    b[i][31:8] == {24{signs[i] && b[i][7]}};
            wide[i] = action[i] == 0 && (MODE == 9 || (MODE == 8 && (i == 0 || !fits4)) ||
                      (MODE == 5 ? !fits4 :
                      MODE == 4 || MODE == 7 ? wide_hint[i] : MODE == 3 || MODE == 6));
            bad[i] = action[i] == 3 || (action[i] == 0 && !(wide[i] ? fits8 : fits4));
            for (int j=0; j<i; j++) begin
                if (ctx[i] == ctx[j]) stop = 1;
                if (tag[i] == tag[j]) bad[i] = 1;
            end
            slot[i] = MODE == 4 ? offset[i] : 0;
            if (MODE == 8 || MODE == 9) slot[i] = 2'(i);
            else if (MODE != 4 && (!wide[i] || MODE == 6))
                for (int t=3; t>=0; t--)
                    if (!used[t]) slot[i] = 2'(t);
            // Hybrid port zero accepts any legal MAC. Replay later wide requests there.
            if (MODE == 8 && i != 0 && wide[i] && !bad[i]) stop = 1;
            mask = wide[i] && MODE < 8 && MODE != 6 ? 4'hf : 4'b1 << slot[i];
            if (action[i] == 0 && !bad[i] && ((mask & used) != 0 ||
                (wide[i] && MODE == 4 && slot[i] != 0))) begin
                if (MODE == 4) bad[i] = 1;
                else stop = 1;
            end
            enable_op[i] = !stop && i < count;
            if (enable_op[i]) accepted = accepted + 1;
            if (enable_op[i] && !bad[i] && action[i] == 0) begin
                used |= mask;
            end
        end
    end

    if (MODE == 8 || MODE == 9) begin : dedicated
        for (genvar i=0; i<4; i++) begin : port_mac
            localparam int W = MODE == 9 || i == 0 ? 8 : 4;
            logic signed [W:0] x, y;
            assign x = {signs[i] && a[i][W-1], a[i][W-1:0]};
            assign y = {signs[i] && b[i][W-1], b[i][W-1:0]};
            assign products[i] = 32'(x * y);
        end
    end else if (MODE == 3 || MODE == 6) begin : fixed_wide
        for (genvar t=0; t<4; t++) begin : unit_slot
            if (MODE == 6 || t == 0) begin : multiplier
                logic signed [8:0] x, y;
                always_comb begin
                    x = 0;
                    y = 0;
                    for (int i=0; i<4; i++)
                        if (enable_op[i] && !bad[i] && action[i] == 0 && slot[i] == t) begin
                            x = {signs[i] && a[i][7],a[i][7:0]};
                            y = {signs[i] && b[i][7],b[i][7:0]};
                        end
                end
                assign products[t] = 32'(x * y);
            end else begin : idle
                assign products[t] = 0;
            end
        end
    end else begin : composed
        logic [3:0][3:0] tile_a, tile_b;
        logic [3:0] high_a, high_b, tile_sign;
        logic combine;
        always_comb begin
            combine = 0;
            tile_a = 0;
            tile_b = 0;
            tile_sign = 0;
            high_a = 0;
            high_b = 0;
            for (int i=0; i<4; i++) begin
                if (enable_op[i] && !bad[i] && action[i] == 0) begin
                    tile_a[slot[i]] = a[i][3:0];
                    tile_b[slot[i]] = b[i][3:0];
                    tile_sign[slot[i]] = signs[i];
                    if (wide[i]) begin
                        combine = 1;
                        high_a = a[i][7:4];
                        high_b = b[i][7:4];
                    end
                end
            end
        end
        mac_tiles tiles(.wide(combine), .signs(tile_sign), .a(tile_a), .b(tile_b),
                        .high_a, .high_b, .products);
    end

    // A writer owns one single-write memory. The schedule excludes duplicate
    // contexts, so at most one writer changes the owner of each context.
    for (genvar w=0; w<4; w++) begin : writer
        logic [31:0] bank [CONTEXTS];
        always_ff @(posedge clk)
            if (enable_op[w] && !bad[w] && action[w] != 1)
                bank[ctx[w]] <= updated[w];
        for (genvar r=0; r<4; r++) begin : reader
            assign reads[r][w] = bank[ctx[r]];
        end
    end

    for (genvar i=0; i<4; i++) begin : accumulate
        logic [31:0] previous;
        assign previous = valid[ctx[i]] ? reads[i][owner[ctx[i]]] : 0;
        assign updated[i] = bad[i] || action[i] == 2 ? 0 :
            previous + (action[i] == 0 ? products[slot[i]] : 0);
    end

    always_ff @(posedge clk) begin
        if (reset) begin
            out_count <= 0;
            valid <= '0;
        end else if (out_count == 0 || out_ready) begin
            out_count <= accepted;
            result <= updated;
            out_ctx <= ctx;
            out_tag <= tag;
            error <= bad;
            out_wide <= wide & ~bad;
            for (int i=0; i<4; i++)
                if (enable_op[i] && !bad[i] && action[i] != 1) begin
                    owner[ctx[i]] <= 2'(i);
                    valid[ctx[i]] <= 1;
                end
        end
    end
endmodule

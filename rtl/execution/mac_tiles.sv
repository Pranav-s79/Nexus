module mac_tiles (
    input logic wide,
    input logic [3:0] signs,
    input logic [3:0][3:0] a, b,
    input logic [3:0] high_a, high_b,
    output logic [3:0][31:0] products
);
    logic [3:0][31:0] partial;
    for (genvar i = 0; i < 4; i++) begin : tile
        logic [3:0] x, y;
        logic sx, sy;
        logic [7:0] raw;
        assign x = wide ? (i >= 2 ? high_a : a[0]) : a[i];
        assign y = wide ? (i % 2 == 1 ? high_b : b[0]) : b[i];
        assign sx = x[3] && (wide ? signs[0] && i >= 2 : signs[i]);
        assign sy = y[3] && (wide ? signs[0] && i % 2 == 1 : signs[i]);
        assign raw = x * y;
        // (x - 16*sx)(y - 16*sy), with an unsigned 4x4 core.
        assign partial[i] = {24'b0,raw} + (sx && sy ? 256 : 0)
                          - (sx ? {24'b0,y,4'b0} : 0)
                          - (sy ? {24'b0,x,4'b0} : 0);
    end
    always_comb begin
        products = partial;
        if (wide) begin
            products = '0;
            products[0] = partial[0] + ((partial[1] + partial[2]) << 4)
                        + (partial[3] << 8);
        end
    end
endmodule

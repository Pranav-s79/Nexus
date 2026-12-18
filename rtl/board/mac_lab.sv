module mac_lab #(parameter int DIV = 109, parameter logic [31:0] BUILD_ID = 1) (
    input logic clk, reset, rx,
    output logic tx
);
    logic valid, send, running, clear;
    logic [111:0] request, reply;
    uart_frame #(.DIV(DIV)) uart(.*);

    logic [87:0] inputs [16];
    logic [63:0] outputs [16];
    logic [4:0] loaded, issued, retired, remaining;
    logic [31:0] cycles;
    logic [2:0] count, accepted, out_count;
    logic [3:0][31:0] a,b,result;
    logic [3:0][15:0] tag,out_tag;
    logic [3:0][4:0] ctx,out_ctx;
    logic [3:0][1:0] action;
    logic [3:0] signs,error,out_wide;
    assign remaining = loaded - issued;
    assign count = !running ? 0 : remaining >= 4 ? 4 : remaining[2:0];
    for (genvar i=0; i<4; i++) begin : fetch
        assign {tag[i],signs[i],action[i],ctx[i],b[i],a[i]} =
            inputs[issued[3:0]+4'(i)];
    end
    nexus_mac mac(.reset(reset || clear), .out_ready(1'b1), .offset('0), .wide_hint('0), .*);

    always_ff @(posedge clk) begin
        send <= 0;
        clear <= 0;
        if (reset) begin
            loaded <= 0;
            issued <= 0;
            retired <= 0;
            running <= 0;
        end else if (running) begin
            issued <= issued + 5'(accepted);
            retired <= retired + 5'(out_count);
            cycles <= cycles + 1;
            for (int i=0; i<4; i++) begin
                if (i < out_count)
                    outputs[retired[3:0]+4'(i)] <= {6'b0,out_wide[i],error[i],3'b0,
                                                     out_ctx[i],out_tag[i],result[i]};
            end
            if (retired + 5'(out_count) == loaded) begin
                running <= 0;
                send <= 1;
                reply[111:16] <= {59'b0,loaded,cycles + 32'd1};
            end
        end else if (valid) begin
            send <= 1;
            reply <= {96'b0,request[15:0]};
            case (request[7:0])
                0,4: begin
                    loaded <= 0;
                    issued <= 0;
                    retired <= 0;
                    if (request[7:0] == 0) begin
                        clear <= 1;
                        reply[47:16] <= BUILD_ID;
                    end
                end
                1: if (loaded < 16 && issued == 0 && request[87:85] == 0 &&
                       request[95:91] == 0) begin
                    inputs[loaded[3:0]] <= {request[111:96],request[90:88],request[84:16]};
                    loaded <= loaded + 1;
                    reply[20:16] <= loaded + 1;
                end else reply[7:0] <= 8'hff;
                2: if (loaded != 0 && issued == 0) begin
                    send <= 0;
                    running <= 1;
                    cycles <= 0;
                end else reply[7:0] <= 8'hff;
                3: if (request[23:16] < 8'(retired))
                    reply[79:16] <= outputs[request[19:16]];
                else reply[7:0] <= 8'hff;
                default: reply[7:0] <= 8'hff;
            endcase
        end
    end
endmodule

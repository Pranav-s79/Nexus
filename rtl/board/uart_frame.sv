module uart_frame #(parameter int DIV = 109) (
    input logic clk, reset, rx, send,
    input logic [111:0] reply,
    output logic tx, valid,
    output logic [111:0] request
);
    (* ASYNC_REG = "TRUE" *) logic [1:0] sync;
    always_ff @(posedge clk) sync <= reset ? 2'b11 : {sync[0],rx};

    function automatic logic [7:0] checksum(input logic [135:0] frame);
        checksum = 0;
        for (int i=0; i<17; i++) checksum ^= frame[i*8+:8];
    endfunction
    logic [135:0] frame;
    logic [7:0] data;
    int unsigned timer, gap;
    logic [3:0] bit_no;
    logic [4:0] index;
    assign request = frame[135:24];

    always_ff @(posedge clk) begin
        valid <= 0;
        if (reset) begin
            index <= 0;
            bit_no <= 0;
            timer <= 0;
            gap <= 0;
        end else if (bit_no == 0) begin
            if (gap >= 20*DIV) index <= 0;
            else gap <= gap + 1;
            if (!sync[1]) begin
                bit_no <= 1;
                timer <= DIV/2-1;
            end
        end else if (timer != 0) timer <= timer - 1;
        else begin
            timer <= DIV-1;
            bit_no <= bit_no + 1;
            if (bit_no == 1) begin
                if (sync[1]) bit_no <= 0;
            end else if (bit_no <= 9) data <= {sync[1],data[7:1]};
            else begin
                bit_no <= 0;
                gap <= 0;
                if (!sync[1]) index <= 0;
                else if (index == 17) begin
                    index <= 0;
                    valid <= data == checksum(frame) && frame[23:0] == 24'h0c01a5;
                end else if (index != 0 || data == 8'ha5) begin
                    frame[index*8+:8] <= data;
                    index <= index + 1;
                end
            end
        end
    end

    logic [179:0] stream;
    logic [135:0] body_bytes;
    int unsigned ticks;
    assign body_bytes = {reply,24'h0c01a5};
    assign tx = stream[0];
    always_ff @(posedge clk) begin
        if (reset) begin
            stream <= '1;
            ticks <= 0;
        end else if (send) begin
            for (int i=0; i<17; i++)
                stream[10*i+:10] <= {1'b1,body_bytes[8*i+:8],1'b0};
            stream[179:170] <= {1'b1,checksum(body_bytes),1'b0};
            ticks <= DIV-1;
        end else if (ticks == 0) begin
            stream <= {1'b1,stream[179:1]};
            ticks <= DIV-1;
        end else ticks <= ticks - 1;
    end
endmodule

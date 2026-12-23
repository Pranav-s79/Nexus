// Two plain ALUs (mode 2) run the CPU's workloads in the same cycles as packing with less area.
module cpu_lab #(parameter int DIV = 109, parameter int MODE = 2) (
    input logic clk, reset, rx,
    output logic tx,
    output logic [6:0] seg,     // active low, segment a is bit 0
    output logic [3:0] an       // active low, the rightmost digit is bit 0
);
    localparam logic [7:0] CLEAR = 8'h10, WRITE_I = 8'h11, WRITE_D = 8'h12,
        READ_D = 8'h13, SET_PC = 8'h14, RUN = 8'h15, STATUS = 8'h16, RETIRED = 8'h17;

    logic valid, send, legal, accept, read_pending;
    logic [111:0] request, reply;
    logic [7:0] command;
    logic [95:0] payload;
    logic [31:0] address, pc, host_rdata;
    logic [7:0][31:0] start_pcs;
    logic running;
    logic [7:0] active, fault;
    logic [63:0] cycles, retired;
    logic [4:0] digit;

    uart_frame #(.DIV(DIV)) uart(.clk, .reset, .rx, .send, .reply, .tx, .valid, .request);
    assign command = request[7:0];
    assign payload = request[111:16];
    assign address = payload[31:0];
    assign pc = payload[39:8];

    // Validate byte addresses before narrowing them to RAM word indices.
    always_comb begin
        case (command)
            CLEAR, STATUS: legal = payload == 0;
            WRITE_I: legal = !running && payload[95:64] == 0 &&
                             address < 4096 && address[1:0] == 0;
            WRITE_D, READ_D: legal = !running && payload[95:64] == 0 &&
                                    (command == WRITE_D || payload[63:32] == 0) &&
                                    address < 16384 && address[1:0] == 0;
            SET_PC: legal = !running && payload[95:40] == 0 && payload[7:0] < 8 &&
                            pc < 4096 && pc[1:0] == 0;
            RUN: legal = !running && payload[95:8] == 0;
            RETIRED: legal = !running && payload == 0;
            default: legal = 0;
        endcase
    end
    assign accept = !reset && valid && legal;

    nexus_cpu #(.MODE(MODE)) cpu(
        .clk, .reset(reset || (accept && command == CLEAR)),
        .start(accept && command == RUN), .start_mask(payload[7:0]), .start_pcs,
        .host_en(accept && (command == WRITE_I || command == WRITE_D || command == READ_D)),
        .host_imem(command == WRITE_I), .host_write(command == WRITE_I || command == WRITE_D),
        .host_addr(address[13:2]), .host_wdata(payload[63:32]), .host_rdata,
        .running, .active, .fault, .digit, .cycles, .retired
    );

    assign an = {3'b111, !digit[4]};
    always_comb begin
        case (digit[3:0])
            0: seg = 7'b1000000;
            1: seg = 7'b1111001;
            2: seg = 7'b0100100;
            3: seg = 7'b0110000;
            4: seg = 7'b0011001;
            5: seg = 7'b0010010;
            6: seg = 7'b0000010;
            7: seg = 7'b1111000;
            8: seg = 7'b0000000;
            9: seg = 7'b0010000;
            default: seg = 7'b0111111;      // a dash
        endcase
    end

    always_ff @(posedge clk) begin
        if (reset || (accept && command == CLEAR)) start_pcs <= '0;
        else if (accept && command == SET_PC) start_pcs[payload[2:0]] <= pc;

        send <= 0;
        read_pending <= 0;
        if (!reset) begin
            if (read_pending) begin
                // The synchronous data RAM sampled the address one edge earlier.
                reply[47:16] <= host_rdata;
                send <= 1;
            end else if (valid) begin
                reply <= {96'b0, request[15:0]};
                send <= 1;
                if (!legal) reply[7:0] <= 8'hff;
                else if (command == READ_D) begin
                    send <= 0;
                    read_pending <= 1;
                end else if (command == STATUS)
                    reply[103:16] <= {cycles, fault, active, 7'b0, running};
                else if (command == RETIRED) reply[79:16] <= retired;
            end
        end
    end
endmodule

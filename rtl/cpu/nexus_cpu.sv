module nexus_cpu #(
    parameter int MODE = 0,
    parameter int QUEUE_DEPTH = 2
)(
    input  logic clk, reset, start,
    input  logic [7:0] start_mask,
    input  logic [7:0][31:0] start_pcs,
    input  logic host_en, host_imem, host_write,
    input  logic [11:0] host_addr,
    input  logic [31:0] host_wdata,
    output logic [31:0] host_rdata,
    output logic running,
    output logic [7:0] active, fault,
    output logic [4:0] digit,      // {lit, value} for the board display
    output logic [63:0] cycles, retired
);
    import nexus_ops::*;

    typedef struct packed {
        logic branch;
        logic invert;
        logic bad_target;
        logic [9:0] target;
        logic [4:0] rd;
    } tag_t;

    function automatic logic bad_pc(input logic [31:0] address);
        return address > 32'd4092 || |address[1:0];
    endfunction

    logic [7:0][31:0] pc, value1, value2;
    logic [7:0] busy;
    logic launch, host, program_write, data_access;
    logic [1:0] fetch, valid, accept, stop, illegal, alu_valid, alu_ready;
    logic [1:0][2:0] pick, tid;
    logic [1:0][31:0] word, next_pc, alu_a, alu_b;
    logic [1:0][4:0] rs1, rs2;
    logic [1:0][3:0] op;
    tag_t [1:0] issue_tag, result_tag;
    logic [1:0] done, error, taken, failed;
    logic [1:0][2:0] result_tid;
    logic [1:0][31:0] result;

    logic [1:0] lsu_req, store, mac_access, digit_access;
    logic [1:0][13:0] address;
    logic [1:0][31:0] source;
    logic turn, winner, transfer, load_pending, load_mac;
    logic [3:0] strobes;
    logic [31:0] store_data, shifted, load_data, mac_rdata;
    logic [2:0] load_op, load_tid;
    logic [1:0] load_offset;
    logic [4:0] load_rd;

    assign running = |active;
    assign launch = start && !running && !reset;
    assign host = host_en && !running && !reset && !start;
    assign program_write = host && host_imem && host_write;
    assign data_access = host && !host_imem;

    // A disabled instruction port holds its last response through backpressure.
    nexus_imem imem (
        .clk, .en_a(program_write || fetch[0]), .en_b(fetch[1]), .we_a(program_write),
        .addr_a(program_write ? host_addr[9:0] : pc[pick[0]][11:2]),
        .addr_b(pc[pick[1]][11:2]), .wdata_a(host_wdata),
        .rdata_a(word[0]), .rdata_b(word[1])
    );

    for (genvar p = 0; p < 2; ++p) begin : gen_path
        logic available, supported, use_imm, invalid_fetch;
        logic [3:0] alu_op;
        logic [4:0] alu_rs1, alu_rs2, rd;
        logic [31:0] imm, insn, a, b, here, offset, target;
        logic [2:0] f;
        logic is_load, is_store, branch, jump, indirect, upper, relative, bad_access;

        assign pick[p][2] = 1'(p);
        thread_picker picker (
            .clk, .reset(reset || launch),
            .eligible(active[4*p +: 4] & ~busy[4*p +: 4]),
            .accept(fetch[p]), .valid(available), .selected(pick[p][1:0])
        );
        assign fetch[p] = !reset && available && (!valid[p] || accept[p]);
        always_ff @(posedge clk) begin
            if (reset || launch) valid[p] <= 0;
            else if (fetch[p]) begin
                valid[p] <= 1;
                tid[p] <= pick[p];
                invalid_fetch <= bad_pc(pc[pick[p]]);
            end else if (accept[p]) valid[p] <= 0;
        end

        assign insn = word[p];
        assign here = pc[tid[p]];
        assign f = insn[14:12];
        rv32_alu_decode decode (
            .instruction(insn), .supported, .operation(alu_op),
            .rs1(alu_rs1), .rs2(alu_rs2), .rd, .use_immediate(use_imm), .immediate(imm)
        );
        assign rs1[p] = supported ? alu_rs1 : insn[19:15];
        assign rs2[p] = supported ? alu_rs2 : insn[24:20];
        assign a = value1[tid[p]];
        assign b = value2[tid[p]];
        assign source[p] = b;

        assign is_load = insn[6:0] == 7'h03 && (f <= 2 || f == 4 || f == 5);
        assign is_store = insn[6:0] == 7'h23 && f <= 2;
        assign store[p] = is_store;
        assign branch = insn[6:0] == 7'h63 && (f[2] || !f[1]);
        assign indirect = insn[6:0] == 7'h67 && f == 0;
        assign jump = insn[6:0] == 7'h6f || indirect;
        assign relative = insn[6:0] == 7'h17;
        assign upper = insn[6:0] == 7'h37 || relative;

        // Share the address adder across memory operations and control transfers.
        always_comb begin
            offset = {{20{insn[31]}}, insn[31:20]};
            if (is_store)
                offset = {{20{insn[31]}}, insn[31:25], insn[11:7]};
            else if (branch)
                offset = {{20{insn[31]}}, insn[7], insn[30:25], insn[11:8], 1'b0};
            else if (jump && !indirect)
                offset = {{12{insn[31]}}, insn[19:12], insn[20], insn[30:21], 1'b0};
            target = (branch || (jump && !indirect) ? here : a) + offset;
            if (indirect) target[0] = 0;
        end
        assign address[p] = target[13:0];
        assign next_pc[p] = jump ? target : here + 4;
        // 0x4000-0x401f is the MAC window, words only. Writes: 0x00, 0x04, 0x08.
        // Reads: 0x10 to 0x1c. The word at 0x4020 is the display, write only.
        assign mac_access[p] = target[31:5] == 27'h200;
        assign digit_access[p] = target == 32'h4020;
        assign bad_access = mac_access[p]
            ? f != 2 || |target[1:0] || (is_store ? target[4] || &target[3:2] : !target[4])
            : digit_access[p] ? f != 2 || !is_store
            : |target[31:14] || (f[1:0] == 1 && target[0]) || (f[1:0] == 2 && |target[1:0]);
        assign illegal[p] = invalid_fetch ||
            !(supported || branch || jump || upper || is_load || is_store || insn == 32'h00100073) ||
            (jump && bad_pc(target)) ||
            ((is_load || is_store) && bad_access);
        assign stop[p] = illegal[p] || insn == 32'h00100073;
        assign lsu_req[p] = valid[p] && !reset && !stop[p] && (is_load || is_store);
        assign alu_valid[p] = valid[p] && !reset && !stop[p] && !is_load && !is_store;
        assign accept[p] = (valid[p] && stop[p]) || (alu_valid[p] && alu_ready[p]) ||
                           (lsu_req[p] && winner == 1'(p));

        always_comb begin
            op[p] = alu_op;
            alu_a[p] = a;
            alu_b[p] = use_imm ? imm : b;
            issue_tag[p] = '0;
            issue_tag[p].rd = supported ? rd : insn[11:7];
            if (upper || jump) begin
                op[p] = ADD;
                alu_a[p] = relative || jump ? here : 0;
                alu_b[p] = jump ? 32'd4 : {insn[31:12], 12'b0};
            end else if (branch) begin
                // SUB is nonzero for NE. SLT/SLTU are nonzero for LT/LTU.
                op[p] = !f[2] ? SUB : (f[1] ? SLTU : SLT);
                issue_tag[p].branch = 1;
                issue_tag[p].invert = f[2] ? f[0] : !f[0];
                issue_tag[p].bad_target = bad_pc(target);
                issue_tag[p].target = target[11:2];
                issue_tag[p].rd = 0;
            end
        end
        assign taken[p] = result_tag[p].branch && ((|result[p]) ^ result_tag[p].invert);
        assign failed[p] = error[p] || (taken[p] && result_tag[p].bad_target);
    end

    logic unused_idle;
    logic [63:0] unused_cycles, unused_retired, unused_used, unused_occupied;
    logic [3:0][63:0] unused_widths;
    logic [4:0][63:0] unused_stalls;
    logic [1:0][63:0] unused_sum, unused_peak;
    nexus_backend #(
        .MODE(MODE), .ISSUE_DEPTH(QUEUE_DEPTH), .RESULT_DEPTH(QUEUE_DEPTH),
        .TAG_WIDTH($bits(tag_t))
    ) backend (
        .clk, .reset(reset || launch),
        .in_valid(alu_valid), .in_ready(alu_ready), .in_a(alu_a), .in_b(alu_b),
        .in_opcode(op), .in_min_slices('0), .in_thread(tid), .in_tag(issue_tag),
        .out_ready(1'b1), .out_valid(done), .out_error(error), .out_result(result),
        .out_thread(result_tid), .out_tag(result_tag), .idle(unused_idle),
        .stats_enable(1'b0), .stats_clear(1'b0), .cycles(unused_cycles),
        .retired(unused_retired), .used_slices(unused_used),
        .occupied_lane_slices(unused_occupied), .width_histogram(unused_widths),
        .stall_cycles(unused_stalls), .occupancy_sum(unused_sum), .occupancy_peak(unused_peak)
    );

    // Alternate priority after every access. A losing request stays in its fetch port.
    assign transfer = |lsu_req;
    assign winner = &lsu_req ? turn : lsu_req[1];
    always_comb begin
        case (word[winner][13:12])
            0: strobes = 4'b0001;
            1: strobes = 4'b0011;
            default: strobes = 4'b1111;
        endcase
        strobes = strobes << address[winner][1:0];
        store_data = source[winner] << {address[winner][1:0], 3'b000};
    end
    nexus_dmem dmem (
        .clk, .en(data_access || (transfer && !mac_access[winner] && !digit_access[winner])),
        .addr(data_access ? host_addr : address[winner][13:2]),
        .wstrb(data_access ? {4{host_write}} : (store[winner] ? strobes : 4'b0)),
        .wdata(data_access ? host_wdata : store_data), .rdata(host_rdata)
    );
    mac_bridge mac (
        .clk, .reset(reset || launch), .en(transfer && mac_access[winner]),
        .write(store[winner]), .thread_id(tid[winner]), .index(address[winner][3:2]),
        .wdata(source[winner]), .rdata(mac_rdata)
    );
    // The digit stays on between runs. Only a reset turns the display off.
    always_ff @(posedge clk) begin
        if (reset) digit <= '0;
        else if (transfer && digit_access[winner]) digit <= {1'b1, source[winner][3:0]};
    end
    always_ff @(posedge clk) begin
        if (reset || launch) begin
            turn <= 0;
            load_pending <= 0;
        end else begin
            load_pending <= transfer && !store[winner];
            if (transfer) begin
                turn <= !winner;
                load_mac <= mac_access[winner];
                load_offset <= address[winner][1:0];
                load_op <= word[winner][14:12];
                load_tid <= tid[winner];
                load_rd <= word[winner][11:7];
            end
        end
    end
    assign shifted = host_rdata >> {load_offset, 3'b000};
    always_comb begin
        case (load_op)
            0: load_data = {{24{shifted[7]}}, shifted[7:0]};
            1: load_data = {{16{shifted[15]}}, shifted[15:0]};
            4: load_data = {24'b0, shifted[7:0]};
            5: load_data = {16'b0, shifted[15:0]};
            default: load_data = load_mac ? mac_rdata : shifted;
        endcase
    end

    // A context is reserved from fetch until writeback, so only one producer
    // can address its bank at an edge. Loads may complete beside both ALU ports.
    for (genvar t = 0; t < 8; ++t) begin : gen_thread
        localparam int P = t / 4;
        logic wb0, wb1, wb_load;
        assign wb0 = done[0] && result_tid[0] == t && !failed[0];
        assign wb1 = done[1] && result_tid[1] == t && !failed[1];
        assign wb_load = load_pending && load_tid == t;
        rv32_register_bank bank (
            .clk, .rs1(rs1[P]), .rs2(rs2[P]), .value1(value1[t]), .value2(value2[t]),
            .write_enable(!reset && (wb0 || wb1 || wb_load)),
            .rd(wb_load ? load_rd : (wb0 ? result_tag[0].rd : result_tag[1].rd)),
            .write_data(wb_load ? load_data : (wb0 ? result[0] : result[1]))
        );

        always_ff @(posedge clk) begin
            if (reset || launch) begin
                active[t] <= !reset && start_mask[t];
                busy[t] <= 0;
                fault[t] <= 0;
                pc[t] <= start_pcs[t];
            end else begin
                if (fetch[P] && pick[P] == t) busy[t] <= 1;
                if (accept[P] && tid[P] == t) begin
                    if (stop[P]) begin
                        active[t] <= 0;
                        fault[t] <= illegal[P];
                        busy[t] <= 0;
                    end else begin
                        pc[t] <= next_pc[P];
                        if (store[P]) busy[t] <= 0;
                    end
                end
                if (wb_load) busy[t] <= 0;
                for (int i = 0; i < 2; i++) begin
                    if (done[i] && result_tid[i] == t) begin
                        busy[t] <= 0;
                        if (failed[i]) begin
                            active[t] <= 0;
                            fault[t] <= 1;
                        end else if (taken[i]) begin
                            pc[t] <= {20'b0, result_tag[i].target, 2'b0};
                        end
                    end
                end
            end
        end
    end

    logic [3:0] completions;
    assign completions = 4'(done[0] && !failed[0]) + 4'(done[1] && !failed[1]) +
                         4'(load_pending) + 4'(transfer && store[winner]);
    always_ff @(posedge clk) begin
        if (reset || launch) begin
            cycles <= 0;
            retired <= 0;
        end else if (running) begin
            cycles <= cycles + 1;
            retired <= retired + 64'(completions);
        end
    end
endmodule

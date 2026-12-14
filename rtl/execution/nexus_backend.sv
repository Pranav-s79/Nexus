module nexus_backend #(
    parameter int MODE = 0,
    parameter int SLICE_WIDTH = 8,
    parameter int LANES = 2,
    parameter int FIXED_SLICES = 2,
    parameter int THREADS = 8,
    parameter int TAG_WIDTH = 16,
    parameter int ISSUE_DEPTH = 8,
    parameter int RESULT_DEPTH = 8,
    parameter int INPUT_PORTS = 2,
    parameter int OUTPUT_PORTS = 2,
    localparam int SLICES = 32 / SLICE_WIDTH,
    localparam int SIZE_BITS = $clog2(SLICES + 1),
    localparam int THREAD_BITS = (THREADS > 1) ? $clog2(THREADS) : 1
)(
    input  logic clk, reset,
    input  logic [INPUT_PORTS-1:0] in_valid,
    output logic [INPUT_PORTS-1:0] in_ready,
    input  logic [INPUT_PORTS-1:0][31:0] in_a, in_b,
    input  logic [INPUT_PORTS-1:0][3:0] in_opcode,
    input  logic [INPUT_PORTS-1:0][SIZE_BITS-1:0] in_min_slices,
    input  logic [INPUT_PORTS-1:0][THREAD_BITS-1:0] in_thread,
    input  logic [INPUT_PORTS-1:0][TAG_WIDTH-1:0] in_tag,

    input  logic out_ready,
    output logic [OUTPUT_PORTS-1:0] out_valid, out_error,
    output logic [OUTPUT_PORTS-1:0][31:0] out_result,
    output logic [OUTPUT_PORTS-1:0][THREAD_BITS-1:0] out_thread,
    output logic [OUTPUT_PORTS-1:0][TAG_WIDTH-1:0] out_tag,
    output logic idle,

    input  logic stats_enable, stats_clear,
    output logic [63:0] cycles, retired, used_slices, occupied_lane_slices,
    output logic [SLICES-1:0][63:0] width_histogram,
    output logic [4:0][63:0] stall_cycles,
    output logic [1:0][63:0] occupancy_sum, occupancy_peak
);
    import nexus_ops::*;

    localparam int LANE_BITS = (LANES > 1) ? $clog2(LANES) : 1;
    localparam int SLICE_INDEX_BITS = (SLICES > 1) ? $clog2(SLICES) : 1;
    localparam int USE_BITS = $clog2(LANES * SLICES + 1);
    typedef logic [SIZE_BITS-1:0] size_t;
    typedef logic [$clog2(ISSUE_DEPTH + 1)-1:0] issue_count_t;
    typedef logic [$clog2(RESULT_DEPTH + 1)-1:0] result_count_t;
    typedef logic [$clog2(THREADS + 1)-1:0] retire_count_t;
    typedef struct packed {
        logic [31:0] a, b;
        logic [3:0] op;
        size_t length;
        logic [THREAD_BITS-1:0] thread_id;
        logic [TAG_WIDTH-1:0] tag;
        logic error;
    } request_t;
    typedef struct packed {
        logic [31:0] value;
        logic [THREAD_BITS-1:0] thread_id;
        logic [TAG_WIDTH-1:0] tag;
        logic error;
    } response_t;

    request_t issue_q [ISSUE_DEPTH], issue_next [ISSUE_DEPTH];
    response_t result_q [RESULT_DEPTH], result_next [RESULT_DEPTH];
    response_t completed [ISSUE_DEPTH];
    issue_count_t issue_count, next_issue_count;
    result_count_t result_count, next_result_count, result_credits;
    retire_count_t retire_count;
    logic [THREADS-1:0] busy, next_busy;
    logic [ISSUE_DEPTH-1:0] pending, grant;
    logic [ISSUE_DEPTH-1:0][SIZE_BITS-1:0] lengths, starts;
    logic [ISSUE_DEPTH-1:0][LANE_BITS-1:0] destinations;
    logic [LANES-1:0][SIZE_BITS-1:0] used;
    logic lane_stall, credit_stall, shift_stall, ingress_stall;

    logic [LANES-1:0][SLICES-1:0][SLICE_WIDTH-1:0] lane_a, lane_b, lane_result;
    logic [LANES-1:0][SLICES-1:0][2:0] lane_op;
    logic [LANES-1:0][SLICES-1:0] join_previous, lane_carry;
    logic [ISSUE_DEPTH-1:0][31:0] aligned_a, aligned_b;
    logic [ISSUE_DEPTH-1:0][2:0] routed_opcode;
    logic [31:0] shift_operand, shift_input, shift_right, shift_result;
    logic [4:0] shift_amount;
    logic shift_left, shift_signed;
    logic [ISSUE_DEPTH-1:0][SIZE_BITS-1:0] ends;

    request_t admitted [INPUT_PORTS];
    issue_count_t retained_issue_index [ISSUE_DEPTH], admission_index [INPUT_PORTS];
    result_count_t completion_index [ISSUE_DEPTH];

    function automatic logic fits_signed(input logic [31:0] value, input int bits);
        logic signed [31:0] prefix;
        prefix = $signed(value) >>> (bits - 1);
        return prefix == 32'sd0 || prefix == -32'sd1;
    endfunction

    if ((MODE != DYNAMIC && MODE != FIRST_FIT && MODE != SCALAR && MODE != FIXED) ||
        (MODE == FIXED && (FIXED_SLICES < 1 || FIXED_SLICES > SLICES)) ||
        SLICE_WIDTH < 1 || (32 % SLICE_WIDTH != 0) || LANES < 1 || THREADS < 1 ||
        TAG_WIDTH < 1 || ISSUE_DEPTH < 1 || RESULT_DEPTH < 1 || INPUT_PORTS < 1 ||
        OUTPUT_PORTS < 1 || OUTPUT_PORTS > RESULT_DEPTH) begin : gen_invalid_configuration
        initial $fatal(1, "Invalid NEXUS backend configuration");
    end

    function automatic size_t execution_length(
        input logic [31:0] a, b, input logic [3:0] op, input logic error, input size_t minimum
    );
        size_t length;
        length = size_t'(SLICES);
        if (!error) begin
            case (op)
                SLL, SRL, SRA: length = 0;
                ADD, SUB, AND_, OR_, XOR_: begin
                    if (MODE == FIXED) begin
                        if ((minimum <= size_t'(FIXED_SLICES)) &&
                            fits_signed(a, FIXED_SLICES * SLICE_WIDTH) &&
                            fits_signed(b, FIXED_SLICES * SLICE_WIDTH)) begin
                            length = size_t'(FIXED_SLICES);
                        end
                    end else if (MODE != SCALAR) begin
                        for (int candidate = SLICES - 1; candidate >= 1; --candidate) begin
                            if ((minimum <= size_t'(candidate)) &&
                                fits_signed(a, candidate * SLICE_WIDTH) &&
                                fits_signed(b, candidate * SLICE_WIDTH)) begin
                                length = size_t'(candidate);
                            end
                        end
                    end
                end
                default: length = size_t'(SLICES);
            endcase
        end
        return length;
    endfunction

    function automatic logic [31:0] reverse_bits(input logic [31:0] value);
        for (int bit_index = 0; bit_index < 32; ++bit_index) begin
            reverse_bits[bit_index] = value[31 - bit_index];
        end
    endfunction

    assign idle = (issue_count == 0) && (result_count == 0);
    assign result_credits = result_count_t'(RESULT_DEPTH) - result_count
                          + result_count_t'(retire_count);
    for (genvar i = 0; i < ISSUE_DEPTH; ++i) begin : gen_pending
        assign pending[i] = i < int'(issue_count);
        assign lengths[i] = issue_q[i].length;
        assign aligned_a[i] = (MODE == SCALAR) ? issue_q[i].a
                            : issue_q[i].a << (int'(starts[i]) * SLICE_WIDTH);
        assign aligned_b[i] = (MODE == SCALAR) ? issue_q[i].b
                            : issue_q[i].b << (int'(starts[i]) * SLICE_WIDTH);
        assign routed_opcode[i] = issue_q[i].error ? 3'b111 :
            ((issue_q[i].op == SLT || issue_q[i].op == SLTU) ? SUB[2:0] : issue_q[i].op[2:0]);
    end

    nexus_allocator #(
        .LANES(LANES), .SLICES(SLICES), .DEPTH(ISSUE_DEPTH), .RESULT_DEPTH(RESULT_DEPTH),
        .BEST_FIT(MODE == DYNAMIC)
    ) allocator (
        .valid(pending), .length(lengths), .credits(result_credits),
        .grant(grant), .lane(destinations), .start(starts), .end_slice(ends), .used(used),
        .lane_stall(lane_stall), .credit_stall(credit_stall), .shift_stall(shift_stall)
    );

    always_comb begin
        shift_operand = '0;
        shift_amount = '0;
        shift_left = 0;
        shift_signed = 0;
        for (int i = 0; i < ISSUE_DEPTH; ++i) begin
            if (grant[i] && lengths[i] == 0) begin
                shift_operand |= issue_q[i].a;
                shift_amount |= issue_q[i].b[4:0];
                shift_left |= issue_q[i].op == SLL;
                shift_signed |= issue_q[i].op == SRA;
            end
        end
    end

    assign shift_input = shift_left ? reverse_bits(shift_operand) : shift_operand;
    assign shift_right = 32'($signed({shift_signed && shift_input[31], shift_input}) >>> shift_amount);
    assign shift_result = shift_left ? reverse_bits(shift_right) : shift_right;

    for (genvar lane_index = 0; lane_index < LANES; ++lane_index) begin : gen_lane
        // Allocated regions are disjoint, so each destination has at most one driver.
        for (genvar slot = 0; slot < SLICES; ++slot) begin : gen_route
            always_comb begin
                lane_a[lane_index][slot] = '0;
                lane_b[lane_index][slot] = '0;
                lane_op[lane_index][slot] = '0;
                join_previous[lane_index][slot] = 0;
                for (int i = 0; i < ISSUE_DEPTH; ++i) begin
                    logic selected;
                    selected = grant[i] && (destinations[i] == LANE_BITS'(lane_index)) &&
                        ((MODE == SCALAR) ? (lengths[i] != 0)
                         : ((starts[i] <= size_t'(slot)) && (size_t'(slot) < ends[i])));
                    lane_a[lane_index][slot] |= selected
                        ? aligned_a[i][slot * SLICE_WIDTH +: SLICE_WIDTH] : '0;
                    lane_b[lane_index][slot] |= selected
                        ? aligned_b[i][slot * SLICE_WIDTH +: SLICE_WIDTH] : '0;
                    lane_op[lane_index][slot] |= selected ? routed_opcode[i] : '0;
                    join_previous[lane_index][slot] |= selected && (MODE != SCALAR)
                                                      && (starts[i] != size_t'(slot));
                end
            end
        end
        if (MODE == SCALAR) begin : gen_scalar
            logic carry_out;
            alu_slice #(.WIDTH(32)) alu (
                .a(lane_a[lane_index]), .b(lane_b[lane_index]),
                .opcode(lane_op[lane_index][0]),
                .carry_in(!join_previous[lane_index][0] && (lane_op[lane_index][0] == SUB[2:0])),
                .result(lane_result[lane_index]), .carry_out(carry_out)
            );
            assign lane_carry[lane_index] = SLICES'(carry_out) << (SLICES - 1);
        end else begin : gen_packed
            partitionable_lane #(.SLICE_WIDTH(SLICE_WIDTH), .SLICES(SLICES)) alu (
                .a(lane_a[lane_index]), .b(lane_b[lane_index]), .opcode(lane_op[lane_index]),
                .join_previous(join_previous[lane_index]),
                .result(lane_result[lane_index]), .carry(lane_carry[lane_index])
            );
        end
    end

    always_comb begin
        logic [31:0] wrapped;
        logic carry_out;
        logic extend_bit;
        logic [SLICE_INDEX_BITS-1:0] final_slice;
        wrapped = '0;
        carry_out = 0;
        extend_bit = 0;
        final_slice = 0;
        for (int i = 0; i < ISSUE_DEPTH; ++i) begin
            completed[i] = '{value: '0, thread_id: issue_q[i].thread_id,
                             tag: issue_q[i].tag, error: issue_q[i].error};
            if (grant[i] && !issue_q[i].error) begin
                if (lengths[i] == 0) begin
                    completed[i].value = shift_result;
                end else begin
                    final_slice = SLICE_INDEX_BITS'(ends[i] - 1'b1);
                    if (MODE == SCALAR) begin
                        carry_out = lane_carry[destinations[i]][SLICES-1];
                        wrapped = lane_result[destinations[i]];
                    end else begin
                        carry_out = 1'(lane_carry[destinations[i]] >> final_slice);
                        wrapped = lane_result[destinations[i]] >> (int'(starts[i]) * SLICE_WIDTH);
                    end
                    case (issue_q[i].op)
                        SLT: completed[i].value = 32'((issue_q[i].a[31] != issue_q[i].b[31])
                                                   ? issue_q[i].a[31] : !carry_out);
                        SLTU: completed[i].value = 32'(!carry_out);
                        default: begin
                            completed[i].value = wrapped;
                            if (MODE != SCALAR) begin
                                for (int size = 1; size < SLICES; ++size) begin
                                    if (lengths[i] == size_t'(size)) begin
                                        // Carry into the first omitted bit gives the signed wide result.
                                        extend_bit = (issue_q[i].op == ADD || issue_q[i].op == SUB)
                                            ? (issue_q[i].a[31] ^ issue_q[i].b[31] ^
                                               (issue_q[i].op == SUB) ^ carry_out)
                                            : wrapped[size * SLICE_WIDTH - 1];
                                        for (int bit_index = 0; bit_index < 32; ++bit_index) begin
                                            if (bit_index >= size * SLICE_WIDTH) begin
                                                completed[i].value[bit_index] = extend_bit;
                                            end
                                        end
                                    end
                                end
                            end
                        end
                    endcase
                end
            end
        end
    end

    always_comb begin
        out_valid = '0;
        out_error = '0;
        out_result = '0;
        out_thread = '0;
        out_tag = '0;
        retire_count = '0;
        for (int port_index = 0; port_index < OUTPUT_PORTS; ++port_index) begin
            if (!reset && (port_index < int'(result_count))) begin
                out_valid[port_index] = 1;
                out_error[port_index] = result_q[port_index].error;
                out_result[port_index] = result_q[port_index].value;
                out_thread[port_index] = result_q[port_index].thread_id;
                out_tag[port_index] = result_q[port_index].tag;
                if (out_ready) retire_count = retire_count + 1'b1;
            end
        end
    end

    always_comb begin
        next_busy = busy;
        next_issue_count = '0;
        next_result_count = result_count - result_count_t'(retire_count);
        in_ready = '0;
        ingress_stall = 0;

        for (int i = 0; i < RESULT_DEPTH; ++i) begin
            if (i < int'(retire_count)) begin
                next_busy[result_q[i].thread_id] = 0;
            end
        end
        for (int i = 0; i < ISSUE_DEPTH; ++i) begin
            retained_issue_index[i] = next_issue_count;
            completion_index[i] = next_result_count;
            if (grant[i]) begin
                next_result_count = next_result_count + 1'b1;
            end else if (pending[i]) begin
                next_issue_count = next_issue_count + 1'b1;
            end
        end
        for (int p = 0; p < INPUT_PORTS; ++p) begin
            admission_index[p] = next_issue_count;
            admitted[p] = '{a: in_a[p], b: in_b[p], op: in_opcode[p], length: '0,
                            thread_id: in_thread[p], tag: in_tag[p],
                            error: (in_opcode[p] > SRA) || (int'(in_min_slices[p]) > SLICES)};
            admitted[p].length = execution_length(in_a[p], in_b[p], in_opcode[p],
                                                 admitted[p].error, in_min_slices[p]);
            if (!reset && (int'(in_thread[p]) < THREADS) &&
                !next_busy[in_thread[p]] && (int'(next_issue_count) < ISSUE_DEPTH)) begin
                in_ready[p] = 1;
                if (in_valid[p]) begin
                    next_issue_count = next_issue_count + 1'b1;
                    next_busy[in_thread[p]] = 1;
                end
            end
            if (in_valid[p] && !in_ready[p]) ingress_stall = 1;
        end
    end

    // Each compaction rank is unique among the surviving entries and new writes.
    for (genvar slot = 0; slot < ISSUE_DEPTH; ++slot) begin : gen_issue_write
        always_comb begin
            issue_next[slot] = '0;
            for (int i = 0; i < ISSUE_DEPTH; ++i) begin
                issue_next[slot] |= (pending[i] && !grant[i] &&
                    (retained_issue_index[i] == issue_count_t'(slot))) ? issue_q[i] : '0;
            end
            for (int p = 0; p < INPUT_PORTS; ++p) begin
                issue_next[slot] |= (in_ready[p] && in_valid[p] &&
                    (admission_index[p] == issue_count_t'(slot))) ? admitted[p] : '0;
            end
        end
    end

    for (genvar slot = 0; slot < RESULT_DEPTH; ++slot) begin : gen_result_write
        always_comb begin
            result_next[slot] = '0;
            for (int i = slot; i < RESULT_DEPTH; ++i) begin
                result_next[slot] |= ((i < int'(result_count)) &&
                    (retire_count == retire_count_t'(i - slot)) &&
                    (i - slot <= OUTPUT_PORTS)) ? result_q[i] : '0;
            end
            for (int i = 0; i < ISSUE_DEPTH; ++i) begin
                result_next[slot] |= (grant[i] && (completion_index[i] == result_count_t'(slot)))
                                    ? completed[i] : '0;
            end
        end
    end

    always_ff @(posedge clk) begin
        if (reset) begin
            issue_count <= '0;
            result_count <= '0;
            busy <= '0;
        end else begin
            issue_count <= next_issue_count;
            result_count <= next_result_count;
            busy <= next_busy;
            issue_q <= issue_next;
            result_q <= result_next;
        end
    end

    always_ff @(posedge clk) begin
        if (reset || stats_clear) begin
            cycles <= '0;
            retired <= '0;
            used_slices <= '0;
            occupied_lane_slices <= '0;
            width_histogram <= '0;
            stall_cycles <= '0;
            occupancy_sum <= '0;
            occupancy_peak <= '0;
        end else if (stats_enable) begin
            logic [USE_BITS-1:0] active, occupied;
            issue_count_t widths [SLICES];
            active = '0;
            occupied = '0;
            widths = '{default: '0};
            for (int lane_index = 0; lane_index < LANES; ++lane_index) begin
                active = active + USE_BITS'(used[lane_index]);
                if (used[lane_index] != 0) occupied = occupied + USE_BITS'(SLICES);
            end
            for (int size = 1; size <= SLICES; ++size) begin
                for (int i = 0; i < ISSUE_DEPTH; ++i) begin
                    if (grant[i] && lengths[i] == size_t'(size)) begin
                        widths[size-1] = widths[size-1] + 1'b1;
                    end
                end
            end
            cycles <= cycles + 1'b1;
            retired <= retired + 64'(retire_count);
            used_slices <= used_slices + 64'(active);
            occupied_lane_slices <= occupied_lane_slices + 64'(occupied);
            for (int size = 0; size < SLICES; ++size) begin
                width_histogram[size] <= width_histogram[size] + 64'(widths[size]);
            end
            stall_cycles[0] <= stall_cycles[0] + 64'(lane_stall);
            stall_cycles[1] <= stall_cycles[1] + 64'(credit_stall);
            stall_cycles[2] <= stall_cycles[2] + 64'(shift_stall);
            stall_cycles[3] <= stall_cycles[3] + 64'(ingress_stall);
            stall_cycles[4] <= stall_cycles[4] + 64'(!out_ready && (result_count != 0));
            occupancy_sum[0] <= occupancy_sum[0] + 64'(issue_count);
            occupancy_sum[1] <= occupancy_sum[1] + 64'(result_count);
            if (64'(issue_count) > occupancy_peak[0]) occupancy_peak[0] <= 64'(issue_count);
            if (64'(result_count) > occupancy_peak[1]) occupancy_peak[1] <= 64'(result_count);
        end
    end
endmodule

module nexus_allocator #(
    parameter int LANES = 2,
    parameter int SLICES = 4,
    parameter int DEPTH = 8,
    parameter int RESULT_DEPTH = 8,
    parameter bit BEST_FIT = 1,
    localparam int LENGTH_BITS = $clog2(SLICES + 1),
    localparam int LANE_BITS = (LANES > 1) ? $clog2(LANES) : 1,
    localparam int CREDIT_BITS = $clog2(RESULT_DEPTH + 1)
)(
    input  logic [DEPTH-1:0]                  valid,
    input  logic [DEPTH-1:0][LENGTH_BITS-1:0] length,
    input  logic [CREDIT_BITS-1:0]            credits,
    output logic [DEPTH-1:0]                  grant,
    output logic [DEPTH-1:0][LANE_BITS-1:0]   lane,
    output logic [DEPTH-1:0][LENGTH_BITS-1:0] start,
    output logic [DEPTH-1:0][LENGTH_BITS-1:0] end_slice,
    output logic [LANES-1:0][LENGTH_BITS-1:0] used,
    output logic                         lane_stall, credit_stall, shift_stall
);
    typedef logic [LENGTH_BITS-1:0] length_t;
    typedef logic [LANE_BITS-1:0] lane_t;
    typedef logic [$clog2(DEPTH + 1)-1:0] count_t;

    logic [DEPTH-1:0] eligible, lane_blocked, shift_blocked, length_in_range;
    length_t latest_start [DEPTH];
    // Fit limits depend only on request lengths, outside the age-ordered scan.
    for (genvar i = 0; i < DEPTH; ++i) begin : gen_fit_limit
        assign latest_start[i] = length_t'(SLICES) - length[i];
        if (length_t'(SLICES) == length_t'('1)) begin : gen_all_lengths
            assign length_in_range[i] = 1;
        end else begin : gen_check_length
            assign length_in_range[i] = length[i] <= length_t'(SLICES);
        end
    end

    always_comb begin
        logic shift_used;
        length_t occupied [LANES];
        length_t next_end [LANES];
        logic found;
        lane_t destination;
        length_t offset;
        length_t chosen_end;

        eligible = '0;
        lane_blocked = '0;
        shift_blocked = '0;
        lane = '0;
        start = '0;
        end_slice = '0;
        occupied = '{default: '0};
        next_end = '{default: '0};
        shift_used = 0;
        found = 0;
        destination = '0;
        offset = '0;
        chosen_end = '0;

        // The compact issue queue supplies a valid prefix. Speculative tail placements
        // cannot affect older requests. Mask them before grants and accounting.
        for (int i = 0; i < DEPTH; ++i) begin
            if (length[i] == 0) begin
                eligible[i] = !shift_used;
                shift_blocked[i] = shift_used;
                shift_used = 1;
            end else begin
                found = 0;
                offset = '0;
                chosen_end = '0;
                for (int slot = 0; slot < LANES; ++slot) begin
                    next_end[slot] = occupied[slot] + length[i];
                    if (length_in_range[i] && (occupied[slot] <= latest_start[i]) &&
                        (!found || (BEST_FIT && (occupied[slot] > offset)))) begin
                        found = 1;
                        destination = lane_t'(slot);
                        offset = occupied[slot];
                        chosen_end = next_end[slot];
                    end
                end
                eligible[i] = found;
                lane_blocked[i] = !found;
                lane[i] = destination;
                start[i] = offset;
                end_slice[i] = chosen_end;
                for (int slot = 0; slot < LANES; ++slot) begin
                    if (found && destination == lane_t'(slot)) begin
                        occupied[slot] = next_end[slot];
                    end
                end
            end
        end
    end

    always_comb begin
        count_t earlier;
        logic has_credit;

        grant = '0;
        used = '0;
        lane_stall = 0;
        credit_stall = 0;
        shift_stall = 0;
        earlier = '0;
        has_credit = 0;
        for (int i = 0; i < DEPTH; ++i) begin
            has_credit = int'(earlier) < int'(credits);
            grant[i] = valid[i] && eligible[i] && has_credit;
            lane_stall |= valid[i] && lane_blocked[i] && has_credit;
            credit_stall |= valid[i] && !has_credit;
            shift_stall |= valid[i] && shift_blocked[i] && has_credit;
            earlier = earlier + count_t'(valid[i] && eligible[i]);
            for (int slot = 0; slot < LANES; ++slot) begin
                if (grant[i] && lane[i] == lane_t'(slot) && length[i] != 0) begin
                    used[slot] = end_slice[i];
                end
            end
        end
    end
endmodule

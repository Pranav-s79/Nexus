`timescale 1ns/1ps
// Gate-level check for nexus_backend, run by fpga/gate_check.tcl against the synthesized netlist.
// Random pairs issue together, so placements share lanes. Reference is plain SV arithmetic.
module tb;
    logic clk = 0, reset = 1;
    logic [1:0] in_valid = 0, in_ready, out_valid, out_error;
    logic [31:0] a0 = 0, b0 = 0, a1 = 0, b1 = 0, r0, r1;
    logic [3:0] op0 = 0, op1 = 0;
    logic [2:0] t0, t1;
    logic [17:0] g0, g1;
    int bad = 0, done = 0;
    always #50 clk = !clk;
    nexus_backend dut(.clk(clk), .reset(reset), .in_valid(in_valid), .in_ready(in_ready),
        .\in_a[0] (a0), .\in_a[1] (a1), .\in_b[0] (b0), .\in_b[1] (b1),
        .\in_opcode[0] (op0), .\in_opcode[1] (op1),
        .\in_min_slices[0] (3'd0), .\in_min_slices[1] (3'd0),
        .\in_thread[0] (3'd0), .\in_thread[1] (3'd1), .\in_tag[0] (18'd0), .\in_tag[1] (18'd1),
        .out_ready(1'b1), .out_valid(out_valid), .out_error(out_error),
        .\out_result[0] (r0), .\out_result[1] (r1), .\out_thread[0] (t0), .\out_thread[1] (t1),
        .\out_tag[0] (g0), .\out_tag[1] (g1), .stats_enable(1'b0), .stats_clear(1'b0));
    function automatic logic [31:0] model(input logic [3:0] op, input logic [31:0] a, b);
        case (op)
            0: return a + b;
            1: return a - b;
            2: return a & b;
            3: return a | b;
            4: return a ^ b;
            5: return 32'($signed(a) < $signed(b));
            6: return 32'(a < b);
            7: return a << b[4:0];
            8: return a >> b[4:0];
            default: return $signed(a) >>> b[4:0];
        endcase
    endfunction
    function automatic logic [31:0] narrow();
        int w = 8 * $urandom_range(1, 4);
        logic signed [31:0] v = $urandom() << (32 - w);
        return v >>> (32 - w);
    endfunction
    task check(input logic [2:0] t, input logic [31:0] got);
        logic [31:0] want = t == 0 ? model(op0, a0, b0) : model(op1, a1, b1);
        done++;
        if (got !== want) begin
            bad++;
            if (bad <= 5) $display("FAIL thread %0d got=%08x want=%08x ops %0d/%0d", t, got, want, op0, op1);
        end
    endtask
    initial begin
        repeat (20) @(negedge clk); reset = 0;
        repeat (3000) begin
            int seen = 0, guard = 0;
            @(negedge clk);
            op0 = 4'($urandom_range(0, 9)); op1 = 4'($urandom_range(0, 9));
            a0 = narrow(); b0 = narrow(); a1 = narrow(); b1 = narrow();
            in_valid = 2'b11;
            if (in_ready !== 2'b11) $display("FAIL not ready");
            @(negedge clk); in_valid = 0;
            while (seen < 2 && guard < 20) begin
                if (out_valid[0]) begin check(t0, r0); seen++; end
                if (out_valid[1]) begin check(t1, r1); seen++; end
                guard++;
                @(negedge clk);
            end
        end
        $display("%s random: %0d results, %0d wrong", bad == 0 && done == 6000 ? "ok  " : "FAIL", done, bad);
        $finish;
    end
endmodule

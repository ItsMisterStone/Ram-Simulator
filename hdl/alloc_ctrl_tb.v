`timescale 1ns/1ps

module alloc_ctrl_tb;

    localparam ALLOC = 1'b0, FREE = 1'b1;

    reg         clk = 0, rst = 1, start = 0, op = 0;
    reg  [15:0] pid_in = 0;
    reg  [10:0] size_in = 0;
    wire        done, success, overflow;
    wire [10:0] addr;

    integer checks = 0, errors = 0;

    alloc_ctrl dut (
        .clk(clk), .rst(rst), .start(start), .op(op),
        .pid_in(pid_in), .size_in(size_in),
        .done(done), .success(success), .addr(addr), .overflow(overflow)
    );

    always #5 clk = ~clk;   // 10 ns clock

    // Send one request, wait for done, compare with the expected result.
    task do_op;
        input        o;
        input [15:0] p;
        input [10:0] s;
        input        exp_ok;
        input [10:0] exp_addr;
        integer      t;
        begin
            @(negedge clk);
            op = o; pid_in = p; size_in = s; start = 1;
            @(negedge clk);
            start = 0;
            t = 0;
            while (!done && t < 1000) begin
                @(negedge clk);
                t = t + 1;
            end
            checks = checks + 1;
            if (t >= 1000) begin
                errors = errors + 1;
                $display("FAIL (timeout) %s P%0d %0d", o ? "FREE " : "ALLOC", p, s);
            end else if (success !== exp_ok || (exp_ok && addr !== exp_addr)) begin
                errors = errors + 1;
                $display("FAIL %s P%0d %0d -> ok=%b addr=%0d  (expected ok=%b addr=%0d)",
                         o ? "FREE " : "ALLOC", p, s, success, addr, exp_ok, exp_addr);
            end else begin
                $display("ok   %s P%0d %0d -> ok=%b addr=%0d",
                         o ? "FREE " : "ALLOC", p, s, success, addr);
            end
        end
    endtask

    initial begin
        rst = 1;
        repeat (3) @(negedge clk);
        rst = 0;
        repeat (2) @(negedge clk);

        //        op     pid size  ok  addr
        do_op(ALLOC,  1, 100, 1,   0);   //  1  P1 [0,100)
        do_op(ALLOC,  2, 200, 1, 100);   //  2  P2 [100,300)
        do_op(ALLOC,  3,  50, 1, 300);   //  3  P3 [300,350)
        do_op(FREE,   2,   0, 1, 100);   //  4  hole [100,300)
        do_op(ALLOC,  4, 150, 1, 100);   //  5  P4 [100,250), split: free [250,300)
        do_op(ALLOC,  5,  60, 1, 350);   //  6  hole 50 too small -> tail
        do_op(FREE,   1,   0, 1,   0);   //  7  free [0,100), no merge
        do_op(FREE,   4,   0, 1, 100);   //  8  merges left AND right -> [0,300)
        do_op(ALLOC,  6, 300, 1,   0);   //  9  exact fit, no split
        do_op(FREE,   6,   0, 1,   0);   // 10  free [0,300) again
        do_op(FREE,   3,   0, 1, 300);   // 11  merges left -> [0,350)
        do_op(ALLOC,  7, 351, 1, 410);   // 12  [0,350) too small -> tail at 410
        do_op(ALLOC,  8, 350, 1,   0);   // 13  exact fit
        do_op(FREE,   5,   0, 1, 350);   // 14  hole [350,410), no merge
        do_op(ALLOC,  9,  61, 1, 761);   // 15  hole 60 too small -> tail at 761
        do_op(ALLOC, 10,1000, 0,   0);   // 16  too big -> FAIL
        do_op(FREE,  99,   0, 0,   0);   // 17  unknown pid -> FAIL
        do_op(ALLOC, 11,  60, 1, 350);   // 18  exact fit in hole
        do_op(ALLOC, 12, 202, 1, 822);   // 19  exact fit, memory now full
        do_op(ALLOC, 13,   1, 0,   0);   // 20  full -> FAIL
        do_op(FREE,  12,   0, 1, 822);   // 21  free the tail
        do_op(FREE,   8,   0, 1,   0);   // 22  free [0,350), no merge
        do_op(ALLOC, 14, 200, 1,   0);   // 23  First Fit: big low hole beats small high one
        do_op(ALLOC, 15, 150, 1, 200);   // 24  exact fit in remaining hole

        // overflow flag must never have been raised
        checks = checks + 1;
        if (overflow !== 1'b0) begin
            errors = errors + 1;
            $display("FAIL overflow flag is set");
        end

        $display("----------------------------------------");
        $display("%0d checks, %0d errors", checks, errors);
        if (errors == 0) $display("ALL TESTS PASSED");
        else             $display("SOME TESTS FAILED");
        $stop;
    end

endmodule
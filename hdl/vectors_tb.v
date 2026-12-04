`timescale 1ns/1ps

// Replays vectors_in.txt through the controller and writes hw_results.txt.
// Each input line:  op pid size     (op 0 = ALLOC, 1 = FREE)
// Each output line: success addr
module vectors_tb;

    reg         clk = 0, rst = 1, start = 0, op = 0;
    reg  [15:0] pid_in = 0;
    reg  [10:0] size_in = 0;
    wire        done, success, overflow;
    wire [10:0] addr;

    integer fin, fout, r, n, t;
    integer v_op, v_pid, v_size;

    alloc_ctrl dut (
        .clk(clk), .rst(rst), .start(start), .op(op),
        .pid_in(pid_in), .size_in(size_in),
        .done(done), .success(success), .addr(addr), .overflow(overflow)
    );

    always #5 clk = ~clk;

    initial begin
        fin  = $fopen("vectors_in.txt", "r");
        fout = $fopen("hw_results.txt", "w");
        if (fin == 0 || fout == 0) begin
            $display("ERROR: cannot open vector files (start ModelSim in the hdl folder)");
            $stop;
        end

        rst = 1;
        repeat (3) @(negedge clk);
        rst = 0;
        repeat (2) @(negedge clk);

        n = 0;
        r = $fscanf(fin, "%d %d %d\n", v_op, v_pid, v_size);
        while (r == 3) begin
            @(negedge clk);
            op = v_op[0]; pid_in = v_pid; size_in = v_size; start = 1;
            @(negedge clk);
            start = 0;
            t = 0;
            while (!done && t < 1000) begin
                @(negedge clk);
                t = t + 1;
            end
            if (t >= 1000) $display("TIMEOUT at vector %0d", n + 1);
            $fdisplay(fout, "%0d %0d", success, addr);
            n = n + 1;
            r = $fscanf(fin, "%d %d %d\n", v_op, v_pid, v_size);
        end

        $fclose(fin);
        $fclose(fout);
        $display("Replayed %0d vectors, overflow flag = %b", n, overflow);
        $stop;
    end

endmodule
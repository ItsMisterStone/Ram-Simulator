// First Fit memory allocation controller (block table).
// ALLOC: lowest-address free block with size >= request (ties impossible: starts are unique).
// FREE : frees the block owned by pid and coalesces with free neighbours.
// pid 0 means "free block", so real process ids must be >= 1.

module alloc_ctrl #(
    parameter N     = 64,     // number of table slots (max blocks)
    parameter W     = 11,     // bits for addresses/sizes (must hold TOTAL)
    parameter PW    = 16,     // bits for pid
    parameter TOTAL = 1024    // total memory units
)(
    input               clk,
    input               rst,
    input               start,     // 1-clock pulse to begin a request
    input               op,        // 0 = ALLOC, 1 = FREE
    input  [PW-1:0]     pid_in,
    input  [W-1:0]      size_in,   // ignored for FREE
    output reg          done,      // 1-clock pulse when finished
    output reg          success,   // valid when done=1
    output reg [W-1:0]  addr,      // valid when done=1 and success=1
    output reg          overflow   // sticky: table had no spare slot for a split
);

    localparam OP_ALLOC = 1'b0;
    localparam OP_FREE  = 1'b1;

    localparam IDLE = 3'd0, SEARCH = 3'd1, SELECT = 3'd2,
               UPDATE = 3'd3, DONE = 3'd4;

    // block table
    reg          b_valid [0:N-1];
    reg [W-1:0]  b_start [0:N-1];
    reg [W-1:0]  b_size  [0:N-1];
    reg [PW-1:0] b_pid   [0:N-1];

    reg [2:0]    state;
    reg          op_r;
    reg [PW-1:0] pid_r;
    reg [W-1:0]  size_r;

    integer      idx;
    reg          found, spare_found;
    integer      best_idx, spare_idx;
    reg [W-1:0]  best_start;

    // temporaries used only inside UPDATE (blocking)
    integer      j, k;
    reg          left_found, right_found;
    integer      left_idx, right_idx, keep_idx;
    reg [W-1:0]  cur_start, cur_end, new_start, new_size;

    always @(posedge clk) begin
        if (rst) begin
            state <= IDLE; done <= 0; success <= 0; addr <= 0; overflow <= 0;
            idx <= 0; found <= 0; spare_found <= 0;
            for (k = 0; k < N; k = k + 1) begin
                b_valid[k] <= 0; b_start[k] <= 0; b_size[k] <= 0; b_pid[k] <= 0;
            end
            b_valid[0] <= 1;          // one big free block at the start
            b_size[0]  <= TOTAL;
        end else begin
            done <= 0;
            case (state)

            IDLE: if (start) begin
                op_r <= op; pid_r <= pid_in; size_r <= size_in;
                idx <= 0; found <= 0; spare_found <= 0;
                state <= SEARCH;
            end

            SEARCH: begin
                if (op_r == OP_ALLOC) begin
                    if (b_valid[idx] && b_pid[idx] == 0 && b_size[idx] >= size_r &&
                        (!found || b_start[idx] < best_start)) begin
                        found <= 1; best_idx <= idx; best_start <= b_start[idx];
                    end
                end else begin
                    if (b_valid[idx] && b_pid[idx] == pid_r) begin
                        found <= 1; best_idx <= idx;
                    end
                end
                if (!b_valid[idx] && !spare_found) begin
                    spare_found <= 1; spare_idx <= idx;
                end
                if (idx == N-1) state <= SELECT;
                else            idx <= idx + 1;
            end

            SELECT: begin
                if (pid_r == 0 || !found || (op_r == OP_ALLOC && size_r == 0)) begin
                    success <= 0; addr <= 0; state <= DONE;
                end else if (op_r == OP_ALLOC && b_size[best_idx] > size_r && !spare_found) begin
                    success <= 0; addr <= 0; overflow <= 1; state <= DONE;
                end else begin
                    state <= UPDATE;
                end
            end

            UPDATE: begin
                if (op_r == OP_ALLOC) begin
                    b_pid[best_idx] <= pid_r;
                    if (b_size[best_idx] > size_r) begin      // split remainder
                        b_size[best_idx]    <= size_r;
                        b_valid[spare_idx]  <= 1;
                        b_start[spare_idx]  <= b_start[best_idx] + size_r;
                        b_size[spare_idx]   <= b_size[best_idx] - size_r;
                        b_pid[spare_idx]    <= 0;
                    end
                    addr <= b_start[best_idx];
                    success <= 1;
                end else begin                                // FREE + coalesce
                    cur_start = b_start[best_idx];
                    cur_end   = b_start[best_idx] + b_size[best_idx];
                    left_found = 0; right_found = 0; left_idx = 0; right_idx = 0;
                    for (j = 0; j < N; j = j + 1) begin
                        if (b_valid[j] && b_pid[j] == 0) begin
                            if (b_start[j] + b_size[j] == cur_start) begin
                                left_found = 1; left_idx = j;
                            end
                            if (b_start[j] == cur_end) begin
                                right_found = 1; right_idx = j;
                            end
                        end
                    end
                    new_start = left_found ? b_start[left_idx] : cur_start;
                    new_size  = b_size[best_idx]
                              + (left_found  ? b_size[left_idx]  : 0)
                              + (right_found ? b_size[right_idx] : 0);
                    keep_idx  = left_found ? left_idx : best_idx;

                    if (left_found)  b_valid[best_idx]  <= 0;
                    if (right_found) b_valid[right_idx] <= 0;
                    b_start[keep_idx] <= new_start;
                    b_size[keep_idx]  <= new_size;
                    b_pid[keep_idx]   <= 0;
                    addr <= cur_start;
                    success <= 1;
                end
                state <= DONE;
            end

            DONE: begin
                done  <= 1;
                state <= IDLE;
            end

            default: state <= IDLE;
            endcase
        end
    end
endmodule
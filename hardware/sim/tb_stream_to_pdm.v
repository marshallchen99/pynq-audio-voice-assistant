`timescale 1ns / 1ps
// ============================================================================
// tb_stream_to_pdm.v -- self-checking testbench for rtl/stream_to_pdm.v
// (runs standalone on Icarus Verilog without Vivado)
//
//  Drives N 16-bit words through the AXI4-Stream slave (tvalid always high,
//  tlast on the final word) and checks:
//   1. sample the serial PWM output MSB-first at the middle of each full slot;
//   2. in steady state a new word is accepted exactly every 16*CYCLES_PER_PULSE
//      clocks (back-pressure via tready = ~en | ser_done);
//   3. audio_shutdown (amplifier enable) drops one clock into the last bit.
//
//  Observed and documented (not changed in RTL): the very last bit of a
//  transfer has only one clock with the amplifier enabled. Check it separately
//  at ser_done; the PWM pin itself may hold the last value after shutdown.
// ============================================================================
module tb_stream_to_pdm;
    localparam integer CPP = 25;           // CYCLES_PER_PULSE used on the board
    localparam integer N   = 12;

    reg clk = 1'b0, rst_n = 1'b0;
    reg  [15:0] tdata = 16'h0;
    reg         tvalid = 1'b0, tlast = 1'b0;
    wire        tready, pwm, amp_en;

    always #5 clk = ~clk;

    stream_to_pdm #(.CYCLES_PER_PULSE(CPP)) dut (
        .clk(clk), .rst_n(rst_n),
        .s_axis_tdata(tdata), .s_axis_tvalid(tvalid),
        .s_axis_tready(tready), .s_axis_tlast(tlast),
        .pwm_audio_o(pwm), .audio_shutdown(amp_en)
    );

    reg [15:0] words [0:N-1];
    integer i, errors = 0;
    initial for (i = 0; i < N; i = i + 1) words[i] = 16'h1357 * (i + 3) ^ (16'hA5A5 >> i);

    // ---- AXIS source ----
    integer idx = 0;
    integer hs_time [0:N-1];
    integer cyc = 0;
    always @(posedge clk) cyc <= cyc + 1;
    always @(posedge clk) begin
        if (rst_n) begin
            if (tvalid && tready) begin
                hs_time[idx] = cyc;
                idx = idx + 1;
            end
            if (idx < N) begin
                tvalid <= 1'b1; tdata <= words[idx]; tlast <= (idx == N - 1);
            end else begin
                tvalid <= 1'b0; tlast <= 1'b0;
            end
        end
    end

    // ---- serial output capture: sample the middle of every bit slot ----
    reg [N*16-1:0] cap;
    integer nbits = 0, slot = 0;
    always @(negedge clk) begin
        if (dut.ps_en_int && dut.ps_cnt_clk == CPP / 2) begin
            // slot 0 is the idle slot before the first word is loaded
            if (slot > 0 && nbits < N * 16) begin
                cap[N*16-1 - nbits] = pwm;
                nbits = nbits + 1;
            end
            slot = slot + 1;
        end
    end

    integer w, gap;
    reg [15:0] got_w;
    initial begin
        repeat (10) @(posedge clk);
        @(negedge clk);
        rst_n = 1'b1;
        wait (idx == N);
        @(posedge dut.ser_done);
        @(negedge clk);
        if (amp_en !== 1'b1 || pwm !== words[N-1][0]) $fatal(1, "Final LSB not presented with amp enabled");
        @(negedge clk);
        if (amp_en !== 1'b0) $fatal(1, "Expected amp disable one clock into final LSB");
        repeat (100) @(posedge clk);

        // 1. Full slots only; never substitute an expected bit into the observation.
        if (nbits != N*16-1 || cap[N*16-1 - 16*(N-1) -: 15] !== words[N-1][15:1])
            $fatal(1, "Wrong slot count or final word prefix");
        for (w = 0; w < N-1; w = w + 1) begin
            got_w = cap[N*16-1 - 16*w -: 16];
            if (got_w !== words[w]) begin
                errors = errors + 1;
                $display("  word %0d: serial out %h, expected %h", w, got_w, words[w]);
            end
        end
        // 2. steady-state acceptance interval
        for (w = 2; w < N; w = w + 1) begin
            gap = hs_time[w] - hs_time[w-1];
            if (gap != 16 * CPP) begin
                errors = errors + 1;
                $display("  handshake gap %0d -> %0d = %0d cycles (expected %0d)", w-1, w, gap, 16 * CPP);
            end
        end
        $display("words=%0d bits_captured=%0d word_period=%0d cycles (%0d ns @100 MHz)",
                 N, nbits, hs_time[N-1] - hs_time[N-2], 10 * (hs_time[N-1] - hs_time[N-2]));
        if (errors == 0) $display("PASS: stream_to_pdm (MSB-first, steady pacing, amp enabled for one clock of final LSB)");
        else             $fatal(1, "FAIL: stream_to_pdm, %0d errors", errors);
        $finish;
    end

    initial begin #3_000_000; $fatal(1, "FAIL: timeout"); end
endmodule

`timescale 1ns / 1ps
// ============================================================================
// tb_pdm_capture.v -- self-checking testbench for rtl/pdm_capture.v
// (runs standalone on Icarus Verilog without Vivado)
//
//  Test 1: continuous stream, tready=1. A known pseudo-random PDM bit stream is
//          driven on pdm_data (changing on the falling edge of an asynchronous
//          PDM clock). The sequence of distinct AXIS words must equal the input
//          bits packed 16 at a time, MSB-first, with no word lost or reordered.
//  Test 2: back-pressure. tready is held low for several word periods; the core
//          must keep only the newest word ("drop old, keep new") and resume.
//
//  KNOWN BEHAVIOUR (found by this testbench, NOT changed in the RTL so the repo
//  matches the deployed bitstream): m_axis_tvalid is a registered copy of
//  frame_pend, so it deasserts one clock late and, with tready held high, every
//  word is transferred twice on consecutive clocks. The testbench counts these
//  duplicate beats and reports them; see docs/rtl_verification.md.
// ============================================================================
module tb_pdm_capture;
    reg clk = 1'b0;               // 100 MHz system clock (FCLK0)
    reg rst_n = 1'b0;
    reg pdm_clk = 1'b0;           // asynchronous PDM clock (period 314 ns, not a multiple of 10 ns)
    reg pdm_data = 1'b0;
    reg tready = 1'b1;

    wire [15:0] tdata;
    wire        tvalid;
    wire        tlast;

    always #5 clk = ~clk;

    pdm_capture dut (
        .clk(clk), .rst_n(rst_n),
        .pdm_clk(pdm_clk), .pdm_data(pdm_data),
        .m_axis_tdata(tdata), .m_axis_tvalid(tvalid),
        .m_axis_tready(tready), .m_axis_tlast(tlast)
    );

    // ---- stimulus: LFSR bit stream, one bit per PDM clock period ----
    localparam integer NBITS = 16 * 64;
    reg [NBITS-1:0] bits;         // bit i is the i-th bit sent
    integer sent = 0;
    reg [15:0] lfsr = 16'hACE1;
    integer k;
    initial begin
        for (k = 0; k < NBITS; k = k + 1) begin
            bits[k] = lfsr[0];
            lfsr = {lfsr[0] ^ lfsr[2] ^ lfsr[3] ^ lfsr[5], lfsr[15:1]};
        end
    end

    reg pdm_run = 1'b0;
    always begin
        #157;
        if (pdm_run) begin
            pdm_clk = ~pdm_clk;
            if (!pdm_clk) begin                 // falling edge: mic updates data
                if (sent < NBITS) pdm_data = bits[sent];
                sent = sent + 1;
            end
        end
    end

    // ---- monitor ----
    // A duplicate beat is a handshake on the clock right after another handshake
    // with identical data (distinct words are >= 16 PDM periods apart).
    integer got = 0, errors = 0, dups = 0;
    reg in_bp = 1'b0;
    reg [15:0] exp_w, prev_w;
    reg prev_hs = 1'b0;
    integer b;
    always @(posedge clk) begin
        if (tvalid && tready && !in_bp) begin
            if (prev_hs && tdata == prev_w) begin
                dups = dups + 1;
            end else begin
                exp_w = 16'h0;
                for (b = 0; b < 16; b = b + 1) exp_w = {exp_w[14:0], bits[got*16 + b]};
                if (tdata !== exp_w) begin
                    errors = errors + 1;
                    if (errors < 5) $display("  MISMATCH word %0d: got %h expected %h", got, tdata, exp_w);
                end
                got = got + 1;
            end
            prev_w = tdata;
        end
        prev_hs = tvalid && tready && !in_bp;
        if (tlast !== 1'b0) begin
            errors = errors + 1; $display("  tlast must stay 0");
        end
    end

    integer j, held_idx;
    reg [15:0] held;
    initial begin
        repeat (10) @(posedge clk);
        rst_n = 1'b1;
        repeat (5) @(posedge clk);
        // first data bit must be valid before the first rising edge
        pdm_data = bits[0]; sent = 1;
        pdm_run = 1'b1;

        // ---- Test 1: 32 words with tready = 1 ----
        wait (got == 32);
        // Include the final word's second beat before reporting the count.
        @(posedge clk); @(negedge clk);
        if (dups != 32) $fatal(1, "Expected 32 duplicate beats in the deployed RTL, got %0d", dups);
        $display("Test 1: %0d distinct words checked, %0d mismatches, %0d duplicate beats", got, errors, dups);

        // ---- Test 2: back-pressure for ~4 word periods ----
        tready = 1'b0; in_bp = 1'b1;
        repeat (4 * 16 * 32) @(posedge clk);
        if (tvalid !== 1'b1) begin errors = errors + 1; $display("  tvalid should be held high while stalled"); end
        // the held word must be a recent one (older words overwritten), not the
        // word that was pending when the stall began
        held_idx = -1;
        for (j = got; j < got + 8; j = j + 1) begin
            exp_w = 16'h0;
            for (b = 0; b < 16; b = b + 1) exp_w = {exp_w[14:0], bits[j*16 + b]};
            if (exp_w == tdata && held_idx < 0) held_idx = j;
        end
        if (held_idx != got + 3) $fatal(1, "Expected newest word #%0d, got #%0d", got + 3, held_idx);
        held = tdata;
        @(negedge clk); tready = 1'b1;
        // One distinct word, two handshakes. This is a regression check,
        // not a claim of AXIS compliance: data changed during the stall.
        repeat (2) begin
            @(posedge clk);
            if (tvalid !== 1'b1 || tdata !== held) $fatal(1, "Missing or wrong release beat");
        end
        repeat (20) begin @(posedge clk); if (tvalid !== 1'b0) $fatal(1, "Extra release beat"); end
        $display("Test 2: word #%0d accepted twice on release; words %0d..%0d dropped", held_idx, got, held_idx - 1);

        if (errors == 0) $display("PASS: pdm_capture (%0d words checked, MSB-first packing, drop-old-keep-new)", got);
        else             $fatal(1, "FAIL: pdm_capture, %0d errors", errors);
        $finish;
    end

    initial begin #2_000_000; $fatal(1, "FAIL: timeout"); end
endmodule

`timescale 1 ns / 1 ps
////////////////////////////////////////////////////////////////////////////////
// ============================================================================
// 模块名:   pdm_capture
// 文件:     rtl/pdm_capture.v
// 角色:     旁路抓取 PDM 麦克风数据流, 包成 AXI4-Stream 给 DMA S2MM 路径
//
// ----------------------------------------------------------------------------
//                              数据通路
// ----------------------------------------------------------------------------
//
//   外部 G18 (PDM data) ───┬─→ audio_direct_0/audio_in (黑盒 IP 自己用)
//                          │
//                          └─→ pdm_capture_0/pdm_data (本模块, 旁路)
//
//   外部 F17 (PDM clk)  ───┬─→ audio_direct_0/pdm_clk (黑盒 IP 输出, ≈3.125 MHz)
//                          │
//                          └─→ pdm_capture_0/pdm_clk (本模块, 当数据用)
//
//   pdm_capture_0
//      ↓ (16-bit AXIS, 约每 5.1 μs 一个新字)
//   AXIS Data FIFO
//      ↓
//   AXI DMA S2MM (simple mode, 每次 transfer 前 reset; 串行单缓冲)
//      ↓ (AXI HP 64-bit: 独立音频工程用 HP0 / 与摄像头合并的工程用 HP1)
//   PS DDR buffer
//      ↓
//   PS 软件轮询 / 中断
//
// ----------------------------------------------------------------------------
//                            时序与同步
// ----------------------------------------------------------------------------
//   pdm_clk 是 audio_direct 内部生成的 ≈3.125 MHz 信号 (sel_direct=0 的 AXI 路径,
//   100 MHz / 32), 在 BD 里 fanout 到本模块.
//   它在 100 MHz 系统时钟域里是异步信号, 需要 2 级 FF 同步避免亚稳态.
//
//   每个 pdm_clk 上升沿 → 把同步后的 pdm_data 移进 16-bit shift reg.
//   攒满 16 bit → 推一次 AXIS.
//
//   tlast 永久为 0: 这是连续流, 没有 packet 边界; 软件用 simple-mode DMA,
//   每次 transfer 前 reset S2MM (见 board/audio_dma_driver.py MicCapture).
//
//   tdata 字格式:
//     最早进来的 bit 在 [15] (MSB-first), 最晚进来的在 [0] (LSB)
//     这样 packed_pdm_to_pcm16(数 1 的个数) 仍然有意义.
// ============================================================================
module pdm_capture (
    input  wire        clk,             // = FCLK0 100 MHz, 与 AXIS 同步
    input  wire        rst_n,           // = ARESETN, 低有效

    // PDM 物理信号 (从 audio_direct_0 旁路过来)
    input  wire        pdm_clk,         // ≈3.125 MHz, 异步信号
    input  wire        pdm_data,        // 1-bit PDM 串行数据, 异步信号

    // AXI4-Stream Master (16-bit, 不带 TLAST 因为是连续流)
    output reg  [15:0] m_axis_tdata,
    output reg         m_axis_tvalid,
    input  wire        m_axis_tready,
    output wire        m_axis_tlast     // 永远 0
);

assign m_axis_tlast = 1'b0;

// ============================================================================
// 异步信号同步: 2 级 FF 防亚稳态
// ============================================================================
reg [2:0] pdm_clk_sync = 3'b000;     // 3 级以稳定取边沿
reg [1:0] pdm_data_sync = 2'b00;

always @(posedge clk) begin
    pdm_clk_sync  <= {pdm_clk_sync[1:0], pdm_clk};
    pdm_data_sync <= {pdm_data_sync[0],  pdm_data};
end

// pdm_clk 上升沿: 同步链中前一个为 1, 再前一个为 0
wire pdm_clk_rising = pdm_clk_sync[1] & ~pdm_clk_sync[2];

// ============================================================================
// 16-bit 串入并出 + 帧计数
// ============================================================================
reg [15:0] shift_reg = 16'h0000;
reg [4:0]  bit_cnt   = 5'd0;          // 0..15

// 待推 AXIS 的整字 (跟 shift_reg 解耦, 便于背压时保持)
reg [15:0] frame     = 16'h0000;
reg        frame_pend = 1'b0;         // 1 = frame 有效但还没被 AXIS 接收

always @(posedge clk) begin
    if (!rst_n) begin
        shift_reg  <= 16'h0000;
        bit_cnt    <= 5'd0;
        frame      <= 16'h0000;
        frame_pend <= 1'b0;
    end else begin
        // AXIS 握手成功 → 清 pending
        if (m_axis_tvalid && m_axis_tready)
            frame_pend <= 1'b0;

        if (pdm_clk_rising) begin
            // 左移, 新位入最低: 16 拍后第 1 个 bit 在 [15], 第 16 个在 [0] (MSB-first)
            shift_reg <= {shift_reg[14:0], pdm_data_sync[1]};

            if (bit_cnt == 5'd15) begin
                bit_cnt    <= 5'd0;
                // 完整 16-bit 字: 把刚移好的 shift 直接交给 frame
                frame      <= {shift_reg[14:0], pdm_data_sync[1]};
                // 如果上一帧还没被 DMA 取走, 直接覆盖 (mic 数据宁可丢旧不丢新)
                frame_pend <= 1'b1;
            end else begin
                bit_cnt <= bit_cnt + 5'd1;
            end
        end
    end
end

// ============================================================================
// AXIS 输出
// ============================================================================
always @(posedge clk) begin
    if (!rst_n) begin
        m_axis_tdata  <= 16'h0000;
        m_axis_tvalid <= 1'b0;
    end else begin
        // 持续暴露最新 frame (frame_pend=1)
        m_axis_tdata  <= frame;
        m_axis_tvalid <= frame_pend;
    end
end

endmodule

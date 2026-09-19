`timescale 1 ns / 1 ps
////////////////////////////////////////////////////////////////////////////////
// ============================================================================
// 模块名:   stream_to_pdm
// 文件:     rtl/stream_to_pdm.v
// 角色:     AXI4-Stream Slave (16-bit packed PDM 字)  →  内联 PdmSer  →  PWM 输出
//           DMA 路径专用. 旧 AXI-Lite PIO 路径已被证明跟不上 (实测 14 kHz < 250 kHz).
//
// ----------------------------------------------------------------------------
//                            数据通路
// ----------------------------------------------------------------------------
//
//   PS DDR
//     ↓ AXI HP (64-bit)
//   AXI DMA MM2S (TDATA=32)
//     ↓ AXI4-Stream
//   AXIS Data FIFO (深 4096, 缓冲突发)
//     ↓ AXI4-Stream
//   AXIS subset converter (32 → 16, 取低 16)
//     ↓
//   stream_to_pdm (本模块)
//     ↓ PWM
//   pwm_audio_o → 板载 RC LPF → 3.5mm 输出
//
// ----------------------------------------------------------------------------
//                       参数 CYCLES_PER_PULSE
// ----------------------------------------------------------------------------
//   决定 PdmSer 内部分频. 每 CYCLES_PER_PULSE 个系统时钟产生 1 个 pdm_clk_rising
//   脉冲. 16 个脉冲消化掉 1 个 16-bit 字.
//
//   字消耗时间 = CYCLES_PER_PULSE * 16 / sysclk
//
//   sysclk = 100 MHz, CYCLES_PER_PULSE = 25 → 4μs/字 (理论 250 kHz 帧率)
//   sysclk = 100 MHz, CYCLES_PER_PULSE = 40 → 6.4μs/字 (156 kHz 帧率)
//
//   实测可能因 AXIS 流水线/AXI 总线握手有 bubble 导致比理论值慢, 但参数化便于调试.
// ============================================================================
module stream_to_pdm #(
    parameter integer CYCLES_PER_PULSE = 25
)(
    input  wire        clk,            // = FCLK0 100 MHz
    input  wire        rst_n,          // = ARESETN, 低有效

    // AXI4-Stream Slave (16-bit packed PDM 字)
    input  wire [15:0] s_axis_tdata,
    input  wire        s_axis_tvalid,
    output wire        s_axis_tready,
    input  wire        s_axis_tlast,

    // 物理输出
    output wire        pwm_audio_o,    // → R18
    output wire        audio_shutdown  // → T17 (1 = 放大器开)
);

// 计数器位宽
localparam integer CW = (CYCLES_PER_PULSE <= 32)   ? 5  :
                        (CYCLES_PER_PULSE <= 64)   ? 6  :
                        (CYCLES_PER_PULSE <= 128)  ? 7  :
                        (CYCLES_PER_PULSE <= 256)  ? 8  : 16;

// ============================================================================
// 顶层握手寄存器
// ============================================================================
reg [15:0] holding;        // 喂给内联 PdmSer 的当前 16-bit 字
reg        en;             // 内联 PdmSer 使能 + 顶层 audio_shutdown
reg        last_seen;      // 已收到 tlast, 等当前帧播完后停止
wire       ser_done;       // 内联 PdmSer 帧完成脉冲

// tready 公式 (核心反压逻辑):
//   闲置时 tready=1 → DMA 不阻塞
//   播放时 tready=ser_done → 严格按节拍消化
assign s_axis_tready = (~en) | ser_done;

always @(posedge clk) begin
    if (!rst_n) begin
        en        <= 1'b0;
        holding   <= 16'h0000;
        last_seen <= 1'b0;
    end else if (s_axis_tvalid && s_axis_tready) begin
        // 握手成功: latch 新一帧, 启动 / 维持播放
        holding   <= s_axis_tdata;
        en        <= 1'b1;
        // tlast=1 表示这是最后一帧, 等 ser_done 再彻底停
        last_seen <= s_axis_tlast;
    end else if (en && last_seen && ser_done) begin
        // 最后一帧已播完 → 停止
        en        <= 1'b0;
        last_seen <= 1'b0;
    end
end

assign audio_shutdown = en;

// ============================================================================
// 内联 PdmSer (沿用 ip_repo/.../PdmSer.v 的逻辑, 改 reg 前缀避免符号冲突)
// ----------------------------------------------------------------------------
// CYCLES_PER_PULSE 个 sys cycle 一个节拍
// 每 16 节拍一个 16-bit 字 → 每 CYCLES_PER_PULSE * 16 sys cycle 消化 1 帧
// ============================================================================
reg              ps_en_int = 1'b0;
reg     [15:0]   ps_pdm_s_tmp = 16'h0000;
reg              ps_done_int  = 1'b0;
reg     [4:0]    ps_cnt_bits  = 5'd0;       // 0..15 循环
reg     [CW-1:0] ps_cnt_clk   = {CW{1'b0}}; // 0..CYCLES_PER_PULSE-1
reg              ps_clk_rising = 1'b0;

assign ser_done    = ps_done_int;
assign pwm_audio_o = ps_pdm_s_tmp[15];

// en 同步打 1 拍
always @(posedge clk) ps_en_int <= en;

// 节拍分频: CYCLES_PER_PULSE sys cycle 打 1 个 1-cycle 脉冲
always @(posedge clk) begin
    if (!ps_en_int) begin
        ps_cnt_clk    <= {CW{1'b0}};
        ps_clk_rising <= 1'b0;
    end else if (ps_cnt_clk == (CYCLES_PER_PULSE - 1)) begin
        ps_cnt_clk    <= {CW{1'b0}};
        ps_clk_rising <= 1'b1;
    end else begin
        ps_cnt_clk    <= ps_cnt_clk + {{(CW-1){1'b0}}, 1'b1};
        ps_clk_rising <= 1'b0;
    end
end

// 帧内 bit 计数: 0..15 循环
always @(posedge clk) begin
    if (!ps_en_int)
        ps_cnt_bits <= 5'd0;
    else if (ps_clk_rising) begin
        if (ps_cnt_bits == 5'd15)
            ps_cnt_bits <= 5'd0;
        else
            ps_cnt_bits <= ps_cnt_bits + 5'd1;
    end
end

// done 在 cnt_bits == 15 + pdm_clk_rising 那拍触发
always @(posedge clk) begin
    if (ps_clk_rising && (ps_cnt_bits == 5'd15))
        ps_done_int <= 1'b1;
    else
        ps_done_int <= 1'b0;
end

// 移位 / 载入: cnt_bits == 0 时整体载入 holding, 否则左移 + 补 0
always @(posedge clk) begin
    if (ps_clk_rising) begin
        if (ps_cnt_bits == 5'd0)
            ps_pdm_s_tmp <= holding;
        else
            ps_pdm_s_tmp <= {ps_pdm_s_tmp[14:0], 1'b0};
    end
end

endmodule

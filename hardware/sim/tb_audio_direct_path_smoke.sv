`timescale 1ns / 1ps
////////////////////////////////////////////////////////////////////////////////
// ============================================================================
// 文件:    sim/tb_audio_direct_path_smoke.sv
// 角色:    audio_direct_path (直通路径) 的"冒烟测试"
//          只验证 PDM 时钟 / PWM 输出 / 放大器使能 三路信号被正常驱动
//
// ----------------------------------------------------------------------------
//                         为什么不仿真整个 BD?
// ----------------------------------------------------------------------------
// PS BD wrapper (audio_direct_system_wrapper) 不能直接当仿真 top, 原因:
//   - DDR 和 FIXED_IO 端口是 inout 类型
//   - 没有 PS 仿真模型时这些 inout 保持 Z
//   - 整条信号链 (FCLK0, FCLK_RESET0_N, M_AXI_GP0, GPIO_O) 全 Z
//   - 整个 PL 无任何活动, 波形全空
//
// 解决方案:
//   - 跳过 PS, 直接仿 audio_direct_path
//   - TB 用 100 MHz 时钟 + 合成 PDM 数据流驱动 DUT
// ============================================================================

module tb_audio_direct_path_smoke;
    // ------------------------------------------------
    // TB 驱动的信号 (输入到 DUT)
    // ------------------------------------------------
    reg clk_i       = 1'b0;       // 100 MHz 系统时钟
    reg en_i        = 1'b0;       // 使能 (上电默认 0, 一段时间后拉高)
    reg pdm_audio_i = 1'b0;       // 模拟麦克风 PDM 数据 (TB 喂)

    // ------------------------------------------------
    // 从 DUT 抓取的信号 (输出)
    // ------------------------------------------------
    wire pdm_m_clk_o;             // DUT 产生的 2 MHz PDM 时钟
    wire pwm_audio_o;             // DUT 产生的 PWM 音频
    wire done_o;                  // 帧完成脉冲
    wire pwm_audio_shutdown;      // 放大器使能 (一次性锁存输出)

    // ------------------------------------------------
    // 测试用的合成 PDM 模式 (4 种 16-bit 模式循环)
    // ------------------------------------------------
    integer idx = 0;              // 模式索引
    reg [15:0] pdm_pattern [0:3]; // 4 组测试模式

    // ============================================================
    // 时钟生成: 100 MHz, 周期 10 ns (5 ns 高 + 5 ns 低)
    // 与 PYNQ-Z1 实际 FCLK0 一致
    // ============================================================
    always #5 clk_i = ~clk_i;

    // ============================================================
    // 主测试流程
    // ============================================================
    initial begin
        // ---- 初始化 4 组合成 PDM 模式 ----
        pdm_pattern[0] = 16'b1111_1111_0000_0000;   // 全 1 半 0 半
        pdm_pattern[1] = 16'b1111_0000_1111_0000;   // 1010... 大方波
        pdm_pattern[2] = 16'b1010_1010_0101_0101;   // 高频混合
        pdm_pattern[3] = 16'b1100_1100_0011_0011;   // 2 个 1 + 2 个 0 周期

        // ---- 等 20 个 sys clock 让信号稳定, 然后拉高 en ----
        repeat (20) @(posedge clk_i);
        en_i <= 1'b1;

        // ---- 跑 5000 个 sys clock = 50 us ≈ 6 个完整 PDM 帧 ----
        repeat (5000) @(posedge clk_i);

        // ---- 检查输出是否被驱动 (不能是 Z) ----
        if (pdm_m_clk_o === 1'bz || pwm_audio_o === 1'bz || pwm_audio_shutdown === 1'bz) begin
            $error("AudioDirect direct-path output is Z. Check that this testbench is the simulation top.");
            $finish;
        end

        // ---- 通过! 打印当前信号状态 ----
        $display("PASS: AudioDirect direct path is driven. pdm_clk=%b pwm_audio=%b shutdown=%b",
                 pdm_m_clk_o, pwm_audio_o, pwm_audio_shutdown);
        $finish;
    end

    // ============================================================
    // 模拟 MEMS 麦克风行为 — 在每个 PDM 时钟上升沿改变数据
    // ----------------------------------------------------------------
    // 这种"被 DUT 输出时钟驱动 TB 输入"的写法:
    //   - 仿真侧合法: TB 不被综合, 任何信号都能当时钟
    //   - 综合侧不合法: 这种"用 wire 当 clock"会被警告
    //   - 但 TB 这么写恰好精确模拟了真实 MEMS mic 的物理行为
    //     (mic datasheet 说: "data changes on rising edge of clock")
    //
    // 实际效果:
    //   每个 PDM 时钟上升沿, 从当前模式取 1 bit 发给 DUT
    //   16 个 PDM 周期循环 1 组模式, 然后切到下一组
    // ============================================================
    always @(posedge pdm_m_clk_o) begin
        // idx[3:2] 选模式 (0~3), idx[3:0] 选模式内位置 (0~15)
        // 15 - idx[3:0] 是为了从 MSB 开始喂
        pdm_audio_i <= pdm_pattern[idx[3:2]][15 - idx[3:0]];
        idx <= idx + 1;
    end

    // ============================================================
    // DUT 例化 — 测试目标
    // ============================================================
    audio_direct_path dut (
        .clk_i(clk_i),
        .en_i(en_i),
        .pdm_audio_i(pdm_audio_i),
        .pdm_m_clk_o(pdm_m_clk_o),
        .pwm_audio_o(pwm_audio_o),
        .done_o(done_o),
        .pwm_audio_shutdown(pwm_audio_shutdown)
    );
endmodule

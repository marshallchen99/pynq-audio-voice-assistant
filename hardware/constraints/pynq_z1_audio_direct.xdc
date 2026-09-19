## ============================================================================
## 文件:   constraints/pynq_z1_audio_direct.xdc
## 用途:   PYNQ-Z1 板载音频接口的引脚约束
## 板子:   PYNQ-Z1 (Xilinx XC7Z020-CLG400-1, Zynq-7020)
##
## ----------------------------------------------------------------------------
## 这 4 个引脚约束的对应物理元件:
## ----------------------------------------------------------------------------
##   信号                   PIN     物理元件                         方向
##   -----------------------------------------------------------------
##   pdm_m_clk[0]           F17     MEMS 麦克风时钟输入端 (CLK)       O
##   pdm_m_data_i           G18     MEMS 麦克风数据输出端 (DOUT)      I
##   pwm_audio_o[0]         R18     板载 RC LPF → 3.5mm 立体声 Jack   O
##   pdm_audio_shutdown[0]  T17     板载音频放大器使能控制             O
##
## ----------------------------------------------------------------------------
## 关键认知:
## ----------------------------------------------------------------------------
## 1. 端口名必须与 PYNQ BaseOverlay 一致!
##    pynq.lib.audio.AudioDirect 通过 hwh 文件读取端口名, 改名会导致驱动崩溃。
##
## 2. 端口被声明为 1-bit 向量 [0:0] 而不是标量,
##    与 BaseOverlay 保持一致, 让 pynq Python 解析顺利。
##
## 3. IOSTANDARD LVCMOS33:
##    PYNQ-Z1 这几个引脚的 bank 电压为 3.3V CMOS, 阈值标准。
##
## 4. 本文件只有 13 行, 无 create_clock / set_input_delay / set_output_delay:
##    - FCLK0 由 PS 派生, BD 集成器自动添加时钟约束
##    - PDM/PWM 都是 IP 自己同步驱动的输出, 不需要外部时钟参考
##    - 麦克风 PDM 数据是 IP 自己产生的 pdm_m_clk 同步下采样的
##      → 输入延迟由麦克风物理特性决定, 在 FPGA 内部完成对齐, 无需 IO 时序约束
## ============================================================================

set_property -dict {PACKAGE_PIN F17 IOSTANDARD LVCMOS33} [get_ports {pdm_m_clk[0]}]
set_property -dict {PACKAGE_PIN G18 IOSTANDARD LVCMOS33} [get_ports {pdm_m_data_i}]
set_property -dict {PACKAGE_PIN R18 IOSTANDARD LVCMOS33} [get_ports {pwm_audio_o[0]}]
set_property -dict {PACKAGE_PIN T17 IOSTANDARD LVCMOS33} [get_ports {pdm_audio_shutdown[0]}]

#==============================================================================
# bus_isolation_hp1.tcl   (v2, 已按 ov5640_audio_mecanum.hwh 核实拓扑)
#
#   目的: 把音频两个 DMA 从 HP0 挪到 HP1, 与摄像头 VDMA 分流, 根治
#         "摄像头出图时音频采集 DMA 被饿死 → 巨响噪声"。
#
#   已核实的现状 (来自 .hwh, 不要假设, 已确认):
#     - 仅 S_AXI_HP0 启用; 一个 interconnect `axi_mem_intercon` (3 从口) 汇入 HP0:
#         S00_AXI <- axi_vdma_0 / M_AXI_S2MM   (摄像头, 仅写通道)
#         S01_AXI <- axi_dma_0  / M_AXI_MM2S   (音频播放, 读)
#         S02_AXI <- axi_dma_1  / M_AXI_S2MM   (音频采集, 写)  ← 被饿死的就是它
#         M00_AXI -> processing_system7_0 / S_AXI_HP0
#     - 复位块 rst_ps7_0_100M 只暴露 peripheral_aresetn (无 interconnect_aresetn)。
#     - axi_lite_motion_ctrl_0 是纯 AXI-Lite 从设备, 不碰 HP, 不动。
#
#   策略 (删旧建新, 避免悬空端口, 最稳):
#     1) 开 HP1;
#     2) 删掉旧 axi_mem_intercon;
#     3) 新建 ic_video(1从口): 摄像头 VDMA -> HP0;
#     4) 新建 ic_audio(2从口): 音频两个 DMA -> HP1;
#     5) 重分配地址 + 校验 + 保存。
#
#   ⚠ 纪律(见 VIVADO_FIX_GUIDE.md):
#     - 先备份: write_bd_tcl backup_before_hp1.tcl  或复制整个工程目录;
#     - 逐段执行, 每段看 Tcl Console 有无 ERROR;
#     - 末尾 validate_bd_design 必须通过; 综合后 report_timing_summary WNS>=0;
#     - GUI 替代方案见文件末尾(一次性改动用 GUI 往往更稳)。
#==============================================================================

# ---- 0) 打开工程/BD (改成你的实际路径; 或在已打开的 BD 上从第1步开始) ----
# open_project   <path/to/your_project>.xpr
# open_bd_design [get_files *.bd]
puts ">>> 当前 cells: [get_bd_cells]"
puts ">>> 备份提醒: 先 write_bd_tcl backup_before_hp1.tcl"

# ---- 1) 打开 PS7 的 HP1, 并给它 100MHz 时钟 ----
set_property -dict [list CONFIG.PCW_USE_S_AXI_HP1 {1}] [get_bd_cells processing_system7_0]
connect_bd_net [get_bd_pins processing_system7_0/S_AXI_HP1_ACLK] \
               [get_bd_pins processing_system7_0/FCLK_CLK0]

# ---- 2) 删掉旧的共享 interconnect (连同它的所有连线) ----
#      删除后: vdma/dma_0/dma_1 的 M_AXI 与 PS7/S_AXI_HP0 都变悬空, 第3/4步重连。
delete_bd_objs [get_bd_cells axi_mem_intercon]

# 复用的时钟/复位句柄 (本设计只有 peripheral_aresetn)
set FCLK [get_bd_pins processing_system7_0/FCLK_CLK0]
set ARSTN [get_bd_pins rst_ps7_0_100M/peripheral_aresetn]

# ---- 3) 视频通路: 新 interconnect (1从口) 摄像头 VDMA -> HP0 ----
create_bd_cell -type ip -vlnv xilinx.com:ip:axi_interconnect:2.1 ic_video
set_property -dict [list CONFIG.NUM_SI {1} CONFIG.NUM_MI {1}] [get_bd_cells ic_video]
foreach p {ACLK S00_ACLK M00_ACLK} { connect_bd_net $FCLK [get_bd_pins ic_video/$p] }
foreach p {ARESETN S00_ARESETN M00_ARESETN} { connect_bd_net $ARSTN [get_bd_pins ic_video/$p] }
connect_bd_intf_net [get_bd_intf_pins axi_vdma_0/M_AXI_S2MM] [get_bd_intf_pins ic_video/S00_AXI]
connect_bd_intf_net [get_bd_intf_pins ic_video/M00_AXI] [get_bd_intf_pins processing_system7_0/S_AXI_HP0]

# ---- 4) 音频通路: 新 interconnect (2从口) 音频两个 DMA -> HP1 ----
create_bd_cell -type ip -vlnv xilinx.com:ip:axi_interconnect:2.1 ic_audio
set_property -dict [list CONFIG.NUM_SI {2} CONFIG.NUM_MI {1}] [get_bd_cells ic_audio]
foreach p {ACLK S00_ACLK S01_ACLK M00_ACLK} { connect_bd_net $FCLK [get_bd_pins ic_audio/$p] }
foreach p {ARESETN S00_ARESETN S01_ARESETN M00_ARESETN} { connect_bd_net $ARSTN [get_bd_pins ic_audio/$p] }
connect_bd_intf_net [get_bd_intf_pins axi_dma_0/M_AXI_MM2S] [get_bd_intf_pins ic_audio/S00_AXI]
connect_bd_intf_net [get_bd_intf_pins axi_dma_1/M_AXI_S2MM] [get_bd_intf_pins ic_audio/S01_AXI]
connect_bd_intf_net [get_bd_intf_pins ic_audio/M00_AXI] [get_bd_intf_pins processing_system7_0/S_AXI_HP1]

# ---- 5) 地址 + 校验 + 保存 ----
#      音频/视频两个 HP 口都映射到整个 DDR (0x00000000..), 寄存器地址不变(PS代码不用改)。
assign_bd_address
puts ">>> 地址映射:"; puts [report_bd_address -force]
validate_bd_design
save_bd_design

puts "=============================================================="
puts " 改完. 下一步:"
puts "  1) Generate Output Products -> Generate Bitstream"
puts "  2) report_timing_summary  (WNS>=0, 时序必须 MET)"
puts "     report_clocks          (音频/视频 aclk 仍同一个 100MHz)"
puts "  3) 导出 .bit/.hwh, 用 hw_fix/verify_busfix.py 在摄像头真出图时验:"
puts "     麦字率应回到 ~398000 word/s (而不是几千)"
puts "=============================================================="

#==============================================================================
# 可选增强 (仅当只分 HP1 还不够时, 一次加一项, 每项单独重测; 见 GUIDE 第4节):
#   - 抬 HP1 的 DDR 读优先级: PS7 -> Re-customize -> DDR Configuration / QoS,
#     把 HP1 的 read priority/issuing 调高于 HP0。(GUI 设, tcl 不稳, 不在此脚本)
#   - 限 VDMA 突发: set_property CONFIG.c_m_axi_s2mm_max_burst_length {...} 调小。
#   - 加深音频采集 AXIS FIFO: 把 axis_fifo_1 的深度从 4096 调到 8192/16384。
#==============================================================================
#
# ───────── GUI 替代方案 (一次性改动, 往往比盲跑 tcl 更稳) ─────────
#  1) PS7 双击 -> PS-PL Configuration -> S AXI HP1 interface 勾上 -> OK
#  2) 删掉 axi_mem_intercon
#  3) 拖入两个 AXI Interconnect, 分别命名 ic_video / ic_audio
#  4) 连线:
#       axi_vdma_0/M_AXI_S2MM -> ic_video/S00_AXI ;  ic_video/M00_AXI -> PS7/S_AXI_HP0
#       axi_dma_0/M_AXI_MM2S  -> ic_audio/S00_AXI ;  axi_dma_1/M_AXI_S2MM -> ic_audio/S01_AXI ;
#       ic_audio/M00_AXI      -> PS7/S_AXI_HP1
#     (时钟/复位用 Run Connection Automation 自动接 FCLK0 + peripheral_aresetn)
#  5) Address Editor -> Assign All ; Validate Design ; 综合
#==============================================================================

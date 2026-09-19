# ============================================================================
# 文件:  scripts/create_audio_dma.tcl
# 用途:  PYNQ-Z1 AudioDirect Overlay (DMA 双向版) 构建脚本
#
# 包含两条独立的 DMA 路径:
#
#   播放路径 (PS → 板扬声器):
#     PS DDR → axi_dma_0 (MM2S) → axis_fifo_0 → axis_subset_0 (32→16)
#         → stream_to_pdm_0 → R18 (PWM)
#
#   录音路径 (板 mic → PS):
#     G18 (PDM data) ──┬─→ audio_direct_0 (黑盒 IP, 内部消化掉)
#                      └─→ pdm_capture_0 (旁路, 新加 RTL)
#                          → axis_fifo_1 → axi_dma_1 (S2MM) → DDR
#
# 旧 audio_direct_0 IP 仍然在场, 提供 pdm_m_clk 信号驱动麦克风 (F17),
# 但它的 PCM/AXI-Lite 端口我们不再使用.
#
# 用法:
#   (先运行 scripts/fetch_audio_direct_ip.sh 把 audio_direct IP 放到 hardware/ip_repo/)
#   cd hardware
#   vivado -mode batch -source scripts/create_audio_dma.tcl                              # 只创建 BD
#   vivado -mode batch -source scripts/create_audio_dma.tcl -tclargs -build_bitstream    # + 综合 + 出 bit
#   (Vivado 在 Windows 上路径过长会失败, 请把仓库放在较短路径下)
# ============================================================================

set script_dir   [file dirname [file normalize [info script]]]
set project_root [file normalize [file join $script_dir ".."]]
set build_dir    [file normalize [file join $project_root "build"]]
set project_name "audio_dma"
set bd_name      "audio_dma_system"
set part_name    "xc7z020clg400-1"
set build_bitstream 0

foreach arg $argv {
  if {$arg eq "-build_bitstream"} { set build_bitstream 1 }
}

file mkdir $build_dir
create_project $project_name [file join $build_dir "vivado_dma"] -part $part_name -force
set_property target_language Verilog [current_project]
set_property simulator_language Mixed [current_project]

# IP repo (复用现有 audio_direct_1.1)
set ip_repo [file join $project_root "ip_repo"]
set_property ip_repo_paths [list $ip_repo] [current_project]
update_ip_catalog

# 注册自写 RTL (RTL Module Reference 用)
set rtl_dir [file join $project_root "rtl"]
add_files -norecurse [file join $rtl_dir "stream_to_pdm.v"]
add_files -norecurse [file join $rtl_dir "pdm_capture.v"]

# ----------------------------------------------------------------------------
# 必备 IP 检查
# ----------------------------------------------------------------------------
set required_ips [list \
  "xilinx.com:user:audio_direct:1.1" \
  "xilinx.com:ip:processing_system7:5.5" \
  "xilinx.com:ip:proc_sys_reset:5.0" \
  "xilinx.com:ip:axi_interconnect:2.1" \
  "xilinx.com:ip:axi_dma:7.1" \
  "xilinx.com:ip:axis_data_fifo:2.0" \
  "xilinx.com:ip:axis_subset_converter:1.1" \
  "xilinx.com:ip:xlconstant:1.1" \
]
foreach ip_vlnv $required_ips {
  if {[llength [get_ipdefs -all $ip_vlnv]] == 0} {
    error "Required IP not found in catalog: $ip_vlnv"
  }
}

# ----------------------------------------------------------------------------
# Block Design
# ----------------------------------------------------------------------------
create_bd_design $bd_name
current_bd_design $bd_name

# 4 个外部 IO (与现有 xdc 完全匹配)
create_bd_port -dir O -from 0 -to 0 pdm_audio_shutdown
create_bd_port -dir O -from 0 -to 0 pdm_m_clk
create_bd_port -dir I                pdm_m_data_i
create_bd_port -dir O -from 0 -to 0 pwm_audio_o

# ----------------------------------------------------------------------------
# PS7: GP0 (AXI-Lite 控制) + HP0 (DMA -> DDR)
# ----------------------------------------------------------------------------
set ps7_0 [create_bd_cell -type ip -vlnv xilinx.com:ip:processing_system7:5.5 ps7_0]
set_property -dict [list \
  CONFIG.PCW_USE_M_AXI_GP0 {1} \
  CONFIG.PCW_USE_S_AXI_HP0 {1} \
  CONFIG.PCW_EN_CLK0_PORT {1} \
  CONFIG.PCW_EN_RST0_PORT {1} \
  CONFIG.PCW_FPGA0_PERIPHERAL_FREQMHZ {100} \
  CONFIG.PCW_ACT_FPGA0_PERIPHERAL_FREQMHZ {100.000000} \
] $ps7_0

make_bd_intf_pins_external [get_bd_intf_pins ps7_0/DDR]
make_bd_intf_pins_external [get_bd_intf_pins ps7_0/FIXED_IO]

set rst_0 [create_bd_cell -type ip -vlnv xilinx.com:ip:proc_sys_reset:5.0 rst_ps7_0_fclk0]

# ============================================================================
# 播放路径 IP
# ============================================================================
# axi_dma_0: MM2S only (PS → PL stream)
set dma_tx [create_bd_cell -type ip -vlnv xilinx.com:ip:axi_dma:7.1 axi_dma_0]
set_property -dict [list \
  CONFIG.c_include_sg {0} \
  CONFIG.c_sg_include_stscntrl_strm {0} \
  CONFIG.c_include_mm2s {1} \
  CONFIG.c_include_s2mm {0} \
  CONFIG.c_mm2s_burst_size {16} \
  CONFIG.c_sg_length_width {23} \
  CONFIG.c_m_axi_mm2s_data_width {64} \
  CONFIG.c_m_axis_mm2s_tdata_width {32} \
] $dma_tx

# 播放 AXIS FIFO
set axis_fifo_tx [create_bd_cell -type ip -vlnv xilinx.com:ip:axis_data_fifo:2.0 axis_fifo_0]
set_property -dict [list \
  CONFIG.TDATA_NUM_BYTES {4} \
  CONFIG.HAS_TLAST {1} \
  CONFIG.FIFO_DEPTH {4096} \
] $axis_fifo_tx

# 播放 32→16 subset converter
set sc_tx [create_bd_cell -type ip -vlnv xilinx.com:ip:axis_subset_converter:1.1 axis_subset_0]
set_property -dict [list \
  CONFIG.S_TDATA_NUM_BYTES {4} \
  CONFIG.M_TDATA_NUM_BYTES {2} \
  CONFIG.TDATA_REMAP {tdata[15:0]} \
  CONFIG.S_HAS_TLAST {1} \
  CONFIG.M_HAS_TLAST {1} \
  CONFIG.M_HAS_TKEEP {0} \
  CONFIG.M_HAS_TSTRB {0} \
] $sc_tx

# stream_to_pdm: AXIS slave → PWM
create_bd_cell -type module -reference stream_to_pdm stream_to_pdm_0

# ============================================================================
# 录音路径 IP
# ============================================================================
# pdm_capture: 旁路抓 mic 数据 → AXIS master
create_bd_cell -type module -reference pdm_capture pdm_capture_0

# 录音 16→32 subset converter (DMA S2MM 也要 32-bit 才能配 64-bit AXI HP)
set sc_rx [create_bd_cell -type ip -vlnv xilinx.com:ip:axis_subset_converter:1.1 axis_subset_1]
set_property -dict [list \
  CONFIG.S_TDATA_NUM_BYTES {2} \
  CONFIG.M_TDATA_NUM_BYTES {4} \
  CONFIG.TDATA_REMAP {16'b0,tdata[15:0]} \
  CONFIG.S_HAS_TLAST {1} \
  CONFIG.M_HAS_TLAST {1} \
  CONFIG.M_HAS_TKEEP {0} \
  CONFIG.M_HAS_TSTRB {0} \
] $sc_rx

# 录音 AXIS FIFO
set axis_fifo_rx [create_bd_cell -type ip -vlnv xilinx.com:ip:axis_data_fifo:2.0 axis_fifo_1]
set_property -dict [list \
  CONFIG.TDATA_NUM_BYTES {4} \
  CONFIG.HAS_TLAST {1} \
  CONFIG.FIFO_DEPTH {4096} \
] $axis_fifo_rx

# axi_dma_1: S2MM only (PL stream → PS)
set dma_rx [create_bd_cell -type ip -vlnv xilinx.com:ip:axi_dma:7.1 axi_dma_1]
set_property -dict [list \
  CONFIG.c_include_sg {0} \
  CONFIG.c_sg_include_stscntrl_strm {0} \
  CONFIG.c_include_mm2s {0} \
  CONFIG.c_include_s2mm {1} \
  CONFIG.c_s2mm_burst_size {16} \
  CONFIG.c_sg_length_width {23} \
  CONFIG.c_m_axi_s2mm_data_width {64} \
  CONFIG.c_s_axis_s2mm_tdata_width {32} \
] $dma_rx

# ============================================================================
# 旧 audio_direct IP (保留, 提供 pdm_m_clk 信号 + 能恢复 mic 不用拆 IP)
# ============================================================================
set audio [create_bd_cell -type ip -vlnv xilinx.com:user:audio_direct:1.1 audio_direct_0]

set sel_const [create_bd_cell -type ip -vlnv xilinx.com:ip:xlconstant:1.1 sel_const]
set_property -dict [list CONFIG.CONST_VAL {0} CONFIG.CONST_WIDTH {1}] $sel_const

# ============================================================================
# AXI Interconnect
#   GP0 → {audio_direct_0/S_AXI, axi_dma_0/S_AXI_LITE, axi_dma_1/S_AXI_LITE}  1主3从
#   HP0 ← {axi_dma_0/M_AXI_MM2S, axi_dma_1/M_AXI_S2MM}                        2主1从
# ============================================================================
set ic_lite [create_bd_cell -type ip -vlnv xilinx.com:ip:axi_interconnect:2.1 ps7_0_axi_periph]
set_property -dict [list CONFIG.NUM_MI {3} CONFIG.NUM_SI {1}] $ic_lite

set ic_hp [create_bd_cell -type ip -vlnv xilinx.com:ip:axi_interconnect:2.1 axi_mem_intercon]
set_property -dict [list CONFIG.NUM_MI {1} CONFIG.NUM_SI {2}] $ic_hp

# ============================================================================
# 时钟连接 (一律 FCLK0 100 MHz)
# ============================================================================
connect_bd_net [get_bd_pins ps7_0/FCLK_CLK0] \
  [get_bd_pins ps7_0/M_AXI_GP0_ACLK] \
  [get_bd_pins ps7_0/S_AXI_HP0_ACLK] \
  [get_bd_pins rst_ps7_0_fclk0/slowest_sync_clk] \
  [get_bd_pins ps7_0_axi_periph/ACLK] \
  [get_bd_pins ps7_0_axi_periph/S00_ACLK] \
  [get_bd_pins ps7_0_axi_periph/M00_ACLK] \
  [get_bd_pins ps7_0_axi_periph/M01_ACLK] \
  [get_bd_pins ps7_0_axi_periph/M02_ACLK] \
  [get_bd_pins axi_mem_intercon/ACLK] \
  [get_bd_pins axi_mem_intercon/S00_ACLK] \
  [get_bd_pins axi_mem_intercon/S01_ACLK] \
  [get_bd_pins axi_mem_intercon/M00_ACLK] \
  [get_bd_pins audio_direct_0/s_axi_aclk] \
  [get_bd_pins axi_dma_0/s_axi_lite_aclk] \
  [get_bd_pins axi_dma_0/m_axi_mm2s_aclk] \
  [get_bd_pins axi_dma_1/s_axi_lite_aclk] \
  [get_bd_pins axi_dma_1/m_axi_s2mm_aclk] \
  [get_bd_pins axis_fifo_0/s_axis_aclk] \
  [get_bd_pins axis_subset_0/aclk] \
  [get_bd_pins stream_to_pdm_0/clk] \
  [get_bd_pins pdm_capture_0/clk] \
  [get_bd_pins axis_subset_1/aclk] \
  [get_bd_pins axis_fifo_1/s_axis_aclk]

# ============================================================================
# 复位连接
# ============================================================================
connect_bd_net [get_bd_pins ps7_0/FCLK_RESET0_N] [get_bd_pins rst_ps7_0_fclk0/ext_reset_in]

connect_bd_net [get_bd_pins rst_ps7_0_fclk0/interconnect_aresetn] \
  [get_bd_pins ps7_0_axi_periph/ARESETN] \
  [get_bd_pins axi_mem_intercon/ARESETN]

connect_bd_net [get_bd_pins rst_ps7_0_fclk0/peripheral_aresetn] \
  [get_bd_pins ps7_0_axi_periph/S00_ARESETN] \
  [get_bd_pins ps7_0_axi_periph/M00_ARESETN] \
  [get_bd_pins ps7_0_axi_periph/M01_ARESETN] \
  [get_bd_pins ps7_0_axi_periph/M02_ARESETN] \
  [get_bd_pins axi_mem_intercon/S00_ARESETN] \
  [get_bd_pins axi_mem_intercon/S01_ARESETN] \
  [get_bd_pins axi_mem_intercon/M00_ARESETN] \
  [get_bd_pins audio_direct_0/s_axi_aresetn] \
  [get_bd_pins axi_dma_0/axi_resetn] \
  [get_bd_pins axi_dma_1/axi_resetn] \
  [get_bd_pins axis_fifo_0/s_axis_aresetn] \
  [get_bd_pins axis_subset_0/aresetn] \
  [get_bd_pins stream_to_pdm_0/rst_n] \
  [get_bd_pins pdm_capture_0/rst_n] \
  [get_bd_pins axis_subset_1/aresetn] \
  [get_bd_pins axis_fifo_1/s_axis_aresetn]

# ============================================================================
# AXI-Lite 总线
# ============================================================================
connect_bd_intf_net [get_bd_intf_pins ps7_0/M_AXI_GP0]            [get_bd_intf_pins ps7_0_axi_periph/S00_AXI]
connect_bd_intf_net [get_bd_intf_pins ps7_0_axi_periph/M00_AXI]   [get_bd_intf_pins audio_direct_0/S_AXI]
connect_bd_intf_net [get_bd_intf_pins ps7_0_axi_periph/M01_AXI]   [get_bd_intf_pins axi_dma_0/S_AXI_LITE]
connect_bd_intf_net [get_bd_intf_pins ps7_0_axi_periph/M02_AXI]   [get_bd_intf_pins axi_dma_1/S_AXI_LITE]

# ============================================================================
# AXI HP0 总线 (两个 DMA 共享)
# ============================================================================
connect_bd_intf_net [get_bd_intf_pins axi_dma_0/M_AXI_MM2S]       [get_bd_intf_pins axi_mem_intercon/S00_AXI]
connect_bd_intf_net [get_bd_intf_pins axi_dma_1/M_AXI_S2MM]       [get_bd_intf_pins axi_mem_intercon/S01_AXI]
connect_bd_intf_net [get_bd_intf_pins axi_mem_intercon/M00_AXI]   [get_bd_intf_pins ps7_0/S_AXI_HP0]

# ============================================================================
# 播放 AXI-Stream 链:
#   axi_dma_0/M_AXIS_MM2S → axis_fifo_0 → axis_subset_0 → stream_to_pdm_0
# ============================================================================
connect_bd_intf_net [get_bd_intf_pins axi_dma_0/M_AXIS_MM2S]      [get_bd_intf_pins axis_fifo_0/S_AXIS]
connect_bd_intf_net [get_bd_intf_pins axis_fifo_0/M_AXIS]         [get_bd_intf_pins axis_subset_0/S_AXIS]
connect_bd_intf_net [get_bd_intf_pins axis_subset_0/M_AXIS]       [get_bd_intf_pins stream_to_pdm_0/s_axis]

# ============================================================================
# 录音 AXI-Stream 链:
#   pdm_capture_0/m_axis → axis_subset_1 (16→32) → axis_fifo_1 → axi_dma_1/S_AXIS_S2MM
# ============================================================================
connect_bd_intf_net [get_bd_intf_pins pdm_capture_0/m_axis]       [get_bd_intf_pins axis_subset_1/S_AXIS]
connect_bd_intf_net [get_bd_intf_pins axis_subset_1/M_AXIS]       [get_bd_intf_pins axis_fifo_1/S_AXIS]
connect_bd_intf_net [get_bd_intf_pins axis_fifo_1/M_AXIS]         [get_bd_intf_pins axi_dma_1/S_AXIS_S2MM]

# ============================================================================
# 物理 IO 与跨模块信号
# ============================================================================
# 播放: stream_to_pdm → pwm_audio_o (R18) + pdm_audio_shutdown (T17)
connect_bd_net [get_bd_ports pwm_audio_o]        [get_bd_pins stream_to_pdm_0/pwm_audio_o]
connect_bd_net [get_bd_ports pdm_audio_shutdown] [get_bd_pins stream_to_pdm_0/audio_shutdown]

# pdm_m_clk 由 audio_direct_0 内部产生 (≈3.125 MHz = 100 MHz/32, sel_direct=0 的 AXI 路径;
# 约每 5.1 µs 一个 16-bit 字), 既送给外部 mic (F17),
# 又给 pdm_capture 当数据采样参考时钟
connect_bd_net [get_bd_pins audio_direct_0/pdm_clk] \
  [get_bd_ports pdm_m_clk] \
  [get_bd_pins pdm_capture_0/pdm_clk]

# G18 (mic data) 同时进 audio_direct_0 (黑盒 IP 自己消化) 和 pdm_capture (旁路抓)
connect_bd_net [get_bd_ports pdm_m_data_i] \
  [get_bd_pins audio_direct_0/audio_in] \
  [get_bd_pins pdm_capture_0/pdm_data]

# 旧 IP 的 sel_direct 锁 0
connect_bd_net [get_bd_pins sel_const/dout]      [get_bd_pins audio_direct_0/sel_direct]

# ============================================================================
# 地址分配:
#   audio_direct_0/S_AXI       0x43C00000  长度 64 KB  (旧 IP 寄存器, 备用)
#   axi_dma_0/S_AXI_LITE       0x40400000  长度 64 KB  (TX DMA 控制)
#   axi_dma_1/S_AXI_LITE       0x40410000  长度 64 KB  (RX DMA 控制)
#   axi_dma_0/Data_MM2S → HP0  全 1 GB DDR
#   axi_dma_1/Data_S2MM → HP0  全 1 GB DDR
# ============================================================================
assign_bd_address -offset 0x43C00000 -range 0x00010000 \
  -target_address_space [get_bd_addr_spaces ps7_0/Data] \
  [get_bd_addr_segs audio_direct_0/S_AXI/S_AXI_reg] -force

assign_bd_address -offset 0x40400000 -range 0x00010000 \
  -target_address_space [get_bd_addr_spaces ps7_0/Data] \
  [get_bd_addr_segs axi_dma_0/S_AXI_LITE/Reg] -force

assign_bd_address -offset 0x40410000 -range 0x00010000 \
  -target_address_space [get_bd_addr_spaces ps7_0/Data] \
  [get_bd_addr_segs axi_dma_1/S_AXI_LITE/Reg] -force

assign_bd_address -offset 0x00000000 -range 0x40000000 \
  -target_address_space [get_bd_addr_spaces axi_dma_0/Data_MM2S] \
  [get_bd_addr_segs ps7_0/S_AXI_HP0/HP0_DDR_LOWOCM] -force

assign_bd_address -offset 0x00000000 -range 0x40000000 \
  -target_address_space [get_bd_addr_spaces axi_dma_1/Data_S2MM] \
  [get_bd_addr_segs ps7_0/S_AXI_HP0/HP0_DDR_LOWOCM] -force

validate_bd_design
save_bd_design

set bd_file [get_files -of_objects [get_filesets sources_1] "${bd_name}.bd"]
generate_target all $bd_file
make_wrapper -files $bd_file -top
set wrapper_file [file join [get_property DIRECTORY [current_project]] "${project_name}.gen" "sources_1" "bd" $bd_name "hdl" "${bd_name}_wrapper.v"]
add_files -norecurse $wrapper_file
set_property top "${bd_name}_wrapper" [current_fileset]

add_files -fileset constrs_1 -norecurse [file join $project_root "constraints" "pynq_z1_audio_direct.xdc"]

if {$build_bitstream} {
  launch_runs synth_1 -jobs 4
  wait_on_run synth_1
  if {[get_property PROGRESS [get_runs synth_1]] ne "100%"} {
    error "Synthesis did not complete successfully"
  }

  launch_runs impl_1 -to_step write_bitstream -jobs 4
  wait_on_run impl_1
  if {[get_property PROGRESS [get_runs impl_1]] ne "100%"} {
    error "Implementation/bitstream did not complete successfully"
  }

  set overlay_dir [file join $project_root "overlay"]
  file mkdir $overlay_dir
  set bit_file [file join [get_property DIRECTORY [current_project]] "${project_name}.runs" "impl_1" "${bd_name}_wrapper.bit"]
  set hwh_file [file join [get_property DIRECTORY [current_project]] "${project_name}.gen" "sources_1" "bd" $bd_name "hw_handoff" "${bd_name}.hwh"]
  
  # 导出 TCL (PYNQ 2.x 需要)
  set tcl_file [file join $overlay_dir "audio_dma.tcl"]
  write_bd_tcl -force $tcl_file
  
  file copy -force $bit_file [file join $overlay_dir "audio_dma.bit"]
  file copy -force $hwh_file [file join $overlay_dir "audio_dma.hwh"]
  puts "================================================================"
  puts "Overlay 已导出:"
  puts "  [file join $overlay_dir audio_dma.bit]"
  puts "  [file join $overlay_dir audio_dma.hwh]"
  puts "  [file join $overlay_dir audio_dma.tcl]"
  puts "================================================================"
}

puts "Vivado project ready:"
puts "  [file join $build_dir vivado_dma ${project_name}.xpr]"

# PYNQ-Z1 音频子系统与车载语音助手

[![FPGA](https://img.shields.io/badge/FPGA-Xilinx%20Zynq--7020%20%28PYNQ--Z1%29-0f6d5c?style=flat-square)](docs/hardware_spec.md)
[![RTL](https://img.shields.io/badge/RTL-Verilog%20%2B%20AXI4--Stream-1d4e89?style=flat-square)](hardware/rtl/)
[![Verification](https://img.shields.io/badge/Verification-Icarus%20Verilog%20%2B%2014%20Offline%20Tests-2e7d32?style=flat-square)](#为本仓库补充的验证)
[![License: MIT](https://img.shields.io/badge/License-MIT-555555?style=flat-square)](LICENSE)

**Zynq-7020 端到端 FPGA 音频子系统：自研 PDM 采集/播放 Verilog RTL、双 AXI DMA 驱动、HP0/HP1 总线争用根因修复、半双工 TCP 音频服务与按需部署的云端语音助手。**

*语言：[English](README.md) | 中文* · [硬件规格与协议](docs/hardware_spec.md) · [总线争用排查案例](docs/noise_investigation.md) · [RTL 验证说明](docs/rtl_verification.md)

本仓库来自北京工业大学《计算机硬件类综合性课程设计》（2026）的四人小组项目。小组在 Xilinx **PYNQ-Z1**（Zynq-7020）上做了一台麦克纳姆轮小车，功能包括摄像头图传、自动循迹、经公网中继的网页遥控和车载语音助手。
**仓库里只有陈润田负责的音频子系统（从硬件到应用全部包括）**，具体有：PDM 麦克风采集和 PWM/PDM 播放的 Verilog、带两套 AXI DMA 的 Vivado Block Design、Python DMA 驱动、板端 TCP 音频服务、用 systemd 部署的语音助手（阿里云流式 ASR → DeepSeek 大模型 → 阿里云 TTS），以及音频并入组员摄像头工程后出现的总线争用问题的排查过程。

![音频子系统架构](docs/figures/A_arch.png)
<sub>红色：PL（FPGA）模块；绿色：板上软件；橙色：云服务；蓝色：小组中继。在实际部署的摄像头+音频组合工程里，音频 DMA 挂在 AXI HP1 上，和挂在 HP0 上的摄像头 VDMA 物理隔离。PCM 音频只在板子和阿里云 ASR/TTS 之间传输，不经过中继和网页；中继只转发文字和命令。</sub>

独立音频工程（`create_audio_dma.tcl`）用的是 HP0；在摄像头+音频组合工程里，由 `hw_fix/bus_isolation_hp1.tcl` 把音频 DMA 挪到 HP1。

---

## 亮点

- **两个为本项目编写的 RTL 模块**：
  - [`pdm_capture.v`](hardware/rtl/pdm_capture.v)：旁路抓取板载 MEMS 麦克风的 PDM 信号，用触发器链同步异步的 PDM 时钟和数据，每 16 bit 按 MSB-first 打包成一个字，输出连续的 AXI4-Stream。
  - [`stream_to_pdm.v`](hardware/rtl/stream_to_pdm.v)：AXI4-Stream 从机，把 16 位密度字串行输出到 PWM 音频引脚。反压规则是 `tready = ~en | ser_done`，DMA 被严格限制在每 4 µs 一个字。
- **根据实测从 PIO 改成 DMA**：Python 逐个写 MMIO 的有效速率只有约 14 kHz，而硬件每秒要消耗 25 万个字（250 kHz）；7.4 秒的音频花了 60 秒才放完，全程都是噪声。解决办法是加一条数据通路 `DDR → AXI DMA(MM2S) → AXIS FIFO → stream_to_pdm`，录音另用一套 S2MM DMA。
- **会自我校准的驱动**：`AudioDMA.calibrate()` 实测硬件帧率，再按实测值重采样 PCM，解决了早期播放慢 1.6 倍的问题。播放按 DMA 的 23 位（8 MB）长度上限分块。录音改为每次传输前复位 S2MM，解决了 simple 模式下乒乓缓冲读错 buffer、听到"有规律脉冲"而不是人声的问题。
- **靠测量定位系统级故障**：并入组合工程后，只要摄像头在出图，麦克风就出现巨大噪声。地址、时钟、采集数据、DDR 负载几个假设被逐一排除，最终确定原因是三个 DMA 主设备共用 `S_AXI_HP0`：麦克风字率从 **约 39.8 万降到约 8 千字/秒**，录音 **RMS 从约 170 升到 13327，削顶 2.5%**。把两个音频 DMA 挪到 **HP1** 后，同样在摄像头出图的情况下录音 RMS 为 181，削顶 0%。[详细分析 →](docs/noise_investigation.md)
- **在实车上部署**：板上的半双工 TCP 音频服务（`MIC`/`PLAY` 两种角色）给语音助手供数据，语音助手作为 systemd 服务运行。音频服务常驻时和摄像头流水线同时运行会导致板子反复重启，因此改为按需启动。
- **为本仓库补充的验证**：两个 RTL 模块各有一个自检 testbench（Icarus Verilog），解调链路有离线 NumPy 测试。testbench 发现 `pdm_capture` 有一个真实但无害的行为：每个字被传输两次。这基本解释了板上实测的字率：按此推算约 39 万字/秒，实测约 39.8 万字/秒。[详情 →](docs/rtl_verification.md)

## 小组系统全貌

![小组系统架构](docs/figures/Sys_arch.png)
<sub>整车架构仅供了解背景（本仓库的图均为英文）。本仓库只包含图中标 [this repo] 的粗框音频部分，摄像头、运动控制、中继和网页由组员完成。</sub>

整车分三层：网页端、公网 WebSocket 中继服务器、PYNQ-Z1 车端。车端 PL 里有组员做的 OV5640 摄像头采集（DVP → VDMA）、麦轮电机控制、摄像头配置 IP，以及本仓库的音频 IP。PS 上运行联网客户端、运动状态机、OpenCV 循迹和语音助手。本仓库只收录音频部分。

## 架构

### 硬件（PL）：[`create_audio_dma.tcl`](hardware/scripts/create_audio_dma.tcl) 生成 Block Design

| 通路 | 链路 |
|---|---|
| 录音 (RX) | 麦克风 `G18` → **`pdm_capture`** → AXIS FIFO → 位宽转换 16→32 → `axi_dma_1`(S2MM) → HP → DDR |
| 播放 (TX) | DDR → HP → `axi_dma_0`(MM2S) → AXIS FIFO（深 4096）→ 位宽转换 32→16 → **`stream_to_pdm`** → PWM `R18`（功放使能 `T17`）|
| 麦克风时钟 | 保留 PYNQ 的 `audio_direct` IP，只用它产生 PDM 麦克风时钟（`F17`），它自己的数据通路不使用 |

| 录音 RTL | 播放 RTL |
|---|---|
| ![pdm_capture](docs/figures/B_pdmcap.png) | ![stream_to_pdm](docs/figures/C_play.png) |

### 软件

- [`board/audio_dma_driver.py`](board/audio_dma_driver.py) 有两个类。`AudioDMA` 负责播放：校准、PCM 转密度字的重采样、分块 MM2S 传输。`MicCapture` 负责 S2MM 录音，每次传输前复位。

  ![驱动结构](docs/figures/D_driver.png)
  [`board/load_overlay_pynq2.py`](board/load_overlay_pynq2.py) 是一个精简的 PYNQ 2.x 寄存器级 DMA 驱动，支持附着模式（`--no-download`），可以直接用摄像头已经加载好的 bitstream，不重新下载。
- [`board/board_server.py`](board/board_server.py) 是单进程服务，同时持有两套 DMA，监听 TCP 8800 端口：
  - `MIC\n`：服务先回 `RATE n`，然后持续推送 PCM16。解调流程是数 1 → 直流跟踪 → 两级 box 降采样，降采样倍数由启动时实测的字率决定。
  - `PLAY\n`：客户端发 `[长度][PCM16@16k]`，播完后服务回 `DONE`。
  - 半双工：播报期间暂停录音。
- [`assistant/car_audio_assistant.py`](assistant/car_audio_assistant.py) 连接中继的 `/car/audio` 通道。它把麦克风 PCM 重采样到 16k 送给阿里云流式 ASR，中间结果和定稿文字都发到网页。定稿句交给 DeepSeek 回答（系统提示词分 7 部分，面向校园代跑业务，保留 6 轮对话记忆），再用阿里云 TTS 合成语音，通过 `PLAY` 播放。助手还用引用计数、经 systemd 按需启停 `board_server`。

  ![系统提示词结构](docs/figures/G_prompt.png)
  <sub>DeepSeek 系统提示词的 7 部分结构（提示词原文为中文）。</sub>

| 板端服务 | 语音助手编排 |
|---|---|
| ![server](docs/figures/E_server.png) | ![orchestration](docs/figures/F_orch.png) |

## 工程过程（简版）

1. **PIO 行不通**：Python 每次 `mmio.write()` 经 AXI-Lite 桥要约 70 µs，而硬件每 4 µs 就消耗一个字。先写一段刚好能放进 IP 内部 FIFO 的 480 字短 burst，能听到清晰的"嗒"声，说明模拟通路没问题，所以决定从架构上改：加 DMA。
2. **Vivado BD 的坑**：AXI-Stream 信号一根一根用 net 连，会把自动推断出的接口拆散；`axis_subset_converter` 的属性名是 `S_HAS_TLAST`/`M_HAS_TLAST`，不是 `HAS_TLAST`。解决办法是用 `connect_bd_intf_net` 整体连接，端口严格按 `s_axis_*`/`m_axis_*` 命名。
3. **以实测为准，不照搬纸面参数**：语音播放慢了 1.6058 倍。没有去深挖原因，而是让驱动用一段已知长度的数据实测帧率，再按实测值重采样。早期版本测得 156.3 kHz；最终设计校准值约 250 kHz，和 RTL 仿真的 4 µs/字一致。
4. **看起来是音频问题，其实是编码问题**："测试结果"被念成了 6 个错字。原因是 Windows PowerShell 5 把 UTF-8 脚本当成 GBK 读了。现在 TTS 脚本改用 Unicode 码点拼字符串（[`tools/gen_tts.ps1`](tools/gen_tts.ps1)）。
5. **长 TTS 句子只播约 1 秒就断**：MM2S 的长度寄存器只有 23 位，超过 8 MB 就回绕。改为每块 150 万字分块播放，每块按精确大小分配 CMA 缓冲；对缓冲做切片会丢掉物理地址。
6. **HP0 争用和重启循环**：见[案例分析](docs/noise_investigation.md)。

播放调通过程的中文工程日志见 [`docs/audio_playback_journey_zh.md`](docs/audio_playback_journey_zh.md)。

## 结果

| 测量项 | 数值 | 来源 |
|---|---|---|
| PIO 播放吞吐（加 DMA 前） | 有效约 14 kHz，需要 250 kHz | 播放调试日志 |
| DMA 播放帧率（最终设计） | 校准后约 250 kHz | 板上 `AudioDMA.calibrate()`；RTL 仿真 100 MHz 下 400 周期/字 |
| 麦克风字率，摄像头关 | 约 398,000 字/秒，输出约 16,585 Hz | `board_server` / `clock_check.py` |
| 麦克风字率，摄像头出图，共用 HP0 | 约 8,080 字/秒，输出 4,040 Hz | `board_server` 启动时的测量 |
| 修复**前**摄像头出图时录音 | RMS 13,327，削顶 2.53%（完整 499 秒文件） | 本次从存档 WAV 重新计算 |
| HP1 修复**后**摄像头出图时录音 | 16,581 Hz，RMS 181，削顶 0% | [`after_hp1_fix_camera_streaming.wav`](docs/audio/after_hp1_fix_camera_streaming.wav) |
| 安静环境底噪，摄像头关 | RMS 165–212 | 存档 A/B 录音 |
| 音频与视频共存（按需启动音频服务） | 看视频的同时 3 次 TTS 播报 + MIC 订阅；摄像头出帧最长停顿 0.08–0.2 秒，板子未重启 | 板上测试记录 |

音频样例：[修复前（10 秒节选）](docs/audio/before_fix_camera_streaming_excerpt10s.wav)，[修复后](docs/audio/after_hp1_fix_camera_streaming.wav)。

## 整理本仓库时实际运行的验证

| 检查 | 命令 | 结果 |
|---|---|---|
| RTL testbench（Icarus Verilog 13.0） | `bash hardware/sim/run_sim.sh` | `pdm_capture` PASS，`stream_to_pdm` PASS（见[说明](docs/rtl_verification.md)） |
| 离线 DSP 测试 | `python3 -m pytest -q tests/` | 3 passed |
| Python 语法 | `python3 -m py_compile ...` | 通过 |
| Shell 语法 | `bash -n assistant/run_audio_assistant.sh` | 通过 |
| IP 获取脚本 | `bash hardware/scripts/fetch_audio_direct_ip.sh` | 从 Xilinx/PYNQ `v2.7.0` 拉取 `audio_direct_1.1`；实际使用的那条路径的 HDL 与项目构建时用的版本一致（不计注释） |

**以下内容这次没有重新运行**：Vivado 综合和出 bitstream（本机没有 Vivado）、PYNQ-Z1 板上的任何操作、云服务（阿里云、DeepSeek、中继服务器）。"结果"表中的数据来自当时板上的实测和存档录音。[`tb_audio_direct_path_smoke.sv`](hardware/sim/tb_audio_direct_path_smoke.sv) 测的是第三方 `audio_direct` IP，面向 Vivado xsim；Icarus 不接受该 IP 里 Verilog-95 风格的端口重复声明，所以没有在这里运行。

## 运行方法

### 1. 硬件（用 Vivado 2023.2 构建，器件 `xc7z020clg400-1`）

```bash
bash hardware/scripts/fetch_audio_direct_ip.sh           # 第三方 IP → hardware/ip_repo/
cd hardware
vivado -mode batch -source scripts/create_audio_dma.tcl -tclargs -build_bitstream
# 产物为 overlay/audio_dma.bit 和 .hwh（不提交到仓库）
```

独立音频工程（`create_audio_dma.tcl`）用的是 HP0；在摄像头+音频组合工程里，由 `hw_fix/bus_isolation_hp1.tcl` 把音频 DMA 挪到 HP1。

如果要把音频并入已经有摄像头 VDMA（挂在 HP0 上）的工程，按指南分步执行 [`hw_fix/bus_isolation_hp1.tcl`](hardware/hw_fix/bus_isolation_hp1.tcl)。

### 2. 板端（PYNQ 2.x 镜像，Python 在 `/opt/python3.6`）

```bash
sudo /opt/python3.6/bin/python3.6 -u board/board_server.py --bit audio_dma.bit --port 8800
# 附着到已经加载的组合 bitstream：
sudo /opt/python3.6/bin/python3.6 -u board/board_server.py --bit <combined>.bit --no-download
sudo /opt/python3.6/bin/python3.6 board/clock_check.py    # 与基准对比的速率自检
```

按需启动用的 systemd 参考单元文件（根据部署记录重建）和 sudoers 规则在 [`board/deploy/`](board/deploy)。这是推荐的部署方式：`car-audio-assistant.service` 常驻，只在需要音频时启动 `board-audio-server.service`（`board_server_stable.py`）。

### 3. 语音助手

```bash
cp assistant/audio_keys.env.example assistant/audio_keys.env   # 填入密钥，不要提交
pip install -r assistant/requirements.txt
# 推荐：安装 board/deploy/ 里的 systemd 单元（见第 2 节）
# 仅用于手动快速测试（后台脱离启动，在板上不稳定）：
cd assistant && bash run_audio_assistant.sh attach
BOARD_HOST=<板子IP> python3 record_mic.py test.wav 10          # PC 端工具用环境变量指定板子地址
```

### 4. 不需要硬件的测试

```bash
make verify                          # 一键运行 RTL 仿真 + 14 项离线测试 + 语法检查
# 或单独运行：
make sim                             # Icarus Verilog 仿真
make test                            # python3 -m unittest discover -s tests -v
make plots                           # 根据归档 WAV 重绘修复前后对比图
```

![HP1 总线隔离前后录音对比诊断图](docs/figures/I_before_after_audio.png)

## 目录结构

```
hardware/      rtl/（自研 RTL）  sim/（自检 testbench）  constraints/  scripts/  hw_fix/（HP1 分流补丁与指南）
board/         DMA 驱动、board_server（TCP MIC/PLAY）、时钟和麦克风诊断、deploy/（systemd）
assistant/     阿里云 ASR/TTS、DeepSeek 客户端、车载语音助手、PC 端工具
tests/         离线 DSP、DMA 分块、TCP 协议、归档音频指标与链接完整性测试（14 项）
tools/         plot_audio_diagnostics.py、plot_rtl_waveforms.py、draw_figures.py、gen_tts.ps1
docs/          hardware_spec.md、noise_investigation.md、rtl_verification.md、架构图、WAV 样音、中文开发日志
Makefile       一键运行 verify / sim / test / lint / plots
pyproject.toml 包元数据与测试配置
```

## 我的角色与作者说明

- **小组 4 人**。陈润田负责**整个音频子系统**：RTL、Block Design、DMA 驱动、板端服务、语音助手、部署，以及音频和摄像头总线争用问题的定位。HP1 分流补丁脚本和操作指南也是他写的；负责组合 Vivado 工程的组员按脚本修改并重新综合了组合 bitstream。组员负责摄像头链路、电机控制、循迹、网页控制台和中继服务器，这些代码**不在**本仓库。陈润田给小组的中继服务器加了音频文字通道（`/car/audio` ↔ `/web/audio`），中继服务器本身没有收录。
- **第三方组件**：`audio_direct` v1.1 IP（Xilinx PYNQ 项目，其中含 Digilent 的 PDM 源码）只用作 PDM 时钟源，构建时从上游拉取，不在本仓库中分发。`stream_to_pdm.v` 内联了该 IP 中 `PdmSer.v` 的串行化逻辑。Xilinx 官方 IP（AXI DMA、FIFO、Interconnect、PS7）在 Vivado 里直接例化。课程提供了硬件和项目要求，这里的音频代码是为本项目编写的。
- **AI 辅助说明**：本项目由陈润田本人设计和实现；少量代码和文档借助 AI 编程助手完成（包括整理本仓库时补充的部分 Icarus testbench、离线测试和英文文档）。所有板上测试和录音都在真实硬件上进行。整理仓库时没有改动算法和 RTL 逻辑，只修正了 RTL 中过时的注释；架构图用 `tools/draw_figures.py` 重新绘制为英文版。

## 致谢

感谢三位组员完成摄像头、运动控制、网页和中继部分，音频子系统是接在这些工作上的；感谢课程老师。`audio_direct` IP 和 PDM 参考逻辑来自 Xilinx PYNQ 项目和 Digilent。

## 许可证

本仓库中陈润田编写的代码采用 MIT 许可证（见 [LICENSE](LICENSE)）；拉取的 `audio_direct` IP 保留其上游许可证。

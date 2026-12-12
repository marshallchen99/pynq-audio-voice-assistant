# PYNQ-Z1 音频子系统与车载语音助手

[![FPGA](https://img.shields.io/badge/FPGA-Xilinx%20Zynq--7020%20%28PYNQ--Z1%29-0f6d5c?style=flat-square)](docs/hardware_spec.md)
[![RTL](https://img.shields.io/badge/RTL-Verilog%20%2B%20AXI4--Stream-1d4e89?style=flat-square)](hardware/rtl/)
[![Verification](https://img.shields.io/badge/Verification-Icarus%20Verilog%20%2B%2014%20Offline%20Tests-2e7d32?style=flat-square)](#离线验证)
[![License: MIT](https://img.shields.io/badge/License-MIT-555555?style=flat-square)](LICENSE)

[English](README.md) · [总线争用排查](docs/noise_investigation.md) · [录音样例](#结果) · [离线验证](#离线验证) · [运行方法](#运行方法)

**让小车在实时图传时也能听、能说。** 这是北京工业大学《计算机硬件类综合性课程设计》（2026）的四人小组项目。我负责音频子系统，从 FPGA 上的麦克风采集和播放逻辑，到 Python DMA 驱动和车载语音助手。

一开图传，麦克风驱动读回的字率就从约 **398,000 降到 8,080 字/秒**。我把故障定位到音视频共用 HP0 端口引起的争用，编写了 HP1 分流补丁。负责完整 PL 工程合并的组员应用补丁并重新生成了组合 bitstream。

![音频子系统架构](docs/figures/A_arch.png)
<sub>板上助手直接调用语音和对话服务。中继的音频通道只传文字与命令，不传 PCM。</sub>

---

## 亮点

- **两个为本项目编写的 RTL 模块**：
  - [`pdm_capture.v`](hardware/rtl/pdm_capture.v)：旁路采集板载 MEMS 麦克风的 PDM 信号，用触发器链同步时钟与数据，每 16 位按高位优先打包成一个字。
  - [`stream_to_pdm.v`](hardware/rtl/stream_to_pdm.v)：把 16 位密度字串行输出到 PWM 音频引脚。反压规则是 `tready = ~en | ser_done`，连续供数时串行器稳态每 4 µs 接收一个字。
- **根据实测从 PIO 改成 DMA**：Python MMIO 循环约能送 1.4 万字/秒，硬件需要 25 万字/秒。改用 MM2S DMA 播放，另用 S2MM DMA 录音。
- **驱动校准和分块**：`AudioDMA.calibrate()` 根据耗时估算吞吐，`play_pcm16()` 据此重采样。播放按 DMA 的 23 位字节计数上限分块。录音改为串行单缓冲，每次传输前复位 S2MM，解决了乒乓缓冲读错数据、听到规律脉冲的问题。
- **在实车上部署**：语音助手作为 systemd 服务常驻。音频服务常驻并与摄像头同时运行时观察到反复重启，因此改为按需启动。重启的底层原因未查明。
- **离线 RTL 与 DSP 验证**：两个 RTL 模块均有 Icarus Verilog 自检 testbench。`pdm_capture` 在 `tready` 持续为高时每个字传两次，长时间受反压时 `tdata` 可能改变，违反 AXI4-Stream 的数据保持要求。测试记录的是已部署版本的行为。[详情 →](docs/rtl_verification.md)

## 小组系统全貌

![小组系统架构](docs/figures/Sys_arch.png)
<sub>整车架构仅供了解背景（本仓库的图均为英文）。本仓库只包含图中标 [this repo] 的粗框音频部分，摄像头、运动控制、中继和网页由组员完成。</sub>

整车分三层：网页端、公网 WebSocket 中继服务器、PYNQ-Z1 车端。车端 PL 里有组员做的 OV5640 摄像头采集（DVP → VDMA）、麦轮电机控制、摄像头配置 IP，以及本仓库的音频 IP。PS 上运行联网客户端、运动状态机、OpenCV 循迹和语音助手。本仓库只收录音频部分。

## 架构

### 硬件（PL）：[`create_audio_dma.tcl`](hardware/scripts/create_audio_dma.tcl) 生成 Block Design

| 通路 | 链路 |
|---|---|
| 录音 (RX) | 麦克风 `G18` → **`pdm_capture`** → 位宽转换 16→32 → AXIS FIFO → `axi_dma_1`(S2MM) → HP → DDR |
| 播放 (TX) | DDR → HP → `axi_dma_0`(MM2S) → AXIS FIFO（深 4096）→ 位宽转换 32→16 → **`stream_to_pdm`** → PWM `R18`（功放使能 `T17`）|
| 麦克风时钟 | 保留 PYNQ 的 `audio_direct` IP，只用它产生 PDM 麦克风时钟（`F17`），它自己的数据通路不使用 |

![pdm_capture](docs/figures/B_pdmcap.png)

![stream_to_pdm](docs/figures/C_play.png)

![Icarus Verilog 仿真提取的 RTL 时序图](docs/figures/J_rtl_waveforms.png)
<sub>上图：反压期间采集数据被覆盖。下图：播放稳态每 4 µs 接收一个字；TLAST 后不再供数时，功放只在最后一位的前 10 ns 保持开启。[验证说明](docs/rtl_verification.md)</sub>

### 软件

- [`board/audio_dma_driver.py`](board/audio_dma_driver.py) 有两个类。`AudioDMA` 负责播放：校准、PCM 转密度字的重采样、分块 MM2S 传输。`MicCapture` 负责 S2MM 录音，每次传输前复位。

  ![驱动结构](docs/figures/D_driver.png)
  [`board/load_overlay_pynq2.py`](board/load_overlay_pynq2.py) 是一个精简的 PYNQ 2.x 寄存器级 DMA 驱动，支持附着模式（`--no-download`），可以直接用摄像头已经加载好的 bitstream，不重新下载。
- [`board/board_server.py`](board/board_server.py) 是单进程服务，同时持有两套 DMA，监听 TCP 8800 端口：
  - `MIC\n`：服务先回 `RATE n`，然后持续推送 PCM16。解调流程是数 1 → 直流跟踪 → 两级 box 降采样，降采样倍数由启动时实测的字率决定。
  - `PLAY\n`：客户端发 `[长度][PCM16 @ 16 kHz]`，服务处理后回 `DONE`，即使播放出错并记入日志也会回执。
  - 半双工：播放标志置位时，录音循环跳过新的读取。[硬件规格与协议](docs/hardware_spec.md)
- [`assistant/car_audio_assistant.py`](assistant/car_audio_assistant.py) 连接中继的 `/car/audio` 通道。它把麦克风 PCM 重采样到 16 kHz 送给阿里云流式 ASR，中间结果和定稿文字都发到网页。队列里最新的定稿句交给 DeepSeek 回答（系统提示词分 7 部分，面向校园代跑业务，保留 6 轮对话记忆），再用阿里云 TTS 合成语音，通过 `PLAY` 播放。助手还用引用计数、经 systemd 按需启停 `board_server`。

  ![系统提示词结构](docs/figures/G_prompt.png)
  <sub>DeepSeek 系统提示词的 7 部分结构（提示词原文为中文）。</sub>

![板端服务](docs/figures/E_server.png)

![语音助手编排](docs/figures/F_orch.png)

## 工程过程（简版）

1. **PIO 行不通**：Python 循环每送一个字约需 70 µs（含多次 MMIO 写），硬件每 4 µs 消耗一个字。预填 480 字短 burst 能听到清晰的“嗒”声，下一步就集中解决持续供数问题。
2. **Vivado BD 的坑**：AXI-Stream 信号一根一根用 net 连，会把自动推断出的接口拆散；`axis_subset_converter` 的属性名是 `S_HAS_TLAST`/`M_HAS_TLAST`，不是 `HAS_TLAST`。解决办法是用 `connect_bd_intf_net` 整体连接，端口严格按 `s_axis_*`/`m_axis_*` 命名。
3. **用实测吞吐校准**：早期播放耗时达到预期的约 1.61 倍。驱动用已知长度的数据估算吞吐，再据此重采样。早期版本测得约 15.63 万字/秒；最终设计校准值约 25 万字/秒，与 RTL 稳态仿真的 4 µs/字相符。
4. **看起来是音频问题，其实是编码问题**："测试结果"被念成了 6 个错字。原因是 Windows PowerShell 5 把 UTF-8 脚本当成 GBK 读了。现在 TTS 脚本改用 Unicode 码点拼字符串（[`tools/gen_tts.ps1`](tools/gen_tts.ps1)）。
5. **长 TTS 句子只播约 1 秒就断**：MM2S 的 23 位字节计数到 8 MiB 就回绕。改为每块最多 150 万字（6 MB），按实际大小分配 CMA 缓冲，避免在项目所用的 PYNQ 2.x 镜像上切片丢失物理地址。
6. **HP0 争用和重启循环**：见[案例分析](docs/noise_investigation.md)。

播放调通过程的中文工程日志见 [`docs/audio_playback_journey_zh.md`](docs/audio_playback_journey_zh.md)。

## 结果

| 测量项 | 数值 | 来源 |
|---|---|---|
| PIO 播放吞吐（加 DMA 前） | 约 1.4 万字/秒，需要 25 万字/秒 | 播放调试日志 |
| DMA 播放吞吐（最终设计） | 约 25 万字/秒 | 板上 `AudioDMA.calibrate()`；RTL 稳态仿真 100 MHz 下 400 周期/字 |
| 麦克风字率，摄像头关 | 约 398,000 字/秒，输出约 16,585 Hz | `board_server` / `clock_check.py` |
| 麦克风字率，摄像头出图，共用 HP0 | 约 8,080 字/秒，输出 4,040 Hz | `board_server` 启动时的测量 |
| 共用 HP0，摄像头出图 | 4,040 Hz，RMS 13,338，2.48% 样本达到 PCM 上下限 | 仓库内 10 秒节选 |
| 音频用 HP1，摄像头出图 | 16,581 Hz，RMS 181，0% 样本达到 PCM 上下限 | 仓库内 4.90 秒录音 |
| 音频与视频共存（按需启动音频服务） | 看视频的同时 3 次 TTS 播报 + MIC 订阅，测试期间板子未重启 | 原板上测试记录 |

音频样例：[修复前（10 秒节选）](docs/audio/before_fix_camera_streaming_excerpt10s.wav)，[修复后](docs/audio/after_hp1_fix_camera_streaming.wav)。

![摄像头出图时的两段存档录音](docs/figures/I_before_after_audio.png)
<sub>[按两份 WAV 重算](tools/plot_audio_diagnostics.py)。采样率来自文件头，由服务启动时的吞吐估算。RMS 表示整段录音的 PCM16 幅值，百分比统计取值为 −32,768 或 +32,767 的样本。两段录音时长和带宽不同，声源也未受控，不能据此计算降噪倍数。</sub>

## 离线验证

在仓库根目录运行。需要 Python 3.10+、Make、Bash 和 Icarus Verilog 11+（`iverilog`、`vvp`）。

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install numpy matplotlib
make verify     # 两个 RTL 仿真、14 项离线测试、语法检查
make plots      # 重绘全部 11 张图，包括重新生成 VCD 和统计 WAV
```

| 检查 | 命令 | 结果 |
|---|---|---|
| RTL testbench（Icarus Verilog 13.0） | `make sim`（`bash hardware/sim/run_sim.sh`） | `pdm_capture` PASS，`stream_to_pdm` PASS（见[说明](docs/rtl_verification.md)） |
| 离线 DSP、TCP 协议与归档证据测试 | `make test`（`python3 -m unittest discover -s tests -v`） | **14 passed**（密度字、合成单音恢复、去直流、23 位 DMA 分块、校准重采样、`MIC`/`PLAY` 帧格式和播放标志、WAV 指标、引脚与链接检查） |
| Python 与 Shell 语法 | `make lint` | 全部通过 |

**验证范围**：仓库中的两段 WAV 可离线复算，其余板上数据来自原项目记录。离线检查不拉取 IP、不运行 Vivado、不访问板子或云服务。[`tb_audio_direct_path_smoke.sv`](hardware/sim/tb_audio_direct_path_smoke.sv) 测的是第三方 `audio_direct` IP，面向 Vivado xsim；Icarus 不接受该 IP 里 Verilog-95 风格的端口重复声明。

## 运行方法

### 1. 硬件（用 Vivado 2023.2 构建，器件 `xc7z020clg400-1`）

```bash
bash hardware/scripts/fetch_audio_direct_ip.sh           # 第三方 IP → hardware/ip_repo/
cd hardware
vivado -mode batch -source scripts/create_audio_dma.tcl -tclargs -build_bitstream
# 产物为 overlay/audio_dma.bit 和 .hwh（不提交到仓库）
```

独立音频工程（`create_audio_dma.tcl`）用的是 HP0；在摄像头+音频组合工程里，由 `hw_fix/bus_isolation_hp1.tcl` 把音频 DMA 挪到 HP1。

[`HP1 补丁`](hardware/hw_fix/bus_isolation_hp1.tcl) 针对已包含两套音频 DMA 和摄像头 VDMA 的组合工程。该工程未收录；移植前应核对实例名，按[指南](hardware/hw_fix/VIVADO_FIX_GUIDE.md)分步操作。

### 2. 板端（PYNQ 2.x 镜像，Python 在 `/opt/python3.6`）

```bash
# 把 board/*.py（保留 board/ 目录）、audio_dma.bit 和 .hwh 复制到板子。
# 仅用于独立工程：clock_check 会重新下载 bitstream，需独占 DMA。
sudo /opt/python3.6/bin/python3.6 board/clock_check.py --bit audio_dma.bit
sudo /opt/python3.6/bin/python3.6 -u board/board_server.py --bit audio_dma.bit --port 8800
# 或附着到已经加载的组合 bitstream（两种启动方式二选一）：
sudo /opt/python3.6/bin/python3.6 -u board/board_server.py --bit ov5640_audio_mecanum_hp1.bit --no-download
```

按需启动用的 systemd 参考单元文件（根据部署记录重建）和 sudoers 规则在 [`board/deploy/`](board/deploy)。这是推荐的部署方式：`car-audio-assistant.service` 常驻，只在需要音频时启动 `board-audio-server.service`（`board_server_stable.py`）。
模板假设板端和助手脚本同在 `/home/xilinx/audio_assistant`，并依赖小组另行提供的 bitstream 加载服务。

### 3. 语音助手

```bash
cp assistant/audio_keys.env.example assistant/audio_keys.env   # 填入密钥，不要提交
/opt/python3.6/bin/python3.6 -m pip install -r assistant/requirements.txt
# 配好中继地址、云凭证与第 2 节的服务模板。
# 板端服务启动后，在装有 NumPy 的 PC 上执行（替换主机名）：
BOARD_HOST=your-board-hostname python3 assistant/record_mic.py test.wav 10
```

语音助手需要能访问云服务和兼容的 WebSocket 中继。PC 录音仅需能连接板端 `MIC` 服务。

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
- **AI 辅助说明**：音频子系统由陈润田设计和实现，原课程项目中仅少量工作借助 AI。后续整理仓库时，AI 也参与了离线 testbench、测试、图表和双语文档的编写与核查。板上数据和录音来自原项目的真实硬件测试，整理过程中保留了原部署逻辑。

## 致谢

感谢三位组员完成摄像头、运动控制、网页和中继部分，音频子系统是接在这些工作上的；感谢课程老师。`audio_direct` IP 和 PDM 参考逻辑来自 Xilinx PYNQ 项目和 Digilent。

## 许可证

本仓库中陈润田编写的代码采用 MIT 许可证（见 [LICENSE](LICENSE)）；拉取的 `audio_direct` IP 保留其上游许可证。

# PYNQ-Z1 播放预录中文语音 - 完整工程实战记录

> **说明（整理进作品集时添加）**：这是开发过程中的原始中文工程日志，保留原貌，仅去掉了板子 IP 等内部信息。文中提到的 `scripts/run_vivado_dma.ps1`、`upload_*.py`、`check_remote_driver.py` 等本地辅助脚本未收录进本仓库（含内网地址/默认口令）；`gen_tts.ps1` 见 `tools/gen_tts.ps1`，其余文件在本仓库中的位置见根目录 README。文中“156 kHz 实测帧率”是早期版本的结果；MM2S `wait()` 修正后，校准值为约 250 kHz（见 README）。


**目标**: 在 PYNQ-Z1 板上播放 PC 用 Windows TTS (Huihui 中文女声) 生成的 WAV 文件
"测试结果, 测试结果, 测试结果", 通过板载 3.5 mm 音频输出口给耳机/喇叭.

**最终实现路径**: PC TTS → WAV → DMA 上传 → AXI DMA → AXIS FIFO → AXIS subset → 内联 PdmSer → PWM → R18 → 板载 RC LPF → 3.5 mm Jack.

**最终结果**: 清晰可辨的中文女声 "测试结果", 三遍, 约 5 秒 (4 秒语音 + 0.8 秒硬件校准 burst).

---

## 目录

1. [最初的踩坑: PYNQ 自动驱动绑定](#最初的踩坑-pynq-自动驱动绑定)
2. [服务器框架: aiohttp → Tornado](#服务器框架-aiohttp--tornado)
3. [PIO 路径之死: CPU 跟不上 250 kHz 硬件消耗率](#pio-路径之死-cpu-跟不上-250-khz-硬件消耗率)
4. [架构转向: 加 DMA 路径](#架构转向-加-dma-路径)
5. [Vivado BD 脚本调试: AXI Stream 接口陷阱](#vivado-bd-脚本调试-axi-stream-接口陷阱)
6. [硬件帧率校准: 实测 156 kHz ≠ 理论 250 kHz](#硬件帧率校准-实测-156-khz--理论-250-khz)
7. [PowerShell 中文编码灾难: GBK 误读 UTF-8 源文件](#powershell-中文编码灾难-gbk-误读-utf-8-源文件)
8. [所有关键文件改动汇总](#所有关键文件改动汇总)
9. [经验教训](#经验教训)

---

## 最初的踩坑: PYNQ 自动驱动绑定

### 现象

Notebook 第一个 cell:

```python
overlay = Overlay('audio_minimal.bit')
audio = AudioDirect(overlay.audio_direct_0)   # ← 报错
```

```
RuntimeError: Could not find audio path select GPIO.
```

### 根因

PYNQ 看到 IP 的 VLNV 是 `xilinx.com:user:audio_direct:1.1`, 自动绑定到了内置驱动
`pynq.lib.audio.AudioDirect`. 这个内置驱动**强制要求** IP 接 EMIO GPIO 来控制
`sel_direct` 信号. 我们的极简版 BD 故意砍掉了 GPIO (用 `xlconstant=0` 代替),
所以驱动初始化失败.

```python
# /usr/local/share/pynq-venv/lib/python3.10/site-packages/pynq/lib/audio.py:60
if len(self._gpio) == 0:
    raise RuntimeError("Could not find audio path select GPIO.")
```

### 修复

绕开自动绑定, 直接用 MMIO 访问寄存器:

```python
ip_info = overlay.ip_dict['audio_direct_0']
mmio = MMIO(ip_info['phys_addr'], ip_info['addr_range'])
audio = AudioDirect(mmio)        # ← 我们自己写的封装
```

**经验**: 凡是访问 `overlay.<ip_name>` 都会触发 PYNQ 的自动驱动查找.
要么你的 IP 完全匹配内置驱动 (含 GPIO 等), 要么换名字 (改 VLNV) 让 PYNQ 找不到驱动,
要么像这样从 `ip_dict` 拿物理地址绕开.

---

## 服务器框架: aiohttp → Tornado

### 现象

```python
from audio_server import start_server_in_background
```

```
ModuleNotFoundError: No module named 'aiohttp'
```

`!pip install --user aiohttp`:

```
Failed to establish a new connection: [Errno -3] Temporary failure in name resolution
```

### 根因

PYNQ-Z1 通过网线直连 PC 的 实验室直连 子网, PC 默认不转发外网流量到板子,
板上 DNS 查询失败, 装不了 aiohttp.

### 修复

把 `audio_server.py` 从 aiohttp 重写成 **Tornado** — Jupyter 本身就基于 Tornado,
PYNQ 镜像必装, 0 依赖. 功能 1:1 等价 (同样的路由 + WebSocket 协议),
不影响前端 HTML.

**经验**: 嵌入式板没外网时, 优先用目标系统已有的库. 选型时检查
`python3 -c "import <pkg>"` 是否秒过.

---

## PIO 路径之死: CPU 跟不上 250 kHz 硬件消耗率

### 第一次尝试 (60 秒灾难)

按 PYNQ-Z1 BaseOverlay 的传统 PIO 思路写驱动:

```python
def play(samples):
    for s in samples:
        mmio.write(DATA_IN, s)         # ~10-30 μs
        mmio.write(FIFO_CTRL, TX_WR)   # ~10-30 μs
        mmio.write(FIFO_CTRL, 0)       # ~10-30 μs
```

7.38 秒 WAV → 1.89M packed PDM 字 → CPU 喂完用了 **60 秒** + 全程嘶嘶噪音.

### 根因 (双重)

1. **CPU 比硬件慢 18 倍**: PdmSer 固定 4 μs/字 (250 kHz), Python `mmio.write()`
   实测每次 ~70 μs. CPU 永远跟不上, FIFO 持续漏空.
2. **FSM 启动就退出**: `pdm_rxtx.vhd` 的 FSM 在 `TxFifoEmpty=1` 时立即从
   `sWrite` 跳回 `sIdle`, `PdmSer.en` 反复 toggle, 输出胡乱 PWM.

### 第二次尝试 (优化 PIO)

- 改用 `mmio.array` (numpy ndarray view), 跳过 `mmio.write()` 的 Python 包装
- 启动前先预填 FIFO 480 个字 (FIFO 深 512), 让 FSM 不会立刻退出
- 同字连续多次写时, `DATA_IN` 只设一次 (省 1/3 MMIO)

实测: PIO 速度从 ~14 kHz 涨到 ~30 kHz, 还是慢硬件 8 倍, **无效**.

### 中间结论

```
[play] wrote 20959/256000 in 1.50s, 实测 PIO 14.0 kHz, 超时被强制停止
```

每次 MMIO 写 ≈ 70 μs, 这是 Zynq AXI4-Lite PS-PL 桥的物理上限,
软件层面**根本没救**. 唯一出路: **加 DMA**.

### 验证音频通路 (短 burst)

写一个 480 字 1 kHz 测试音, 一次性塞进 FIFO 让硬件干净播完 (~1.92 ms),
30 次连续 burst 模拟节奏 beep. 听到清晰的"嗒"声证明:
**时钟、AXI、FIFO、PdmSer、RC LPF、JP3、3.5 mm 输出全部通路正常**.
确认问题就是 IP 缺 DMA 通道.

**经验**: 当一条路被证明走不通, 先用最简单的"通路验证"实验隔离问题, 再决定方向.

---

## 架构转向: 加 DMA 路径

### 新架构

```
        PS DDR (CMA 物理连续缓冲)
            │
       [AXI HP0 64-bit]      ← 高速通路, 跟 GP0 完全独立
            │
       AXI DMA (MM2S)
            │
       [AXI4-Stream 32-bit]
            │
    AXIS Data FIFO (深 4096)  ← 缓冲 DMA 突发
            │
    AXIS Subset Converter      ← TDATA[15:0] 截位
            │
       [AXI4-Stream 16-bit + TLAST]
            │
       stream_to_pdm.v         ← 为本项目编写的 RTL
       │  内联 PdmSer 节拍器
       │  tready 严格按 ser_done 节拍
       │
       PWM → R18 → 板载 RC LPF → 3.5 mm
```

旧 `audio_direct_0` IP **保留**: 它的 AXI-Lite 寄存器和 PDM 麦克风路径仍可用
(为后续录音功能铺路).

### 新增 RTL 模块: `stream_to_pdm.v`

核心反压逻辑 (一句话):

```verilog
assign s_axis_tready = (~en) | ser_done;
```

意思:
- **闲置时** (`en=0`) `tready=1` → DMA 一启动立刻就能塞第一帧
- **播放中** (`en=1`) `tready=ser_done` → 每 4 μs 接受 1 帧, 严格按 PdmSer 节拍

上游 AXIS FIFO 自然反压, DMA 也自然限速. **不会再漏空**.

`tlast` 跟最后一帧一起拉高, `last_seen` 寄存, 等当前帧串完 (`ser_done`)
拉低 `en` 干净停止.

PdmSer 逻辑直接内联进来 (改 `ps_` 前缀避免符号冲突), 用 `parameter CYCLES_PER_PULSE`
控制分频, 方便后续调试.

### 软件 Driver

```python
class AudioDMA:
    def play_packed(self, packed_samples):
        buf = allocate(shape=(n,), dtype=np.uint32)  # CMA 物理连续
        buf[:] = packed_samples.astype(np.uint32)
        self.dma.sendchannel.transfer(buf)
        self.dma.sendchannel.wait()
```

PYNQ 自带的 `pynq.allocate()` 给出物理连续缓冲, 直接喂 `dma.sendchannel.transfer()`,
等 `wait()` 返回就播完. **CPU 几乎不参与**, 只负责 setup.

### 第一次实测

```
WAV: 16-bit 1ch 16000 Hz, 118128 samples (7.38 s)
按 16× 上采样 → 转 packed PDM ...
生成 1890048 个 16-bit packed PDM 字 (约 7.56 s 硬件时间)
✓ DMA 播放完成, wall time 12.14 s
```

声音清晰**没杂音**了, 但被拉长 1.6 倍, 听不懂.

→ 见下一节.

---

## Vivado BD 脚本调试: AXI Stream 接口陷阱

### 第一版脚本错误

```tcl
connect_bd_net [get_bd_pins axis_subset_0/m_axis_tdata]   [get_bd_pins stream_to_pdm_0/s_axis_tdata]
connect_bd_net [get_bd_pins axis_subset_0/m_axis_tvalid]  [get_bd_pins stream_to_pdm_0/s_axis_tvalid]
...
```

报错:

```
WARNING: [BD 41-1306] The connection to interface pin <axis_subset_0/m_axis_tdata>
is being overridden by the user with net <axis_subset_0_m_axis_tdata>.
This pin will not be connected as a part of interface connection <M_AXIS>.
WARNING: [BD 5-235] No pins matched 'get_bd_pins axis_subset_0/m_axis_tlast'
ERROR: [BD 41-701] connect_bd_net requires at least two pins/ports
```

### 根因

1. Vivado BD 集成器把 `s_axis_*` 信号自动**推断成 axis interface**, 用 `connect_bd_net`
   连单根线会撕掉 interface, 触发 warning.
2. `axis_subset_converter` 默认 `HAS_TLAST=0`, 没有 `m_axis_tlast` 引脚.
   我配置时给的属性名是 `HAS_TLAST` 而正确的是 `S_HAS_TLAST` 和 `M_HAS_TLAST`.

### 修复

```tcl
# 启用 TLAST (主从都要)
set_property -dict [list \
  CONFIG.S_HAS_TLAST {1} \
  CONFIG.M_HAS_TLAST {1} \
  ...
] $sc_0

# 用 intf_net 整体连接, 不撕 interface
connect_bd_intf_net [get_bd_intf_pins axis_subset_0/M_AXIS] \
                    [get_bd_intf_pins stream_to_pdm_0/s_axis]
```

`stream_to_pdm` 的 `s_axis_*` 信号必须被 BD 自动推断成 interface, 这要求:
- 信号名严格按 `s_axis_tdata/tvalid/tready/tlast` 命名 (BD 模式匹配)
- BD 控制台日志会显示 `Inferred bus interface 's_axis'`

**经验**: AXI Stream 在 BD 里**永远用 intf_net 整体连**, 单根 net 是反模式.
如果模块端口名不能改, 加 `IPI` tcl 注解显式声明 interface.

---

## 硬件帧率校准: 实测 156 kHz ≠ 理论 250 kHz

### 现象

DMA 播放干净, 但所有声音被拉长 **1.6058 倍**:

```
原 WAV 时长:  7.38 s
DMA wall time: 12.14 s
比例: 12.14 / 7.56 = 1.6058
```

声音清晰但完全听不懂.

### 不深究的根因

stream_to_pdm 设计成每 25 sys cycle (100 MHz) 一拍, 16 拍消化 1 字 = 250 kHz.
但实测 156 kHz. 12.14 s / 1.89M frame = **6.4 μs/字**, 而不是设计的 4 μs.

可能因素:
- AXIS 流水线 bubble (每帧握手要几个时钟)
- AXI HP0 burst 切换的 idle cycle
- Subset converter 的内部寄存级 latency
- 综合后的实际时钟比 100 MHz 略低

精确分析需要上 ILA 抓波形, 但我们走另一条路: **不要硬纠死硬件的实际帧率,
让软件自己测出来再补偿**.

### 修复: AudioDMA.calibrate() + play_pcm16()

```python
def calibrate(self, n_words=200_000):
    cal = np.full(n_words, 0x0F0F, dtype=np.uint16)  # 中等密度词
    t0 = time.monotonic()
    self.play_packed(cal)
    wall = time.monotonic() - t0
    self.hw_frame_rate_hz = n_words / wall   # 实测帧率
```

跑一段已知大小的 packed PDM (200k 字 ≈ 0.8 秒, 听到轻微嗡声),
用 wall time 反推出真实硬件帧率.

```python
def play_pcm16(self, pcm_bytes, sample_rate):
    if not self._calibrated:
        self.calibrate()

    pcm = np.frombuffer(pcm_bytes, dtype='<i2')
    # 按 (PCM 总样本 × 硬件帧率 / 采样率) 算需要多少 packed 字
    n_packed = int(round(len(pcm) * self.hw_frame_rate_hz / sample_rate))
    # 最近邻索引重采样 + 密度词查表
    idx = (np.arange(n_packed) * len(pcm) // n_packed).clip(0, len(pcm) - 1)
    ones = ((pcm.astype(np.int32) + 32768) * 16) // 65536
    table = np.array([_build_density_word(k) for k in range(17)], dtype=np.uint16)
    packed = table[ones[idx]]
    self.play_packed(packed)
```

### 实测效果

```
[calibrate] 200000 words in 1.280s → 156.3 kHz hw frame rate
✓ 播放完成
  实测硬件帧率: 156.3 kHz
  原 WAV 时长:  7.38 s
  实际 wall:    8.5 s (含 ~0.8 s 校准 burst)
```

播放时长跟 WAV 完全一致, **但听到的还是错的**...
→ 见下一节.

**经验**: 硬件实测值跟纸面计算差几十个百分点是常态. 重要的是参数化 + 校准,
不是死磕"为什么不准". 软件能补偿就补偿, 留 ILA 的工作给真有节拍要求的场合.

---

## PowerShell 中文编码灾难: GBK 误读 UTF-8 源文件

### 现象

DMA + 校准都对, 但听到的不是"测试结果", 而是 **xian/nai/su/chun/chun/yong** 6 个汉字.

### 推理

6 个汉字而不是 4 个 → 不是简单的语音错乱, **是 TTS 收到了不同的文本**.

`gen_tts.ps1` 里的字符串是 "测试结果", 4 个汉字 + 标点. 但读音是 6 字, 排除空格.
说明 TTS 接收的字符串是**6 个汉字**, 也就是说"测试结果"被错误解码成了 6 字.

### 根因 (UTF-8 → GBK 误解码)

```
"测试结果"  UTF-8 字节 = e6 b5 8b   e8 af 95   e7 bb 93   e6 9e 9c
                      └测─┘     └试─┘     └结─┘     └果─┘
                      3 字节×4 = 12 字节

按 GBK 重新分组: e6b5  8be8  af95  e7bb  93e6  9e9c
                 └娴─┘└嬭─┘└瘯─┘└缁─┘└撴─┘└灉─┘
                 6 个 GBK 汉字
```

**6 个汉字 = "娴嬭瘯缁撴灉"**, 拼音 xián nǎi cù zī dūn yōng — 跟你听到的
`xian/nai/su/chun/chun/yong` 几乎完全对应 (chun ≈ zi/dun, yong 一致).

**Windows PowerShell 5 在没有 BOM 时按系统活动代码页 (CN 系统是 CP936/GBK)
读 .ps1 文件**, 而我的源文件是 UTF-8. 12 字节被 GBK 拼成了 6 字, TTS 念这 6 字.

### 修复 (终极防御: ASCII-only 源码)

```powershell
# 测=U+6D4B 试=U+8BD5 结=U+7ED3 果=U+679C
$char_ce  = [char]0x6D4B
$char_shi = [char]0x8BD5
$char_jie = [char]0x7ED3
$char_guo = [char]0x679C
$word     = [string]$char_ce + $char_shi + $char_jie + $char_guo
$sentence = $word + ', ' + $word + ', ' + $word

$synth.Speak($sentence)
```

源码完全 ASCII, 无论保存为 UTF-8 / UTF-16 / GBK / latin-1, 字符在内存里
都是正确的 Unicode 码点, **不可能误读**.

实测: 重新生成的 WAV 从 230 KB 降到 169 KB (4 个汉字 < 6 个汉字的 TTS 时长),
板上播出**清晰可辨的"测试结果"** × 3 遍.

**经验**:
- Windows PowerShell 5.x 处理中文是雷区. 优先用 PowerShell 7+ (默认 UTF-8),
  或者写 ASCII-only 脚本.
- 多语言字符遇到"奇怪的乱码"时, 先想编码层. 算 hex 再用其它编码解一遍, 90% 命中.
- 终极防御: 源码不写非 ASCII 字符, 用码点常量构造.

---

## 所有关键文件改动汇总

### 新增文件

| 文件 | 作用 |
|---|---|
| `rtl/stream_to_pdm.v` | RTL 模块: AXI4-Stream → 内联 PdmSer → PWM. 反压逻辑核心. |
| `scripts/create_audio_dma.tcl` | Vivado BD 脚本: PS7+HP0+DMA+AXIS FIFO+subset+stream_to_pdm |
| `scripts/run_vivado_dma.ps1` | Vivado batch 综合 + bitstream |
| `pynq_app/audio_dma_driver.py` | `AudioDMA` 类: `play_packed`, `calibrate`, `play_pcm16` |
| `scripts/gen_tts.ps1` | 用 Unicode 码点生成 "测试结果" WAV (ASCII-only 源) |
| `scripts/upload_full.py` | 板子重装后的全量上传 |
| `scripts/upload_dma.py` | 增量上传 .bit + .hwh + driver + notebook |
| `scripts/check_remote_driver.py` | 验证服务器端文件版本 |

### 修改的文件

| 文件 | 改动 |
|---|---|
| `pynq_app/audio_driver.py` | `play()` 重写: mmio.array + 预填 FIFO + 兜底超时 (PIO 备用路径) |
| `pynq_app/audio_server.py` | aiohttp → Tornado 重写, 0 外网依赖 |
| `pynq_app/demo.ipynb` | Cell 1 改加载 `audio_dma.bit`, 调试 2 改用 `play_pcm16()` |

### 文件之间的依赖关系

```
gen_tts.ps1 (PC)
    ↓ 输出 WAV
pynq_app/samples/test_result.wav (16-bit mono 16 kHz)
    ↓ 上传
pynq_app/samples/test_result.wav (板上)
    ↑ 被读取
pynq_app/demo.ipynb 调试 2 cell
    ↓ 调用
pynq_app/audio_dma_driver.py: AudioDMA.play_pcm16()
    ↓ DMA transfer
overlay/audio_dma.bit (板上)
    ├─ axi_dma_0
    ├─ axis_data_fifo_0  (深 4096)
    ├─ axis_subset_0     (32→16, TLAST 透传)
    └─ stream_to_pdm_0   ← rtl/stream_to_pdm.v
        └─ 内联 PdmSer (CYCLES_PER_PULSE=25)
            ↓
    pwm_audio_o → R18 → 板载 RC LPF → 3.5mm Jack
```

---

## 经验教训

### 1. 信号比解释更准确

之前一直纠结"PdmSer 是不是 250 kHz", 看 Verilog 算理论值. 后来直接测 wall time
反推, 立刻拿到真实值 156 kHz. 软件层面别死磕硬件实际细节, 校准 + 补偿是更
可维护的方案.

### 2. 通路验证 = 用最小子集排除底层故障

PIO 60 秒噪音时, 我没有继续优化 PIO, 而是写了个 480 字的短 burst (能塞进 FIFO 一次播完),
听到清晰"嗒"声立即知道**音频物理通路完好**, 问题就是 CPU 喂数据慢. 这一步省了
几小时 RTL 调试时间.

### 3. AXI Stream 在 BD 里永远用 intf_net

`connect_bd_net` 单根线连 axis 信号会撕掉自动推断的 interface, 引发 warning 链.
模块端口必须严格按 `s_axis_*` / `m_axis_*` 命名让 BD 自动识别成 interface.

### 4. PYNQ 自动驱动绑定有副作用

凡是 IP 的 VLNV 命中内置驱动 (audio, gpio, dma 等), 访问 `overlay.<ip_name>`
会自动 instantiation. 想绕开就别让 BD 写出已知 VLNV (改 IP name) 或者从
`ip_dict` 取地址.

### 5. 硬件 IP 不接 DMA 就是性能死刑

任何 250 kHz 以上消耗率的硬件接口, 不接 DMA 都白搭. PIO 即使在 100 MHz 系统
也只有 ~14 kHz 实际有效写入率 (Zynq AXI4-Lite PS-PL bridge 物理上限).

### 6. PowerShell 5 + 中文 = 跨编码雷区

不要在 .ps1 脚本里直接写非 ASCII 字符, 用 `[char]0xXXXX` 码点常量构造.
要么升级到 PowerShell 7 (默认 UTF-8). 这个坑找了 1 小时, 修了 5 分钟.

### 7. 校准比硬件参数更可靠

实际帧率 156 kHz vs 理论 250 kHz 差了 37%. 与其找原因不如做 calibrate(),
让软件适应硬件. 类似的还有时钟漂移、温度系数等, 校准能解决 90% 的"参数不准"问题.

---

## 最终验证步骤 (复现指南)

### 一次性准备

```powershell
# 在 PC 上生成 WAV
cd <repo>/hardware
.\scripts\gen_tts.ps1
```

### 构建 bitstream (~12 min)

```powershell
.\scripts\run_vivado_dma.ps1 -BuildBitstream
```

输出: `overlay/audio_dma.bit` + `overlay/audio_dma.hwh`

### 上传到 PYNQ

```powershell
python scripts\upload_full.py
```

### 浏览器测试

1. 访问 `http://<board-ip>:9090/notebooks/pynq_app/demo.ipynb`
2. Kernel → Restart & Clear Output
3. Run All

预期: 步骤 1 加载 overlay 成功, 调试 2 校准 (~0.8 秒嗡声) → 三遍清晰"测试结果".

---

**总结一句话**: 从"我以为 PYNQ 能直接 PIO 播音频"到"必须 DMA + 软件校准 +
ASCII-only PowerShell 脚本", 中间踩了 7 个坑. 每个坑都让架构更稳健.

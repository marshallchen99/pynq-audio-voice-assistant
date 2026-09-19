#!/opt/python3.6/bin/python3.6
# -*- coding: utf-8 -*-
"""验证 HP 总线分流是否根治了"摄像头出图时音频被饿死"。

在板上 root 运行, **务必在摄像头真出图时测**:
    sudo /opt/python3.6/bin/python3.6 verify_busfix.py

判据:
  成功: 摄像头开着时 mic 字率 ≈ 398000 word/s, pop_std ≈ 0.46, 录音 RMS 几百、无削顶
  失败: 字率仍是几千~几万 → 还在被饿死, 没修好

需要: pynq_app 的 load_overlay_pynq2.py / audio_dma_driver.py 在 path 上。
注意: 若 board_server 正占着音频 DMA, 先停掉它再跑本脚本 (本脚本独占 RX DMA 测原始字率)。
"""
import sys, time
import os
sys.path.insert(0, os.environ.get('PYNQ_APP_DIR', os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'board')))
import numpy as np
from pynq import MMIO
from load_overlay_pynq2 import SimpleDMA, DMA_RX_ADDR, DMA_RANGE
from audio_dma_driver import MicCapture

VDMA_BASE = 0x43000000
BASELINE_WORDRATE = 398000.0
_POP = np.array([bin(v).count('1') for v in range(65536)], dtype=np.float32)

# 摄像头是否真在出图 (VDMA park 指针是否前进)
v = MMIO(VDMA_BASE, 0x10000)
ps = set(); t0 = time.time()
while time.time() - t0 < 1.0:
    ps.add(v.read(0x28) & 0x1f); time.sleep(0.04)
sr = v.read(0x34)
cam_streaming = len(ps) > 1
print("摄像头 VDMA: park_advancing=%s  DMASR=0x%08X halt=%d idle=%d" % (
    cam_streaming, sr, sr & 1, (sr >> 1) & 1))
if not cam_streaming:
    print("⚠ 摄像头此刻没在出图 (park不动)。本测试要在摄像头真出图时跑才有意义！")

# 测麦克风字率 + 数据是否干净
mic = MicCapture(SimpleDMA(MMIO(DMA_RX_ADDR, DMA_RANGE), 2))
mic.start(buf_words=4096)
n = 0; t0 = time.time(); chunks = []
while time.time() - t0 < 2.0:
    c = mic.read_chunk(); n += len(c); chunks.append(c)
wr = n / (time.time() - t0)
w = np.concatenate(chunks).astype(np.uint16); ones = _POP[w]
ratio = BASELINE_WORDRATE / max(1.0, wr)
print("mic 字率 = %.0f word/s  (基线 ~%.0f, 慢 %.1f 倍)  pop_std = %.3f" % (
    wr, BASELINE_WORDRATE, ratio, float(ones.std())))
mic.stop()

ok = (wr > 0.85 * BASELINE_WORDRATE)
if cam_streaming:
    print("\n判定: %s" % ("✅ 根治 (摄像头出图时字率正常)" if ok
                          else "❌ 仍被饿死 (字率显著偏低), 需继续按指南第4节加项"))
else:
    print("\n(摄像头没出图, 仅供参考; 正常空闲基线应 ≈ %.0f)" % BASELINE_WORDRATE)

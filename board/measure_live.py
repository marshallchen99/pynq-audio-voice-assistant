#!/opt/python3.6/bin/python3.6
# -*- coding: utf-8 -*-
import sys, time
import os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))   # load_overlay_pynq2 / audio_dma_driver
import numpy as np
from pynq import MMIO
from load_overlay_pynq2 import SimpleDMA, DMA_RX_ADDR, DMA_RANGE
from audio_dma_driver import MicCapture
_POP = np.array([bin(v).count('1') for v in range(65536)], dtype=np.float32)

v = MMIO(0x43000000, 0x10000)
ps = set(); t0 = time.time()
while time.time() - t0 < 1.0:
    ps.add(v.read(0x28) & 0x1f); time.sleep(0.04)
sr = v.read(0x34)
print("摄像头 VDMA: park_advancing=%s (出图中?)  DMASR=0x%08X halt=%d idle=%d" % (
    len(ps) > 1, sr, sr & 1, (sr >> 1) & 1), flush=True)

mic = MicCapture(SimpleDMA(MMIO(DMA_RX_ADDR, DMA_RANGE), 2)); mic.start(buf_words=4096)
n = 0; t0 = time.time(); chunks = []
while time.time() - t0 < 1.5:
    c = mic.read_chunk(); n += len(c); chunks.append(c)
wr = n / (time.time() - t0)
w = np.concatenate(chunks).astype(np.uint16); ones = _POP[w]
print("当前麦字率 = %.0f word/s   pop_std=%.3f   (摄像头关时基线 ≈ 398000 word/s)" % (
    wr, float(ones.std())), flush=True)
print("→ 比基线慢 %.1f 倍" % (398000.0 / max(1, wr)), flush=True)
mic.stop()

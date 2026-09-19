#!/opt/python3.6/bin/python3.6
# -*- coding: utf-8 -*-
"""时钟/速率自检 —— 验证音频子系统被别人整合到大设计后, 时钟是否仍然正确.

原理: 音频逻辑的"时钟对不对", 不用看波形, 直接体现在三个**可在板上测量**的物理量:
  1) FCLK0  —— AXI/逻辑时钟, 设计为 100 MHz (直接读 PS 时钟寄存器);
  2) mic 字率 —— ≈398k word/s, 反映 PDM 麦时钟 + 采集时钟链 (pdm_capture 的 clk);
  3) 播放硬件帧率 —— ≈250k, 反映 stream_to_pdm 的 PWM 时钟.
集成后若有人改了驱动音频逻辑的时钟(频率变了/接错了/接到别的时钟源), 这三个值就会
偏离基准 —— 本工具据此判 PASS/FAIL; 再附带一个"mic 是否冻结"的功能性检查.

用法 (板子上, root):
  # ① 在你"已知正确"的板子上录一次基准 (生成 clock_ref.json):
  sudo /opt/python3.6/bin/python3.6 clock_check.py --record
  # ② 别人整合后的板子上跑自检 (与基准对比):
  sudo /opt/python3.6/bin/python3.6 clock_check.py
"""
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import numpy as np
from load_overlay_pynq2 import load_audio_dma_overlay
from audio_dma_driver import AudioDMA, MicCapture

REF_FILE = str(Path(__file__).resolve().parent / "clock_ref.json")
# 设计期望(粗略, 没有基准文件时兜底用)
EXPECT = {"fclk0_mhz": 100.0, "mic_word_rate": 398000.0, "play_hw_frame": 249000.0}
TOL = 0.05            # 允许 ±5% 偏差 (板间/温度抖动)


def measure(bitfile='audio_dma.bit'):
    ol = load_audio_dma_overlay(bitfile)
    try:
        from pynq import Clocks
        fclk = float(Clocks.fclk0_mhz)
    except Exception:
        fclk = None
    # mic 字率 + 是否冻结
    mic = MicCapture(ol.dma_rx); mic.start(buf_words=4096)
    t0 = time.time()                                 # 热身: 丢弃刚下载bit后的瞬态首读(否则字率被低估→误报)
    while time.time() - t0 < 0.6:
        mic.read_chunk()
    n = 0; uniq_min = 1 << 30; t0 = time.time()
    while time.time() - t0 < 1.0:
        c = mic.read_chunk(); n += len(c)
        uniq_min = min(uniq_min, int(np.unique(c).size))
    mic_rate = n / (time.time() - t0); mic.stop()
    # 播放硬件帧率 (校准)
    aud = AudioDMA(ol.dma_tx); hw = aud.calibrate(verbose=False)
    return {"fclk0_mhz": fclk, "mic_word_rate": mic_rate,
            "play_hw_frame": hw, "mic_uniq_min": uniq_min}


def main():
    record = "--record" in sys.argv
    bitfile = 'audio_dma.bit'
    for i, a in enumerate(sys.argv):
        if a == "--bit" and i + 1 < len(sys.argv):
            bitfile = sys.argv[i + 1]
    print("加载 bitstream: %s" % bitfile)
    m = measure(bitfile)
    print("实测: FCLK0=%.1f MHz  mic字率=%.0f  播放帧率=%.0f  mic唯一值min=%d" % (
        (m["fclk0_mhz"] or -1), m["mic_word_rate"], m["play_hw_frame"], m["mic_uniq_min"]))

    if record:
        json.dump(m, open(REF_FILE, "w"), indent=2)
        print("✓ 已把当前(已知正确)的测量存为基准 → %s" % REF_FILE)
        return

    if os.path.exists(REF_FILE):
        ref = json.load(open(REF_FILE)); src = "基准文件 clock_ref.json"
    else:
        ref = EXPECT; src = "设计期望(无基准文件, 粗略)"
    print("\n对比 %s (容差 ±%.0f%%):" % (src, TOL * 100))

    ok = True
    checks = [("fclk0_mhz", "FCLK0 (AXI/逻辑时钟)"),
              ("mic_word_rate", "mic 字率 (PDM麦/采集时钟)"),
              ("play_hw_frame", "播放帧率 (PWM时钟)")]
    for key, label in checks:
        rv, mv = ref.get(key), m.get(key)
        if rv is None or mv is None:
            print("  [跳过] %-24s (无数据)" % label); continue
        dev = abs(mv - rv) / rv if rv else 1.0
        st = "PASS" if dev <= TOL else "FAIL"
        if st == "FAIL":
            ok = False
        print("  [%s] %-24s 实测=%.1f 基准=%.1f 偏差=%.1f%%" % (st, label, mv, rv, dev * 100))

    if m["mic_uniq_min"] <= 2:                       # 功能性: 采集没冻结
        ok = False
        print("  [FAIL] mic 数据冻结(唯一值≤2) → 采集时钟未跑/连线断")

    print("\n=== 总判定: %s ===" % (
        "✅ 时钟正确, 集成无误" if ok else "❌ 时钟异常 → 检查集成时音频逻辑的时钟连接/频率"))
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()

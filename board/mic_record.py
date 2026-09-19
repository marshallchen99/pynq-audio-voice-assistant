#!/opt/python3.6/bin/python3.6
# -*- coding: utf-8 -*-
"""板麦录音 → WAV (实测字率 + 低通抽取解调).

流程:
  1) 先空跑测真实字率 (words/sec);
  2) 据此定抽取倍数 D, 使输出 ≈ 16 kHz;
  3) 连续抓 N 秒, popcount → 去直流 → 低通抽取 → PCM16;
  4) 存成 WAV (采样率 = 实测 word_rate / D, 保证音高/时长正确).

用法:
    sudo /opt/python3.6/bin/python3.6 mic_record.py [秒数] [输出wav]
"""
import sys
import time
import wave
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import numpy as np
from load_overlay_pynq2 import load_audio_dma_overlay
from audio_dma_driver import MicCapture

_POP = np.array([bin(v).count('1') for v in range(65536)], dtype=np.float32)

TARGET_RATE = 16000.0
BUF = 4096                     # = 录音 FIFO 深度, 让每次读尽量贴源速率、间隙最小


def main():
    secs = float(sys.argv[1]) if len(sys.argv) > 1 else 4.0
    out = sys.argv[2] if len(sys.argv) > 2 else 'samples/mic_capture.wav'
    Path(out).parent.mkdir(parents=True, exist_ok=True)

    print("Loading overlay...")
    ol = load_audio_dma_overlay('audio_dma.bit')
    mic = MicCapture(ol.dma_rx)
    mic.start(buf_words=BUF)

    # ---- 1) 测真实字率 ----
    print("测字率 (0.6s) ...")
    nwords = 0
    t0 = time.time()
    while time.time() - t0 < 0.6:
        c = mic.read_chunk()
        nwords += len(c)
    word_rate = nwords / (time.time() - t0)
    D = max(1, int(round(word_rate / TARGET_RATE)))
    out_rate = word_rate / D
    print("  字率 ≈ %.0f Hz → 抽取 D=%d → 输出采样率 ≈ %.0f Hz" % (word_rate, D, out_rate))

    # ---- 2) 连续抓 secs 秒 ----
    print("录音 %.1f 秒, 请对着板上麦克风说话 ..." % secs)
    ones_parts = []
    t0 = time.time()
    while time.time() - t0 < secs:
        c = mic.read_chunk()
        ones_parts.append(_POP[c.astype(np.uint16)])
        el = time.time() - t0
        sys.stdout.write("\r  %.1f s" % el)
        sys.stdout.flush()
    mic.stop()
    print()

    ones = np.concatenate(ones_parts)
    ones -= ones.mean()                                # 去直流

    # ---- 3) 低通抽取 (两级 boxcar ≈ 三角窗, 抗混叠比单级好) ----
    d1 = max(1, D // 2)
    d2 = max(1, D // d1)
    def boxdec(x, k):
        n = (len(x) // k) * k
        return x[:n].reshape(-1, k).mean(axis=1) if k > 1 else x
    sig = boxdec(boxdec(ones, d1), d2)
    actual_rate = word_rate / (d1 * d2)
    # 注: 之前试过 FFT 带通 80-3800Hz 降噪, 但实测对 ASR 反而略降准确率
    # (牺牲了区分近音字的高频细节), 且听感发闷. 故保留原始解调音频.
    # 准确率改由"热词/领域提示"解决 (见 pc_client/hotwords.txt).

    # ---- 4) 归一 + 存 WAV ----
    peak = float(np.max(np.abs(sig))) or 1.0
    pcm = np.clip(sig / peak * 22000.0, -32768, 32767).astype('<i2')  # 留点余量
    with wave.open(out, 'wb') as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(int(round(actual_rate)))
        w.writeframes(pcm.tobytes())

    rms = float(np.sqrt(np.mean((sig - sig.mean()) ** 2)))
    print("✓ 已存 %s" % out)
    print("  采样率 %d Hz, %d 样本 (%.2f s), 归一前 RMS=%.1f peak=%.1f" % (
        int(round(actual_rate)), len(pcm), len(pcm) / actual_rate, rms, peak))


if __name__ == '__main__':
    main()

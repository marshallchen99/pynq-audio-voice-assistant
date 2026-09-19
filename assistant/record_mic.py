#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把板子 board_server 的 MIC 流录成 WAV (跑在 PC, 连 $BOARD_HOST:8800).

用于 A/B 噪声对比: 同一个 board_server(gain 4000), 分别在
  (A) 摄像头未出图   (B) 摄像头正在出图(组员开)
两种情况各录一段, 听/比 RMS。

用法:
    python3 record_mic.py A_cameraOFF.wav 12      # 录12秒到 A_cameraOFF.wav
    python3 record_mic.py B_cameraON.wav  12
录音期间对着板载麦克风正常说话(或保持安静测底噪)。
"""
import os
import socket
import sys
import time
import wave

import numpy as np

HOST = os.environ.get("BOARD_HOST", "127.0.0.1")
PORT = int(os.environ.get("BOARD_PORT", "8800"))


def main():
    out = sys.argv[1] if len(sys.argv) > 1 else "mic.wav"
    secs = float(sys.argv[2]) if len(sys.argv) > 2 else 12.0
    s = socket.create_connection((HOST, PORT), timeout=10)
    s.sendall(b"MIC\n")
    rl = b""
    while not rl.endswith(b"\n"):
        rl += s.recv(1)
    rate = int(rl.split()[1])
    print("已连板子 MIC, 采样率=%d Hz。录 %.0f 秒 ... (现在说话)" % (rate, secs))
    buf = bytearray()
    t0 = time.time()
    while time.time() - t0 < secs:
        d = s.recv(8192)
        if not d:
            break
        buf += d
    s.close()
    x = np.frombuffer(bytes(buf), dtype="<i2")
    w = wave.open(out, "wb")
    w.setnchannels(1); w.setsampwidth(2); w.setframerate(rate)
    w.writeframes(x.tobytes()); w.close()
    rms = float(np.sqrt((x.astype(float) ** 2).mean())) if len(x) else 0.0
    pk = int(np.max(np.abs(x))) if len(x) else 0
    print("✓ %d 样本 (%.1fs) → %s   RMS=%.0f  peak=%d" % (
        len(x), len(x) / float(rate), out, rms, pk))


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""文字播报队列服务 (跑在你的 PC/服务器).

  组员A/B/C ──TCP发文字──> [本服务: 排队] ──阿里云TTS(16000)──> SSH ──> 板子 play_server 依次播报

  * 多组员接口: TCP 端口 (默认 9100), 每行 UTF-8 文字 = 一条播报请求, 入队;
  * 顺序保证: 单队列 + 单 worker, 严格先到先播, 一条放完(收到板子 DONE)再放下一条;
  * 采样率: 阿里云 TTS 直接出 16000Hz PCM, 板子 play_server 也按 16000 播, 全程不用再转;
  * 测试: --test-wav some.wav 时跳过 TTS, 每条请求都播这个 wav, 用来验证"排队+板子播放".

组员怎么用 (示例):
    printf '三号宿舍楼的快递到了\n' | nc <你的IP> 9100
    # 或 python: s=socket.create_connection((IP,9100)); s.sendall('文字\n'.encode())

启动:
    export ALI_AK_ID=... ALI_AK_SECRET=... ALI_APPKEY=...
    python3 tts_queue_server.py
    python3 tts_queue_server.py --test-wav ../voice.wav   # 无凭证先验证链路
"""
import argparse
import os
import queue
import socket
import struct
import subprocess
import sys
import threading
import time
import wave

import numpy as np
from scipy import signal

BOARD_HOST = os.environ.get("BOARD_HOST", "127.0.0.1")
BOARD_PORT = int(os.environ.get("BOARD_PORT", "8800"))                 # board_server 的 TCP 端口 (统一进程, MIC/PLAY 共用)
PLAY_RATE = 16000


class BoardPlayer:
    """连到板子 board_server 的 PLAY 通道(TCP), send_pcm 阻塞到板子回 DONE.

    前提: 板子已启动 board_server.py (它一次加载 overlay, 同时支持录音流和播报,
    并在播报期间自动暂停录音). 启动: SSH 到板子 sudo 运行 board_server.py.
    """

    def __init__(self, host=BOARD_HOST, port=BOARD_PORT):
        self.host, self.port = host, port
        self.sock = None
        self.lock = threading.Lock()

    def _connect(self):
        self.sock = socket.create_connection((self.host, self.port), timeout=10)
        self.sock.sendall(b"PLAY\n")

    def send_pcm(self, pcm_bytes):
        with self.lock:
            if self.sock is None:
                self._connect()
            try:
                self.sock.sendall(struct.pack("<I", len(pcm_bytes)) + pcm_bytes)
                buf = b""
                while not buf.endswith(b"\n"):           # 等回执 DONE
                    d = self.sock.recv(64)
                    if not d:
                        raise ConnectionError("board_server 连接断开")
                    buf += d
            except (ConnectionError, OSError):
                try: self.sock.close()
                except Exception: pass
                self.sock = None
                raise


class DryPlayer:
    """仿真板子: 不连板子, 按 PCM 时长 sleep, 用来本地验证排队/顺序逻辑."""
    def send_pcm(self, pcm_bytes):
        dur = len(pcm_bytes) / 2.0 / PLAY_RATE
        print("   [仿真播放] %.2fs ..." % dur)
        time.sleep(min(dur, 1.5))                    # 测试时上限 1.5s, 不空等太久
        print("   [仿真播放] DONE")


def load_test_pcm(path):
    """读 wav → 16000 单声道 PCM16 字节 (测试用)."""
    w = wave.open(path, "rb"); r = w.getframerate()
    x = np.frombuffer(w.readframes(w.getnframes()), dtype="<i2")
    if w.getnchannels() == 2:
        x = x.reshape(-1, 2).mean(axis=1).astype(np.int16)
    if r != PLAY_RATE:
        g = np.gcd(int(r), PLAY_RATE); x = signal.resample_poly(x, PLAY_RATE // g, int(r) // g)
        x = np.clip(x, -32768, 32767).astype("<i2")
    return x.tobytes()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=9100, help="组员发文字的 TCP 端口")
    ap.add_argument("--test-wav", help="测试: 跳过TTS, 每条都播此wav")
    ap.add_argument("--dry-run", action="store_true", help="仿真: 不连板子, 按时长sleep(本地验证排队)")
    args = ap.parse_args()

    if args.test_wav:
        test_pcm = load_test_pcm(args.test_wav)
        def synth(text):
            print("  [测试模式] 文字=%r → 播放 %s" % (text, args.test_wav)); return test_pcm
    else:
        import tts_aliyun
        def synth(text):
            return tts_aliyun.synthesize(text, rate=PLAY_RATE)

    jobs = queue.Queue()
    player = DryPlayer() if args.dry_run else BoardPlayer()

    def worker():
        while True:
            text = jobs.get()
            if text is None:
                break
            try:
                pcm = synth(text)
                print("[播报] (%d 待播) ▶ %s" % (jobs.qsize(), text))
                player.send_pcm(pcm)
            except Exception as e:
                print("[错误] 处理 %r 失败: %s" % (text, e))
    threading.Thread(target=worker, daemon=True).start()

    # 组员 TCP 接口
    def handle(conn, addr):
        print("[连接] 组员 %s:%d" % addr)
        f = conn.makefile("r", encoding="utf-8")
        try:
            for line in f:
                t = line.strip()
                if t:
                    jobs.put(t)
                    conn.sendall(("QUEUED(%d): %s\n" % (jobs.qsize(), t)).encode("utf-8"))
        except Exception:
            pass
        finally:
            conn.close()

    def my_ip():
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); s.connect(("8.8.8.8", 80))
            ip = s.getsockname()[0]; s.close(); return ip
        except Exception:
            return "0.0.0.0"

    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(("0.0.0.0", args.port)); srv.listen(16)
    print("=" * 56)
    print("文字播报队列服务已启动")
    print("  组员发文字 → TCP %s:%d (每行一条)" % (my_ip(), args.port))
    print("  TTS: %s  | 播放: 板子 %s 喇叭, 16000Hz, 依次播报" % (
        "测试WAV" if args.test_wav else "阿里云", BOARD_HOST))
    print("=" * 56)
    sys.stdout.flush()
    try:
        while True:
            conn, addr = srv.accept()
            threading.Thread(target=handle, args=(conn, addr), daemon=True).start()
    except KeyboardInterrupt:
        print("\n停止.")


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""车载语音助手编排器 (跑在 PC) —— 用户提的"音频独立 + 云端问答"方案的完整实现.

  板载MIC ──TCP8800/MIC──▶ [PC] 阿里云ASR(转文字) ──▶ DeepSeek(生成回答)
                                                          │
  板载喇叭 ◀─TCP8800/PLAY─ [PC] 阿里云TTS(文字→PCM16@16k) ◀┘

为什么编排器在 PC 而不在板子:
  * 板子(实验室网络)**无外网**(只有到 PC 的链路, 没有默认网关), 无法直接连阿里云/DeepSeek;
  * 所以板子只跑 board_server.py 提供 MIC/PLAY (TCP 8800), 所有云端调用都在 PC 这侧.
  * board_server 是半双工: 播报(PLAY)时自动暂停 MIC, 天然防止助手把自己的播报录进去(无回声)。

前置:
  1) 板子上(用音频独立 bit, 不加摄像头, 最干净):
        ssh <user>@$BOARD_HOST
        cd ~/jupyter_notebooks/pynq_app
        sudo /opt/python3.6/bin/python3.6 -u board_server.py --bit audio_dma.bit
     (若要在三合一 bit 上跑: --bit ../ov5640_audio_mecanum.bit)
  2) PC 上装依赖:  pip install numpy scipy websocket-client requests
  3) PC 上设凭证:
        set ALI_AK_ID=...   set ALI_AK_SECRET=...        (阿里云 AccessKey)
        set DEEPSEEK_API_KEY=sk-...                       (DeepSeek)

运行:
    python3 voice_assistant.py
对着板载麦克风说话 → 听板子喇叭回答。Ctrl+C 退出。
"""
import os
import queue
import socket
import struct
import sys
import threading
import time

import numpy as np
from scipy import signal

import tts_aliyun
from asr_aliyun import AliyunASR, APPKEY
from deepseek_chat import DeepSeek

BOARD_HOST = os.environ.get("BOARD_HOST", "127.0.0.1")
BOARD_PORT = 8800
PLAY_RATE = 16000


# ─────────────────────────────────────────────────────────────
# 板子 PLAY 通道 (持久连接, 阻塞到板子回 DONE)
# ─────────────────────────────────────────────────────────────
class BoardPlayer:
    def __init__(self, host=BOARD_HOST, port=BOARD_PORT):
        self.host, self.port = host, port
        self.sock = None
        self.lock = threading.Lock()

    def _connect(self):
        self.sock = socket.create_connection((self.host, self.port), timeout=10)
        self.sock.sendall(b"PLAY\n")

    def play(self, pcm_bytes):
        with self.lock:
            if self.sock is None:
                self._connect()
            try:
                self.sock.sendall(struct.pack("<I", len(pcm_bytes)) + pcm_bytes)
                buf = b""
                while not buf.endswith(b"\n"):
                    d = self.sock.recv(64)
                    if not d:
                        raise ConnectionError("board_server 断开")
                    buf += d
            except (ConnectionError, OSError):
                try: self.sock.close()
                except Exception: pass
                self.sock = None
                raise


# ─────────────────────────────────────────────────────────────
# 板子 MIC 订阅 → 重采样到 16k → 喂给 ASR
# ─────────────────────────────────────────────────────────────
class MicStreamer(threading.Thread):
    def __init__(self, asr, paused, host=BOARD_HOST, port=BOARD_PORT):
        super().__init__(daemon=True)
        self.asr, self.paused = asr, paused
        self.host, self.port = host, port
        self._stop = threading.Event()

    def run(self):
        s = socket.create_connection((self.host, self.port), timeout=10)
        s.sendall(b"MIC\n")
        rl = b""
        while not rl.endswith(b"\n"):
            rl += s.recv(1)
        src_rate = int(rl.split()[1])
        g = np.gcd(int(src_rate), 16000)
        up, down = 16000 // g, src_rate // g
        print("[mic] 板子采样率 %d Hz → 16k 喂 ASR" % src_rate)
        carry = np.empty(0, np.int16)
        while not self._stop.is_set():
            d = s.recv(8192)
            if not d:
                break
            if self.paused.is_set():           # 播报中: 丢弃(board也暂停了, 这里双保险)
                carry = np.empty(0, np.int16)
                continue
            x = np.frombuffer(d, "<i2")
            carry = np.concatenate([carry, x])
            if len(carry) >= src_rate // 5:    # ~200ms 一发
                y = signal.resample_poly(carry.astype(np.float32), up, down)
                self.asr.send_audio(np.clip(y, -32768, 32767).astype("<i2").tobytes())
                carry = np.empty(0, np.int16)
        try: s.close()
        except Exception: pass

    def stop(self):
        self._stop.set()


def main():
    ak_id = os.environ.get("ALI_AK_ID"); ak_sec = os.environ.get("ALI_AK_SECRET")
    if not (ak_id and ak_sec):
        print("缺少阿里云 AccessKey: 设 ALI_AK_ID / ALI_AK_SECRET"); sys.exit(2)
    ds = DeepSeek()                            # 读 DEEPSEEK_API_KEY, 缺了会直接报错退出

    print("取阿里云 Token ...")
    token = tts_aliyun.get_token(ak_id, ak_sec)

    player = BoardPlayer()
    paused = threading.Event()                 # 置位=正在播报
    jobs = queue.Queue()

    # 每句定稿 → 入队 (ASR 回调里只做轻量入队, 不阻塞 ws 线程)
    def on_final(text):
        jobs.put(text)

    asr = AliyunASR(APPKEY, token, on_final=on_final)
    asr.start()
    print("✓ ASR 已就绪。对着板载麦克风说话 (Ctrl+C 退出)\n")

    # 问答 worker: 文字 → DeepSeek → TTS → 板子播报
    def worker():
        while True:
            text = jobs.get()
            if text is None:
                break
            # 清掉播报期间积压的旧句 (避免一次说多句时排队回答过时内容)
            while not jobs.empty():
                try: text = jobs.get_nowait()
                except queue.Empty: break
            try:
                t0 = time.time()
                reply = ds.ask(text)
                print("  [DeepSeek %.1fs] 🤖 %s" % (time.time() - t0, reply))
                pcm = tts_aliyun.synthesize(reply, ak_id=ak_id, ak_secret=ak_sec, rate=PLAY_RATE)
                paused.set()                   # 暂停喂麦 (board 也会在 PLAY 时暂停推流)
                player.play(pcm)
                time.sleep(0.2)                # 让板子余音放完再恢复录音
                paused.clear()
            except Exception as e:
                paused.clear()
                print("  [错误] %s" % e)
    threading.Thread(target=worker, daemon=True).start()

    mic = MicStreamer(asr, paused)
    mic.start()
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        print("\n退出 ...")
        mic.stop(); jobs.put(None)
        try: asr.stop()
        except Exception: pass


if __name__ == "__main__":
    main()

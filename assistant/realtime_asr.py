#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""实时流式中文转写 (GPU-free, 转写在后台线程, 主循环不阻塞).

  板子 mic ─SSH─> stream_mic_binary.py ─PCM─> [VAD断句] ─段─> 后台 whisper ─> 出字

要点:
  * 转写跑在独立线程: 主循环持续 VAD + 状态条, 绝不冻住;
  * 句末停顿即转写; 单句超 maxlen 自动切; Ctrl+C 补转挂起句;
  * 领域提示句 + hotwords.txt 热词.

用法 (WSL, 板子在线):
    python3 realtime_asr.py [--model small] [--thr 400] [--sil 0.5] [--maxlen 6]
"""
import argparse, os, queue, socket, sys, threading, time, collections
import numpy as np
from scipy import signal

BOARD_HOST = os.environ.get("BOARD_HOST", "127.0.0.1")        # PYNQ board running board_server.py
BOARD_PORT = int(os.environ.get("BOARD_PORT", "8800"))
DOMAIN_PROMPT = ("这是北京工业大学代跑小车的中文语音对话，常说代跑、跑步、快递、"
                 "多少钱、什么功能、怎么用、能听到吗、菜鸟驿站、宿舍楼、操场、西门。")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="medium")
    ap.add_argument("--rate", type=int, default=0)
    ap.add_argument("--thr", type=float, default=0)
    ap.add_argument("--sil", type=float, default=0.5)
    ap.add_argument("--maxlen", type=float, default=6.0)
    ap.add_argument("--log", help="把诊断写到此文件(卡住时发我看)")
    args = ap.parse_args()

    logf = open(args.log, "w") if args.log else None
    def LOG(m):
        if logf: logf.write("%.2f %s\n" % (time.time(), m)); logf.flush()

    print("加载 faster-whisper %s (CPU int8, 限6核留余量) ..." % args.model)
    from faster_whisper import WhisperModel
    model = WhisperModel(args.model, device="cpu", compute_type="int8", cpu_threads=6)
    hwf = os.path.join(os.path.dirname(__file__), "hotwords.txt")
    hw = (",".join(t.strip() for t in open(hwf, encoding="utf-8").read().replace("\n", ",").split(",") if t.strip())
          if os.path.exists(hwf) else None)

    print("连接板子 board_server (MIC 订阅) ...")
    sock = socket.create_connection((BOARD_HOST, BOARD_PORT), timeout=10)
    sock.sendall(b"MIC\n")
    rl = b""
    while not rl.endswith(b"\n"):
        c = sock.recv(1)
        if not c: break
        rl += c
    rate = args.rate or (int(rl.split()[1]) if rl.startswith(b"RATE") else 16585)
    print("✓ 采样率 %d Hz, 模型就绪. (board_server 播报时会自动暂停录音)\n" % rate)

    stop = threading.Event()

    # ── 读流线程: board_server MIC PCM → 队列 ──
    q = collections.deque(); lock = threading.Lock()
    def reader():
        while not stop.is_set():
            try:
                d = sock.recv(8192)
            except OSError:
                d = b""
            if not d:
                with lock: q.append(None)   # 流结束信号
                break
            with lock: q.append(np.frombuffer(d, dtype="<i2"))
    threading.Thread(target=reader, daemon=True).start()

    # ── 转写线程: 段队列 → whisper → 出字 (主循环不阻塞) ──
    import re
    seg_q = queue.Queue()
    def transcribe(seg):
        a = seg.astype(np.float32); g = np.gcd(int(rate), 16000)
        a = signal.resample_poly(a, 16000 // g, int(rate) // g); a /= max(1e-3, np.abs(a).max())
        # 关掉 hotwords 强偏置(会幻觉/复读); 只用温和的领域提示句 + 禁复读 + 不跨句条件
        segs, _ = model.transcribe(a, language="zh", vad_filter=True, beam_size=5,
                                   initial_prompt=DOMAIN_PROMPT,
                                   no_repeat_ngram_size=3, condition_on_previous_text=False)
        return "".join(s.text.strip() for s in segs)
    def is_junk(t):                                   # 空/纯标点/单字复读 视为噪声丢弃
        core = re.sub(r"[，。、？！,.\?!\s]", "", t)
        return len(core) < 2 or len(set(core)) <= 1
    def worker():
        while True:
            item = seg_q.get()
            if item is None: break
            seg, tag = item
            LOG("WORKER start transcribe %.1fs" % (len(seg) / rate))
            try: txt = transcribe(seg)
            except Exception as e: txt = "(转写出错: %s)" % e
            LOG("WORKER done: %s" % txt)
            if txt and not is_junk(txt):              # 跳过空/标点/复读垃圾
                sys.stdout.write("\r  ▶ %s%s%s\n" % (txt, tag, " " * 20)); sys.stdout.flush()
    threading.Thread(target=worker, daemon=True).start()

    # ── 主循环: VAD + 状态条 ──
    FR = max(1, int(rate * 0.03)); frame_dt = FR / float(rate)
    floor = None; cal = []; thr = args.thr or 9e9
    speech = []; in_speech = False; sil_run = 0.0
    carry = np.empty(0, dtype=np.int16); last_status = 0.0; cur_rms = 0.0; hb = [0]
    def emit(tag=""):
        nonlocal speech
        if speech:
            seg = np.concatenate(speech)
            if len(seg) / rate >= 0.3:
                seg_q.put((seg, tag)); LOG("EMIT %.1fs segq=%d" % (len(seg) / rate, seg_q.qsize()))
        speech = []

    print("先安静 ~1 秒校准本底 ..." if not args.thr else "阈值手动=%.0f" % thr, flush=True)
    try:
        while True:
            with lock: chunks = list(q); q.clear()
            ended = False
            if chunks:
                if chunks[-1] is None: ended = True; chunks = [c for c in chunks if c is not None]
                if chunks: carry = np.concatenate([carry] + chunks)
            while len(carry) >= FR:
                fr = carry[:FR]; carry = carry[FR:]
                rms = float(np.sqrt(np.mean(fr.astype(np.float32) ** 2))); cur_rms = rms
                if floor is None and not args.thr:
                    cal.append(rms)
                    if len(cal) * frame_dt >= 1.0:
                        floor = float(np.median(cal)); thr = max(floor * 3.0, floor + 120)
                        print("\r本底=%.0f → 阈值=%.0f. 开始说话吧。%s\n" % (floor, thr, " " * 10), flush=True)
                    continue
                if rms > thr:
                    in_speech = True; sil_run = 0.0; speech.append(fr)
                elif in_speech:
                    sil_run += frame_dt; speech.append(fr)
                    if sil_run >= args.sil:
                        emit(); in_speech = False; sil_run = 0.0
                if in_speech and sum(len(s) for s in speech) / rate >= args.maxlen:
                    emit(" …"); sil_run = 0.0      # 切一段, 继续听(in_speech 保持)
            if ended:
                print("\n[板子流结束]"); break
            now = time.time()
            if floor is not None and now - last_status > 0.2:
                hb[0] = (hb[0] + 1) % 4
                spin = "|/-\\"[hb[0]]               # 永远转动=活着; 停转=真卡死
                st = "说话中" if in_speech else "聆听中"
                pend = seg_q.qsize()
                bar = "#" * min(20, int(cur_rms / max(thr, 1) * 10))
                sys.stdout.write("\r%s [%s RMS%5.0f/阈%4.0f%s] %-20s" % (
                    spin, st, cur_rms, thr, (" 转写%d" % pend if pend else "    "), bar)); sys.stdout.flush()
                if hb[0] == 0:
                    LOG("alive in_speech=%s rms=%.0f carry=%d segq=%d" % (in_speech, cur_rms, len(carry), seg_q.qsize()))
                last_status = now
            time.sleep(0.02)
    except KeyboardInterrupt:
        emit(" (结束补转)")
        time.sleep(0.3)
        print("\n停止.")
    finally:
        stop.set()
        try: sock.close()
        except Exception: pass


if __name__ == "__main__":
    main()

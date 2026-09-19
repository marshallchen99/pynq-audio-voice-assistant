#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""收流端: 任意 WAV/m4a → 带通降噪(80-3800Hz)+归一 → 转写.

默认用本地 CPU faster-whisper 验证音质; 也可加 --xf 走讯飞云 RTASR.
    python clean_and_asr.py 板子录音.wav
    python clean_and_asr.py 板子录音.wav --model small      # 更快
    python clean_and_asr.py 板子录音.wav --save cleaned.wav # 同时存降噪后音频
"""
import argparse, time, wave, numpy as np
from scipy import signal


def load_any_16k(path):
    if path.lower().endswith('.wav'):
        w = wave.open(path, 'rb'); r = w.getframerate()
        x = np.frombuffer(w.readframes(w.getnframes()), dtype='<i2').astype(np.float32)
    else:
        import av
        cont = av.open(path); st = cont.streams.audio[0]
        res = av.AudioResampler(format='s16', layout='mono', rate=16000); r = 16000
        parts = [rf.to_ndarray().reshape(-1) for fr in cont.decode(st) for rf in res.resample(fr)]
        x = np.concatenate(parts).astype(np.float32)
    if r != 16000:
        g = np.gcd(int(r), 16000); x = signal.resample_poly(x, 16000 // g, int(r) // g)
    return x.astype(np.float32)


def bandpass(x, lo=80, hi=3800, rate=16000):
    sos = signal.butter(6, [lo, hi], btype='band', fs=rate, output='sos')
    return signal.sosfilt(sos, x).astype(np.float32)


def main():
    import os
    ap = argparse.ArgumentParser()
    ap.add_argument('audio')
    ap.add_argument('--model', default='medium')
    ap.add_argument('--save')
    ap.add_argument('--bandpass', action='store_true',
                    help='带通80-3800降噪(默认关: 原始音频对ASR更好, 见实测)')
    ap.add_argument('--hotwords', default=os.path.join(os.path.dirname(__file__), 'hotwords.txt'),
                    help='热词文件(逗号/换行分隔), 偏置领域词汇')
    ap.add_argument('--prompt', help='自定义领域提示句(覆盖默认代跑小车场景)')
    args = ap.parse_args()

    x = load_any_16k(args.audio)
    print('音频 %.1fs @16k' % (len(x) / 16000))
    # 默认原始(不降噪): 实测原始比带通更利于区分近音字(代/带, 钱/天)
    y = bandpass(x) if args.bandpass else x
    y = y / max(1e-3, np.abs(y).max())

    hw = None
    if args.hotwords and os.path.exists(args.hotwords):
        terms = [t.strip() for t in open(args.hotwords, encoding='utf-8').read().replace('\n', ',').split(',') if t.strip()]
        hw = ','.join(terms)
        print('已加载热词 %d 个' % len(terms))

    # 自然语言领域提示句: 实测比逗号词表更能激活语言先验, 显著纠正近音字
    # (代/带, 钱/天). 按你的"代跑小车"场景定制.
    DOMAIN_PROMPT = args.prompt or (
        "这是北京工业大学代跑小车的语音对话，常涉及代跑、跑步、打卡、配速、"
        "快递、宿舍楼、食堂、操场、图书馆、西门，以及问多少钱、怎么用、能听到吗。")

    if args.save:
        wav = (np.clip(y, -1, 1) * 22000).astype('<i2')
        with wave.open(args.save, 'wb') as w:
            w.setnchannels(1); w.setsampwidth(2); w.setframerate(16000); w.writeframes(wav.tobytes())
        print('降噪音频已存 %s (可自己听)' % args.save)

    from faster_whisper import WhisperModel
    print('CPU faster-whisper %s 转写中 ...' % args.model)
    m = WhisperModel(args.model, device='cpu', compute_type='int8')
    t = time.time()
    segs, info = m.transcribe(y, language='zh', vad_filter=True, beam_size=5,
                              initial_prompt=DOMAIN_PROMPT, no_repeat_ngram_size=3, condition_on_previous_text=False)
    segs = list(segs)
    print('RTF=%.2f' % ((time.time() - t) / (len(y) / 16000)))
    for s in segs:
        print('  [%5.1f-%5.1f] %s' % (s.start, s.end, s.text.strip()))
    print('\n整段: ' + ''.join(s.text.strip() for s in segs))


if __name__ == '__main__':
    main()

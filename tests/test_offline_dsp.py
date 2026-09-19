# -*- coding: utf-8 -*-
"""Offline tests for the board-side audio DSP (no PYNQ board required).

These tests stub out the `pynq` package so that board/audio_dma_driver.py and
board/board_server.py can be imported on a normal PC, then exercise the pure
NumPy parts of the pipeline:

  * playback: PCM16 -> 16-bit "density words" (what stream_to_pdm.v serialises)
  * capture : a synthetic 1 kHz tone is sigma-delta modulated at the PDM clock
              rate, packed 16 bits/word MSB-first (what pdm_capture.v produces),
              then demodulated with the same popcount + DC-tracking + box-filter
              chain that board_server.mic_loop() uses.

Run:  python3 -m pytest -q tests/      (or)   python3 tests/test_offline_dsp.py
"""
import os
import sys
import types

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "board"))

# ---- stub the pynq package (only names imported at module level) ----
_pynq = types.ModuleType("pynq")
_pynq.allocate = lambda shape, dtype: np.zeros(shape, dtype=dtype)
for _name in ("Bitstream", "MMIO", "Xlnk"):
    setattr(_pynq, _name, type(_name, (), {}))
sys.modules.setdefault("pynq", _pynq)

import audio_dma_driver as drv   # noqa: E402
import board_server as bs        # noqa: E402

PDM_CLK_HZ = 100e6 / 32          # audio_direct IP: 100 MHz / (2*16) = 3.125 MHz


def test_density_words_have_exact_popcount():
    for k in range(17):
        w = drv._build_density_word(k)
        assert bin(w).count("1") == k


def test_pcm_to_packed_is_monotonic():
    pcm = np.linspace(-32768, 32767, 1000).astype(np.int16)
    packed = drv.pcm16_to_packed_pdm(pcm)
    ones = np.array([bin(int(v)).count("1") for v in packed])
    # -32768 -> 0 ones; +32767 -> 15 ones ((65535*16)//65536), i.e. 0..15 of 16
    assert ones.min() == 0 and ones.max() == 15
    assert np.all(np.diff(ones) >= 0)


def _sigma_delta(x):
    """First-order 1-bit sigma-delta modulator, x in [-1, 1]."""
    out = np.empty(len(x), dtype=np.uint8)
    acc = 0.0
    for i, v in enumerate(x):
        acc += v - (1.0 if acc >= 0 else -1.0)
        out[i] = 1 if acc >= 0 else 0
    return out


def _pack_msb_first(bits):
    n = (len(bits) // 16) * 16
    b = bits[:n].reshape(-1, 16).astype(np.uint32)
    weights = (1 << np.arange(15, -1, -1)).astype(np.uint32)
    return (b * weights).sum(axis=1).astype(np.uint16)


def test_capture_chain_recovers_1khz_tone():
    dur = 0.12
    t = np.arange(int(PDM_CLK_HZ * dur)) / PDM_CLK_HZ
    bits = _sigma_delta(0.5 * np.sin(2 * np.pi * 1000.0 * t))
    words = _pack_msb_first(bits)
    word_rate = PDM_CLK_HZ / 16

    # same decimation choice as BoardServer._measure_rate()
    D = max(2, int(round(word_rate / bs.TARGET_RATE)))
    d1 = max(1, D // 2)
    d2 = max(1, int(round(D / float(d1))))
    out_rate = word_rate / (d1 * d2)

    # same per-chunk processing as BoardServer.mic_loop()
    ones = bs._POP[words]
    dc = float(ones.mean())
    sig = bs._box(bs._box(ones - dc, d1), d2)
    pcm = np.clip(sig * bs.GAIN, -32768, 32767)

    spec = np.abs(np.fft.rfft(pcm * np.hanning(len(pcm))))
    freqs = np.fft.rfftfreq(len(pcm), 1.0 / out_rate)
    peak = freqs[np.argmax(spec[1:]) + 1]
    assert abs(peak - 1000.0) < 20.0, peak
    assert 15000 < out_rate < 17000


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print("ok  ", name)
    print("all offline DSP tests passed")

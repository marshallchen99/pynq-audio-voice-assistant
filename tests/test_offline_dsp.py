# -*- coding: utf-8 -*-
"""Offline unit tests for board-side audio DSP and DMA driver logic (no PYNQ board required).

Stubs out the `pynq` package so `board/audio_dma_driver.py` and `board/board_server.py`
can be imported and verified on any standard Python 3 environment.

Run:
    python3 -m unittest discover -s tests -v
    python3 -m pytest -q tests/
"""
import os
import sys
import types
import unittest
from unittest.mock import patch

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "board"))

# ---- stub the pynq package (only names imported at module level) ----
_pynq = types.ModuleType("pynq")
_pynq.allocate = lambda shape, dtype: np.zeros(shape, dtype=dtype)
for _name in ("Bitstream", "MMIO", "Xlnk"):
    setattr(_pynq, _name, type(_name, (), {}))
sys.modules.setdefault("pynq", _pynq)

import audio_dma_driver as drv  # noqa: E402
import board_server as bs       # noqa: E402

PDM_CLK_HZ = 100e6 / 32         # audio_direct IP: 100 MHz / (2 * 16) = 3.125 MHz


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


class _MockSendChannel:
    def __init__(self):
        self.transfers = []
        self.waits = 0

    def transfer(self, buf):
        # Verify AudioDMA passes an exact-sized, un-sliced buffer object
        self.transfers.append((len(buf), buf.dtype, buf.flags["C_CONTIGUOUS"]))

    def wait(self):
        self.waits += 1


class _MockDMA:
    def __init__(self):
        self.sendchannel = _MockSendChannel()


class TestOfflineDSP(unittest.TestCase):
    def test_density_words_have_exact_popcount(self):
        for k in range(17):
            w = drv._build_density_word(k)
            self.assertEqual(bin(w).count("1"), k)
        self.assertEqual(drv._build_density_word(-3), 0x0000)
        self.assertEqual(drv._build_density_word(20), 0xFFFF)

    def test_pcm_to_packed_is_monotonic(self):
        pcm = np.linspace(-32768, 32767, 1000).astype(np.int16)
        packed = drv.pcm16_to_packed_pdm(pcm)
        ones = np.array([bin(int(v)).count("1") for v in packed])
        self.assertEqual(int(ones.min()), 0)
        self.assertEqual(int(ones.max()), 15)
        self.assertTrue(np.all(np.diff(ones) >= 0))

    def test_pcm_to_packed_upsample_factor(self):
        pcm = np.array([-32768, 0, 32767], dtype=np.int16)
        packed = drv.pcm16_to_packed_pdm(pcm, upsample_factor=4)
        self.assertEqual(len(packed), 12)
        self.assertTrue(np.all(packed[:4] == packed[0]))
        self.assertTrue(np.all(packed[4:8] == packed[4]))
        self.assertTrue(np.all(packed[8:] == packed[8]))

    def _demodulate_tone(self, freq_hz, dur=0.12, dc_bias=0.0):
        t = np.arange(int(PDM_CLK_HZ * dur)) / PDM_CLK_HZ
        sig_in = np.clip(dc_bias + 0.45 * np.sin(2 * np.pi * freq_hz * t), -0.95, 0.95)
        bits = _sigma_delta(sig_in)
        words = _pack_msb_first(bits)
        word_rate = PDM_CLK_HZ / 16

        D = max(2, int(round(word_rate / bs.TARGET_RATE)))
        d1 = max(1, D // 2)
        d2 = max(1, int(round(D / float(d1))))
        out_rate = word_rate / (d1 * d2)

        ones = bs._POP[words]
        dc = float(ones.mean())
        sig = bs._box(bs._box(ones - dc, d1), d2)
        pcm = np.clip(sig * bs.GAIN, -32768, 32767)
        return pcm, out_rate

    def test_capture_chain_recovers_1khz_tone(self):
        pcm, out_rate = self._demodulate_tone(1000.0)
        spec = np.abs(np.fft.rfft(pcm * np.hanning(len(pcm))))
        freqs = np.fft.rfftfreq(len(pcm), 1.0 / out_rate)
        peak = freqs[np.argmax(spec[1:]) + 1]
        self.assertLess(abs(peak - 1000.0), 20.0)
        self.assertTrue(15000 < out_rate < 17000)

    def test_capture_chain_recovers_multiple_speech_band_tones(self):
        for target_hz in (440.0, 2500.0):
            pcm, out_rate = self._demodulate_tone(target_hz, dur=0.14)
            spec = np.abs(np.fft.rfft(pcm * np.hanning(len(pcm))))
            freqs = np.fft.rfftfreq(len(pcm), 1.0 / out_rate)
            peak = freqs[np.argmax(spec[1:]) + 1]
            self.assertLess(abs(peak - target_hz), 25.0, f"missed {target_hz} Hz (got {peak:.1f})")

    def test_capture_chain_rejects_dc_bias(self):
        pcm, _ = self._demodulate_tone(1000.0, dc_bias=0.35)
        # After DC removal, mean should stay near zero relative to signal RMS
        rms = float(np.sqrt(np.mean(pcm ** 2)))
        self.assertGreater(rms, 100.0)
        self.assertLess(abs(float(np.mean(pcm))) / rms, 0.05)

    def test_audio_dma_chunking_respects_23bit_limit(self):
        mock_dma = _MockDMA()
        audio = drv.AudioDMA(mock_dma)
        # 3,200,000 words > 2 * 1,500,000 -> must split into [1_500_000, 1_500_000, 200_000]
        packed = np.zeros(3_200_000, dtype=np.uint16)
        audio.play_packed(packed)
        sizes = [t[0] for t in mock_dma.sendchannel.transfers]
        self.assertEqual(sizes, [1_500_000, 1_500_000, 200_000])
        self.assertEqual(mock_dma.sendchannel.waits, 3)
        self.assertTrue(all(t[1] == np.uint32 and t[2] for t in mock_dma.sendchannel.transfers))

    def test_audio_dma_calibrate_and_play_pcm16_resampling(self):
        mock_dma = _MockDMA()
        audio = drv.AudioDMA(mock_dma)
        # Simulate 200,000 words taking 0.8 s -> 250 kHz calibrated hardware frame rate
        with patch.object(drv.time, "monotonic", side_effect=[10.0, 10.8]):
            rate = audio.calibrate(n_words=200_000, verbose=False)
        self.assertAlmostEqual(rate, 250_000.0, places=1)
        self.assertTrue(audio._calibrated)

        # Play 0.2 s of 16 kHz PCM16 -> expects round(3200 * 250000 / 16000) = 50,000 packed words
        mock_dma.sendchannel.transfers.clear()
        pcm = np.zeros(3200, dtype=np.int16)
        audio.play_pcm16(pcm, sample_rate=16000, auto_calibrate=False)
        self.assertEqual([t[0] for t in mock_dma.sendchannel.transfers], [50_000])


def test_density_words_have_exact_popcount():
    TestOfflineDSP().test_density_words_have_exact_popcount()


def test_pcm_to_packed_is_monotonic():
    TestOfflineDSP().test_pcm_to_packed_is_monotonic()


def test_capture_chain_recovers_1khz_tone():
    TestOfflineDSP().test_capture_chain_recovers_1khz_tone()


if __name__ == "__main__":
    unittest.main(verbosity=2)

# -*- coding: utf-8 -*-
"""Protocol, archived audio evidence, and repository integrity tests (no hardware required)."""
import re
import socket
import struct
import sys
import threading
import types
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "board"))

# Stub pynq before importing board_server
_pynq = types.ModuleType("pynq")
_pynq.allocate = lambda shape, dtype: np.zeros(shape, dtype=dtype)
for _name in ("Bitstream", "MMIO", "Xlnk"):
    setattr(_pynq, _name, type(_name, (), {}))
sys.modules.setdefault("pynq", _pynq)

import board_server as bs  # noqa: E402


class _FakeAudio:
    def __init__(self):
        self.played = []
        self.playing_observed = []
        self._flag_ref = None

    def play_pcm16(self, pcm, sample_rate=16000):
        self.played.append((len(pcm), sample_rate))
        if self._flag_ref is not None:
            self.playing_observed.append(self._flag_ref.is_set())


class TestBoardProtocol(unittest.TestCase):
    def _make_server(self):
        srv = object.__new__(bs.BoardServer)
        srv.audio = _FakeAudio()
        srv.playing = threading.Event()
        srv.audio._flag_ref = srv.playing
        srv.play_lock = threading.Lock()
        srv.subs = set()
        srv.subs_lock = threading.Lock()
        return srv

    def test_mic_handshake_returns_measured_rate(self):
        srv = self._make_server()
        # Drive the real startup estimator with synthetic 4096-word reads.
        # The two rates exercise different decimation factors, not live hardware.
        for words_per_sec, expected in ((398040, 16585), (8080, 4040)):
            elapsed = 0.0

            def read_chunk():
                nonlocal elapsed
                elapsed += bs.MIC_BUF / words_per_sec
                return range(bs.MIC_BUF)

            srv.mic = types.SimpleNamespace(read_chunk=read_chunk)
            with patch.object(bs, "time", types.SimpleNamespace(time=lambda: elapsed)):
                srv.out_rate = srv._measure_rate()
            self.assertEqual(srv.out_rate, expected)
            self._check_mic_header(srv, expected)

    def _check_mic_header(self, srv, expected):
        c_sock, s_sock = socket.socketpair()
        c_sock.settimeout(2.0)
        t = threading.Thread(target=srv.handle, args=(s_sock, ("127.0.0.1", 0)), daemon=True)
        t.start()
        try:
            c_sock.sendall(b"MIC\n")
            line = c_sock.makefile("rb").readline()
            self.assertEqual(line, f"RATE {expected}\n".encode())
        finally:
            c_sock.close()
            t.join(timeout=2.0)

    def test_play_framing_and_half_duplex_flag(self):
        srv = self._make_server()
        c_sock, s_sock = socket.socketpair()
        t = threading.Thread(target=srv.handle, args=(s_sock, ("127.0.0.1", 0)), daemon=True)
        t.start()
        try:
            payload = np.arange(320, dtype="<i2").tobytes()
            c_sock.sendall(b"PLAY\n" + struct.pack("<I", len(payload)) + payload)
            reply = c_sock.makefile("rb").readline()
            self.assertEqual(reply, b"DONE\n")
            self.assertEqual(srv.audio.played, [(320, 16000)])
            self.assertEqual(srv.audio.playing_observed, [True])
            self.assertFalse(srv.playing.is_set())
        finally:
            c_sock.close()
            t.join(timeout=2.0)

    def test_unknown_role_returns_error(self):
        srv = self._make_server()
        c_sock, s_sock = socket.socketpair()
        t = threading.Thread(target=srv.handle, args=(s_sock, ("127.0.0.1", 0)), daemon=True)
        t.start()
        try:
            c_sock.sendall(b"INVALID\n")
            reply = c_sock.makefile("rb").readline()
            self.assertEqual(reply, b"ERR unknown role\n")
        finally:
            c_sock.close()
            t.join(timeout=2.0)


class TestArchivedAudioEvidence(unittest.TestCase):
    def _wav_stats(self, rel_path):
        path = ROOT / rel_path
        self.assertTrue(path.is_file(), f"missing {rel_path}")
        with wave.open(str(path), "rb") as wf:
            sr = wf.getframerate()
            samples = np.frombuffer(wf.readframes(wf.getnframes()), dtype="<i2").astype(np.float64)
        rms = float(np.sqrt(np.mean(samples ** 2)))
        clip_pct = float(np.mean((samples == -32768) | (samples == 32767)) * 100.0)
        return sr, rms, clip_pct

    def test_before_and_after_wav_metrics_match_documentation(self):
        sr_b, rms_b, clip_b = self._wav_stats("docs/audio/before_fix_camera_streaming_excerpt10s.wav")
        sr_a, rms_a, clip_a = self._wav_stats("docs/audio/after_hp1_fix_camera_streaming.wav")

        self.assertEqual(sr_b, 4040)
        self.assertAlmostEqual(rms_b, 13338.0, delta=5.0)
        self.assertAlmostEqual(clip_b, 2.48, delta=0.05)

        self.assertEqual(sr_a, 16581)
        self.assertAlmostEqual(rms_a, 181.0, delta=2.0)
        self.assertEqual(clip_a, 0.0)


class TestRepositoryIntegrity(unittest.TestCase):
    def test_pin_constraints_present(self):
        xdc = (ROOT / "hardware/constraints/pynq_z1_audio_direct.xdc").read_text()
        for pin in ("F17", "G18", "R18", "T17"):
            self.assertIn(pin, xdc)

    def test_readme_local_links_resolve(self):
        link_pat = re.compile(r"!?\[[^\]]*\]\(([^)#]+)(?:#[^)]+)?\)")
        for doc_name in ("README.md", "README_zh.md", "docs/noise_investigation.md", "docs/hardware_spec.md", "docs/rtl_verification.md"):
            doc = ROOT / doc_name
            text = doc.read_text()
            for target in link_pat.findall(text):
                if target.startswith(("http://", "https://", "mailto:")):
                    continue
                resolved = (doc.parent / target).resolve()
                self.assertTrue(resolved.exists(), f"{doc_name} -> broken link {target}")


if __name__ == "__main__":
    unittest.main(verbosity=2)

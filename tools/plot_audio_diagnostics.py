#!/usr/bin/env python3
"""Plot the two archived WAVs using their own header rates and full sample arrays."""
from pathlib import Path
import wave

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np


ROOT = Path(__file__).resolve().parent.parent
AUDIO_DIR = ROOT / "docs" / "audio"
OUT_PATH = ROOT / "docs" / "figures" / "I_before_after_audio.png"
BEFORE_WAV = AUDIO_DIR / "before_fix_camera_streaming_excerpt10s.wav"
AFTER_WAV = AUDIO_DIR / "after_hp1_fix_camera_streaming.wav"


def load_wav(path: Path):
    with wave.open(str(path), "rb") as wf:
        if (wf.getnchannels(), wf.getsampwidth()) != (1, 2):
            raise ValueError(f"{path}: expected mono PCM16")
        sr = wf.getframerate()
        n = wf.getnframes()
        samples = np.frombuffer(wf.readframes(n), dtype="<i2").astype(np.float64)
    if len(samples) != n or n < 4:
        raise ValueError(f"{path}: incomplete or too short")
    rms = np.sqrt(np.mean(samples ** 2))
    rail_pct = np.mean((samples == -32768) | (samples == 32767)) * 100
    return sr, samples, rms, rail_pct


def compute_psd_dbfs(samples: np.ndarray, sr: int, nfft: int = 1024):
    """One-sided Welch density (dBFS/Hz); remove the whole-file mean, FS = 32768."""
    x = (samples - samples.mean()) / 32768.0
    nfft = min(nfft, len(x))
    win = np.hanning(nfft)
    psd = np.zeros(nfft // 2 + 1)
    starts = range(0, len(x) - nfft + 1, nfft // 2)
    for start in starts:
        psd += np.abs(np.fft.rfft(x[start:start + nfft] * win)) ** 2
    psd /= len(starts) * sr * np.sum(win ** 2)
    # Fold negative frequencies except DC and (for even transforms) Nyquist.
    psd[1:(nfft + 1) // 2] *= 2
    freqs = np.fft.rfftfreq(nfft, d=1.0 / sr) / 1000.0
    return freqs, 10 * np.log10(np.maximum(psd, 1e-16))


def main():
    plt.rcParams.update({"axes.spines.top": False, "axes.spines.right": False,
                         "axes.grid": True, "grid.alpha": 0.25, "axes.axisbelow": True})
    fig = plt.figure(figsize=(11, 6.3), layout="constrained")
    grid = fig.add_gridspec(2, 2, hspace=0.12, wspace=0.05)
    spectrum = fig.add_subplot(grid[1, :])
    recordings = [
        (BEFORE_WAV, "Shared HP0 · excerpt", "#b33d32", 512),
        (AFTER_WAV, "Audio on HP1", "#176e60", 2048),
    ]
    for i, (path, label, color, nfft) in enumerate(recordings):
        sr, x, rms, rail_pct = load_wav(path)
        duration = len(x) / sr
        stats = f"{sr:,} Hz   ·   RMS {rms:,.0f}   ·   {rail_pct:.2f}% at PCM rails"
        print(f"{path.name}: {len(x)} samples, {duration:.3f} s, {stats}")
        ax = fig.add_subplot(grid[0, i])
        ax.plot(np.arange(len(x)) / sr, x, color=color, linewidth=0.4)
        ax.set(xlim=(0, duration), ylim=(-35000, 35000), xlabel="WAV time (s)",
               ylabel="PCM16 counts")
        ax.set_title(f"{label}  ({duration:.2f} s)\n{stats}", color=color,
                     fontweight="bold", fontsize=10.5, pad=9)
        f, db = compute_psd_dbfs(x, sr, nfft)
        spectrum.plot(f, db, linewidth=1.35, color=color,
                      label=f"{label}  (Nyquist {sr / 2000:.2f} kHz)")
    spectrum.set(xlabel="Frequency from WAV header (kHz)", ylabel="PSD (dBFS/Hz)")
    spectrum.set_xlim(left=0)
    spectrum.legend(loc="upper right", frameon=False, fontsize=10)
    fig.suptitle("PYNQ-Z1 recording levels and spectra with live video\n"
                 "Separate captures, different sample rates · not a controlled noise test",
                 fontsize=13, weight="bold")
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(OUT_PATH, dpi=220, bbox_inches="tight")
    plt.close(fig)
    print(f"Saved {OUT_PATH} ({OUT_PATH.stat().st_size:,} bytes)")


if __name__ == "__main__":
    main()

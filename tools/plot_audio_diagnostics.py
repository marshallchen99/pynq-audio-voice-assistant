#!/usr/bin/env python3
"""Generate before/after audio diagnostic figure from archived board recordings.

Reads the two real WAV recordings committed under docs/audio/:
  - before_fix_camera_streaming_excerpt10s.wav (shared S_AXI_HP0, camera streaming)
  - after_hp1_fix_camera_streaming.wav         (isolated S_AXI_HP1, camera streaming)

Outputs:
  docs/figures/I_before_after_audio.png  (300 dpi)
"""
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
        sr = wf.getframerate()
        n = wf.getnframes()
        raw = wf.readframes(n)
    samples = np.frombuffer(raw, dtype="<i2").astype(np.float64)
    rms = float(np.sqrt(np.mean(samples ** 2)))
    clip_pct = float(np.mean(np.abs(samples) >= 32767.0) * 100.0)
    return sr, samples, rms, clip_pct


def compute_psd_dbfs(samples: np.ndarray, sr: int, nfft: int = 1024):
    """Averaged Welch-style periodogram in dBFS using pure NumPy."""
    x = samples / 32768.0
    x = x - np.mean(x)
    nfft = min(nfft, len(x))
    step = max(1, nfft // 2)
    win = np.hanning(nfft)
    win_pow = np.sum(win ** 2)
    acc = np.zeros(nfft // 2 + 1, dtype=np.float64)
    count = 0
    for start in range(0, len(x) - nfft + 1, step):
        seg = x[start:start + nfft] * win
        spec = np.fft.rfft(seg)
        acc += (np.abs(spec) ** 2) / win_pow
        count += 1
    psd = acc / max(1, count)
    freqs = np.fft.rfftfreq(nfft, d=1.0 / sr) / 1000.0  # kHz
    db = 10.0 * np.log10(np.maximum(psd, 1e-12))
    return freqs, db


def main():
    sr_b, x_b, rms_b, clip_b = load_wav(BEFORE_WAV)
    sr_a, x_a, rms_a, clip_a = load_wav(AFTER_WAV)

    # Compare matching 4.5 s windows for fair visual waveform scale
    dur = min(4.5, len(x_b) / sr_b, len(x_a) / sr_a)
    nb = int(sr_b * dur)
    na = int(sr_a * dur)
    tb = np.arange(nb) / sr_b
    ta = np.arange(na) / sr_a

    fb, db_b = compute_psd_dbfs(x_b, sr_b, nfft=512)
    fa, db_a = compute_psd_dbfs(x_a, sr_a, nfft=2048)

    plt.rcParams.update({
        "font.family": "sans-serif",
        "font.sans-serif": ["DejaVu Sans", "Liberation Sans"],
        "axes.spines.top": False,
        "axes.spines.right": False,
        "axes.grid": True,
        "grid.alpha": 0.28,
        "grid.linestyle": "--",
        "figure.facecolor": "white",
    })

    fig = plt.figure(figsize=(12.2, 6.8), dpi=300)
    gs = fig.add_gridspec(2, 2, height_ratios=[1.0, 1.05], hspace=0.40, wspace=0.26)

    c_before = "#c0392b"
    c_after = "#1b7a68"

    # (a) Before waveform
    ax1 = fig.add_subplot(gs[0, 0])
    ax1.plot(tb, x_b[:nb], color=c_before, linewidth=0.55, alpha=0.9)
    ax1.axhline(32767, color="#7f1d1d", linestyle=":", linewidth=0.8)
    ax1.axhline(-32768, color="#7f1d1d", linestyle=":", linewidth=0.8)
    ax1.set_ylim(-35500, 35500)
    ax1.set_xlim(0, dur)
    ax1.set_title("(a) Before Fix: Shared S_AXI_HP0 (Camera Streaming)", fontsize=11, fontweight="bold", pad=8)
    ax1.set_xlabel("Time (s)", fontsize=9.5)
    ax1.set_ylabel("PCM16 Amplitude", fontsize=9.5)
    ax1.text(
        0.02, 0.94,
        f"Rate: {sr_b:,} Hz  |  RMS: {rms_b:,.0f}  |  Clipped: {clip_b:.2f}%",
        transform=ax1.transAxes, va="top", fontsize=8.8, fontweight="bold",
        color="#7f1d1d", bbox=dict(boxstyle="round,pad=0.3", facecolor="#fdecea", edgecolor="#e6b0aa"),
    )

    # (b) After waveform (same scale + zoomed inset)
    ax2 = fig.add_subplot(gs[0, 1])
    ax2.plot(ta, x_a[:na], color=c_after, linewidth=0.6, alpha=0.95)
    ax2.set_ylim(-35500, 35500)
    ax2.set_xlim(0, dur)
    ax2.set_title("(b) After Fix: Isolated S_AXI_HP1 (Same Y-Axis Scale)", fontsize=11, fontweight="bold", pad=8)
    ax2.set_xlabel("Time (s)", fontsize=9.5)
    ax2.set_ylabel("PCM16 Amplitude", fontsize=9.5)
    ax2.text(
        0.02, 0.94,
        f"Rate: {sr_a:,} Hz  |  RMS: {rms_a:,.0f}  |  Clipped: {clip_a:.2f}%",
        transform=ax2.transAxes, va="top", fontsize=8.8, fontweight="bold",
        color="#114b3f", bbox=dict(boxstyle="round,pad=0.3", facecolor="#e6f5f1", edgecolor="#9bd0c3"),
    )
    inset = ax2.inset_axes([0.52, 0.09, 0.45, 0.37])
    inset.set_facecolor("white")
    inset.plot(ta[:int(sr_a * 1.5)], x_a[:int(sr_a * 1.5)], color=c_after, linewidth=0.55)
    inset.set_ylim(-1000, 1000)
    inset.set_xlim(0, 1.5)
    inset.set_title("Zoomed (±1,000, 0–1.5 s)", fontsize=7.8, pad=2)
    inset.tick_params(labelsize=7)
    inset.grid(True, alpha=0.25, linestyle=":")

    # (c) Power Spectral Density
    ax3 = fig.add_subplot(gs[1, 0])
    ax3.plot(fb, db_b, color=c_before, linewidth=1.6, label=f"Before (HP0 shared, Nyquist = {sr_b/2000:.2f} kHz)")
    ax3.plot(fa, db_a, color=c_after, linewidth=1.6, label=f"After (HP1 isolated, Nyquist = {sr_a/2000:.2f} kHz)")
    ax3.axvline(sr_b / 2000.0, color=c_before, linestyle="--", linewidth=1.0, alpha=0.75)
    ax3.set_xlim(0, 8.5)
    ax3.set_ylim(-92, 8)
    ax3.set_title("(c) Averaged Power Spectrum (Archived Board WAVs)", fontsize=11, fontweight="bold", pad=8)
    ax3.set_xlabel("Frequency (kHz)", fontsize=9.5)
    ax3.set_ylabel("Power (dBFS / bin)", fontsize=9.5)
    ax3.legend(loc="lower right", fontsize=8.3, frameon=True, facecolor="white", framealpha=0.95)
    ax3.annotate(
        "Starved Nyquist\n(2.02 kHz)",
        xy=(sr_b / 2000.0, -24), xytext=(2.85, -26),
        arrowprops=dict(arrowstyle="->", color=c_before, lw=1.05),
        fontsize=8.5, color=c_before, fontweight="bold",
    )

    # (d) Normalized Before vs After Metrics Summary
    ax4 = fig.add_subplot(gs[1, 1])
    metrics = ["Effective Sample\nRate (kHz)", "Noise Floor\nRMS (÷1,000)", "Clipped\nSamples (%)"]
    before_vals = [sr_b / 1000.0, rms_b / 1000.0, clip_b]
    after_vals = [sr_a / 1000.0, rms_a / 1000.0, clip_a]
    x_pos = np.arange(len(metrics))
    width = 0.34
    bars_b = ax4.bar(x_pos - width / 2, before_vals, width, color=c_before, alpha=0.88, label="Before (HP0 shared)")
    bars_a = ax4.bar(x_pos + width / 2, after_vals, width, color=c_after, alpha=0.90, label="After (HP1 isolated)")
    ax4.set_xticks(x_pos)
    ax4.set_xticklabels(metrics, fontsize=9)
    ax4.set_ylim(0, 21.0)
    ax4.set_ylabel("Measured Value (per metric unit)", fontsize=9.5)
    ax4.set_title("(d) Measured Recovery Under Live Camera Streaming", fontsize=11, fontweight="bold", pad=8)
    ax4.legend(loc="upper right", fontsize=8.5, frameon=True, facecolor="white")

    labels_b = [f"{sr_b/1000:.2f} kHz", f"{rms_b:,.0f}", f"{clip_b:.2f}%"]
    labels_a = [f"{sr_a/1000:.2f} kHz\n(4.1×)", f"{rms_a:,.0f}\n(74×↓)", "0.00%"]
    for bar, txt in zip(bars_b, labels_b):
        ax4.text(bar.get_x() + bar.get_width() / 2, bar.get_height() + 0.4, txt,
                 ha="center", va="bottom", fontsize=8.2, color="#7f1d1d", fontweight="bold")
    for bar, txt in zip(bars_a, labels_a):
        ax4.text(bar.get_x() + bar.get_width() / 2 + 0.02, bar.get_height() + 0.4, txt,
                 ha="center", va="bottom", fontsize=8.2, color="#114b3f", fontweight="bold")

    fig.suptitle(
        "PYNQ-Z1 AXI Bus Contention Diagnosis: Measured Audio Recovery (HP0 Shared vs. HP1 Isolated)",
        fontsize=12.5, fontweight="bold", y=0.985,
    )
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(OUT_PATH, dpi=300, bbox_inches="tight")
    plt.close(fig)
    print(f"Saved {OUT_PATH} ({OUT_PATH.stat().st_size:,} bytes)")


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""Generate RTL timing diagrams from Icarus Verilog VCD traces.

Compiles and runs lightweight VCD-enabled copies of the self-checking testbenches
against the exact RTL modules under `hardware/rtl/` (`pdm_capture.v` and `stream_to_pdm.v`),
parses the simulated VCD transitions, and renders `docs/figures/J_rtl_waveforms.png` (300 dpi).
"""
from pathlib import Path
import re
import subprocess
import tempfile

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt


ROOT = Path(__file__).resolve().parent.parent
RTL_DIR = ROOT / "hardware" / "rtl"
SIM_DIR = ROOT / "hardware" / "sim"
OUT_PATH = ROOT / "docs" / "figures" / "J_rtl_waveforms.png"


def run_tb_with_vcd(tb_src: Path, rtl_src: Path, vcd_path: Path, tmp_dir: Path, top: str):
    """Inject a $dumpfile/$dumpvars block into a temporary copy of the testbench and run iverilog."""
    text = tb_src.read_text(encoding="utf-8")
    dump_block = f'\n    initial begin $dumpfile("{vcd_path}"); $dumpvars(0, {top}); end\n'
    patched = text.replace("endmodule", dump_block + "endmodule", 1)
    tb_tmp = tmp_dir / tb_src.name
    tb_tmp.write_text(patched, encoding="utf-8")
    vvp_bin = tmp_dir / f"{top}.vvp"
    subprocess.run(
        ["iverilog", "-g2012", "-o", str(vvp_bin), str(tb_tmp), str(rtl_src)],
        check=True,
    )
    res = subprocess.run(["vvp", str(vvp_bin)], check=True, capture_output=True, text=True)
    if "PASS:" not in res.stdout:
        raise RuntimeError(f"Testbench {top} did not PASS:\n{res.stdout}")


def parse_vcd(vcd_path: Path, wanted_names: set):
    """Read Icarus transitions and the simulation end time (ps)."""
    if not re.search(r"\$timescale\s+1\s*ps\s+\$end", vcd_path.read_text()):
        raise ValueError("Expected a 1 ps VCD timescale")
    id_to_names = {}
    scope_stack = []
    events = {n: [] for n in wanted_names}
    cur_t = 0

    with vcd_path.open("r", encoding="utf-8", errors="ignore") as f:
        in_defs = True
        for raw in f:
            line = raw.strip()
            if not line:
                continue
            if in_defs:
                if line.startswith("$scope"):
                    parts = line.split()
                    if len(parts) >= 3:
                        scope_stack.append(parts[2])
                elif line.startswith("$upscope"):
                    if scope_stack:
                        scope_stack.pop()
                elif line.startswith("$var"):
                    parts = line.split()
                    if len(parts) >= 5:
                        sym = parts[3]
                        sig = parts[4]
                        full = ".".join(scope_stack + [sig])
                        for candidate in (full, sig):
                            if candidate in wanted_names:
                                id_to_names.setdefault(sym, []).append(candidate)
                elif line.startswith("$enddefinitions"):
                    in_defs = False
            else:
                if line.startswith("#"):
                    cur_t = int(line[1:])
                elif line[0] in "01xzXZ":
                    val, sym = line[0], line[1:]
                    for name in id_to_names.get(sym, ()):
                        events[name].append((cur_t, val))
                elif line[0] in "bB":
                    parts = line[1:].split()
                    if len(parts) == 2:
                        val, sym = parts
                        for name in id_to_names.get(sym, ()):
                            events[name].append((cur_t, val))
    missing = [name for name, changes in events.items() if not changes]
    if missing:
        raise ValueError(f"Missing VCD data: {missing}")
    return events, cur_t / 1e6


def plot_digital_panel(ax, signals, t_start_us, t_end_us, title, color_map):
    """Render stacked digital logic waveforms over [t_start_us, t_end_us] (VCD times in ps)."""
    t0_ps = int(t_start_us * 1e6)
    t1_ps = int(t_end_us * 1e6)
    n = len(signals)
    yticks = []
    ylabels = []

    for idx, (label, evs, is_bus) in enumerate(signals):
        y_base = (n - 1 - idx) * 1.45
        yticks.append(y_base + 0.4)
        ylabels.append(label)
        col = color_map.get(label, "#1f4e78")

        # Build step series clipped to [t0_ps, t1_ps]
        last_val = "x"
        pts_t = [t_start_us]
        pts_v = []
        for t_ps, val in evs:
            if t_ps <= t0_ps:
                last_val = val
            elif t_ps <= t1_ps:
                if not pts_v:
                    pts_v.append(last_val)
                pts_t.append(t_ps / 1e6)
                pts_v.append(val)
                last_val = val
        if not pts_v:
            pts_v.append(last_val)
        pts_t.append(t_end_us)
        pts_v.append(last_val)

        if not is_bus:
            if any(v not in ("0", "1") for v in pts_v):
                raise ValueError(f"Unknown state for {label} in the selected interval")
            y_vals = [y_base + (0.82 if v == "1" else 0.0) for v in pts_v]
            ax.step(pts_t, y_vals, where="post", color=col, linewidth=1.35)
            ax.fill_between(pts_t, y_base, y_vals, step="post", color=col, alpha=0.12)
        else:
            # Draw bus envelope with hex labels where wide enough
            for k in range(len(pts_t) - 1):
                xa, xb = pts_t[k], pts_t[k + 1]
                ax.plot([xa, xb], [y_base, y_base], color=col, linewidth=1.15)
                ax.plot([xa, xb], [y_base + 0.82, y_base + 0.82], color=col, linewidth=1.15)
                ax.plot([xa, xa], [y_base, y_base + 0.82], color=col, linewidth=1.0)
                if (xb - xa) > (t_end_us - t_start_us) * 0.065:
                    try:
                        hx = f"0x{int(pts_v[k], 2):04X}"
                    except ValueError:
                        hx = pts_v[k]
                    ax.text(
                        (xa + xb) / 2, y_base + 0.41, hx,
                        ha="center", va="center", fontsize=8.5, fontweight="bold",
                        color="#1d2d44", family="monospace",
                    )

    ax.set_yticks(yticks)
    ax.set_yticklabels(ylabels, fontsize=8.8, family="monospace")
    ax.set_xlim(t_start_us, t_end_us)
    ax.set_ylim(-0.35, n * 1.45 + 0.15)
    ax.set_xlabel("Simulation Time (µs)", fontsize=9.2)
    ax.set_title(title, fontsize=10.6, fontweight="bold", pad=8)
    ax.grid(axis="x", linestyle="--", alpha=0.3)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)


def main():
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        vcd_cap = tmp / "pdm_capture.vcd"
        vcd_play = tmp / "stream_to_pdm.vcd"

        run_tb_with_vcd(SIM_DIR / "tb_pdm_capture.v", RTL_DIR / "pdm_capture.v", vcd_cap, tmp, "tb_pdm_capture")
        run_tb_with_vcd(SIM_DIR / "tb_stream_to_pdm.v", RTL_DIR / "stream_to_pdm.v", vcd_play, tmp, "tb_stream_to_pdm")

        cap_sigs = {
            "tb_pdm_capture.pdm_clk",
            "tb_pdm_capture.pdm_data",
            "tb_pdm_capture.tvalid",
            "tb_pdm_capture.tready",
            "tb_pdm_capture.tdata",
        }
        play_sigs = {
            "tb_stream_to_pdm.tvalid",
            "tb_stream_to_pdm.tready",
            "tb_stream_to_pdm.tlast",
            "tb_stream_to_pdm.amp_en",
            "tb_stream_to_pdm.pwm",
            "tb_stream_to_pdm.dut.holding",
            "tb_stream_to_pdm.dut.ser_done",
        }
        ev_cap, cap_end = parse_vcd(vcd_cap, cap_sigs)
        ev_play, play_end = parse_vcd(vcd_play, play_sigs)

    # Use the observed stall edges, serializer pulses and actual trace endpoints.
    ready = ev_cap["tb_pdm_capture.tready"]
    start, stop = next((a, b) for (a, v), (b, w) in zip(ready, ready[1:])
                       if v == "0" and w == "1")
    bp_start_us, bp_end_us = start / 1e6, stop / 1e6
    held = next(v for t, v in reversed(ev_cap["tb_pdm_capture.tdata"]) if t <= stop)
    rises = [t for t, v in ev_cap["tb_pdm_capture.pdm_clk"] if v == "1"]
    pdm_mhz = 1e6 / (rises[1] - rises[0])
    done = [t for t, v in ev_play["tb_stream_to_pdm.dut.ser_done"] if v == "1"]
    period_us = (done[-1] - done[-2]) / 1e6
    amp_off = max(t for t, v in ev_play["tb_stream_to_pdm.amp_en"] if v == "0")
    tail_ns = (amp_off - done[-1]) / 1e3
    print(f"Capture stall: {bp_start_us:.3f}–{bp_end_us:.3f} µs; "
          f"last ser_done: {done[-1]/1e6:.3f} µs; amp off: {amp_off/1e6:.3f} µs")

    plt.rcParams.update({
        "font.family": "sans-serif",
        "font.sans-serif": ["DejaVu Sans", "Liberation Sans"],
        "figure.facecolor": "white",
    })

    fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(12.0, 7.2), dpi=300)

    cmap_cap = {
        "pdm_clk": "#2b6cb0",
        "pdm_data (async)": "#4a5568",
        "m_axis_tvalid": "#1b7a68",
        "m_axis_tready": "#c0392b",
        "m_axis_tdata[15:0]": "#6c4aa6",
    }
    plot_digital_panel(
        ax1,
        [
            ("pdm_clk", ev_cap["tb_pdm_capture.pdm_clk"], False),
            ("pdm_data (async)", ev_cap["tb_pdm_capture.pdm_data"], False),
            ("m_axis_tvalid", ev_cap["tb_pdm_capture.tvalid"], False),
            ("m_axis_tready", ev_cap["tb_pdm_capture.tready"], False),
            ("m_axis_tdata[15:0]", ev_cap["tb_pdm_capture.tdata"], True),
        ],
        bp_start_us - 4.0,
        cap_end,
        f"(a) Capture · {pdm_mhz:.3f} MHz stimulus · TREADY low for {bp_end_us-bp_start_us:.3f} µs (shaded) · 0x{int(held, 2):04X} at release",
        cmap_cap,
    )
    ax1.axvspan(bp_start_us, bp_end_us, color="#fdecea", alpha=0.8, zorder=0)

    cmap_play = {
        "s_axis_tvalid": "#2b6cb0",
        "s_axis_tready": "#1b7a68",
        "s_axis_tlast": "#c0392b",
        "audio_shutdown": "#d97706",
        "pwm_audio_o": "#1f2937",
        "holding[15:0]": "#6c4aa6",
        "ser_done": "#1b7a68",
    }
    plot_digital_panel(
        ax2,
        [
            ("s_axis_tvalid", ev_play["tb_stream_to_pdm.tvalid"], False),
            ("s_axis_tready", ev_play["tb_stream_to_pdm.tready"], False),
            ("s_axis_tlast", ev_play["tb_stream_to_pdm.tlast"], False),
            ("ser_done", ev_play["tb_stream_to_pdm.dut.ser_done"], False),
            ("audio_shutdown", ev_play["tb_stream_to_pdm.amp_en"], False),
            ("pwm_audio_o", ev_play["tb_stream_to_pdm.pwm"], False),
            ("holding[15:0]", ev_play["tb_stream_to_pdm.dut.holding"], True),
        ],
        done[-5] / 1e6 - 0.5,
        play_end,
        f"(b) Playback · {period_us:.2f} µs steady word interval · amplifier off {tail_ns:g} ns after final ser_done rises",
        cmap_play,
    )

    fig.suptitle(
        "PYNQ-Z1 audio RTL · Icarus Verilog simulation traces",
        fontsize=12.4, fontweight="bold", y=0.988,
    )
    fig.tight_layout(rect=[0, 0, 1, 0.96])
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(OUT_PATH, dpi=300, bbox_inches="tight")
    plt.close(fig)
    print(f"Saved {OUT_PATH} ({OUT_PATH.stat().st_size:,} bytes)")


if __name__ == "__main__":
    main()

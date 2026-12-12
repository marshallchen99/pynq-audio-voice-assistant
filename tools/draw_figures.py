#!/usr/bin/env python3
"""Redraw the English architecture diagrams in docs/figures/.

The original slide diagrams had Chinese labels and some layout overlaps. This
script redraws them with matplotlib only (no CJK fonts needed). The content is
taken from the code and write-ups in this repository.

    python3 tools/draw_figures.py            # writes docs/figures/*.png
"""
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch

OUT = Path(__file__).resolve().parent.parent / "docs" / "figures"

# role colours: (edge, fill)
PL = ("#d62728", "#fdecea")      # FPGA logic
SW = ("#4b7f2a", "#eef6e8")      # on-board software
CLOUD = ("#e07b24", "#fff3e6")   # cloud services
NET = ("#3a6fc4", "#eaf1fb")     # team relay / web / generic
MEM = ("#3a6fc4", "#eaf1fb")
EXT = ("#777777", "#f1f1f1")     # external parts / teammates' peripherals
FRAME = ("#9fb4d6", "#f7f9fd")   # grouping container

plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 10})


def canvas(w, h):
    fig, ax = plt.subplots(figsize=(w, h), dpi=150)
    ax.set_xlim(0, w)
    ax.set_ylim(0, h)
    ax.axis("off")
    return fig, ax


def box(ax, x, y, w, h, text, style, fs=9.5, weight="normal", lw=1.6, z=2):
    edge, fill = style
    ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0,rounding_size=0.06",
                                ec=edge, fc=fill, lw=lw, zorder=z))
    if text:
        ax.text(x + w / 2, y + h / 2, text, ha="center", va="center", fontsize=fs,
                weight=weight, zorder=z + 1, linespacing=1.35)
    return (x, y, w, h)


def frame(ax, x, y, w, h, title, style=FRAME, fs=10.5, tcolor=None):
    """Container with its title in a strip above the children."""
    edge, fill = style
    ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0,rounding_size=0.08",
                                ec=edge, fc=fill, lw=1.4, zorder=0))
    ax.text(x + 0.15, y + h - 0.12, title, ha="left", va="top", fontsize=fs,
            weight="bold", color=tcolor or edge, zorder=1)


def arrow(ax, p, q, color="#555555", lw=1.8, style="-|>", ls="-", rad=0.0, z=4):
    ax.add_patch(FancyArrowPatch(p, q, arrowstyle=style, mutation_scale=13, color=color,
                                 lw=lw, linestyle=ls, zorder=z,
                                 connectionstyle="arc3,rad=%s" % rad))


def label(ax, x, y, text, color="#333333", fs=8.5, ha="center", va="center", **kw):
    ax.text(x, y, text, ha=ha, va=va, fontsize=fs, color=color, zorder=6, **kw)


def save(fig, name):
    fig.savefig(OUT / name, bbox_inches="tight", pad_inches=0.12, facecolor="white")
    plt.close(fig)
    print("wrote", OUT / name)


# ---------------------------------------------------------------------------
def sys_arch():
    fig, ax = canvas(13, 8.6)
    # tier 1: web + cloud
    frame(ax, 0.3, 6.9, 6.2, 1.55, "(1) Web console  [teammates]", NET)
    box(ax, 0.5, 7.0, 5.8, 1.05, "Browser on PC / tablet / phone\n"
        "on-screen & physical keyboard, gamepad, touch D-pad\n"
        "video view, voice-chat panel, login / control lock, e-stop", NET, fs=8.8)
    frame(ax, 7.9, 6.9, 4.8, 1.55, "Cloud AI services", CLOUD)
    box(ax, 8.1, 7.0, 4.4, 1.05, "Aliyun real-time ASR / TTS\nDeepSeek LLM chat\n"
        "(reached through the car phone's mobile data)", CLOUD, fs=8.8)
    # tier 2: relay
    frame(ax, 0.3, 5.0, 7.3, 1.45, "(2) Public relay server  [teammates]", NET)
    box(ax, 0.5, 5.1, 6.9, 0.95, "WebSocket relay: control / video / audio-text / status channels\n"
        "account & control-lock auth, on-demand video", NET, fs=8.8)
    # tier 3: board
    frame(ax, 0.3, 0.25, 12.4, 4.35,
          "(3) PYNQ-Z1 car board (Zynq-7020, PS + PL, FCLK0 = 100 MHz)", FRAME, fs=10.5,
          tcolor="#3a5a8c")
    frame(ax, 0.55, 1.55, 5.6, 2.6, "PS: ARM Cortex-A9, Linux", SW)
    box(ax, 0.75, 3.15, 5.2, 0.6, "car_net_client: relay link, remote control,\n"
        "video/status upload, reconnect  [teammates]", SW, fs=8.3)
    box(ax, 0.75, 2.42, 5.2, 0.6, "motion state machine, e-stop priority,\n"
        "OpenCV line following  [teammates]", SW, fs=8.3)
    box(ax, 0.75, 1.69, 5.2, 0.6, "voice assistant: ASR -> DeepSeek -> TTS,\n"
        "board_server + audio DMA drivers  [this repo]", SW, fs=8.3, lw=2.6)
    frame(ax, 6.85, 1.55, 5.6, 2.6, "PL: FPGA custom IP", PL)
    box(ax, 7.05, 3.15, 5.2, 0.6, "sccb_master + ov5640_cfg_init_ctrl\n"
        "(OV5640 register init)  [teammates]", PL, fs=8.3)
    box(ax, 7.05, 2.42, 5.2, 0.6, "ov5640_dvp_capture + vid_in_axi4s + VDMA\n"
        "video capture (S_AXI_HP0)  [teammates]", PL, fs=8.3)
    box(ax, 7.05, 1.69, 5.2, 0.6, "pdm_capture / stream_to_pdm + 2 audio DMAs\n"
        "mic + speaker (S_AXI_HP1)  [this repo]", PL, fs=8.3, lw=2.6)
    arrow(ax, (6.15, 2.85), (6.85, 2.85), color="#666666", style="<|-|>")
    label(ax, 6.5, 3.25, "AXI", fs=8.5, color="#555555")
    # PL motion controller + peripherals, below the containers
    box(ax, 7.05, 0.45, 5.2, 0.8, "axi_lite_motion_ctrl: 4-wheel STEP/DIR\n"
        "(M_AXI_GP0)  [teammates]", PL, fs=8.3)
    box(ax, 0.55, 0.45, 1.75, 0.8, "OV5640 camera\n(DVP / SCCB)", EXT, fs=8.3)
    box(ax, 2.45, 0.45, 1.75, 0.8, "PDM mic +\n3.5 mm output", EXT, fs=8.3)
    box(ax, 4.35, 0.45, 1.8, 0.8, "stepper drivers\n+ car phone (USB)", EXT, fs=8.3)
    # links between tiers
    arrow(ax, (2.6, 6.9), (2.6, 6.45), color=NET[0], style="<|-|>")
    label(ax, 2.8, 6.67, "control / status / JPEG video / audio text", color=NET[0], fs=8, ha="left")
    arrow(ax, (3.95, 5.0), (3.95, 4.6), color=NET[0], style="<|-|>")
    label(ax, 5.2, 4.8, "WebSocket (text + JPEG)", color=NET[0], fs=8)
    arrow(ax, (9, 6.9), (9, 4.6), color=CLOUD[0], style="<|-|>", ls="--")
    label(ax, 10.85, 5.75, "ASR audio up / TTS audio down\nDeepSeek text\n(direct, not via relay)",
          color=CLOUD[0], fs=9)
    save(fig, "Sys_arch.png")


# ---------------------------------------------------------------------------
def a_arch():
    fig, ax = canvas(13.5, 5.6)
    frame(ax, 0.15, 0.25, 9.2, 5.1, "PYNQ-Z1 · combined camera + audio design", FRAME, tcolor="#3a5a8c")
    for y, name, pin, rtl, dma, direction in [
        (4.0, "Capture", "PDM mic\nF17 / G18", "pdm_capture\n16-bit words", "S2MM", "-|>"),
        (1.4, "Playback", "3.5 mm jack\nR18 / T17", "stream_to_pdm\nserial output", "MM2S", "<|-"),
    ]:
        label(ax, 0.45, y + 0.77, name, color=PL[0], fs=10, ha="left", weight="bold")
        box(ax, 0.45, y - 0.55, 1.4, 1.1, pin, EXT)
        box(ax, 2.25, y - 0.55, 1.8, 1.1, rtl, PL)
        box(ax, 4.45, y - 0.55, 1.6, 1.1, f"{dma} DMA\nHP1 / DDR", PL)
        for x in (1.85, 4.05, 6.05):
            arrow(ax, (x, y), (x + 0.4, y), color=PL[0], style=direction)
    label(ax, 3.25, 2.8, "Camera VDMA uses HP0 · DDR is shared", color="#3a5a8c", fs=9)
    box(ax, 6.45, 0.6, 2.55, 4.2, "Linux on ARM\n\nboard_server\nDMA + PCM conversion\n\nTCP :8800\nMIC / PLAY\n\nVoice assistant\nCloud API client", SW)
    for y, service, style in [
        (4.75, "Aliyun ASR\n16 kHz PCM → text", CLOUD),
        (3.45, "DeepSeek chat\nTranscript → reply", CLOUD),
        (2.15, "Aliyun TTS\nReply → 16 kHz PCM", CLOUD),
        (0.85, "Team relay · /car/audio\nText and commands only", NET),
    ]:
        box(ax, 10.25, y - 0.5, 3.0, 1.0, service, style)
        arrow(ax, (9, y - 0.14 if y == 4.75 else y), (10.25, y - 0.14 if y == 4.75 else y),
              color=style[0], style="<|-|>")
    save(fig, "A_arch.png")


# ---------------------------------------------------------------------------
def b_pdmcap():
    fig, ax = canvas(13.5, 2.9)
    xs = [0.2, 2.45, 4.7, 6.95, 9.2, 11.45]
    texts = [("PDM mic (async)\nclk F17 ~3.125 MHz\ndata G18", PL),
             ("3 FFs on clock\n2 FFs on data\nrising-edge detect", NET),
             ("16-bit shift register\nMSB-first\nshift_reg", NET),
             ("full word -> AXIS\ntvalid, tlast = 0\nframe_pend", NET),
             ("16 → 32 bits\nthen AXIS FIFO\n4096 entries", NET),
             ("S2MM DMA\nreset per transfer\nHP0 / HP1 → DDR", PL)]
    for x, (t, s) in zip(xs, texts):
        box(ax, x, 0.8, 1.95, 1.1, t, s, fs=8.5)
    for x in xs[1:]:
        arrow(ax, (x - 0.3, 1.35), (x, 1.35), color=NET[0])
    label(ax, 6.75, 2.45, "Capture · audio_direct supplies the clock; pdm_capture samples the microphone data",
          color=PL[0], fs=10, weight="bold")
    label(ax, 6.75, 0.35, "One new word per 16 rising edges. With TREADY high, each word transfers twice; during a long stall TDATA can change.",
          color=NET[0], fs=9)
    save(fig, "B_pdmcap.png")


# ---------------------------------------------------------------------------
def c_play():
    fig, ax = canvas(13.5, 2.9)
    xs = [0.2, 2.05, 3.9, 5.75, 7.6, 9.6, 11.6]
    texts = [("DDR\n(PS)", MEM), ("MM2S DMA\n32-bit AXIS\nHP0 / HP1", PL),
             ("AXIS FIFO\ndepth 4096\nburst buffer", NET), ("subset converter\n32 -> 16\nlow 16 bits", NET),
             ("stream_to_pdm.v\nhold word / en\ntready pacing", PL),
             ("inlined PdmSer\n/25 divider\npwm = bit[15]", PL),
             ("R18 -> RC low-pass\n-> 3.5 mm jack\nT17 amp enable", PL)]
    for x, (t, s) in zip(xs, texts):
        box(ax, x, 0.8, 1.65 if x < 7.6 else 1.8, 1.1, t, s, fs=8.3)
    for i, x in enumerate(xs[1:]):
        arrow(ax, (x - 0.2, 1.35), (x, 1.35), color=PL[0])
    label(ax, 6.75, 2.45, "Playback · steady serializer input: 25 × 16 clocks at 100 MHz = 4 µs/word (250 k words/s)",
          color=NET[0], fs=10, weight="bold")
    label(ax, 6.75, 0.35, "tready = ~en | ser_done. With no next word after TLAST, the amplifier turns off one clock into the final bit.",
          color=PL[0], fs=9)
    save(fig, "C_play.png")


# ---------------------------------------------------------------------------
def d_driver():
    fig, ax = canvas(13.5, 4.3)
    g, o = SW, CLOUD
    ax.text(0.2, 4.15, "Playback: AudioDMA.play_pcm16()", fontsize=10.5, weight="bold",
            color=g[0], va="top")
    row = [("PCM16\n@ 16 kHz", MEM), ("calibrate(): estimate\nwall-clock throughput\n(~250 k words/s)", g),
           ("Density mapping\n0–15 ones per word,\nspread evenly", g),
           ("play_packed(): chunks of\nup to 1.5 M words\n(6,000,000 bytes)", g),
           ("MM2S transfer\nthen wait for DMA\ncompletion", MEM)]
    xs = [0.2, 2.35, 5.0, 7.65, 10.9]
    ws = [1.8, 2.3, 2.3, 2.9, 2.3]
    for x, w, (t, s) in zip(xs, ws, row):
        box(ax, x, 2.45, w, 1.1, t, s, fs=8.5)
    for i in range(1, 5):
        arrow(ax, (xs[i - 1] + ws[i - 1], 3.0), (xs[i], 3.0), color=g[0])
    label(ax, 6.75, 2.1, "Each 16-bit word occupies one 32-bit DMA slot. Exact-size CMA buffers avoid slicing on the PYNQ 2.x image.", color=PL[0], fs=9)
    ax.text(0.2, 1.85, "Capture: MicCapture (S2MM, simple mode)", fontsize=10.5, weight="bold",
            color=o[0], va="top")
    row = [("S2MM DMA\nreset per transfer\n(recover from halt)", o),
           ("read_chunk(): one\n4096-word buffer\nin board_server", o),
           ("board_server: popcount\n-> DC tracking\n-> 2-stage box filter", o),
           ("decimate d1 x d2 from\nmeasured word rate\n-> PCM16 ~16.6 kHz", o),
           ("PCM16\n-> assistant / ASR", MEM)]
    for x, w, (t, s) in zip(xs, ws, row):
        box(ax, x, 0.2, w, 1.1, t, s, fs=8.5)
    for i in range(1, 5):
        arrow(ax, (xs[i - 1] + ws[i - 1], 0.75), (xs[i], 0.75), color=o[0])
    save(fig, "D_driver.png")


# ---------------------------------------------------------------------------
def e_server():
    fig, ax = canvas(13.5, 3.9)
    frame(ax, 0.2, 0.7, 5.4, 3.0, "board_server (root, single process)", FRAME, tcolor="#3a5a8c")
    box(ax, 0.4, 2.45, 2.3, 0.75, "load overlay once\n(--no-download = attach)", NET, fs=8.5)
    box(ax, 0.4, 0.9, 2.3, 1.1, "AudioDMA (dma_tx)\nMicCapture (dma_rx)\ntwo independent DMAs", SW, fs=8.5)
    box(ax, 3.0, 0.9, 2.4, 1.6, "mic_loop thread\ncapture -> popcount\n-> DC tracking (0.99/0.01)\n"
        "-> box filters -> GAIN\n-> all subscribers", SW, fs=8.3)
    arrow(ax, (1.55, 2.45), (1.55, 2.0), color=NET[0])
    arrow(ax, (2.7, 1.45), (3.0, 1.6), color=SW[0])
    box(ax, 6.1, 2.75, 5.0, 0.7, "TCP :8800  -  first line of a connection declares its role", NET, fs=9)
    box(ax, 6.1, 0.9, 2.35, 1.35, '"MIC\\n"\n-> "RATE n"\n-> continuous PCM16', NET, fs=8.5)
    box(ax, 8.75, 0.9, 2.35, 1.35, '"PLAY\\n"\n-> [4-byte len][PCM16]\n-> play -> "DONE"', NET, fs=8.5)
    box(ax, 11.4, 0.9, 1.95, 1.35, "half-duplex:\nplaying.set()\npauses capture while\nspeaking", PL, fs=8.3)
    arrow(ax, (5.6, 3.1), (6.1, 3.1), color=NET[0])
    arrow(ax, (7.27, 2.75), (7.27, 2.25), color=NET[0])
    arrow(ax, (9.92, 2.75), (9.92, 2.25), color=NET[0])
    arrow(ax, (11.1, 1.57), (11.4, 1.57), color=PL[0])
    label(ax, 6.75, 0.3, "RATE is an estimate from startup throughput and decimation. DONE acknowledges a handled frame, even on a logged playback error.", color=NET[0], fs=8.5)
    save(fig, "E_server.png")


# ---------------------------------------------------------------------------
def f_orch():
    fig, ax = canvas(13.5, 6.3)
    cols = [("board_server", SW, 1.2), ("Voice assistant", SW, 4.0),
            ("Aliyun ASR", CLOUD, 6.8), ("DeepSeek", CLOUD, 9.6), ("Aliyun TTS", CLOUD, 12.3)]
    for name, s, x in cols:
        box(ax, x - 1.15, 5.55, 2.3, 0.55, name, s, fs=10)
        ax.plot([x, x], [0.55, 5.55], color="#c5cde0", lw=1.2, zorder=1)
    def msg(x0, x1, y, text, color):
        arrow(ax, (x0, y), (x1, y), color=color)
        label(ax, (x0 + x1) / 2, y + 0.2, text, color=color, fs=9,
              bbox=dict(facecolor="white", edgecolor="none", pad=0.5))
    msg(1.2, 4.0, 4.95, "MIC · RATE + PCM16", SW[0])
    msg(4.0, 6.8, 4.35, "16 kHz PCM16", SW[0])
    msg(6.8, 4.0, 3.75, "Partial and final text", NET[0])
    msg(4.0, 9.6, 3.15, "Latest queued final text + prompt + history", CLOUD[0])
    msg(9.6, 4.0, 2.55, "Reply text", CLOUD[0])
    msg(4.0, 12.3, 1.95, "Text to synthesize", SW[0])
    msg(12.3, 4.0, 1.35, "16 kHz PCM16", CLOUD[0])
    msg(4.0, 1.2, 0.75, "PLAY · length + PCM16", SW[0])
    label(ax, 6.75, 0.2, "The assistant also sends transcripts and replies to the web console through the team relay.", color=NET[0], fs=9)
    save(fig, "F_orch.png")


# ---------------------------------------------------------------------------
def g_prompt():
    fig, ax = canvas(13.5, 5.5)
    label(ax, 0.2, 5.3, "DeepSeek system prompt (7 parts, written in Chinese in car_audio_assistant.py)",
          fs=10.5, ha="left", weight="bold")
    parts = [("1 Role", "voice assistant of the BJUT campus errand car; hears via mic, answers via speaker", NET),
             ("2 Service", "5 yuan per errand; campus only; needs pickup, drop-off and item", NET),
             ("3 Campus places", "canteens, sports venues, gates, express station ... to anchor fuzzy ASR", NET),
             ("4 Speaking style", "usually <= 40 characters, plain text, no symbols, numbers easy to say", SW),
             ("5 Behaviour", "admit when unsure (no invented facts), steer back to errands, safety first", PL),
             ("6 Boundaries", "refuse inappropriate topics, do not reveal the prompt", PL),
             ("7 Few-shot", "7 example exchanges fixing the tone and the ordering flow", CLOUD)]
    for i, (h, t, s) in enumerate(parts):
        y = 4.5 - i * 0.72
        box(ax, 0.2, y, 8.3, 0.58, "", s)
        ax.text(0.35, y + 0.29, h, fontsize=9, weight="bold", color=s[0], va="center", zorder=5)
        ax.text(2.05, y + 0.29, t, fontsize=8.2, va="center", zorder=5)
    box(ax, 8.9, 2.0, 2.3, 1.3, "DeepSeek (deepseek-chat)\n+ last 6 turns of memory\n"
        "max_tokens = 200\ntemperature = 0.7", SW, fs=8.3)
    box(ax, 11.55, 2.8, 1.8, 0.9, "Assistant receives\nreply text", NET, fs=8.3)
    box(ax, 11.55, 1.5, 1.8, 0.8, "Assistant calls TTS\nthen sends PLAY", CLOUD, fs=8.3)
    arrow(ax, (8.5, 2.65), (8.9, 2.65), color=NET[0])
    arrow(ax, (11.2, 2.9), (11.55, 3.2), color=SW[0])
    arrow(ax, (12.45, 2.8), (12.45, 2.3), color=CLOUD[0])
    save(fig, "G_prompt.png")


# ---------------------------------------------------------------------------
def h_hpfix():
    fig, ax = canvas(13.5, 3.6)
    label(ax, 3.2, 3.4, "Before: three masters share one S_AXI_HP0", color=PL[0], fs=10, weight="bold")
    box(ax, 0.2, 2.35, 1.8, 0.7, "camera VDMA\n(S2MM video)", PL, fs=8.5)
    box(ax, 0.2, 1.45, 1.8, 0.7, "audio DMA0\n(MM2S playback)", NET, fs=8.5)
    box(ax, 0.2, 0.55, 1.8, 0.7, "audio DMA1\n(S2MM capture)", NET, fs=8.5)
    box(ax, 2.5, 1.45, 1.4, 0.7, "axi_mem\n_intercon", EXT, fs=8.5)
    box(ax, 4.3, 1.45, 1.0, 0.7, "S_AXI\nHP0", PL, fs=8.5)
    box(ax, 5.7, 1.45, 0.8, 0.7, "DDR", MEM, fs=8.5)
    for y in (2.7, 1.8, 0.9):
        arrow(ax, (2.0, y), (2.5, 1.8), color="#777777")
    arrow(ax, (3.9, 1.8), (4.3, 1.8), color=PL[0])
    arrow(ax, (5.3, 1.8), (5.7, 1.8), color=PL[0])
    label(ax, 3.35, 0.15, "All three masters request DDR access via one interconnect.", color=PL[0], fs=9)
    ax.plot([6.95, 6.95], [0.1, 3.5], color="#bbbbbb", lw=1, ls="--")
    label(ax, 10.2, 3.4, "After: both audio DMAs on HP1, camera stays on HP0", color=SW[0], fs=10,
          weight="bold")
    box(ax, 7.3, 2.35, 1.9, 0.7, "camera VDMA", PL, fs=8.5)
    box(ax, 7.3, 1.35, 1.9, 0.6, "audio DMA0 playback", SW, fs=8.3)
    box(ax, 7.3, 0.55, 1.9, 0.6, "audio DMA1 capture", SW, fs=8.3)
    box(ax, 9.9, 2.35, 1.2, 0.7, "S_AXI HP0", PL, fs=8.5)
    box(ax, 9.9, 0.95, 1.2, 0.7, "S_AXI HP1", SW, fs=8.5)
    box(ax, 11.8, 1.65, 0.9, 0.7, "DDR", MEM, fs=8.5)
    arrow(ax, (9.2, 2.7), (9.9, 2.7), color=PL[0])
    arrow(ax, (9.2, 1.65), (9.9, 1.4), color=SW[0])
    arrow(ax, (9.2, 0.85), (9.9, 1.15), color=SW[0])
    arrow(ax, (11.1, 2.7), (11.8, 2.1), color=PL[0])
    arrow(ax, (11.1, 1.3), (11.8, 1.9), color=SW[0])
    label(ax, 10.2, 0.15, "Separate interconnects and HP ports, still sharing DDR.", color=SW[0], fs=9)
    save(fig, "H_hpfix.png")


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    for f in (sys_arch, a_arch, b_pdmcap, c_play, d_driver, e_server, f_orch, g_prompt, h_hpfix):
        f()

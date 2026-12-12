# PYNQ-Z1 Audio Subsystem & Voice Assistant

[![FPGA](https://img.shields.io/badge/FPGA-Xilinx%20Zynq--7020%20%28PYNQ--Z1%29-0f6d5c?style=flat-square)](docs/hardware_spec.md)
[![RTL](https://img.shields.io/badge/RTL-Verilog%20%2B%20AXI4--Stream-1d4e89?style=flat-square)](hardware/rtl/)
[![Verification](https://img.shields.io/badge/Verification-Icarus%20Verilog%20%2B%2014%20Offline%20Tests-2e7d32?style=flat-square)](#offline-verification)
[![License: MIT](https://img.shields.io/badge/License-MIT-555555?style=flat-square)](LICENSE)

[中文](README_zh.md) · [Bus contention](docs/noise_investigation.md) · [Recordings](#results) · [Offline checks](#offline-verification) · [Build](#how-to-run)

**A robot car that listens and speaks while streaming video.** I built the audio subsystem,
from the FPGA microphone and playback logic to the Python DMA drivers and voice assistant,
for a four-person course project at Beijing University of Technology (2026).

When video started, the microphone driver returned about **8,080 words/s instead of 398,000**.
I traced the problem to contention on the [shared path to HP0](docs/noise_investigation.md) and wrote the HP1 patch.
A teammate integrated the full FPGA design and rebuilt it with audio and video on separate ports.

![Audio subsystem architecture](docs/figures/A_arch.png)
<sub>The board calls the speech and chat services directly. The relay's audio channel carries text and commands, not PCM.</sub>

---

## Highlights

- **Two custom RTL modules (written for this project)**:
  - [`pdm_capture.v`](hardware/rtl/pdm_capture.v) passively taps the on-board MEMS microphone's
    PDM stream, synchronizes the asynchronous PDM clock and data with flip-flop chains, packs
    16 bits per word MSB-first, and drives a streaming interface with the limitations below.
  - [`stream_to_pdm.v`](hardware/rtl/stream_to_pdm.v) is an AXI4-Stream slave that serializes
    16-bit density words to the PWM audio pin. Its back-pressure rule is
    `tready = ~en | ser_done`. With continuous input the serializer accepts one word every 4 µs in steady state.
- **Moved from PIO to DMA based on measurements.** The Python MMIO loop delivered about 14 k words/s
  against the 250 k words/s the hardware consumes.
  The fix was a second data path: `DDR → AXI DMA (MM2S) → AXIS FIFO → 32-to-16 converter → stream_to_pdm`,
  plus a separate `S2MM` DMA for the microphone.
- **Self-calibrating drivers.** `AudioDMA.calibrate()` estimates throughput from elapsed time;
  `play_pcm16()` resamples PCM to match. Playback is split into chunks under
  the DMA's 23-bit byte-count limit. Capture uses a reset-per-transfer S2MM scheme that fixed a
  "regular pulses instead of voice" bug caused by ping-pong buffers in simple-mode DMA.
- **Deployed on a real car.** A half-duplex TCP audio server on the board (`MIC` / `PLAY` roles)
  feeds a voice assistant that runs as a systemd service. The audio server is started on demand
  instead of running all the time, after a reboot loop was observed alongside the
  camera pipeline.
- **Offline RTL & DSP verification.** Self-checking Icarus Verilog testbenches for both RTL
  modules and offline NumPy/socket tests for the demodulation, DMA chunking, and TCP protocol chain.
  `pdm_capture` transfers each word twice with `tready` high and can change `tdata` while stalled,
  violating AXI4-Stream's stability rule. The tests document the deployed behavior.
  [Details →](docs/rtl_verification.md)

## System context (team project)

![Team system architecture](docs/figures/Sys_arch.png)
<sub>Whole-car architecture for context. Only the bold-outlined blocks marked [this repo] are in this
repository; the camera, motion, relay and web blocks are the teammates' work.</sub>

The car has three tiers: a web console, a public WebSocket relay server, and the PYNQ-Z1 board.
On the board, the PL holds the teammates' OV5640 camera capture (DVP → VDMA), the mecanum motor
controller and the camera configuration IP, plus the audio IP from this repository. The PS runs the
networking client, the motion state machine, OpenCV line following, and the voice assistant.
Only the audio blocks are included here.

## Architecture

### Hardware (PL): Vivado block design [`create_audio_dma.tcl`](hardware/scripts/create_audio_dma.tcl)

| Path | Chain |
|---|---|
| Capture (RX) | MEMS mic `G18` → **`pdm_capture`** → subset converter 16→32 → AXIS FIFO → `axi_dma_1` (S2MM) → HP → DDR |
| Playback (TX) | DDR → HP → `axi_dma_0` (MM2S) → AXIS FIFO (depth 4096) → subset converter 32→16 → **`stream_to_pdm`** → PWM `R18` (amplifier enable `T17`) |
| Mic clock | PYNQ's `audio_direct` IP is kept only to generate the PDM microphone clock (`F17`); its own data path is unused |

![pdm_capture](docs/figures/B_pdmcap.png)

![stream_to_pdm](docs/figures/C_play.png)

![Simulated RTL timing diagrams](docs/figures/J_rtl_waveforms.png)
<sub>Icarus VCD traces: capture data changes while stalled; playback accepts a word every 4 µs in steady state. With no next word after TLAST, the amplifier is enabled for only the first 10 ns of the final bit. [Verification notes](docs/rtl_verification.md)</sub>

### Software

- [`board/audio_dma_driver.py`](board/audio_dma_driver.py) has two classes. `AudioDMA` handles
  playback: calibration, PCM → density-word resampling, and chunked MM2S. `MicCapture` handles
  S2MM capture with a reset per transfer.

  ![DMA driver](docs/figures/D_driver.png)
  [`board/load_overlay_pynq2.py`](board/load_overlay_pynq2.py) is a minimal register-level DMA
  driver for PYNQ 2.x. It supports attach mode (`--no-download`), so audio can join a bitstream
  the camera has already loaded.
- [`board/board_server.py`](board/board_server.py) is a single process that owns both DMAs and
  listens on TCP port 8800.
  - `MIC\n`: the server replies `RATE n`, then streams PCM16. Demodulation is popcount →
    DC tracking → two-stage box decimation, with factors derived from the word rate measured at
    startup.
  - `PLAY\n`: the client sends `[len][PCM16 @ 16 kHz]`. `DONE` acknowledges processing, even on a logged playback error.
  - The mic loop skips new reads while the playback flag is set. [Protocol and pinout](docs/hardware_spec.md)
- [`assistant/car_audio_assistant.py`](assistant/car_audio_assistant.py) connects to the relay's
  `/car/audio` channel. It resamples mic PCM to 16 kHz and sends it to Aliyun streaming ASR.
  The assistant forwards partial and final transcripts to the web page. It sends the latest
  queued final sentence to DeepSeek with a seven-part campus errand prompt and up to six turns
  of history. It requests Aliyun TTS audio and sends it to `PLAY`. It also starts and stops `board_server` through
  systemd using a reference count.

  ![System prompt structure](docs/figures/G_prompt.png)
  <sub>Structure of the 7-part DeepSeek system prompt (the prompt itself is in Chinese).</sub>

![Board server](docs/figures/E_server.png)

![Voice assistant orchestration](docs/figures/F_orch.png)

## Engineering story (short version)

1. **PIO was a dead end.** The Python loop took about 70 µs per word (several MMIO writes),
   against 4 µs/word at the serializer. A 480-word burst fit in the FIFO and produced an audible
   click, pointing to sustained throughput as the next problem to solve.
2. **Vivado BD pitfalls.** Connecting AXI-Stream signals one net at a time broke the inferred
   interface. `axis_subset_converter` needs `S_HAS_TLAST`/`M_HAS_TLAST`, not `HAS_TLAST`. The fix
   was to connect with `connect_bd_intf_net` and use strict `s_axis_*`/`m_axis_*` port names.
3. **Calibrate from elapsed time.** An early transfer took 12.14 s instead of the nominal 7.56 s.
   The driver estimates throughput with a known burst and resamples to it.
   An early build measured 156.3 k words/s; the final design calibrated to about 250 k words/s, consistent with
   the 4 µs/word in the RTL simulation.
4. **Encoding bug disguised as an audio bug.** The test sentence "测试结果" was spoken as six wrong
   syllables. Windows PowerShell 5 read the UTF-8 script as GBK. The TTS script now builds the
   string from Unicode code points ([`tools/gen_tts.ps1`](tools/gen_tts.ps1)).
5. **Long TTS replies were cut off after about 1 s.** The 23-bit MM2S length register wrapped
   around at 8 MiB. Playback now uses chunks of at most 1.5 million words (6 MB) and exact-sized
   CMA buffers to avoid losing physical addresses on the project's PYNQ 2.x image.
6. **HP0 contention and the reboot loop.** See the [case study](docs/noise_investigation.md).

A long-form Chinese engineering log of the playback bring-up is kept in
[`docs/audio_playback_journey_zh.md`](docs/audio_playback_journey_zh.md).

## Results

| Measurement | Value | Source |
|---|---|---|
| PIO playback throughput (before DMA) | ≈ 14 k words/s vs 250 k words/s needed | on-board log in the playback write-up |
| DMA playback throughput (final design) | ≈ 250 k words/s | `AudioDMA.calibrate()` on the board; RTL sim: 400 clk/word at 100 MHz |
| Mic word rate, camera off | ≈ 398,000 words/s → PCM output ≈ 16,585 Hz | `board_server` / `clock_check.py` |
| Mic word rate, camera streaming, shared HP0 | ≈ 8,080 words/s → output 4,040 Hz | `board_server` startup measurement |
| Recording with video, shared HP0 | 4,040 Hz, RMS 13,338, 2.48% at PCM limits | included 10 s excerpt |
| Recording with video, audio on HP1 | 16,581 Hz, RMS 181, 0% at PCM limits | included 4.90 s WAV |
| Audio + live video (on-demand server) | 3 TTS playbacks + MIC subscription, no reboot during the test | original board observations |

Audio samples: [before (10 s excerpt)](docs/audio/before_fix_camera_streaming_excerpt10s.wav) ·
[after](docs/audio/after_hp1_fix_camera_streaming.wav).

![Before vs. after HP1 bus isolation audio diagnostics](docs/figures/I_before_after_audio.png)
<sub>[Recomputed from both WAVs](tools/plot_audio_diagnostics.py). Rates are header values based on server startup estimates. RMS is the whole recording level in PCM16 counts; the percentages count samples at −32,768 or +32,767. The recordings differ in duration, bandwidth and potentially sound content. They are not a controlled noise-floor comparison.</sub>

## Offline Verification

From the repository root with Python 3.10+, Make, Bash and Icarus Verilog 11+ (`iverilog`, `vvp`):

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install numpy matplotlib
make verify     # two RTL simulations, 14 offline tests, syntax checks
make plots      # all 11 figures, including fresh VCD traces and WAV statistics
```

| Check | Command | Result |
|---|---|---|
| RTL testbenches (Icarus Verilog 13.0) | `make sim` (`bash hardware/sim/run_sim.sh`) | `pdm_capture` PASS, `stream_to_pdm` PASS (see [notes](docs/rtl_verification.md)) |
| Offline DSP, TCP protocol & artifact tests | `make test` (`python3 -m unittest discover -s tests -v`) | **14 passed** (density words, synthetic tone recovery, DC rejection, 23-bit DMA chunking, calibration resampling, `MIC`/`PLAY` framing and playback flag, WAV metrics, link & pin checks) |
| Python & shell syntax | `make lint` | OK (including figure scripts) |

**Offline scope:** the WAV rows are reproducible from this checkout. The other board observations
are historical. These checks do not fetch IP, run Vivado, access hardware or contact cloud services.
The Vivado smoke test
[`tb_audio_direct_path_smoke.sv`](hardware/sim/tb_audio_direct_path_smoke.sv) targets the
third-party `audio_direct` IP and is meant for Vivado xsim; Icarus rejects a Verilog-95 port
redeclaration in that IP.

## How to run

### 1. Hardware (built with Vivado 2023.2, part `xc7z020clg400-1`)

```bash
bash hardware/scripts/fetch_audio_direct_ip.sh           # third-party IP → hardware/ip_repo/
cd hardware
vivado -mode batch -source scripts/create_audio_dma.tcl -tclargs -build_bitstream
# outputs overlay/audio_dma.bit + .hwh (not committed)
```

The standalone audio design (`create_audio_dma.tcl`) uses HP0; in the combined camera+audio design
the audio DMAs are moved to HP1 by `hw_fix/bus_isolation_hp1.tcl`.

The [HP1 patch](hardware/hw_fix/bus_isolation_hp1.tcl) assumes both audio DMAs and the camera
VDMA are already present in the team's combined design. That project is not included.
Check instance names and follow the [guide](hardware/hw_fix/VIVADO_FIX_GUIDE.md) before adapting it.

### 2. Board (PYNQ 2.x image, Python at `/opt/python3.6`)

```bash
# Copy board/*.py (keep the board/ directory) and audio_dma.bit/.hwh to the board.
# Standalone only: clock_check reloads the bitstream and needs exclusive DMA access.
sudo /opt/python3.6/bin/python3.6 board/clock_check.py --bit audio_dma.bit
sudo /opt/python3.6/bin/python3.6 -u board/board_server.py --bit audio_dma.bit --port 8800
# Alternative for the already loaded combined design (run only one server):
sudo /opt/python3.6/bin/python3.6 -u board/board_server.py --bit ov5640_audio_mecanum_hp1.bit --no-download
```

Reference systemd units (reconstructed from deployment notes) and the sudoers rule for on-demand
operation are in [`board/deploy/`](board/deploy). This is the supported deployment:
`car-audio-assistant.service` runs all the time and starts `board-audio-server.service`
(`board_server_stable.py`) only while audio is in use. The templates expect the board and assistant
scripts in `/home/xilinx/audio_assistant` and a separate team bitstream-loader unit.

### 3. Voice assistant

```bash
cp assistant/audio_keys.env.example assistant/audio_keys.env   # fill in keys; never commit
/opt/python3.6/bin/python3.6 -m pip install -r assistant/requirements.txt
# Configure the relay URL, cloud credentials and service templates from §2.
# From a PC with NumPy, while the board server is running:
BOARD_HOST=your-board-hostname python3 assistant/record_mic.py test.wav 10
```

The voice assistant needs network access to the cloud APIs and a compatible WebSocket relay.
The PC recording tool only needs a reachable `MIC` server.

## Repository structure

```
hardware/
  rtl/            pdm_capture.v, stream_to_pdm.v           (custom RTL)
  sim/            self-checking testbenches + run_sim.sh; Vivado smoke TB for the IP path
  constraints/    PYNQ-Z1 pin constraints (F17, G18, R18, T17)
  scripts/        create_audio_dma.tcl (block design), fetch_audio_direct_ip.sh, helpers
  hw_fix/         HP1 bus-isolation patch, verification script, guide (Chinese)
board/            DMA drivers, board_server (TCP MIC/PLAY), clock/mic diagnostics, deploy/ (systemd)
assistant/        Aliyun ASR/TTS clients, DeepSeek client, car voice assistant, PC-side tools
tests/            offline DSP, DMA chunking, TCP protocol, WAV metric & link integrity tests
tools/            plot_audio_diagnostics.py, plot_rtl_waveforms.py, draw_figures.py, gen_tts.ps1
docs/             hardware_spec.md, noise_investigation.md, rtl_verification.md, figures, WAVs, dev log
Makefile          one-command verify / sim / test / lint / plots targets
pyproject.toml    package metadata and test configuration
```

## My role and authorship

- **Team:** I was responsible for the audio RTL, block design, drivers, server, assistant and deployment.
  I diagnosed the audio/video contention and wrote the HP1 patch and guide. A teammate merged
  the full PL design, applied the patch and rebuilt the combined bitstream. My teammates built
  the camera, motor control, line following, web console and relay server. I added the audio
  text channel (`/car/audio` ↔ `/web/audio`) to that relay. This repository contains only the audio subsystem.
- **Third-party components:** the `audio_direct` v1.1 IP (Xilinx PYNQ project, with Digilent PDM
  sources) is used only as a PDM clock source and is fetched at build time, not redistributed.
  `stream_to_pdm.v` inlines the serializer logic of that IP's `PdmSer.v`. Xilinx IP cores (AXI DMA,
  FIFOs, interconnect, PS7) are instantiated from Vivado. The course provided the hardware and the
  project requirements; the audio code here was written for this project.
- **AI assistance:** I used AI coding tools for a small part of the original coursework.
  AI also helped prepare and review the later offline testbenches,
  tests, figures and bilingual documentation. Board measurements and recordings came from the
  original hardware runs; repository preparation preserved the deployed logic.

## Acknowledgements

Thanks to the three teammates for the camera, motion, web and relay work that the audio subsystem
plugs into, and to the course instructors. The PYNQ project (Xilinx) and Digilent provided the
`audio_direct` IP and PDM reference logic.

## License

MIT for Runtian's code in this repository (see [LICENSE](LICENSE)). The fetched `audio_direct` IP
keeps its own upstream license.

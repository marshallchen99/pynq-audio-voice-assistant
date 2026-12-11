# PYNQ-Z1 Audio Subsystem & Voice Assistant

[![FPGA](https://img.shields.io/badge/FPGA-Xilinx%20Zynq--7020%20%28PYNQ--Z1%29-0f6d5c?style=flat-square)](docs/hardware_spec.md)
[![RTL](https://img.shields.io/badge/RTL-Verilog%20%2B%20AXI4--Stream-1d4e89?style=flat-square)](hardware/rtl/)
[![Verification](https://img.shields.io/badge/Verification-Icarus%20Verilog%20%2B%2014%20Offline%20Tests-2e7d32?style=flat-square)](#verification-performed-for-this-repository)
[![License: MIT](https://img.shields.io/badge/License-MIT-555555?style=flat-square)](LICENSE)

**End-to-end FPGA audio subsystem on Zynq-7020: custom PDM capture/playback Verilog RTL, dual AXI DMA drivers, HP0/HP1 bus-contention root-cause fix, half-duplex TCP audio server, and on-demand cloud voice assistant.**

*Language: English | [中文](README_zh.md)* · [Architecture](#architecture) · [Bus-Contention Case Study](docs/noise_investigation.md) · [Hardware Spec](docs/hardware_spec.md) · [RTL Verification](docs/rtl_verification.md) · [Results](#results) · [How to Run](#how-to-run)

This is the audio subsystem of a four-person hardware course project at Beijing University of
Technology (Comprehensive Computer Hardware Course Design, 2026). The team built a mecanum-wheel
robot car on a Xilinx **PYNQ-Z1** (Zynq-7020) board, with camera streaming, line following,
remote control through a web relay, and a voice assistant.
**This repository contains only Runtian Chen's part: the audio subsystem, end to end.** It covers
the Verilog for PDM microphone capture and PWM/PDM playback, the Vivado block design with two AXI
DMA engines, the Python DMA drivers, an on-board TCP audio server, and a speech assistant
(Aliyun streaming ASR → DeepSeek LLM → Aliyun TTS) deployed with systemd. It also includes the
debugging of a hardware bus-contention problem that appeared when audio was merged with the
teammates' camera pipeline.

![Audio subsystem architecture](docs/figures/A_arch.png)
<sub>Audio path. Red: PL (FPGA) blocks. Green: on-board software. Orange: cloud services. Blue:
the team relay. In the deployed combined camera+audio design the audio DMAs are on AXI HP1, isolated
from the camera VDMA on HP0. Raw PCM goes only to the board and Aliyun's ASR/TTS endpoints; the team
relay and web page carry only text and commands.</sub>

The standalone audio design (`create_audio_dma.tcl`) uses HP0; in the combined camera+audio design
the audio DMAs are moved to HP1 by `hw_fix/bus_isolation_hp1.tcl`.

---

## Highlights

- **Two custom RTL modules (written for this project)**:
  - [`pdm_capture.v`](hardware/rtl/pdm_capture.v) passively taps the on-board MEMS microphone's
    PDM stream, synchronizes the asynchronous PDM clock and data with flip-flop chains, packs
    16 bits per word MSB-first, and outputs a continuous AXI4-Stream.
  - [`stream_to_pdm.v`](hardware/rtl/stream_to_pdm.v) is an AXI4-Stream slave that serializes
    16-bit density words to the PWM audio pin. Its back-pressure rule is
    `tready = ~en | ser_done`, so the DMA is paced at exactly one word per 4 µs.
- **Moved from PIO to DMA based on measurements.** Python MMIO writes reached only about 14 kHz
  effective against the 250 kHz the hardware consumes, and a 7.4 s clip took 60 s of noisy
  playback. The fix was a second data path: `DDR → AXI DMA (MM2S) → AXIS FIFO → stream_to_pdm`,
  plus a separate `S2MM` DMA for the microphone.
- **Self-calibrating drivers.** `AudioDMA.calibrate()` measures the real hardware frame rate and
  resamples PCM to match; this fixed an early 1.6× slow-down. Playback is split into chunks under
  the DMA's 23-bit (8 MB) length limit. Capture uses a reset-per-transfer S2MM scheme that fixed a
  "regular pulses instead of voice" bug caused by ping-pong buffers in simple-mode DMA.
- **Root-caused a system-level bug with measurements.** After integration, the mic produced loud
  noise only while the camera streamed. Address, clock, capture and DDR-load hypotheses were ruled
  out one by one. The cause was all three DMA masters sharing `S_AXI_HP0`. Mic word rate dropped
  from **≈398 k to ≈8 k words/s**, and recordings went from **RMS ≈ 170 to 13,327 with 2.5 %
  clipping**. Moving both audio DMAs to **HP1** fixed it: recording under live video afterwards
  had RMS 181 and 0 % clipping. [Case study →](docs/noise_investigation.md)
- **Deployed on a real car.** A half-duplex TCP audio server on the board (`MIC` / `PLAY` roles)
  feeds a voice assistant that runs as a systemd service. The audio server is started on demand
  instead of running all the time, after a resident deployment caused a reboot loop next to the
  camera pipeline.
- **Verification added for this repo.** Self-checking Icarus Verilog testbenches for both RTL
  modules and offline NumPy tests for the demodulation chain. The testbench found a real,
  harmless quirk in `pdm_capture` (each word is transferred twice). This accounts for most of
  the measured rate: ≈ 390 k words/s expected vs ≈ 398 k measured. [Details →](docs/rtl_verification.md)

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
| Capture (RX) | MEMS mic `G18` → **`pdm_capture`** → AXIS FIFO → subset converter 16→32 → `axi_dma_1` (S2MM) → HP → DDR |
| Playback (TX) | DDR → HP → `axi_dma_0` (MM2S) → AXIS FIFO (depth 4096) → subset converter 32→16 → **`stream_to_pdm`** → PWM `R18` (amplifier enable `T17`) |
| Mic clock | PYNQ's `audio_direct` IP is kept only to generate the PDM microphone clock (`F17`); its own data path is unused |

| Capture RTL | Playback RTL |
|---|---|
| ![pdm_capture](docs/figures/B_pdmcap.png) | ![stream_to_pdm](docs/figures/C_play.png) |

![Simulated RTL timing diagrams](docs/figures/J_rtl_waveforms.png)
<sub>Simulated RTL timing diagrams extracted from Icarus Verilog 13.0 VCD traces ([`tools/plot_rtl_waveforms.py`](tools/plot_rtl_waveforms.py)): (a) `pdm_capture.v` drop-old-keep-new back-pressure handling; (b) `stream_to_pdm.v` exact 4.0 µs/word AXI4-Stream pacing and clean amplifier shutdown on `tlast`.</sub>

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
  - `PLAY\n`: the client sends `[len][PCM16 @ 16 kHz]` and the server replies `DONE`.
  - The link is half-duplex: capture pauses while speaking.
- [`assistant/car_audio_assistant.py`](assistant/car_audio_assistant.py) connects to the relay's
  `/car/audio` channel. It resamples mic PCM to 16 kHz and sends it to Aliyun streaming ASR.
  Partial and final text goes to the web page. Final sentences go to DeepSeek, which has a
  7-part system prompt for a campus errand-running service and keeps 6 turns of memory. Aliyun TTS
  speaks the reply through `PLAY`. The assistant also starts and stops `board_server` through
  systemd using a reference count.

  ![System prompt structure](docs/figures/G_prompt.png)
  <sub>Structure of the 7-part DeepSeek system prompt (the prompt itself is in Chinese).</sub>

| Board server | Assistant orchestration |
|---|---|
| ![server](docs/figures/E_server.png) | ![orchestration](docs/figures/F_orch.png) |

## Engineering story (short version)

1. **PIO was a dead end.** Each Python `mmio.write()` costs about 70 µs over the AXI-Lite bridge,
   against a 4 µs/word hardware consumption rate. A short 480-word burst that fit in the IP's FIFO
   played a clean click, which proved the analog path worked, so the fix was architectural: add
   DMA.
2. **Vivado BD pitfalls.** Connecting AXI-Stream signals one net at a time broke the inferred
   interface. `axis_subset_converter` needs `S_HAS_TLAST`/`M_HAS_TLAST`, not `HAS_TLAST`. The fix
   was to connect with `connect_bd_intf_net` and use strict `s_axis_*`/`m_axis_*` port names.
3. **Measure instead of trusting the paper number.** Speech played 1.6058× too slow. Instead of
   chasing the cause, the driver measures the frame rate with a known burst and resamples to it.
   An early build measured 156.3 kHz; the final design calibrates to about 250 kHz, which matches
   the 4 µs/word in the RTL simulation.
4. **Encoding bug disguised as an audio bug.** The test sentence "测试结果" was spoken as six wrong
   syllables. Windows PowerShell 5 read the UTF-8 script as GBK. The TTS script now builds the
   string from Unicode code points ([`tools/gen_tts.ps1`](tools/gen_tts.ps1)).
5. **Long TTS replies were cut off after about 1 s.** The 23-bit MM2S length register wrapped
   around above 8 MB. Playback is now split into 1.5 M-word chunks, each with exactly-sized CMA
   buffers, because slicing a buffer loses its physical address.
6. **HP0 contention and the reboot loop.** See the [case study](docs/noise_investigation.md).

A long-form Chinese engineering log of the playback bring-up is kept in
[`docs/audio_playback_journey_zh.md`](docs/audio_playback_journey_zh.md).

## Results

| Measurement | Value | Source |
|---|---|---|
| PIO playback throughput (before DMA) | ≈ 14 kHz effective vs 250 kHz needed | on-board log in the playback write-up |
| DMA playback frame rate (final design) | ≈ 250 kHz after calibration | `AudioDMA.calibrate()` on the board; RTL sim: 400 clk/word at 100 MHz |
| Mic word rate, camera off | ≈ 398,000 words/s → PCM output ≈ 16,585 Hz | `board_server` / `clock_check.py` |
| Mic word rate, camera streaming, shared HP0 | ≈ 8,080 words/s → output 4,040 Hz | `board_server` startup measurement |
| Recording, camera streaming, **before** fix | RMS 13,327, 2.53 % clipped (full 499 s file) | recomputed from archived WAV |
| Recording, camera streaming, **after** HP1 fix | 16,581 Hz, RMS 181, 0 % clipped | [`after_hp1_fix_camera_streaming.wav`](docs/audio/after_hp1_fix_camera_streaming.wav) |
| Quiet-room noise floor, camera off | RMS 165–212 | archived A/B recordings |
| Audio + live video coexistence (on-demand server) | 3 TTS playbacks + MIC while streaming; camera frame stalls ≤ 0.08–0.2 s, no reboot | on-board test log |

Audio samples: [before (10 s excerpt)](docs/audio/before_fix_camera_streaming_excerpt10s.wav) ·
[after](docs/audio/after_hp1_fix_camera_streaming.wav).

![Before vs. after HP1 bus isolation audio diagnostics](docs/figures/I_before_after_audio.png)
<sub>Measured waveform, averaged power spectral density, and recovery metrics computed directly from the archived board recordings under live camera streaming ([`tools/plot_audio_diagnostics.py`](tools/plot_audio_diagnostics.py)). Moving both audio DMAs to `S_AXI_HP1` restores effective sample rate from 4.04 kHz to 16.58 kHz (4.1×), cuts noise-floor RMS by 74× (13,338 → 181), and eliminates clipping (2.48% → 0.00%).</sub>

## Verification performed for this repository

| Check | Command | Result |
|---|---|---|
| RTL testbenches (Icarus Verilog 13.0) | `make sim` (`bash hardware/sim/run_sim.sh`) | `pdm_capture` PASS, `stream_to_pdm` PASS (see [notes](docs/rtl_verification.md)) |
| Offline DSP, TCP protocol & artifact tests | `make test` (`python3 -m unittest discover -s tests -v`) | **14 passed** (density words, multi-tone PDM recovery, DC rejection, 23-bit DMA chunking, calibration resampling, TCP `MIC`/`PLAY` half-duplex protocol, archived WAV metric audit, link & constraint checks) |
| Python & shell syntax | `make lint` | OK (`board/*.py`, `assistant/*.py`, `hardware/hw_fix/*.py`, `tests/*.py`, `tools/plot_audio_diagnostics.py`, shell scripts) |
| IP fetch script | `bash hardware/scripts/fetch_audio_direct_ip.sh` | fetched `audio_direct_1.1` from Xilinx/PYNQ `v2.7.0`; the HDL of the used path matches the copy the project was built with (ignoring comments) |

**Not re-run here:** Vivado synthesis and bitstream generation (no Vivado on this machine), anything
on the PYNQ-Z1 board, and the cloud services (Aliyun, DeepSeek, relay server). The numbers in
*Results* come from the original on-board runs and archived recordings. The Vivado smoke test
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

To add audio to an existing design that already has a camera VDMA on HP0, apply
[`hw_fix/bus_isolation_hp1.tcl`](hardware/hw_fix/bus_isolation_hp1.tcl) one step at a time as
described in the guide.

### 2. Board (PYNQ 2.x image, Python at `/opt/python3.6`)

```bash
# copy board/*.py and the .bit/.hwh to the board, then as root:
sudo /opt/python3.6/bin/python3.6 -u board/board_server.py --bit audio_dma.bit --port 8800
# attach to a bitstream that is already loaded (e.g. the combined camera+audio design):
sudo /opt/python3.6/bin/python3.6 -u board/board_server.py --bit <combined>.bit --no-download
sudo /opt/python3.6/bin/python3.6 board/clock_check.py    # rate self-test against a reference
```

Reference systemd units (reconstructed from deployment notes) and the sudoers rule for on-demand
operation are in [`board/deploy/`](board/deploy). This is the supported deployment:
`car-audio-assistant.service` runs all the time and starts `board-audio-server.service`
(`board_server_stable.py`) only while audio is in use.

### 3. Voice assistant

```bash
cp assistant/audio_keys.env.example assistant/audio_keys.env   # fill in keys; never commit
pip install -r assistant/requirements.txt
# supported: install the systemd units from board/deploy/ (see §2)
# quick manual test only (detached launch, known to be flaky on the board):
cd assistant && bash run_audio_assistant.sh attach
# PC-side tools talk to the board via BOARD_HOST / BOARD_PORT, e.g.
BOARD_HOST=<board-ip> python3 record_mic.py test.wav 10
```

### 4. Tests without hardware

```bash
make verify                          # runs RTL sim + 14 offline tests + syntax lint
# or individually:
make sim                             # needs iverilog >= 11
make test                            # python3 -m unittest discover -s tests -v
make plots                           # regenerates docs/figures/I_before_after_audio.png
```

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

- **Team:** 4 students. Runtian Chen was responsible for the **entire audio subsystem**: RTL,
  block design, DMA drivers, board server, voice assistant, deployment, and the audio/camera
  bus-contention diagnosis. He also wrote the HP1 patch script and guide. The teammate who owned
  the integrated Vivado project applied that patch and rebuilt the combined bitstream. Teammates
  built the camera pipeline, motor control, line following, the web console and the relay server.
  Their code is **not** in this repository. Runtian added the audio text channel
  (`/car/audio` ↔ `/web/audio`) to the team's relay server; the relay server itself is not
  included.
- **Third-party components:** the `audio_direct` v1.1 IP (Xilinx PYNQ project, with Digilent PDM
  sources) is used only as a PDM clock source and is fetched at build time, not redistributed.
  `stream_to_pdm.v` inlines the serializer logic of that IP's `PdmSer.v`. Xilinx IP cores (AXI DMA,
  FIFOs, interconnect, PS7) are instantiated from Vivado. The course provided the hardware and the
  project requirements; the audio code here was written for this project.
- **AI assistance:** designed and implemented by Runtian; AI coding assistants were used for a small
  portion of the code and documentation (including some of the Icarus testbenches, offline tests and
  English write-ups added while preparing this repository). All on-board tests and recordings were
  done on the real hardware. Repository preparation did not change the algorithms or the RTL logic;
  only stale RTL comments were corrected, and the diagrams were redrawn in English by
  `tools/draw_figures.py`.

## Acknowledgements

Thanks to the three teammates for the camera, motion, web and relay work that the audio subsystem
plugs into, and to the course instructors. The PYNQ project (Xilinx) and Digilent provided the
`audio_direct` IP and PDM reference logic.

## License

MIT for Runtian's code in this repository (see [LICENSE](LICENSE)). The fetched `audio_direct` IP
keeps its own upstream license.

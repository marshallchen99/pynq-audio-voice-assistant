# Case study: "loud noise when the camera is on" — audio DMA starved by camera VDMA

This is a condensed English write-up of the debugging that took place when the audio
subsystem was merged into the team's combined bitstream (camera + mecanum motors + audio).
The original Chinese guide handed to the teammate who owned the integrated Vivado project is
kept in [`hardware/hw_fix/VIVADO_FIX_GUIDE.md`](../hardware/hw_fix/VIVADO_FIX_GUIDE.md).

## Symptom

On the standalone audio bitstream, microphone capture and speaker playback were clean.
On the combined bitstream, the microphone stream turned into very loud, clipped noise
**only while the camera was actually streaming frames**.

## Hypotheses ruled out (by measurement, one at a time)

| Hypothesis | How it was checked | Result |
|---|---|---|
| Wrong register addresses after integration | Compared the combined `.hwh` with the standalone design | Same: `axi_dma_0` (TX) `0x40400000`, `axi_dma_1` (RX) `0x40410000`, `audio_direct_0` `0x43C00000` |
| Wrong clock after integration | Read FCLK0 from the PS clock registers (`board/clock_check.py`) | 100 MHz in both designs |
| Capture returns garbage bits | Popcount statistics of raw PDM words (`pop_std`) | ≈ 0.46, i.e. real microphone data, not a stuck/clock pattern |
| Generic DDR load raises the noise floor | Stressed DDR with 8 MB CMA buffer churn while recording | Noise floor rose only about 11 % — not "loud" |
| Playback path is the problem | Calibrated and played on both bitstreams under load | Playback calibrated to ≈ 250 kHz on both and played cleanly (no MM2S error) |

## Root cause

The combined design's `.hwh` showed that **only `S_AXI_HP0` was enabled**. All three AXI
masters that touch DDR — the camera `axi_vdma_0` (S2MM write), audio playback
`axi_dma_0` (MM2S read) and audio capture `axi_dma_1` (S2MM write) — shared HP0 through a single
`axi_mem_intercon`. While the camera streamed, its long write bursts starved the audio capture
DMA. The AXIS FIFO in front of the S2MM DMA overflowed, whole blocks of PDM words went missing, and
the demodulator turned the gaps into full-scale noise.

Total DDR bandwidth was never the limit (video tens of MB/s plus audio under 1 MB/s). The problem
was **arbitration and latency on one shared port**, so software could not fix it.

| Condition (combined bitstream) | Mic word rate | `board_server` output rate | Recording RMS | Clipped samples |
|---|---|---|---|---|
| Camera off | ≈ 398,000 words/s | 16,585 Hz | 165–212 | 0 % |
| Camera streaming | ≈ 8,080 words/s (≈ 50× lower) | 4,040 Hz | 13,327 | 2.53 % |

(The RMS and clipping figures were re-computed from the archived recordings while preparing this
repository. The camera-off word rate comes from the on-board measurement scripts
(`board/measure_live.py`, `board/clock_check.py`). The camera-streaming word rate is the value that
`board_server` measured at startup: with 8,080 words/s its decimation logic picks a factor of 2,
which gives the reported `RATE 4040`.)

## Fix

Two things were done:

1. **Short-term decoupling.** Audio ran on its own bitstream, or the camera stayed idle during
   voice interaction, so the voice assistant could be demonstrated right away.
2. **Hardware fix: split the HP ports.** [`bus_isolation_hp1.tcl`](../hardware/hw_fix/bus_isolation_hp1.tcl)
   enables `S_AXI_HP1`, removes the shared interconnect, puts the camera VDMA alone on HP0
   (`ic_video`) and both audio DMAs on HP1 (`ic_audio`). Register addresses stay the same, so no
   PS-side code changes. The guide requires one change at a time, a backup first,
   `validate_bd_design` with no errors, timing met (WNS ≥ 0), and then a measurement with the camera
   streaming (`verify_busfix.py`: pass if the word rate is at least 85 % of the 398 k baseline).
   Runtian diagnosed the problem and wrote the patch script, the verification script and the guide.
   The teammate who owned the integrated Vivado project applied the patch and rebuilt the bitstream
   (`ov5640_audio_mecanum_hp1.bit`).

![HP0 vs HP1](figures/H_hpfix.png)

## Result

| Recording on the HP1-fixed bitstream | Sample rate | RMS | Clipped |
|---|---|---|---|
| Camera streaming real video (`docs/audio/after_hp1_fix_camera_streaming.wav`) | 16,581 Hz | 181 | 0 % |
| Camera under load (`D_FIXED_cameraload`, not included) | 16,569 Hz | 165 | 0 % |
| Before the fix, camera streaming (`docs/audio/before_fix_camera_streaming_excerpt10s.wav`, first 10 s of a 499 s file) | 4,040 Hz | 13,338 (excerpt) | 2.48 % (excerpt) |

The recorded sample rate is `board_server`'s decimated output rate, so a value of about 16.58 kHz
means the capture word rate is back at its camera-off level.

![Before vs. after HP1 bus isolation audio diagnostics](figures/I_before_after_audio.png)

## A second, separate problem: board reboot loop with a resident audio server

After the fix, `board_server` (which holds both audio DMAs) was deployed as a **resident** systemd
service next to the car's camera/motor pipeline. The board then power-cycled about every 60 s. An
A/B test (disable both audio services, and uptime climbs steadily) confirmed that the resident audio
chain was involved. The exact low-level cause was not pinned down.

The workaround that was deployed is **on-demand** operation:

* `car-audio-assistant.service` (network/cloud only, no DMA access) stays resident.
* `board-audio-server.service` is not enabled. The assistant starts it with
  `sudo -n systemctl restart …` when the mic is opened or a reply has to be spoken, and stops it
  when idle. A reference count covers mic and TTS use. Cold start takes about 12–18 s (attach +
  calibration).
* The unit uses `KillSignal=SIGKILL`, `TimeoutStopSec=5` and `Restart=no`, so a stale process never
  blocks the next start (see [`board/deploy/`](../board/deploy)).

In a later coexistence test, `board_server` ran with a web client watching live video, did 3 TTS
playbacks and held a MIC subscription. Camera frame production never stalled for more than about
0.08–0.2 s, and the board did not reboot.

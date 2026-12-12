# Case study: microphone noise with live video on shared HP0

This is a condensed English write-up of the debugging that took place when the audio
subsystem was merged into the team's combined bitstream (camera + mecanum motors + audio).
The [Chinese integration guide](../hardware/hw_fix/VIVADO_FIX_GUIDE.md) records the original
board observations. The combined design, raw bus traces and full recording are not included.
The two WAVs below can be checked offline.

## Symptom

On the standalone audio bitstream, microphone capture and speaker playback were clean.
On the combined bitstream, the microphone stream turned into very loud, clipped noise
**only while the camera was actually streaming frames**.

## Checks during the original investigation

| Hypothesis | How it was checked | Result |
|---|---|---|
| Wrong register addresses after integration | Compared the combined `.hwh` with the standalone design | Same: `axi_dma_0` (TX) `0x40400000`, `axi_dma_1` (RX) `0x40410000`, `audio_direct_0` `0x43C00000` |
| Wrong clock after integration | Read FCLK0 from the PS clock registers (`board/clock_check.py`) | 100 MHz in both designs |
| Capture is frozen | Popcount statistics of raw PDM words (`pop_std`) | ≈ 0.46 shows variation, not proof of intact audio |
| Generic DDR load reproduces the symptom | Stressed DDR with 8 MB CMA buffer churn while recording | Reported RMS rose about 11%; this load did not reproduce the symptom |
| Playback path is the problem | Calibrated and played on both bitstreams under load | Playback calibrated to ≈ 250 k words/s on both and sounded clean (no MM2S error reported) |

## Diagnosis and limits of the evidence

The combined design's `.hwh` showed that **only `S_AXI_HP0` was enabled**. All three AXI
masters that touch DDR — the camera `axi_vdma_0` (S2MM write), audio playback
`axi_dma_0` (MM2S read) and audio capture `axi_dma_1` (S2MM write) — shared HP0 through a single
`axi_mem_intercon`. The camera-dependent throughput loss and subsequent operation after
rerouting point to **contention on that shared path**. The patch changes both the interconnect
and the HP port. It does not isolate one arbitration stage or establish FIFO overflow.

One plausible loss mechanism is back-pressure reaching `pdm_capture`: the [standalone RTL
simulation](rtl_verification.md) shows that it overwrites pending data during a stall. That
simulation does not show that this happened on the board. The demodulator also changes its
averaging window when startup throughput changes, affecting the resulting signal level.
At 398,000 returned words/s the 32-bit buffers represent about 1.59 MB/s of capture payload;
that estimate alone cannot establish peak bus use or latency.

| Original shared-HP0 runs | Driver words/s | `board_server` RATE | Recording RMS (PCM16) | Reported clipping |
|---|---|---|---|---|
| Camera off | ≈ 398,000 | 16,585 Hz | 165–212 | 0 % |
| Camera streaming (full recording, not included) | ≈ 8,080 | 4,040 Hz | 13,327 | 2.53 % |

These are historical figures from the integration guide. `board_server._measure_rate()` counts
4096-word buffers returned over at least 0.5 s. `SimpleDMA.wait()` also returns on S2MM error
bits; the count does not verify the freshness or uniqueness of each word. The server divides
by `d1 × d2` and rounds: about 8,080 words/s with a divisor of 2 yields `RATE 4040`.
At about 398,000 words/s the divisor is 24. `record_mic.py` copies `RATE` to the WAV header;
it does not measure a continuous hardware sample clock.

## Fix

Two things were done:

1. **Short-term decoupling.** Audio ran on its own bitstream, or the camera stayed idle during
   voice interaction, so the voice assistant could be demonstrated right away.
2. **Hardware fix: split the HP ports.** [`bus_isolation_hp1.tcl`](../hardware/hw_fix/bus_isolation_hp1.tcl)
   enables `S_AXI_HP1`, removes the shared interconnect, puts the camera VDMA alone on HP0
   (`ic_video`) and both audio DMAs on HP1 (`ic_audio`). Register addresses stay the same, so no
   PS-side code changes. The guide requires one change at a time, a backup first,
   `validate_bd_design` with no errors, timing met (WNS ≥ 0), and then a measurement with the camera
   streaming. `verify_busfix.py` compares throughput with a strict `> 85%` of 398,000 words/s.
   Verify live video separately: the script's `park_advancing` samples only the low five bits
   of VDMA register `0x28`, not a count of captured frames. It does not compute WAV statistics.
   Runtian diagnosed the problem and wrote the patch script, the verification script and the guide.
   The teammate who owned the integrated Vivado project applied the patch and rebuilt the bitstream
   (`ov5640_audio_mecanum_hp1.bit`).

![HP0 vs HP1](figures/H_hpfix.png)

## Result

| Recording | WAV header rate | RMS (PCM16) | At PCM limits |
|---|---|---|---|
| Shared HP0, streaming ([10 s excerpt](audio/before_fix_camera_streaming_excerpt10s.wav), 40,400 samples) | 4,040 Hz | 13,338 | 1,003 (2.48%) |
| Audio on HP1, streaming ([4.90 s WAV](audio/after_hp1_fix_camera_streaming.wav), 81,260 samples) | 16,581 Hz | 181 | 0 (0%) |

The second header is close to the camera-off PCM rate. The divisor is adaptive, so the
header alone cannot recover the raw word rate. RMS includes the entire signal. The percentage
counts PCM codes −32,768 and +32,767, not clipping measured at the microphone. The two captures
differ in length and bandwidth and lack a matched acoustic input. They illustrate the observed
symptom, not a controlled measurement of noise reduction.

`make plots` recomputes both waveforms and one-sided Welch power spectral densities using
the header rates, a full-scale reference of 32,768, whole-file mean removal, Hann windows
of 512 and 2048 samples respectively, and 50% overlap.

![Before vs. after HP1 bus isolation audio diagnostics](figures/I_before_after_audio.png)

## A second, separate problem: board reboot loop with a resident audio server

After the fix, `board_server` (which holds both audio DMAs) was deployed as a **resident** systemd
service next to the car's camera/motor pipeline. The board then power-cycled about every 60 s. An
uptime check after disabling both audio services implicated the resident audio chain but
did not isolate a specific service or low-level cause.

The workaround that was deployed is **on-demand** operation:

* `car-audio-assistant.service` (network/cloud only, no DMA access) stays resident.
* `board-audio-server.service` is not enabled. The assistant starts it with
  `sudo -n systemctl restart …` if the server is unavailable when first needed, and stops it
  when idle. A reference count covers mic and TTS use. Cold start takes about 12–18 s (attach +
  calibration).
* The reference unit uses `KillSignal=SIGKILL`, `TimeoutStopSec=5` and `Restart=no`
  (see [`board/deploy/`](../board/deploy)).

In a later coexistence test, `board_server` ran with a web client watching live video, did 3 TTS
playbacks and held a MIC subscription. The board did not reboot during that test.

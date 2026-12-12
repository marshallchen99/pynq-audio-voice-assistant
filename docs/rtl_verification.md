# RTL verification notes

During development the RTL was validated on the board: DMA playback of speech, microphone
capture into ASR, and the rate self-check in `board/clock_check.py`. For offline regression
testing without Vivado, two **self-checking Icarus Verilog testbenches** cover both custom
RTL modules:

```bash
bash hardware/sim/run_sim.sh          # needs iverilog >= 11 (tested with Icarus Verilog 13.0)
```

Output from the run recorded for this repository:

```
Test 1: 32 distinct words checked, 0 mismatches, 32 duplicate beats
Test 2: word #35 accepted twice on release; words 32..34 dropped
PASS: pdm_capture (32 words checked, MSB-first packing, drop-old-keep-new)
words=12 bits_captured=191 word_period=400 cycles (4000 ns @100 MHz)
PASS: stream_to_pdm (MSB-first, steady pacing, amp enabled for one clock of final LSB)
```

![Simulated RTL timing diagrams](figures/J_rtl_waveforms.png)
<sub>Run `make plots` to regenerate these VCD traces with [the plotting script](../tools/plot_rtl_waveforms.py). The capture stimulus uses a 314 ns period (≈3.185 MHz), deliberately different from the nominal board clock. The playback plot shows the final part of the transfer; `holding` is the latched word, not the input bus.</sub>

PASS here means the two modules reproduce the deployed behavior for these inputs, including
the limitations below. These simulations do not model the FIFO, DMA, HP ports or camera.

## `stream_to_pdm.v` (playback)

* With continuous input, steady-state handshakes are 400 clocks apart (4 µs at 100 MHz,
  250 k words/s). The test excludes the startup interval. The board's `AudioDMA.calibrate()`
  times an MM2S transfer, not the individual serializer handshakes.
* Of the 192 bits in 12 words, 191 are checked at the middle of 25-clock slots, MSB-first.
  The bench checks the final LSB separately: `ser_done` rises as this bit begins, and with
  no new word offered, `audio_shutdown` (active-high amplifier enable) falls one clock later.
  The amplifier is enabled for 10 ns of that slot instead of 250 ns. The PWM pin can retain
  the bit value after shutdown. The simulation cannot establish audibility.

## `pdm_capture.v` (microphone)

* With `tready` high, the first 32 distinct AXIS words match the input PDM bit stream packed
  16 bits per word, MSB-first. The PDM clock is asynchronous and the data changes on
  its falling edge, like a real MEMS microphone.
* During a 20.480 µs stall, `tdata` changes while `tvalid` remains high and `tready` is low.
  **This violates the AXI4-Stream requirement to hold the payload stable until acceptance.**
  Words 32–34 are overwritten and word 35 is accepted twice on release. The bench checks
  these two beats and the next 20 quiet clocks, not long-term recovery.
* **Finding: every word is transferred twice.** `m_axis_tvalid` is a registered copy of
  `frame_pend`, so it deasserts one clock after the handshake. With `tready` held high, the same
  word is accepted again on the next clock. With `sel_direct = 0`
  (the AXI path used in this design, `pdm_des.vhd` with `C_PDM_FREQ_MHZ = 3`), the audio_direct IP's
  PDM clock is 100 MHz / 32 = 3.125 MHz, so one word per 16 bits is ≈ 195 k words/s (one word every
  ≈ 5.1 µs). With duplication, the nominal rate is 390,625 beats/s. The historical driver
  estimate was ≈398,000 returned words/s. The ≈2% difference remains unresolved; the
  software count is not a direct measurement of individual AXIS transfers. Startup
  decimation adapts to that count but cannot reconstruct dropped words or establish audio quality.

## Offline software tests

`tests/test_offline_dsp.py` stubs `pynq` and checks density mapping, DMA chunking and
calibration with a mock DMA. Separate synthetic 440 Hz, 1 kHz and 2.5 kHz tones exercise the
popcount table and two box filters. The model subtracts a whole-array mean, not the server's
running DC estimate, and omits duplicate beats, chunk boundaries and stalls.
`tests/test_protocol_and_artifacts.py` feeds the real startup estimator simulated buffer
timings (398,040 and 8,080 words/s), checks the `RATE` replies over socket pairs, and checks
playback framing, WAV statistics, pin names and local links. It does not run a live microphone
or cloud session.

```bash
make test        # 14 unittest cases
```

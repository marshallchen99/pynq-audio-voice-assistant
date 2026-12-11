# RTL verification notes

During development the RTL was validated on the board: DMA playback of speech, microphone
capture into ASR, and the rate self-check in `board/clock_check.py`. While preparing this repository,
two **self-checking Icarus Verilog testbenches** were added for the two custom RTL modules (written for this project). They
run without Vivado:

```bash
bash hardware/sim/run_sim.sh          # needs iverilog >= 11 (tested with Icarus Verilog 13.0)
```

Output from the run recorded for this repository:

```
Test 1: 32 distinct words checked, 0 mismatches, 31 duplicate beats
  NOTE: known behaviour - each word is handed to the DMA twice when tready=1 (see header)
Test 2: stalled 4 word periods; held word is #35 (older words 32..34 dropped)
Test 2: back-pressure hold/release behaved as expected
PASS: pdm_capture (32 words checked, MSB-first packing, drop-old-keep-new)
words=12 bits_captured=191 word_period=400 cycles (4000 ns @100 MHz)
PASS: stream_to_pdm (bit-exact MSB-first output, tready pacing, clean stop on tlast)
```

![Simulated RTL timing diagrams](figures/J_rtl_waveforms.png)
<sub>Timing diagrams extracted directly from Icarus Verilog 13.0 VCD traces via [`tools/plot_rtl_waveforms.py`](../tools/plot_rtl_waveforms.py). Top: `pdm_capture.v` back-pressure stall (`tready = 0`) demonstrating drop-old-keep-new semantics. Bottom: `stream_to_pdm.v` exact 4.0 µs/word `tready` pacing and clean `audio_shutdown` deassertion after `tlast`.</sub>

## `stream_to_pdm.v` (playback)

* Every 16-bit word comes out on `pwm_audio_o` MSB-first, one bit per `CYCLES_PER_PULSE` = 25
  clocks.
* In steady state a new AXIS word is accepted exactly every 400 clocks = 4 µs, which is 250 k
  words/s. This matches the ≈ 250 kHz frame rate that `AudioDMA.calibrate()` measured on the board
  for the final design.
* Observed detail: the last bit of a transfer (LSB of the `tlast` word) is driven for only a few
  clocks, because `en` drops on the `ser_done` pulse at the moment that bit starts. At 250 k
  words/s this is a sub-microsecond truncation at the very end of a clip and is inaudible. The
  testbench documents it and excludes that single bit from the comparison.

## `pdm_capture.v` (microphone)

* The sequence of distinct AXIS words matches the input PDM bit stream packed 16 bits per word,
  MSB-first, with nothing lost or reordered. The PDM clock is asynchronous and the data changes on
  its falling edge, like a real MEMS microphone.
* Back-pressure: when `tready` is held low for 4 word periods, the core keeps only the **newest**
  word (the design intent is "drop old, keep new") and resumes cleanly.
* **Finding: every word is transferred twice.** `m_axis_tvalid` is a registered copy of
  `frame_pend`, so it deasserts one clock after the handshake. With `tready` held high, the same
  word is accepted again on the next clock. This roughly matches the board. With `sel_direct = 0`
  (the AXI path used in this design, `pdm_des.vhd` with `C_PDM_FREQ_MHZ = 3`), the audio_direct IP's
  PDM clock is 100 MHz / 32 = 3.125 MHz, so one word per 16 bits is ≈ 195 k words/s (one word every
  ≈ 5.1 µs). With duplication, the expected rate is ≈ 390 k words/s. The measured rate was ≈ 398 k words/s,
  a difference of about 2 % that was not investigated. (The IP's other path, `PdmDes.v`, which this
  design does not use, runs at 2 MHz.) The software never assumed a fixed rate. `board_server` measures the
  word rate at startup and sizes its box-filter decimation (`d1 × d2`) from it, so audio quality was
  unaffected. The only costs are 2× DMA traffic for capture and a duplicated sample (a zero-order
  hold) before decimation.
* A one-line change was checked **in simulation only**:
  `m_axis_tvalid <= frame_pend & ~(m_axis_tvalid & m_axis_tready);`. It removes the duplicate beats
  (0 duplicates, and both tests still pass). It is **not** applied to `rtl/pdm_capture.v`, so the
  repository still matches the bitstream that was deployed and measured.

## Offline software tests

`tests/test_offline_dsp.py` stubs the `pynq` package and checks the NumPy parts of the board-side
driver:

* density words have the exact popcount;
* the PCM→PDM mapping is monotonic;
* a 1 kHz tone, sigma-delta modulated at 3.125 MHz and packed like `pdm_capture`, comes back at
  1 kHz (within 20 Hz) through the same popcount → DC-tracking → box-filter chain as
  `board_server.mic_loop()`.

```bash
python3 -m pytest -q tests/        # 3 passed
```

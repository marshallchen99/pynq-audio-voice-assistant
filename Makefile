PYTHON ?= python3

.PHONY: help sim test lint plots verify

help:
	@echo "Targets:"
	@echo "  make sim     - Run self-checking Icarus Verilog RTL testbenches"
	@echo "  make test    - Run offline DSP, TCP protocol, audio evidence, and integrity tests"
	@echo "  make lint    - Syntax-check all Python and shell scripts"
	@echo "  make plots   - Regenerate before/after audio diagnostic plot from archived WAVs"
	@echo "  make verify  - Run sim + test + lint"

sim:
	bash hardware/sim/run_sim.sh

test:
	$(PYTHON) -m unittest discover -s tests -v

lint:
	$(PYTHON) -m py_compile board/*.py assistant/*.py hardware/hw_fix/*.py tests/*.py tools/plot_audio_diagnostics.py tools/plot_rtl_waveforms.py
	bash -n assistant/run_audio_assistant.sh hardware/sim/run_sim.sh hardware/scripts/fetch_audio_direct_ip.sh

plots:
	$(PYTHON) tools/plot_audio_diagnostics.py
	$(PYTHON) tools/plot_rtl_waveforms.py

verify: sim test lint

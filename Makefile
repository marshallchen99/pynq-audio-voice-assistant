PYTHON ?= python3

.PHONY: help sim test lint plots verify

help:
	@echo "Targets:"
	@echo "  make sim     - Run self-checking Icarus Verilog RTL testbenches"
	@echo "  make test    - Run offline DSP, TCP protocol, audio evidence, and integrity tests"
	@echo "  make lint    - Syntax-check all Python and shell scripts"
	@echo "  make plots   - Regenerate all diagrams, WAV diagnostics and RTL traces"
	@echo "  make verify  - Run sim + test + lint"

sim:
	bash hardware/sim/run_sim.sh

test:
	$(PYTHON) -m unittest discover -s tests -v

lint:
	$(PYTHON) -m py_compile board/*.py assistant/*.py hardware/hw_fix/*.py tests/*.py tools/*.py
	@for file in assistant/*.sh hardware/sim/*.sh hardware/scripts/*.sh; do bash -n "$$file" || exit 1; done

plots:
	$(PYTHON) tools/draw_figures.py
	$(PYTHON) tools/plot_audio_diagnostics.py
	$(PYTHON) tools/plot_rtl_waveforms.py

verify: sim test lint

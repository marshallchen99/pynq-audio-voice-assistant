#!/usr/bin/env bash
# Run the self-checking RTL testbenches with Icarus Verilog (iverilog >= 11).
# Usage: bash hardware/sim/run_sim.sh      (set IVERILOG / VVP to override binaries)
set -euo pipefail
cd "$(dirname "$0")"
IVERILOG="${IVERILOG:-iverilog}"
VVP="${VVP:-vvp}"
OUT="$(mktemp -d)"
trap 'rm -rf "$OUT"' EXIT
"$IVERILOG" -g2012 -Wall -o "$OUT/tb_pdm_capture"   tb_pdm_capture.v   ../rtl/pdm_capture.v
"$VVP" "$OUT/tb_pdm_capture"
"$IVERILOG" -g2012 -Wall -o "$OUT/tb_stream_to_pdm" tb_stream_to_pdm.v ../rtl/stream_to_pdm.v
"$VVP" "$OUT/tb_stream_to_pdm"

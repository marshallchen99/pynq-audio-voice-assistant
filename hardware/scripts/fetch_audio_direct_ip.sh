#!/usr/bin/env bash
# Fetch the Xilinx PYNQ `audio_direct` v1.1 IP (used here only to generate the PDM
# microphone clock) into hardware/ip_repo/, where scripts/create_audio_dma.tcl expects it.
# The IP is third-party (Xilinx PYNQ project, includes Digilent PDM sources) and is
# therefore not vendored in this repository.
#
# Usage: bash hardware/scripts/fetch_audio_direct_ip.sh [git-ref]   (default ref: v2.7.0)
set -euo pipefail
REF="${1:-v2.7.0}"
HERE="$(cd "$(dirname "$0")/.." && pwd)"
DEST="$HERE/ip_repo"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
git clone --depth 1 --branch "$REF" --filter=blob:none --sparse https://github.com/Xilinx/PYNQ.git "$TMP/PYNQ"
git -C "$TMP/PYNQ" sparse-checkout set boards/ip/audio_direct_1.1
mkdir -p "$DEST"
rm -rf "$DEST/audio_direct_1.1"
cp -r "$TMP/PYNQ/boards/ip/audio_direct_1.1" "$DEST/"
echo "audio_direct_1.1 copied to $DEST"

#!/usr/bin/env bash
# Reproducible clip extraction script for ph-meeting-action-assistant.
# Downloads and trims the two public Philippine Senate Impeachment Trial
# excerpts directly from Internet Archive using ffmpeg.
#
# Tested with: ffmpeg 5.1.9-0+deb12u1 (Debian 12 / LAME MP3 encoder)
# Usage: bash scripts/fetch_and_prepare_clips.sh
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
AUDIO_DIR="${ROOT_DIR}/audio"
mkdir -p "${AUDIO_DIR}"

CLIP1_URL="https://archive.org/download/philippine-senate-impeachment-trial-2026-07-07/%5BA%5D%20Impeachment%20Trial%20of%20Vice%20President%20Sara%20Zimmerman%20Duterte%20%28July%207%2C%202026%29%20%5BDHXtpcWqORo%5D.webm"
CLIP2_URL="https://archive.org/download/philippine-senate-impeachment-trial-2026-07-15/%5BA%5D%20Impeachment%20Trial%20of%20Vice%20President%20Sara%20Zimmerman%20Duterte%20%28July%2015%2C%202026%29%20%5BS_uQFF-0ciM%5D.m4a"

CLIP1_OUT="${AUDIO_DIR}/clip1_senate_20260707_002400_002730.mp3"
CLIP2_OUT="${AUDIO_DIR}/clip2_senate_20260715_033200_033530.mp3"

echo "Extracting Clip 1 (July 7, 2026 — 00:24:00 to 00:27:30, offset 1440s)..."
ffmpeg -y -ss 00:24:00 -i "${CLIP1_URL}" -t 210 -ac 1 -ar 16000 -b:a 64k "${CLIP1_OUT}"

echo "Extracting Clip 2 (July 15, 2026 — 03:32:00 to 03:35:30, offset 12720s)..."
ffmpeg -y -ss 03:32:00 -i "${CLIP2_URL}" -t 210 -ac 1 -ar 16000 -b:a 64k "${CLIP2_OUT}"

echo "Done. File durations and SHA-256 digests:"
for f in "${CLIP1_OUT}" "${CLIP2_OUT}"; do
  dur="$(ffprobe -v error -show_entries format=duration -of default=noprint_wrappers=1:nokey=1 "${f}")"
  sha="$(sha256sum "${f}" | awk '{print $1}')"
  echo "  $(basename "${f}") | duration=${dur}s | sha256=${sha}"
done

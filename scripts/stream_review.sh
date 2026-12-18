#!/usr/bin/env bash
# Stream every image from the phone straight into the local classifier. Nothing is written to disk
# except the output CSV (paths, sizes, dates only). Use the USB cable for big libraries.
# usage: scripts/stream_review.sh <out.csv> [python-with-nudenet]
set -euo pipefail
export MSYS_NO_PATHCONV=1  # Git Bash on Windows: stop rewriting /data/... phone paths
cd "$(dirname "$0")/.."
export ANDROID_SERIAL="${ANDROID_SERIAL:-$(scripts/connect.sh)}"
out="${1:?output csv, outside the repo}"; py="${2:-python}"

adb shell 'find /sdcard/ -type f \( -iname "*.jpg" -o -iname "*.jpeg" -o -iname "*.png" -o -iname "*.webp" \) 2>/dev/null \
  | grep -vE "/Android/data/|/\.thumbnails/|/\.Links/|/\.Shared/|Stickers" > /data/local/tmp/cyp-imgs.txt; wc -l < /data/local/tmp/cyp-imgs.txt' \
  | tr -d '\r' | sed 's/$/ images to check/'
adb exec-out 'tar -cf - -T /data/local/tmp/cyp-imgs.txt 2>/dev/null' | "$py" -I scripts/review_scan.py - "$out"
adb shell rm -f /data/local/tmp/cyp-imgs.txt

#!/usr/bin/env bash
# Stream every image on the phone into ONE tar on this computer (for the local review classifier).
# Nothing is extracted; review_scan.py reads the tar in memory. Delete the tar afterwards.
# usage: scripts/pull_images.sh <workdir-outside-repo>
set -euo pipefail
export MSYS_NO_PATHCONV=1  # Git Bash on Windows: stop rewriting /data/... phone paths
cd "$(dirname "$0")/.."
export ANDROID_SERIAL="${ANDROID_SERIAL:-$(scripts/connect.sh)}"
work="${1:?give a work folder outside the repo, e.g. ~/cyp-work}"
mkdir -p "$work"

adb shell 'find /sdcard/ -type f \( -iname "*.jpg" -o -iname "*.jpeg" -o -iname "*.png" -o -iname "*.webp" \) 2>/dev/null \
  | grep -vE "/Android/data/|/\.thumbnails/|Stickers" > /data/local/tmp/cyp-imgs.txt; wc -l < /data/local/tmp/cyp-imgs.txt' \
  | tr -d '\r' | sed 's/$/ images/'
adb exec-out 'tar -cf - -T /data/local/tmp/cyp-imgs.txt 2>/dev/null' > "$work/imgs.tar"
adb shell rm -f /data/local/tmp/cyp-imgs.txt
echo "pulled: $(( $(stat -c %s "$work/imgs.tar") / 1048576 )) MB, $(tar -tf "$work/imgs.tar" 2>/dev/null | wc -l) images"
echo "If the count is short, the phone locked mid-pull: keep the screen on and run again."

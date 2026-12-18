#!/usr/bin/env bash
# Re-enable packages disabled by clean.sh.
#   scripts/restore.sh logs/<stamp>-disabled.txt     one run
#   scripts/restore.sh all                           every package ever disabled from this computer
#   scripts/restore.sh --dry-run <log|all>           list what would be re-enabled
set -euo pipefail
export MSYS_NO_PATHCONV=1  # Git Bash on Windows: stop rewriting /data/... phone paths
cd "$(dirname "$0")/.."
export ANDROID_SERIAL="${ANDROID_SERIAL:-$(scripts/connect.sh)}"
DRY=0; if [ "${1:-}" = "--dry-run" ]; then DRY=1; shift; fi
if [ "${1:-}" = "all" ]; then files=(logs/*-disabled.txt); else files=("${1:?log file or 'all'}"); fi
cat "${files[@]}" | sort -u | while read -r pkg; do
  [ -z "$pkg" ] && continue
  if [ $DRY = 1 ]; then echo "would enable $pkg"; continue; fi
  adb shell pm enable --user 0 "$pkg" </dev/null >/dev/null 2>&1 && echo "enabled $pkg" || echo "failed $pkg"
done

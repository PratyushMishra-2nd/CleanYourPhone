#!/usr/bin/env bash
# Run ONLY an approved action. Every action is logged to logs/.
#
#   scripts/clean.sh caches                      clear all app caches (no user files touched)
#   scripts/clean.sh files   <list.txt>          delete phone paths listed one per line
#   scripts/clean.sh move    <list.txt> <pcdir>  copy to this computer, verify size, then delete on phone
#   scripts/clean.sh disable <pkgs.txt>          pm disable-user (undo with scripts/restore.sh)
#   scripts/clean.sh --dry-run <action> ...      show what would happen, change nothing
set -euo pipefail
export MSYS_NO_PATHCONV=1  # Git Bash on Windows: stop rewriting /data/... phone paths
cd "$(dirname "$0")/.."
export ANDROID_SERIAL="${ANDROID_SERIAL:-$(scripts/connect.sh)}"
mkdir -p logs
stamp=$(date +%Y%m%d-%H%M%S)
DRY=0; if [ "${1:-}" = "--dry-run" ]; then DRY=1; shift; echo "DRY RUN: nothing will be changed"; fi
# adb inside "while read" loops must get </dev/null, or it swallows the rest of the list.
shq() { printf "'%s'" "$(printf %s "$1" | sed "s/'/'\\\\''/g")"; }  # quote one path for the phone shell
free() { adb shell df -h /storage/emulated | tail -1 | awk '{print $4 " free"}'; }

check_paths() {  # only shared storage, never app-private or system paths
  local bad
  bad=$(grep -vE '^/(sdcard|storage/emulated/0)/' "$1" | grep -v '^\s*$' || true)
  bad+=$(grep -E '/\.\./|^/sdcard/Android/data/|^/sdcard/Android/obb/' "$1" || true)
  # the live WhatsApp chat database (no date in the name) is never deletable
  bad+=$(grep -E '/Databases/msgstore\.db\.crypt[0-9]*$|/Databases/wa\.db' "$1" || true)
  if [ -n "$bad" ]; then echo "Refusing: paths outside shared storage or protected:"; echo "$bad"; exit 1; fi
}

case "${1:-}" in
  caches)
    if [ $DRY = 1 ]; then echo "would run: pm trim-caches 999G (clears every app's cache)"; exit 0; fi
    echo "before: $(free)"
    adb shell pm trim-caches 999G
    echo "caches cleared" | tee -a "logs/$stamp-caches.log"
    echo "after: $(free)"
    ;;

  files)
    list="${2:?list file}"; check_paths "$list"
    if [ $DRY = 1 ]; then
      adb push "$list" /data/local/tmp/cyp-del.txt >/dev/null
      adb shell 'n=0; b=0; while IFS= read -r p; do p=${p%$(printf "\r")}; [ -z "$p" ] && continue;
        if [ -f "$p" ]; then n=$((n+1)); b=$((b+$(stat -c %s "$p"))); else echo "missing $p"; fi;
        done < /data/local/tmp/cyp-del.txt; rm -f /data/local/tmp/cyp-del.txt; echo "would delete $n files, $((b/1048576)) MB"' | tr -d '\r'
      exit 0
    fi
    echo "before: $(free)"
    adb push "$list" /data/local/tmp/cyp-del.txt >/dev/null
    adb shell 'n=0; while IFS= read -r p; do p=${p%$(printf "\r")}; [ -z "$p" ] && continue;
      if [ -f "$p" ]; then rm -f -- "$p" && echo "deleted $p" && n=$((n+1)); else echo "missing $p"; fi;
      done < /data/local/tmp/cyp-del.txt; rm -f /data/local/tmp/cyp-del.txt; echo "total deleted: $n"' \
      | tr -d '\r' | tee "logs/$stamp-files.log" | tail -3
    adb shell 'cmd media.scanner 2>/dev/null; true' >/dev/null || true
    echo "after: $(free)   log: logs/$stamp-files.log"
    ;;

  move)
    list="${2:?list file}"; dest="${3:?computer folder}"; check_paths "$list"; mkdir -p "$dest"
    while IFS= read -r p; do
      p=${p%$'\r'}; [ -z "$p" ] && continue
      rel=${p#/sdcard/}; rel=${rel#/storage/emulated/0/}
      mkdir -p "$dest/$(dirname "$rel")"
      if [ $DRY = 1 ]; then echo "would move $p -> $dest/$rel"; continue; fi
      q=$(shq "$p")
      if adb pull "$p" "$dest/$rel" </dev/null >/dev/null 2>&1; then
        phone=$(adb shell "stat -c %s -- $q" </dev/null | tr -d '\r'); pc=$(stat -c %s "$dest/$rel")
        if [ "$phone" = "$pc" ]; then adb shell "rm -f -- $q" </dev/null; echo "moved $p"; else echo "size mismatch, kept $p"; fi
      else echo "pull failed, kept $p"; fi
    done < "$list" | tee "logs/$stamp-move.log" | tail -3
    echo "log: logs/$stamp-move.log"
    ;;

  disable)
    pkgs="${2:?package list}"
    roles=$(for r in HOME SMS DIALER BROWSER ASSISTANT; do adb shell cmd role get-role-holders android.app.role.$r 2>/dev/null; done | tr -d '\r')
    ime=$(adb shell settings get secure default_input_method | tr -d '\r' | cut -d/ -f1)
    log="logs/$stamp-disabled.txt"
    mapfile -t never < <(grep -vE '^\s*(#|$)' lists/never-touch.txt | awk '{print $1}')
    blocked() {  # $1 = package; never-touch entries are shell globs, e.g. com.android.providers.*
      local pat
      for pat in "${never[@]}"; do [[ "$1" == $pat ]] && return 0; done
      grep -qxF "$1" <<<"$roles" || [ "$1" = "$ime" ]
    }
    grep -vE '^\s*(#|$)' "$pkgs" | awk '{print $1}' | while read -r pkg; do
      if blocked "$pkg"; then echo "BLOCKED (never-touch or default app): $pkg"; continue; fi
      if [ $DRY = 1 ]; then echo "would disable $pkg"; continue; fi
      if adb shell pm disable-user --user 0 "$pkg" </dev/null 2>&1 | tr -d '\r' | grep -q "new state: disabled"; then
        echo "$pkg" >> "$log"; echo "disabled $pkg"
      else echo "failed $pkg"; fi
    done
    [ $DRY = 1 ] || echo "undo: scripts/restore.sh $log"
    ;;

  *) sed -n '2,9p' "$0"; exit 1 ;;
esac

#!/usr/bin/env bash
# Read-only scan. Changes nothing on the phone. Writes reports/<serial-date>/scan.txt
# usage: scripts/scan.sh            (uses scripts/connect.sh to find the phone)
set -uo pipefail   # read-only and best-effort: one failing find must not stop the report
export MSYS_NO_PATHCONV=1  # Git Bash on Windows: stop rewriting /data/... phone paths
cd "$(dirname "$0")/.."
export ANDROID_SERIAL="${ANDROID_SERIAL:-$(scripts/connect.sh)}"
PY="${PYTHON:-python}"

model=$(adb shell getprop ro.product.model | tr -d '\r')
brand=$(adb shell getprop ro.product.brand | tr -d '\r')
out="reports/$(echo "$brand-$model" | tr ' A-Z' '-a-z')-$(date +%Y%m%d-%H%M)"
mkdir -p "$out"
echo "$out" > reports/LATEST

{
echo "# Scan: $brand $model, Android $(adb shell getprop ro.build.version.release | tr -d '\r')"
echo
echo "## Storage"
adb shell df -h /storage/emulated | tail -1

echo
echo "## Biggest folders (MB)"
adb shell 'du -sm /sdcard/* 2>/dev/null | sort -rn | head -12'

WA=/sdcard/Android/media/com.whatsapp/WhatsApp
echo
echo "## WhatsApp media by type (MB)"
adb shell "du -sm '$WA'/Media/* 2>/dev/null | sort -rn | head -10"
echo
echo "## WhatsApp 'Sent' copies (MB)"
adb shell "for t in Video Documents Images; do du -sm \"$WA/Media/WhatsApp \$t/Sent\" 2>/dev/null; done"
echo
echo "## WhatsApp media by age"
for a in 365 180 90; do   # toybox "find -exec {} +" silently drops batches: always use -print0 | xargs -0
  adb shell "find '$WA/Media' -type f -mtime +$a -print0 2>/dev/null | xargs -0 stat -c %s 2>/dev/null | awk '{s+=\$1;n++} END{printf \"older than $a days: %d files, %d MB\\n\",n,s/1048576}'"
done
echo
echo "## WhatsApp chat backups (only the newest msgstore.db.crypt14 is needed)"
adb shell "ls -l '$WA/Databases/' 2>/dev/null" | awk 'NF>=8 {printf "%6d MB  %s\n", $5/1048576, $NF}'

echo
echo "## App storage and cache"
adb shell dumpsys diskstats | "$PY" -I scripts/diskstats.py 15

echo
echo "## Game asset packs (Android/obb, MB): deleting forces a re-download in the game"
adb shell 'du -sm /sdcard/Android/obb/* 2>/dev/null | sort -rn | head -5'
echo
echo "## Thumbnail caches (MB): safe, regenerate"
adb shell 'find /sdcard/ -type d -name ".thumbnails" -not -path "*/Android/data/*" -exec du -sm {} + 2>/dev/null'

echo
echo "## Other messengers (MB)"
adb shell 'for d in /sdcard/Android/media/com.whatsapp.w4b/WhatsApp\ Business/Media /sdcard/Android/media/org.telegram.messenger /sdcard/Telegram /sdcard/Download/Telegram; do [ -d "$d" ] && du -sm "$d"; done 2>/dev/null; true'
echo
echo "## Partial / abandoned downloads (.downloading .part .tmp .crdownload over 10 MB)"
adb shell 'find /sdcard/ -type f -size +10M \( -iname "*.downloading" -o -iname "*.part" -o -iname "*.tmp" -o -iname "*.crdownload" \) -not -path "*/Android/data/*" -print0 2>/dev/null | xargs -0 stat -c "%s %n" 2>/dev/null | awk "{s+=\$1; n++; \$1=\"\"; print \" \" \$0} END{printf \"%d files, %d MB\\n\", n, s/1048576}"; true'

echo
echo "## Old APKs and downloads older than 90 days"
adb shell 'find /sdcard/ -type f -iname "*.apk" -not -path "*/Android/data/*" 2>/dev/null' | tr -d '\r' | sed 's/^/apk: /'
adb shell 'find /sdcard/Download -type f -mtime +90 2>/dev/null | wc -l' | tr -d '\r' | sed 's/^/old downloads: /'

echo
echo "## Preinstalled packages matched against lists/"
adb shell pm list packages -s -e --user 0 | grep '^package:' | tr -d '\r' | sed 's/^package://' | sort > "$out/system-enabled.txt"
cat lists/bloat-*.txt | grep -vE '^\s*(#|$)' | while read -r pkg verdict note; do
  grep -qxF "$pkg" "$out/system-enabled.txt" && printf '%-8s %-45s %s\n' "$verdict" "$pkg" "$note"
done | sort || true
echo
echo "user-installed apps: $(adb shell pm list packages -3 --user 0 | grep -c '^package:')"
} | tee "$out/scan.txt"

# Big files feed the review list; kept separate as data.
adb shell 'find /sdcard/ -type f -size +100M -not -path "*/Android/data/*" -not -path "*/Android/obb/*" -not -path "*/Databases/*" -print0 2>/dev/null | xargs -0 stat -c "%s|%Y|%n" 2>/dev/null' \
  | tr -d '\r' > "$out/big-files.txt"
echo
echo "Saved: $out/scan.txt  ($(wc -l < "$out/big-files.txt") files over 100 MB in big-files.txt)"

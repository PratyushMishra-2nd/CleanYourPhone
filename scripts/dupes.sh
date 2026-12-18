#!/usr/bin/env bash
# Find byte-identical files. Hashing runs on the phone; only hashes and paths come back.
# Writes <report>/dupes.txt as: size|md5|path   (first path of each hash = the copy to keep, oldest-looking path order)
set -euo pipefail
export MSYS_NO_PATHCONV=1  # Git Bash on Windows: stop rewriting /data/... phone paths
cd "$(dirname "$0")/.."
export ANDROID_SERIAL="${ANDROID_SERIAL:-$(scripts/connect.sh)}"
out=$(cat reports/LATEST)

adb shell 'cd /sdcard/ && T=/data/local/tmp/cyp
find Android/media DCIM Pictures Download Documents Movies Music -type f -size +50k -not -name ".nomedia" \
  -print0 2>/dev/null | xargs -0 stat -c "%s|%n" 2>/dev/null > $T.sz
cut -d"|" -f1 $T.sz | sort | uniq -d > $T.dsz
grep -F -f $T.dsz $T.sz | while IFS="|" read s n; do
  [ "${#s}" -gt 0 ] && echo "$s|$(md5sum "$n" | cut -c1-32)|/sdcard/$n"
done
rm -f $T.sz $T.dsz' | tr -d '\r' | sort -t'|' -k2,2 -k3,3 > "$out/dupes-all.txt"

# keep only hashes seen more than once
awk -F'|' '{c[$2]++; l[NR]=$0; h[NR]=$2} END{for(i=1;i<=NR;i++) if(c[h[i]]>1) print l[i]}' "$out/dupes-all.txt" > "$out/dupes.txt"
rm -f "$out/dupes-all.txt"
awk -F'|' '{if(seen[$2]++){n++; w+=$1}} END{printf "duplicate copies: %d, wasted: %d MB\n", n, w/1048576}' "$out/dupes.txt"
# list of extra copies (everything except the first of each hash), ready for clean.sh files
awk -F'|' 'seen[$2]++ {print $3}' "$out/dupes.txt" > "$out/dupes-extra-copies.txt"
echo "Extra copies list: $out/dupes-extra-copies.txt"

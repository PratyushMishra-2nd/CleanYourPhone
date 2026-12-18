#!/usr/bin/env bash
# Find byte-identical files. Hashing runs on the phone; only hashes and paths come back.
# Writes <report>/dupes.txt as: size|md5|path   and <report>/dupes-extra-copies.txt (safe to delete).
#
# Which copy is kept: the one in the most "owned" folder, by rank
#   DCIM < Pictures < Documents < Download < Movies/Music < WhatsApp received < WhatsApp Sent < anything else,
# then the shortest path. Hidden folders (.Links, .Shared, .thumbnails, .Statuses...) are never scanned,
# so an app's internal copy can never outrank your real photo.
set -euo pipefail
export MSYS_NO_PATHCONV=1  # Git Bash on Windows: stop rewriting /data/... phone paths
cd "$(dirname "$0")/.."
export ANDROID_SERIAL="${ANDROID_SERIAL:-$(scripts/connect.sh)}"
out=$(cat reports/LATEST)

# toybox "find -exec {} +" silently drops batches: always -print0 | xargs -0.
# Sizes are matched exactly (awk), not as substrings.
adb shell 'cd /sdcard/ && T=/data/local/tmp/cyp
find Android/media DCIM Pictures Download Documents Movies Music -type f -size +50k \
  -not -path "*/.*" -print0 2>/dev/null | xargs -0 stat -c "%s|%n" 2>/dev/null > $T.sz
cut -d"|" -f1 $T.sz | sort | uniq -d > $T.dsz
awk -F"|" "NR==FNR{d[\$1]; next} (\$1 in d)" $T.dsz $T.sz | while IFS= read -r line; do
  s=${line%%\|*}; n=${line#*\|}   # \| : mksh treats a bare | in patterns as "or"
  echo "$s|$(md5sum "$n" | cut -c1-32)|/sdcard/$n"
done
rm -f $T.sz $T.dsz; true' | tr -d '\r' > "$out/dupes-all.txt"

# The path is everything after the 2nd "|", so a "|" inside a filename is harmless.
: > "$out/dupes-extra-copies.txt"
awk -F'|' -v EXTRA="$out/dupes-extra-copies.txt" '
function rank(p) {
  if (p ~ "^/sdcard/DCIM/") return 0
  if (p ~ "^/sdcard/Pictures/") return 1
  if (p ~ "^/sdcard/Documents/") return 2
  if (p ~ "^/sdcard/Download/") return 3
  if (p ~ "^/sdcard/(Movies|Music)/") return 4
  if (p ~ "/WhatsApp/Media/" && p !~ "/Sent/") return 5
  if (p ~ "/WhatsApp/Media/") return 6
  return 7
}
length($2) != 32 { next }   # failed hash: never group these
{ p = substr($0, length($1) + length($2) + 3); h = $2
  c = ++cnt[h]; line[h, c] = $0; path[h, c] = p; score[h, c] = rank(p) * 100000 + length(p) }
END {
  for (h in cnt) if (cnt[h] > 1) {
    best = 1
    for (i = 2; i <= cnt[h]; i++) if (score[h, i] < score[h, best]) best = i
    for (i = 1; i <= cnt[h]; i++) { print line[h, i]; if (i != best) print path[h, i] > EXTRA }
  }
}' "$out/dupes-all.txt" | sort -t'|' -k2,2 > "$out/dupes.txt"
rm -f "$out/dupes-all.txt"

groups=$(cut -d'|' -f2 "$out/dupes.txt" | sort -u | wc -l)
awk -F'|' 'NR==FNR{x[$0]; next} {p=substr($0, length($1)+length($2)+3)} (p in x){n++; w+=$1} END{printf "duplicate groups: %d, extra copies: %d, wasted: %d MB\n", '"$groups"', n, w/1048576}' \
  "$out/dupes-extra-copies.txt" "$out/dupes.txt"
echo "Extra copies list (one copy of each always kept): $out/dupes-extra-copies.txt"

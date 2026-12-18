"""Find byte-identical files. Hashing runs on the phone; only hashes and paths come back.

Writes <report>/dupes.txt (size|md5|path) and <report>/dupes-extra-copies.txt (safe to delete).

Which copy is kept: the one in the most "owned" folder, by rank
  DCIM < Pictures < Documents < Download < Movies/Music < WhatsApp received < WhatsApp Sent < anything else,
then the shortest path. Hidden folders (.Links, .Shared, .thumbnails, .Statuses...) are never scanned,
so an app's internal copy can never outrank your real photo.
"""
from __future__ import annotations

import os
import re
import tempfile
from collections import defaultdict
from pathlib import Path
from typing import Callable, Dict, List, Tuple

from .adb import Adb
from .report import MB

REMOTE_LIST = "/data/local/tmp/cyp-hash.txt"
HASH_RE = re.compile(r"^[0-9a-f]{32}$")

# toybox `find -exec {} +` drops batches: -print0 | xargs -0. "find ... ; true": protected dirs exit 1.
LIST_SCRIPT = (
    "cd /sdcard/ && find Android/media DCIM Pictures Download Documents Movies Music -type f -size +50k "
    "-not -path '*/.*' -print0 2>/dev/null | xargs -0 stat -c '%s|%n' 2>/dev/null; true"
)
# read the pushed list of relative paths; md5 via stdin so odd names never reach a command line
HASH_SCRIPT = (
    "cd /sdcard/ && while IFS= read -r n; do h=$(md5sum < \"$n\" 2>/dev/null | cut -c1-32); "
    f"printf '%s|%s\\n' \"$h\" \"$n\"; done < {REMOTE_LIST}; rm -f {REMOTE_LIST}; true"
)


def rank(p: str) -> int:
    if p.startswith("/sdcard/DCIM/"):
        return 0
    if p.startswith("/sdcard/Pictures/"):
        return 1
    if p.startswith("/sdcard/Documents/"):
        return 2
    if p.startswith("/sdcard/Download/"):
        return 3
    if p.startswith("/sdcard/Movies/") or p.startswith("/sdcard/Music/"):
        return 4
    if "/WhatsApp/Media/" in p and "/Sent/" not in p:
        return 5
    if "/WhatsApp/Media/" in p:
        return 6
    return 7


def is_hidden(rel: str) -> bool:
    return any(part.startswith(".") for part in rel.split("/") if part)


def parse_sized_list(text: str) -> Dict[int, List[str]]:
    """`size|relative/path` lines -> {size: [paths]}. The path is everything after the FIRST '|'."""
    by_size: Dict[int, List[str]] = defaultdict(list)
    for ln in text.splitlines():
        s, sep, name = ln.partition("|")
        if sep and s.isdigit() and name and not is_hidden(name):
            by_size[int(s)].append(name)
    return by_size


def parse_hashes(text: str) -> List[Tuple[str, str]]:
    """`md5|relative/path` lines -> [(md5, path)]. Failed hashes (not 32 hex chars) are dropped."""
    out = []
    for ln in text.splitlines():
        h, sep, name = ln.partition("|")
        if sep and name and HASH_RE.match(h):
            out.append((h, name))
    return out


def group_dupes(records: List[Tuple[int, str, str]]) -> Tuple[List[str], List[str]]:
    """records: (size, md5, '/sdcard/...' path). Returns (dupes.txt lines, extra-copy paths).

    Pure function. Records whose hash is not 32 hex chars are never grouped.
    """
    groups: Dict[str, List[Tuple[int, str, str]]] = defaultdict(list)
    for size, h, p in records:
        if HASH_RE.match(h):
            groups[h].append((size, h, p))
    lines: List[str] = []
    extras: List[str] = []
    for h, recs in groups.items():
        if len(recs) < 2:
            continue
        best = 0
        for i in range(1, len(recs)):
            if rank(recs[i][2]) * 100000 + len(recs[i][2]) < rank(recs[best][2]) * 100000 + len(recs[best][2]):
                best = i
        for i, (s, hh, p) in enumerate(recs):
            lines.append(f"{s}|{hh}|{p}")
            if i != best:
                extras.append(p)
    lines.sort(key=lambda ln: (ln.split("|", 2)[1], ln))
    return lines, extras


def run_dupes(adb: Adb, report: Path, out: Callable[[str], None] = print) -> Tuple[int, int, int]:
    """Returns (groups, extra copies, wasted bytes) and writes dupes.txt / dupes-extra-copies.txt."""
    report = Path(report)
    by_size = parse_sized_list(adb.shell(LIST_SCRIPT, timeout=1800))
    candidates = [(s, n) for s, names in by_size.items() if len(names) > 1 for n in names]

    records: List[Tuple[int, str, str]] = []
    if candidates:
        size_of = {n: s for s, n in candidates}
        fd, tmp = tempfile.mkstemp(prefix="cyp-hash-", suffix=".txt")
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:   # LF only, never CRLF
                for _, n in candidates:
                    fh.write(n + "\n")
            adb.push(tmp, REMOTE_LIST)
        finally:
            os.unlink(tmp)
        for h, n in parse_hashes(adb.shell(HASH_SCRIPT, timeout=None)):
            if n in size_of:
                records.append((size_of[n], h, "/sdcard/" + n))

    lines, extras = group_dupes(records)
    size_by_path = {p: s for s, _, p in records}
    (report / "dupes.txt").write_bytes(("".join(ln + "\n" for ln in lines)).encode("utf-8"))  # LF on every OS
    (report / "dupes-extra-copies.txt").write_bytes(("".join(p + "\n" for p in extras)).encode("utf-8"))  # LF on every OS

    groups = len({ln.split("|", 2)[1] for ln in lines})
    wasted = sum(size_by_path.get(p, 0) for p in extras)
    out(f"duplicate groups: {groups}, extra copies: {len(extras)}, wasted: {wasted // MB} MB")
    out(f"Extra copies list (one copy of each always kept): {report / 'dupes-extra-copies.txt'}")
    return groups, len(extras), wasted

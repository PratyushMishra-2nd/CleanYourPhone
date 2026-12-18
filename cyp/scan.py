"""Read-only scan. Changes nothing on the phone. Writes reports/<phone>-<stamp>/scan.txt and big-files.txt."""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Callable, List, Optional

from .adb import Adb, q
from .lists import load_bloat
from .report import MB, new_report_dir

WA = "/sdcard/Android/media/com.whatsapp/WhatsApp"

# Phone-side commands. Notes (see cyp/adb.py): toybox `find -exec {} +` drops batches, so every big
# listing is `-print0 | xargs -0`; `find /sdcard/` needs the slash and may exit 1 on protected dirs.
BIG_FILES = (
    "find /sdcard/ -type f -size +100M -not -path '*/Android/data/*' -not -path '*/Android/obb/*' "
    "-not -path '*/Databases/*' -print0 2>/dev/null | xargs -0 stat -c '%s|%Y|%n' 2>/dev/null; true"
)
PARTIAL = (
    "find /sdcard/ -type f -size +10M \\( -iname '*.downloading' -o -iname '*.part' -o -iname '*.tmp' "
    "-o -iname '*.crdownload' \\) -not -path '*/Android/data/*' -print0 2>/dev/null "
    "| xargs -0 stat -c '%s %n' 2>/dev/null; true"
)
MESSENGERS = (
    "for d in /sdcard/Android/media/com.whatsapp.w4b/WhatsApp\\ Business/Media "
    "/sdcard/Android/media/org.telegram.messenger /sdcard/Telegram /sdcard/Download/Telegram; "
    'do [ -d "$d" ] && du -sm "$d"; done 2>/dev/null; true'
)


# ---------------- parsers (pure, unit-tested) ----------------
def _arr(text: str, key: str) -> list:
    m = re.search(re.escape(key) + r": (\[.*?\])", text)
    return json.loads(m.group(1)) if m else []


def parse_diskstats(text: str, top: int = 15) -> str:
    """`dumpsys diskstats` -> per-app table, total cache, biggest caches."""
    names = [n.strip('"') for n in _arr(text, "Package Names")]
    apk, data, cache = _arr(text, "App Sizes"), _arr(text, "App Data Sizes"), _arr(text, "Cache Sizes")
    apps = list(zip(names, apk, data, cache))
    rows = sorted(apps, key=lambda r: -(r[1] + r[2]))[:top]
    out = [f"{'app':45} {'apk MB':>7} {'data MB':>8} {'cache MB':>9}"]
    for n, a, d, c in rows:
        out.append(f"{n:45} {a // MB:7} {d // MB:8} {c // MB:9}")
    out.append(f"TOTAL_CACHE_MB {sum(cache) // MB}")
    out.append("TOP_CACHES " + ", ".join(f"{n}={c // MB}MB" for n, _, _, c in sorted(apps, key=lambda r: -r[3])[:8]))
    return "\n".join(out)


def parse_age_bucket(stat_output: str, days: int) -> str:
    sizes = [int(t) for t in stat_output.split() if t.isdigit()]
    return f"older than {days} days: {len(sizes)} files, {sum(sizes) // MB} MB"


def parse_backups(ls_output: str) -> List[str]:
    out = []
    for ln in ls_output.splitlines():
        f = ln.split()
        if len(f) >= 8 and f[4].isdigit():
            out.append(f"{int(f[4]) // MB:6d} MB  {f[-1]}")
    return out


def parse_partial(text: str) -> List[str]:
    out, total, n = [], 0, 0
    for ln in text.splitlines():
        s, _, name = ln.partition(" ")
        if s.isdigit() and name:
            total += int(s)
            n += 1
            out.append(f"  {name}")
    out.append(f"{n} files, {total // MB} MB")
    return out


def packages(pm_output: str) -> List[str]:
    return sorted({ln.strip()[len("package:"):] for ln in pm_output.splitlines() if ln.strip().startswith("package:")})


# ---------------- scan ----------------
def run_scan(adb: Adb, root: Path, lists_dir: Optional[Path] = None,
             out: Callable[[str], None] = print) -> Path:
    model = adb.getprop("ro.product.model")
    brand = adb.getprop("ro.product.brand")
    report = new_report_dir(root, brand, model)
    lines: List[str] = []

    def emit(s: str = "") -> None:
        lines.append(s)
        out(s)

    def block(title: str, body: List[str]) -> None:
        emit()
        emit(f"## {title}")
        for b in body:
            emit(b)

    def sh(script: str) -> List[str]:
        return [ln for ln in adb.shell(script).splitlines() if ln.strip()]

    emit(f"# Scan: {brand} {model}, Android {adb.getprop('ro.build.version.release')}")
    df = sh("df -h /storage/emulated")
    block("Storage", df[-1:])
    block("Biggest folders (MB)", sh("du -sm /sdcard/* 2>/dev/null | sort -rn | head -12"))
    block("WhatsApp media by type (MB)", sh(f"du -sm {q(WA + '/Media')}/* 2>/dev/null | sort -rn | head -10"))
    block("WhatsApp 'Sent' copies (MB)", sh(
        f'for t in Video Documents Images; do du -sm "{WA}/Media/WhatsApp $t/Sent" 2>/dev/null; done'))
    ages = []
    for a in (365, 180, 90):
        txt = adb.shell(f"find {q(WA + '/Media')} -type f -mtime +{a} -print0 2>/dev/null "
                        "| xargs -0 stat -c %s 2>/dev/null; true")
        ages.append(parse_age_bucket(txt, a))
    block("WhatsApp media by age", ages)
    block("WhatsApp chat backups (only the newest msgstore.db.crypt14 is needed)",
          parse_backups(adb.shell(f"ls -l {q(WA + '/Databases/')} 2>/dev/null")))
    block("App storage and cache", parse_diskstats(adb.shell("dumpsys diskstats"), 15).splitlines())
    block("Game asset packs (Android/obb, MB): deleting forces a re-download in the game",
          sh("du -sm /sdcard/Android/obb/* 2>/dev/null | sort -rn | head -5"))
    block("Thumbnail caches (MB): safe, regenerate", sh(
        "find /sdcard/ -type d -name '.thumbnails' -not -path '*/Android/data/*' -print0 2>/dev/null "
        "| xargs -0 du -sm 2>/dev/null; true"))
    block("Other messengers (MB)", sh(MESSENGERS))
    block("Partial / abandoned downloads (.downloading .part .tmp .crdownload over 10 MB)",
          parse_partial(adb.shell(PARTIAL)))

    apks = sh("find /sdcard/ -type f -iname '*.apk' -not -path '*/Android/data/*' 2>/dev/null; true")
    old = sh("find /sdcard/Download/ -type f -mtime +90 2>/dev/null; true")
    block("Old APKs and downloads older than 90 days", [f"apk: {a}" for a in apks] + [f"old downloads: {len(old)}"])

    enabled = packages(adb.shell("pm list packages -s -e --user 0"))
    (report / "system-enabled.txt").write_bytes(("".join(p + "\n" for p in enabled)).encode("utf-8"))  # LF on every OS
    have = set(enabled)
    hits = sorted(f"{b.verdict:<8} {b.package:<45} {b.note}" for b in load_bloat(lists_dir) if b.package in have)
    block("Preinstalled packages matched against lists/", hits)
    emit()
    emit(f"user-installed apps: {len(packages(adb.shell('pm list packages -3 --user 0')))}")

    (report / "scan.txt").write_bytes(("\n".join(lines) + "\n").encode("utf-8"))  # LF on every OS

    # Big files feed the review list; kept separate as data.
    big = [ln for ln in adb.shell(BIG_FILES, timeout=1800).splitlines() if ln.strip()]
    (report / "big-files.txt").write_bytes(("".join(ln + "\n" for ln in big)).encode("utf-8"))  # LF on every OS
    out("")
    out(f"Saved: {report / 'scan.txt'}  ({len(big)} files over 100 MB in big-files.txt)")
    return report

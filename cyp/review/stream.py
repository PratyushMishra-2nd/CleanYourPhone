"""Zero-temp streaming review: phone tar -> memory -> detector. Nothing but the CSVs and the
cache DB is written on this computer; phone temp files are always removed."""
from __future__ import annotations

import csv
import os
import tarfile
import tempfile
from typing import Optional

from ..adb import Adb
from . import blur as blur_mod
from . import cache as cache_mod
from . import detect as detect_mod
from . import neardup as neardup_mod

PHONE_LIST = "/data/local/tmp/cyp-imgs.txt"
PHONE_TODO = "/data/local/tmp/cyp-imgs-todo.txt"

_LIST_SCRIPT = (
    r"find /sdcard/ -type f \( -iname '*.jpg' -o -iname '*.jpeg' -o -iname '*.png' -o -iname '*.webp' \) 2>/dev/null"
    r" | grep -vE '/Android/data/|/\.thumbnails/|/\.Links/|/\.Shared/|Stickers' > " + PHONE_LIST + "; "
    r"tr '\n' '\000' < " + PHONE_LIST + r" | xargs -0 stat -c '%s|%Y|%n' 2>/dev/null"
)


def _list_phone(adb: Adb) -> dict[str, tuple[int, int]]:
    out = adb.shell(_LIST_SCRIPT)
    found = {}
    for ln in out.splitlines():
        parts = ln.split("|", 2)
        if len(parts) != 3 or not parts[0].isdigit() or not parts[1].isdigit():
            continue
        found[parts[2]] = (int(parts[0]), int(parts[1]))
    return found


def _push_todo(adb: Adb, paths: list[str]) -> None:
    fd, tmp = tempfile.mkstemp(suffix=".txt")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write("\n".join(paths) + "\n")
        adb.push(tmp, PHONE_TODO)
    finally:
        os.unlink(tmp)


def _write_csv(path: str, rows) -> None:
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["phone_path", "bytes", "mtime"])
        w.writerows(rows)


def run_review(adb: Adb, out_csv: str, cache_db: str, *, near_dups_csv: Optional[str] = None,
               blur_csv: Optional[str] = None, max_side: int = 640) -> dict:
    counts = {"listed": 0, "scanned": 0, "cached": 0, "flagged": 0, "unreadable": 0,
              "near_dup_groups": 0, "blurry": 0, "truncated": False}
    cache = cache_mod.Cache(cache_db)
    try:
        try:
            listed = _list_phone(adb)
            counts["listed"] = len(listed)
            known = cache.get_all()
            todo = [p for p, sm in sorted(listed.items())
                    if p not in known or (known[p]["bytes"], known[p]["mtime"]) != sm]
            counts["cached"] = len(listed) - len(todo)
            if todo:
                _scan(adb, todo, listed, cache, counts, max_side)
        finally:
            adb.shell(f"rm -f {PHONE_LIST} {PHONE_TODO}")
        cache.commit()
        state = cache.get_all()
        current = {p: state[p] for p in listed if p in state}
        _write_csv(out_csv, [(p, v["bytes"], v["mtime"]) for p, v in sorted(current.items()) if v["flagged"]])
        counts["flagged"] = sum(1 for v in current.values() if v["flagged"])
        if near_dups_csv:
            counts["near_dup_groups"] = neardup_mod.write_near_dups_csv(
                near_dups_csv, {p: (v["bytes"], v["mtime"], v["dhash"])
                                for p, v in current.items() if v["dhash"] is not None})
        if blur_csv:
            counts["blurry"] = blur_mod.write_blur_csv(
                blur_csv, [(p, v["bytes"], v["mtime"], v["blur"]) for p, v in current.items()])
    finally:
        cache.close()
    if counts["truncated"]:
        print("Stream ended early; results so far are saved. Re-run to scan the rest.")
    return counts


def _scan(adb, todo, listed, cache, counts, max_side) -> None:
    import cv2
    detector = detect_mod.load_detector()
    _push_todo(adb, todo)
    proc = adb.exec_out(f"tar -cf - -T {PHONE_TODO} 2>/dev/null")
    seen = 0
    try:
        with tarfile.open(fileobj=proc.stdout, mode="r|") as tf:
            for m in tf:
                if not m.isfile():
                    continue
                path = "/" + m.name.lstrip("/")
                data = tf.extractfile(m).read()
                seen += 1
                size, mtime = listed.get(path, (m.size, int(m.mtime)))
                try:
                    mat = detect_mod.decode(data)
                    if mat is None:
                        raise ValueError("undecodable")
                    mat = detect_mod.downscale(mat, max_side)
                    gray = cv2.cvtColor(mat, cv2.COLOR_BGR2GRAY)
                    h = neardup_mod.dhash(gray)
                    bl = blur_mod.laplacian_var(gray)
                    flagged = bool(detector(mat))
                except Exception:
                    counts["unreadable"] += 1
                    continue
                cache.put(path, size, mtime, flagged, h, bl)
                counts["scanned"] += 1
                if counts["scanned"] % 200 == 0:
                    cache.commit()
    except (tarfile.ReadError, EOFError, OSError):
        counts["truncated"] = True
    finally:
        try:
            proc.stdout.close()
            proc.wait(timeout=5)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass
    if seen < len(todo):
        counts["truncated"] = True

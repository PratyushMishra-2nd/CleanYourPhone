"""Merge big files + classifier candidates into one neutral review list.

Every row looks the same: path, size, date. No labels, scores or reasons, ever.
Writes <report>/review.csv and <report>/review.md.
"""
from __future__ import annotations

import csv
import os
import re
from datetime import datetime
from pathlib import Path
from typing import Dict, Optional, Tuple

# The live WhatsApp chat database (no date in the name) is never offered for deletion.
_PROTECTED = re.compile(r"/Databases/")


def norm(p: str) -> str:
    for pre in ("/storage/emulated/0/", "/sdcard/"):
        if p.startswith(pre):
            return "/sdcard/" + p[len(pre):]
    return p


def load_big(path: Path) -> Dict[str, Tuple[int, int]]:
    rows: Dict[str, Tuple[int, int]] = {}
    if os.path.exists(path):
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                parts = line.rstrip("\r\n").split("|", 2)
                if len(parts) == 3 and parts[0].isdigit() and parts[1].isdigit() and not _PROTECTED.search(parts[2]):
                    rows[norm(parts[2])] = (int(parts[0]), int(parts[1]))
    return rows


def load_candidates(path: Path) -> Dict[str, Tuple[int, int]]:
    rows: Dict[str, Tuple[int, int]] = {}
    with open(path, encoding="utf-8", newline="") as fh:
        for r in csv.DictReader(fh):
            try:
                p = norm(r["phone_path"])
                if _PROTECTED.search(p):
                    continue
                rows.setdefault(p, (int(r["bytes"]), int(r["mtime"])))
            except (KeyError, ValueError, TypeError):
                continue
    return rows


def build_review(report: Path, candidates: Optional[Path] = None) -> Tuple[int, int]:
    """Write review.csv / review.md into `report`. Returns (file count, total bytes)."""
    report = Path(report)
    rows = load_big(report / "big-files.txt")
    if candidates and os.path.exists(candidates):
        for p, v in load_candidates(Path(candidates)).items():
            rows.setdefault(p, v)

    ordered = sorted(rows.items(), key=lambda kv: (os.path.dirname(kv[0]), -kv[1][0]))
    with open(report / "review.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["n", "phone_path", "size_mb", "date", "decision"])
        for i, (p, (s, t)) in enumerate(ordered, 1):
            w.writerow([i, p, f"{s / 1048576:.1f}", datetime.fromtimestamp(t).date(), ""])

    total = sum(s for s, _ in rows.values())
    with open(report / "review.md", "w", encoding="utf-8") as fh:
        fh.write(f"# Files to review\n\n{len(rows)} files, {total / 1048576:.0f} MB. "
                 "Nothing here is deleted unless you mark it.\n\n| # | File | Size | Date |\n|---|---|---|---|\n")
        for i, (p, (s, t)) in enumerate(ordered, 1):
            fh.write(f"| {i} | `{p}` | {s / 1048576:.1f} MB | {datetime.fromtimestamp(t).date()} |\n")
    return len(rows), total

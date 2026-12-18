"""Report folders (reports/<phone>-<stamp>/, reports/LATEST), logs and small shared helpers."""
from __future__ import annotations

import re
import time
from pathlib import Path
from typing import Optional

from .adb import Adb

MB = 1 << 20


def log_stamp(now: Optional[float] = None) -> str:
    return time.strftime("%Y%m%d-%H%M%S", time.localtime(now))


def new_report_dir(root: Path, brand: str, model: str, now: Optional[float] = None) -> Path:
    slug = f"{brand}-{model}".translate(str.maketrans(" ", "-")).lower()
    slug = re.sub(r"[^a-z0-9._-]", "-", slug)
    d = Path(root) / "reports" / f"{slug}-{time.strftime('%Y%m%d-%H%M', time.localtime(now))}"
    d.mkdir(parents=True, exist_ok=True)
    (Path(root) / "reports" / "LATEST").write_text(f"{d.relative_to(Path(root)).as_posix()}\n", encoding="utf-8")
    return d


def latest_report(root: Path) -> Path:
    f = Path(root) / "reports" / "LATEST"
    if not f.exists():
        raise FileNotFoundError("no reports/LATEST: run `python -m cyp scan` first")
    return Path(root) / f.read_text(encoding="utf-8").strip()


def free_space(adb: Adb) -> str:
    """Available space on shared storage, from the last line of `df -h /storage/emulated`."""
    rows = [ln for ln in adb.shell("df -h /storage/emulated").splitlines() if ln.strip()]
    if not rows:
        return "unknown free"
    f = rows[-1].split()
    return (f[3] if len(f) >= 4 else "?") + " free"

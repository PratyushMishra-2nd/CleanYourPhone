"""Re-enable packages disabled by `clean disable` (logs/<stamp>-disabled.txt)."""
from __future__ import annotations

from pathlib import Path
from typing import Callable, List

from .adb import Adb
from .lists import valid_package


def restore(adb: Adb, target: str, logs: Path, dry_run: bool = False, out: Callable[[str], None] = print) -> dict:
    files: List[Path] = sorted(Path(logs).glob("*-disabled.txt")) if target == "all" else [Path(target)]
    pkgs = set()
    for f in files:
        with open(f, encoding="utf-8-sig") as fh:
            pkgs.update(ln.strip() for ln in fh if ln.strip())
    res = {"enabled": 0, "failed": 0}
    for pkg in sorted(pkgs):
        if not valid_package(pkg):
            out(f"failed {pkg}")
            res["failed"] += 1
        elif dry_run:
            out(f"would enable {pkg}")
        else:
            txt = adb.shell_args("pm", "enable", "--user", "0", pkg)
            if "new state: enabled" in txt:
                out(f"enabled {pkg}")
                res["enabled"] += 1
            else:
                out(f"failed {pkg}")
                res["failed"] += 1
    return res

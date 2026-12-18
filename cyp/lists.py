"""Read lists/*.txt and match packages against never-touch globs."""
from __future__ import annotations

import fnmatch
import os
import re
from pathlib import Path
from typing import Iterable, List, NamedTuple, Optional

PKG_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]*(\.[A-Za-z0-9_]+)*$")
VERDICTS = ("safe", "ask")


class Bloat(NamedTuple):
    package: str
    verdict: str
    note: str


def default_lists_dir() -> Path:
    env = os.environ.get("CYP_LISTS")
    if env:
        return Path(env)
    for cand in (Path.cwd() / "lists", Path(__file__).resolve().parent.parent / "lists"):
        if cand.is_dir():
            return cand
    raise FileNotFoundError("lists/ folder not found; run from the repo or pass --lists / set CYP_LISTS")


def _rows(path: Path) -> Iterable[str]:
    with open(path, encoding="utf-8-sig") as fh:
        for raw in fh:
            ln = raw.strip()
            if ln and not ln.startswith("#"):
                yield ln


def load_never_touch(lists_dir: Optional[Path] = None) -> List[str]:
    d = Path(lists_dir) if lists_dir else default_lists_dir()
    return [ln.split()[0] for ln in _rows(d / "never-touch.txt")]


def load_bloat(lists_dir: Optional[Path] = None) -> List[Bloat]:
    d = Path(lists_dir) if lists_dir else default_lists_dir()
    out: List[Bloat] = []
    for f in sorted(d.glob("bloat-*.txt")):
        for ln in _rows(f):
            parts = ln.split(None, 2)
            out.append(Bloat(parts[0], parts[1] if len(parts) > 1 else "", parts[2] if len(parts) > 2 else ""))
    return out


def matches_never_touch(pkg: str, globs: Iterable[str]) -> bool:
    """Entries are shell globs (com.android.providers.*): case-sensitive, * crosses dots."""
    return any(fnmatch.fnmatchcase(pkg, g) for g in globs)


def valid_package(pkg: str) -> bool:
    return bool(PKG_RE.match(pkg))

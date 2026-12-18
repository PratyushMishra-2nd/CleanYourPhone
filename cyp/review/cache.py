"""SQLite cache of scan results. Stores only path, size, mtime, a flagged boolean and
perceptual-hash / blur numbers. Never class names, scores or reasons."""
from __future__ import annotations

import sqlite3
import time
from typing import Optional

_SCHEMA = """
CREATE TABLE IF NOT EXISTS images (
    phone_path TEXT PRIMARY KEY,
    bytes INTEGER NOT NULL,
    mtime INTEGER NOT NULL,
    flagged INTEGER NOT NULL,
    dhash INTEGER,
    blur REAL,
    scanned_at INTEGER NOT NULL
)"""


def _signed(v: int) -> int:
    return v - (1 << 64) if v >= (1 << 63) else v


def _unsigned(v: int) -> int:
    return v + (1 << 64) if v < 0 else v


class Cache:
    def __init__(self, path: str):
        self.db = sqlite3.connect(path)
        self.db.execute(_SCHEMA)
        self.db.commit()

    def get_all(self) -> dict[str, dict]:
        out = {}
        for p, b, m, f, d, bl in self.db.execute(
                "SELECT phone_path, bytes, mtime, flagged, dhash, blur FROM images"):
            out[p] = {"bytes": b, "mtime": m, "flagged": bool(f),
                      "dhash": None if d is None else _unsigned(d), "blur": bl}
        return out

    def put(self, path: str, size: int, mtime: int, flagged: bool,
            dhash: Optional[int], blur: Optional[float]) -> None:
        self.db.execute(
            "INSERT OR REPLACE INTO images VALUES (?,?,?,?,?,?,?)",
            (path, int(size), int(mtime), 1 if flagged else 0,
             None if dhash is None else _signed(int(dhash)),
             None if blur is None else float(blur), int(time.time())))

    def commit(self) -> None:
        self.db.commit()

    def close(self) -> None:
        self.db.commit()
        self.db.close()

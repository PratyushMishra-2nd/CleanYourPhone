"""The phone index: one local SQLite file describing every file in shared storage.

Lives on the computer (default reports/index.db, git-ignored). Holds metadata and tags only:
never file contents, never OCR text, never classifier labels or scores.

Tables
  files(path PK, size, mtime, folder, app, kind, seen_at)
      path    /sdcard/... as on the phone
      folder  parent directory
      app     owning app guessed from the path: whatsapp, whatsapp-business, telegram, camera,
              screenshots, downloads, documents, instagram, snapchat, music, movies, other
      kind    image, video, audio, document, archive, apk, other   (from the extension)
      seen_at unix time of the index run that last saw it; rows not seen in the latest run are stale
  tags(path, tag, source, PK(path, tag))
      tag     lowercase, e.g. id-aadhaar, id-passport, id-pan, id-license, document, screenshot,
              review, near-dup, blurry, sent-copy
      source  which analyzer set it (ocr, path, review, neardup, blur)
  meta(key PK, value)   e.g. last_index_at, device
"""
from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Iterable, Tuple

SCHEMA = """
CREATE TABLE IF NOT EXISTS files (
  path TEXT PRIMARY KEY, size INTEGER NOT NULL, mtime INTEGER NOT NULL,
  folder TEXT NOT NULL, app TEXT NOT NULL, kind TEXT NOT NULL, seen_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS files_mtime ON files(mtime);
CREATE INDEX IF NOT EXISTS files_app ON files(app);
CREATE TABLE IF NOT EXISTS tags (
  path TEXT NOT NULL, tag TEXT NOT NULL, source TEXT NOT NULL, PRIMARY KEY (path, tag)
);
CREATE INDEX IF NOT EXISTS tags_tag ON tags(tag);
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
"""


def connect(db: str | Path) -> sqlite3.Connection:
    Path(db).parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(db))
    con.executescript(SCHEMA)
    return con


def set_tags(con: sqlite3.Connection, rows: Iterable[Tuple[str, str, str]], *, replace_source: str | None = None) -> int:
    """Insert (path, tag, source) rows. replace_source: first drop every tag that source set before."""
    if replace_source:
        con.execute("DELETE FROM tags WHERE source = ?", (replace_source,))
    cur = con.executemany("INSERT OR REPLACE INTO tags(path, tag, source) VALUES (?, ?, ?)", list(rows))
    con.commit()
    return cur.rowcount


def get_meta(con: sqlite3.Connection, key: str, default: str = "") -> str:
    row = con.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
    return row[0] if row else default


def set_meta(con: sqlite3.Connection, key: str, value: str) -> None:
    con.execute("INSERT OR REPLACE INTO meta(key, value) VALUES (?, ?)", (key, value))
    con.commit()

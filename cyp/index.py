"""`cyp index`: one phone call listing every file in shared storage -> local SQLite index (cyp/indexdb.py).

Stores metadata and tags only. Never file contents, OCR text, labels or scores.

Classification rules (path is lowercased, relative to /sdcard/; first match wins) -> `app`:
  com.whatsapp.w4b or "whatsapp business"        whatsapp-business
  Android/media/com.whatsapp/ or WhatsApp/        whatsapp
  Telegram/ or org.telegram                       telegram        (also Download/Telegram)
  DCIM/Screenshots, Pictures/Screenshots,
    any folder named Screenshots                  screenshots
  DCIM/Camera                                     camera
  Download/ (Downloads/)                          downloads
  Documents/                                      documents
  a folder named Instagram / Snapchat             instagram / snapchat
  Music/, Recordings/, Sounds/                    music
  Movies/                                         movies
  anything else                                   other
`kind` comes from the file extension (image, video, audio, document, archive, apk, other).
Path tags (source "path", rebuilt every run): `screenshot` for screenshot folders,
`sent-copy` for WhatsApp ".../Sent/..." files.
Hidden paths (any component starting with ".") and Android/data, Android/obb are never indexed.
"""
from __future__ import annotations

import csv
import sqlite3
import time
from pathlib import Path
from typing import Optional, Tuple

from .adb import Adb, AdbError
from .indexdb import connect, set_meta, set_tags

ROOT = "/sdcard"

LIST_CMD = (
    "find /sdcard/ -type f -not -path '/sdcard/Android/data/*' -not -path '/sdcard/Android/obb/*' "
    "-not -path '*/.*' -print0 2>/dev/null | xargs -0 stat -c '%s|%Y|%n' 2>/dev/null; true"
)

EXT = {
    "image": {"jpg", "jpeg", "png", "gif", "webp", "heic", "heif", "bmp", "dng", "raw", "tiff", "tif", "avif"},
    "video": {"mp4", "mkv", "mov", "avi", "3gp", "webm", "m4v", "wmv", "flv", "mpg", "mpeg"},
    "audio": {"mp3", "m4a", "aac", "wav", "ogg", "opus", "flac", "amr", "wma", "mid"},
    "document": {"pdf", "doc", "docx", "xls", "xlsx", "ppt", "pptx", "txt", "csv", "rtf", "odt", "ods",
                 "epub", "md", "json", "xml", "html"},
    "archive": {"zip", "rar", "7z", "tar", "gz", "bz2", "xz", "tgz"},
    "apk": {"apk", "xapk", "apks", "apkm"},
}
_KIND = {e: k for k, exts in EXT.items() for e in exts}


def kind_of(path: str) -> str:
    base = path.rsplit("/", 1)[-1]
    return _KIND.get(base.rsplit(".", 1)[-1].lower(), "other") if "." in base else "other"


def _segments(path: str) -> list[str]:
    rel = path[len(ROOT) + 1:] if path.startswith(ROOT + "/") else path.lstrip("/")
    return [s.lower() for s in rel.split("/")]


def app_of(path: str) -> str:
    seg = _segments(path)
    low = "/" + "/".join(seg) + "/"
    if "com.whatsapp.w4b" in low or "whatsapp business" in seg:
        return "whatsapp-business"
    if "/com.whatsapp/" in low or "whatsapp" in seg:
        return "whatsapp"
    if "telegram" in seg or "org.telegram.messenger" in seg:
        return "telegram"
    if "screenshots" in seg[:-1]:
        return "screenshots"
    if seg[:2] == ["dcim", "camera"]:
        return "camera"
    if seg[0] in ("download", "downloads"):
        return "downloads"
    if seg[0] == "documents":
        return "documents"
    if "instagram" in seg[:-1]:
        return "instagram"
    if "snapchat" in seg[:-1]:
        return "snapchat"
    if seg[0] in ("music", "recordings", "sounds"):
        return "music"
    if seg[0] == "movies":
        return "movies"
    return "other"


def path_tags(path: str, app: str) -> list[str]:
    tags = []
    if app == "screenshots":
        tags.append("screenshot")
    if app in ("whatsapp", "whatsapp-business") and "sent" in _segments(path)[:-1]:
        tags.append("sent-copy")
    return tags


def included(path: str) -> bool:
    if not path.startswith(ROOT + "/"):
        return False
    seg = path[len(ROOT) + 1:].split("/")
    if any(s.startswith(".") for s in seg):
        return False
    return not (len(seg) > 2 and seg[0] == "Android" and seg[1] in ("data", "obb"))


def parse_listing(text: str) -> list[Tuple[str, int, int]]:
    """`size|mtime|path` lines -> (path, size, mtime). Paths may contain `|`, spaces, quotes, unicode."""
    out = []
    for line in text.split("\n"):
        parts = line.split("|", 2)
        if len(parts) != 3 or not parts[0].isdigit() or not parts[1].isdigit():
            continue
        if included(parts[2]):
            out.append((parts[2], int(parts[0]), int(parts[1])))
    return out


def build_index(adb: Adb, db: str, *, review_db: Optional[str] = None, near_dups_csv: Optional[str] = None,
                blur_csv: Optional[str] = None) -> dict:
    rows = parse_listing(adb.shell(LIST_CMD))
    if not rows:
        raise AdbError("The phone returned no files (locked, disconnected or storage unavailable); index left unchanged.")
    now = int(time.time())
    con = connect(db)
    try:
        con.execute("CREATE TEMP TABLE seen(path TEXT PRIMARY KEY)")
        data, tags = [], []
        for p, size, mtime in rows:
            app = app_of(p)
            data.append((p, size, mtime, p.rsplit("/", 1)[0], app, kind_of(p), now))
            tags += [(p, t, "path") for t in path_tags(p, app)]
        con.executemany("INSERT OR REPLACE INTO files(path,size,mtime,folder,app,kind,seen_at) VALUES (?,?,?,?,?,?,?)", data)
        con.executemany("INSERT OR IGNORE INTO seen(path) VALUES (?)", [(r[0],) for r in data])
        removed = con.execute("DELETE FROM files WHERE path NOT IN (SELECT path FROM seen)").rowcount
        con.execute("DELETE FROM tags WHERE path NOT IN (SELECT path FROM files)")
        con.commit()
        set_tags(con, tags, replace_source="path")
        result = {"files": len(data), "removed": removed, "bytes": sum(r[1] for r in data)}
        if review_db:
            result["review"] = import_review(con, review_db)
        if near_dups_csv:
            result["near-dup"] = import_near_dups(con, near_dups_csv)
        if blur_csv:
            result["blurry"] = import_blur(con, blur_csv)
        model = adb.shell("getprop ro.product.model").strip()
        set_meta(con, "device", model)
        set_meta(con, "last_index_at", str(now))
        return result
    finally:
        con.close()


def _known(con: sqlite3.Connection, paths) -> list[str]:
    paths = list(dict.fromkeys(paths))
    have = {r[0] for r in con.execute("SELECT path FROM files")}
    return [p for p in paths if p in have]


def import_review(con: sqlite3.Connection, review_db: str) -> int:
    """Tag `review` on files the review cache flagged. Reads only path and the flagged bit."""
    rc = sqlite3.connect(f"file:{Path(review_db).as_posix()}?mode=ro", uri=True)
    try:
        paths = [r[0] for r in rc.execute("SELECT phone_path FROM images WHERE flagged = 1")]
    finally:
        rc.close()
    paths = _known(con, paths)
    set_tags(con, [(p, "review", "review") for p in paths], replace_source="review")
    return len(paths)


def import_near_dups(con: sqlite3.Connection, csv_path: str) -> int:
    """CSV group_id,phone_path,...: tag `near-dup` on every file of a group except the first listed."""
    seen_groups, dups = set(), []
    with open(csv_path, encoding="utf-8-sig", newline="") as fh:
        for row in csv.DictReader(fh):
            g, p = row.get("group_id"), row.get("phone_path")
            if not p:
                continue
            if g in seen_groups:
                dups.append(p)
            else:
                seen_groups.add(g)
    dups = _known(con, dups)
    set_tags(con, [(p, "near-dup", "neardup") for p in dups], replace_source="neardup")
    return len(dups)


def import_blur(con: sqlite3.Connection, csv_path: str) -> int:
    with open(csv_path, encoding="utf-8-sig", newline="") as fh:
        paths = [r["phone_path"] for r in csv.DictReader(fh) if r.get("phone_path")]
    paths = _known(con, paths)
    set_tags(con, [(p, "blurry", "blur") for p in paths], replace_source="blur")
    return len(paths)

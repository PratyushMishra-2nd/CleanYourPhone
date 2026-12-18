"""ID-document guard: before deleting, read only the images in the delete list and take out any ID documents.

Reads exactly the images about to be deleted (never the whole library), reuses earlier results from the
index (each unchanged image is read at most once), and never prints or stores what an image says, only
which paths were kept back.
"""
from __future__ import annotations

from typing import Callable, List, Sequence, Tuple

IMAGE_EXT = (".jpg", ".jpeg", ".png", ".webp", ".heic", ".heif", ".bmp", ".gif")


NARROW_HINT = 1000   # more new images than this -> suggest a narrower query


def _minutes(secs: float) -> str:
    return "under a minute" if secs < 60 else f"{round(secs / 60)} min"


class GuardUnavailable(RuntimeError):
    pass


def is_image(path: str) -> bool:
    return path.lower().endswith(IMAGE_EXT)


def _indexed(db: str, paths: Sequence[str]) -> set:
    from .indexdb import connect
    con = connect(db)
    try:
        want = set(paths)
        return {p for (p,) in con.execute("SELECT path FROM files WHERE kind = 'image'") if p in want}
    finally:
        con.close()


def check_content(adb, db: str, paths: Sequence[str], out: Callable[[str], None] = print) -> dict:
    """Read (if not already read) exactly these images. Refreshes the index first if any are unknown to it."""
    imgs = [p for p in paths if is_image(p)]
    if not imgs:
        return {"candidates": 0}
    try:
        from .tags.docs import tag_documents
    except ImportError as e:
        raise GuardUnavailable(f"content check needs the review extra: pip install .[review] ({e})")
    if len(_indexed(db, imgs)) < len(set(imgs)):
        from .index import build_index
        out("refreshing the phone index first...")
        build_index(adb, db)
    from .tags.docs import pending
    todo, rate = pending(db, imgs)
    if todo:
        est = f", about {_minutes(todo / rate)}" if rate else ""
        out(f"{todo} of {len(set(imgs))} images not read before{est}")
        if todo > NARROW_HINT:
            out("tip: narrow the query (--app, --in, --before) to read fewer images")
    res = tag_documents(adb, db, paths=imgs)
    out(f"content check: {res.get('candidates', 0)} images, {res.get('skipped_unchanged', 0)} already known, "
        f"{res.get('scanned', 0)} read now" + (" (stream ended early: re-run)" if res.get("truncated") else "")
        + (f", {res['failed']} could not be read" if res.get("failed") else ""))
    if res.get("truncated"):
        raise GuardUnavailable("the phone stopped sending images mid-check; reconnect and run again")
    if res.get("failed"):
        raise GuardUnavailable(f"{res['failed']} image(s) could not be read (OCR failed); run again")
    return res


def guard(adb, db: str, paths: Sequence[str], out: Callable[[str], None] = print) -> Tuple[List[str], List[str]]:
    """-> (paths still to delete, ID documents taken out). Raises GuardUnavailable if it cannot check."""
    imgs = [p for p in paths if is_image(p)]
    if not imgs:
        return list(paths), []
    check_content(adb, db, imgs, out)
    from .tags.docs import id_documents
    ids = id_documents(db, imgs)
    kept = [p for p in paths if p not in ids]
    removed = [p for p in paths if p in ids]
    if removed:
        out(f"ID guard: kept {len(removed)} ID document(s) out of the delete list:")
        for p in removed:
            out(f"  kept {p}")
    else:
        out("ID guard: no ID documents in the list")
    return kept, removed

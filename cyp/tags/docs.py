"""Tag document scans and ID photos in the phone index, fully on this computer.

Flow: pick image rows from the index `files` table -> skip those unchanged since the last run
(`ocr_seen` table) -> stream only the todo images from the phone as a tar into memory (no image is
written to disk) -> downscale -> RapidOCR -> rule table -> tags with source "ocr".

Privacy: recognized text lives in memory for the current image only. It is never stored, printed,
logged or returned. The DB receives tag names, plus path/size/mtime in `ocr_seen`.

Rule table (matching is case-insensitive; for keywords all whitespace and punctuation is removed
from the text first, so "GOVERN MENT OF  INDIA" and line breaks do not matter)

  tag          needs
  -----------  ---------------------------------------------------------------------------
  id-aadhaar   12 digits in 4-4-4 groups AND (aadhaar/aadhar/आधार/uidai/unique identification authority
               OR "government of india" together with a card field: dob, date/year of birth, male, female)
               ("government of india" + a number alone also matches official memos and letters)
               AND a 12-digit number in 4-4-4 groups (space or dash between groups optional)
  id-pan       "income tax department" or "permanent account number"
               AND a PAN pattern: 5 letters, 4 digits, 1 letter
  id-passport  "passport" AND ("republic of india" OR an MRZ), OR (any country) an MRZ alone.
               MRZ = a line starting P<IND, or two consecutive lines of 42-46 chars from
               [A-Z0-9<] (spaces removed) that each contain at least 3 '<'.
  id-license   ("driving licence" OR "driving license" OR "union of india") AND "transport"
  id-voter     "election commission of india"
  document     >= 25 recognized words, OR >= 8 text boxes covering >= 25% of the image area.
               Always also set on images that got any id-* tag, so
               "documents except IDs" is `--tag document --not-tag 'id-*'`.
"""
from __future__ import annotations

import re
import sqlite3
import tarfile

from .. import indexdb
from ..review import stream as _stream

DEFAULT_FOLDERS = [
    "/sdcard/DCIM/", "/sdcard/Pictures/", "/sdcard/Download/", "/sdcard/Documents/",
    "/sdcard/Android/media/com.whatsapp/WhatsApp/Media/WhatsApp Images/",
    "/sdcard/Android/media/com.whatsapp/WhatsApp/Media/WhatsApp Documents/",
    "/sdcard/Android/media/com.whatsapp.w4b/WhatsApp Business/Media/WhatsApp Business Images/",
    "/sdcard/Android/media/com.whatsapp.w4b/WhatsApp Business/Media/WhatsApp Business Documents/",
    "/sdcard/Telegram/Telegram Images/", "/sdcard/Telegram/Telegram Documents/",
    "/sdcard/Pictures/Telegram/", "/sdcard/Download/Telegram/",
]

MIN_WORDS = 25
MIN_BOXES_FOR_COVERAGE = 8
MIN_COVERAGE = 0.25

_SEEN_SCHEMA = "CREATE TABLE IF NOT EXISTS ocr_seen (path TEXT PRIMARY KEY, size INTEGER NOT NULL, mtime INTEGER NOT NULL)"

_AADHAAR_WORDS = ("aadhaar", "aadhar", "आधार", "uniqueidentificationauthority", "uidai")
_AADHAAR_FRONT = ("dob", "d0b", "dateofbirth", "yearofbirth", "male", "female", "जन्मतिथि")
_AADHAAR_NUM = re.compile(r"(?<!\d)\d{4}[\s-]?\d{4}[\s-]?\d{4}(?!\d)")
_PAN_NUM = re.compile(r"(?<![A-Z0-9])[A-Z]{5}[0-9]{4}[A-Z](?![A-Z0-9])")
_MRZ_CHARS = re.compile(r"^[A-Z0-9<]{42,46}$")


class NoIndexError(RuntimeError):
    pass


def _squash(s: str) -> str:
    """lowercase, keep only letters/digits (any script, incl. Devanagari marks)."""
    return "".join(ch for ch in s.lower() if ch.isalnum() or "\u0900" <= ch <= "\u097f")


def _has_mrz(lines: list[str]) -> tuple[bool, bool]:
    """(any MRZ, India P<IND MRZ)."""
    cleaned = [re.sub(r"\s+", "", ln).upper() for ln in lines]
    ind = any(c.startswith("P<IND") for c in cleaned)
    ok = [bool(_MRZ_CHARS.match(c)) and c.count("<") >= 3 for c in cleaned]
    pair = any(a and b for a, b in zip(ok, ok[1:]))
    return (ind or pair), ind


def classify(lines: list[str], coverage: float = 0.0) -> set[str]:
    """Rule table above. `lines` = recognized text lines (one per OCR box); `coverage` = share of
    the image area covered by text boxes. Returns a set of tags; never keeps the text."""
    squashed = _squash(" ".join(lines))
    joined = " ".join(lines)
    upper = joined.upper()
    tags: set[str] = set()
    aadhaar_words = any(w in squashed for w in _AADHAAR_WORDS) or (
        "governmentofindia" in squashed and any(f in squashed for f in _AADHAAR_FRONT))
    if aadhaar_words and _AADHAAR_NUM.search(joined):
        tags.add("id-aadhaar")
    if ("incometaxdepartment" in squashed or "permanentaccountnumber" in squashed) and (
            _PAN_NUM.search(upper) or any(_PAN_NUM.search(ln.upper()) for ln in lines)):
        tags.add("id-pan")
    mrz, _ = _has_mrz(lines)
    if mrz or ("passport" in squashed and "republicofindia" in squashed):
        tags.add("id-passport")
    if ("drivinglicence" in squashed or "drivinglicense" in squashed or "unionofindia" in squashed) \
            and "transport" in squashed:
        tags.add("id-license")
    if "electioncommissionofindia" in squashed:
        tags.add("id-voter")
    words = sum(len(ln.split()) for ln in lines)
    if tags or words >= MIN_WORDS or (len(lines) >= MIN_BOXES_FOR_COVERAGE and coverage >= MIN_COVERAGE):
        tags.add("document")
    return tags


def _make_ocr():
    """RapidOCR on the NVIDIA GPU when onnxruntime-gpu is installed, else on the CPU."""
    import onnxruntime as ort
    from rapidocr_onnxruntime import RapidOCR
    if "CUDAExecutionProvider" not in ort.get_available_providers():
        return RapidOCR()
    try:
        ort.preload_dlls()   # CUDA/cuDNN from the nvidia-* pip wheels, if that's how they came
    except Exception:
        pass
    engine = RapidOCR()
    # RapidOCR 1.2 puts only some sessions on CUDA, and with EXHAUSTIVE cuDNN search, which re-benchmarks
    # every new input shape (every image here has its own size). Set all three ourselves, HEURISTIC search.
    cuda = ("CUDAExecutionProvider", {"device_id": 0, "cudnn_conv_algo_search": "HEURISTIC"})
    for owner in (getattr(engine, "text_detector", None) and engine.text_detector.infer,
                  getattr(engine, "text_recognizer", None) and engine.text_recognizer.session,
                  getattr(engine, "text_cls", None) and engine.text_cls.infer):
        sess = getattr(owner, "session", None)
        if sess is not None:
            try:
                sess.set_providers([cuda[0], "CPUExecutionProvider"], [cuda[1], {}])
            except Exception:
                pass   # stays on CPU
    return engine


MIN_TEXT_BOXES = 3   # quick pass: fewer text regions than this -> not a document, skip reading
QUICK_SIDE = 640     # quick pass runs text *detection* only, on a small copy


def _has_text(engine, mat) -> bool:
    """Cheap pre-check: detection only (no recognition, no rotation step) on a small copy.
    Most photos, memes and stickers have little or no text and stop here, which is several times faster."""
    import cv2
    h, w = mat.shape[:2]
    scale = QUICK_SIDE / float(max(h, w))
    small = cv2.resize(mat, (int(w * scale), int(h * scale))) if scale < 1 else mat
    try:
        boxes, _ = engine(small, use_det=True, use_cls=False, use_rec=False)
    except TypeError:  # older RapidOCR without these switches: fall back to the full read
        return True
    return boxes is not None and len(boxes) >= MIN_TEXT_BOXES


def _ocr_lines(engine, mat) -> tuple[list[str], float]:
    """-> (text lines, share of image area covered by boxes). Text stays in the caller's memory."""
    if not _has_text(engine, mat):
        return [], 0.0
    try:
        result, _ = engine(mat, use_cls=False)
    except TypeError:
        result, _ = engine(mat)
    if not result:
        return [], 0.0
    h, w = mat.shape[:2]
    area = 0.0
    lines = []
    for box, text, _score in result:
        lines.append(str(text))
        xs = [p[0] for p in box]
        ys = [p[1] for p in box]
        area += (max(xs) - min(xs)) * (max(ys) - min(ys))
    return lines, min(1.0, area / float(max(1, w * h)))


def _candidates(con: sqlite3.Connection, folders: list[str], only: set | None = None) -> dict[str, tuple[int, int]]:
    if con.execute("SELECT 1 FROM files LIMIT 1").fetchone() is None:
        raise NoIndexError("The phone index is empty. Run `cyp index` first, then `cyp tag-docs`.")
    out = {}
    for path, size, mtime in con.execute("SELECT path, size, mtime FROM files WHERE kind = 'image'"):
        if "\n" in path:
            continue
        if only is not None:
            if path not in only:  # targeted check: exactly these files, wherever they are
                continue
        elif not any(path.startswith(f) for f in folders):
            continue
        out[path] = (int(size), int(mtime))
    return out


def tag_documents(adb, index_db: str, *, folders: list[str] | None = None, paths=None, max_side: int = 1280) -> dict:
    """Tag images as ID documents / documents. `paths` limits the check to exactly those files (targeted
    check: read only what a query or a delete list is about); otherwise every image in `folders`.
    Each image is read at most once while unchanged (ocr_seen cache)."""
    counts = {"candidates": 0, "scanned": 0, "skipped_unchanged": 0, "tagged_id": 0,
              "tagged_document": 0, "unreadable": 0, "truncated": False}
    con = indexdb.connect(index_db)
    try:
        con.execute(_SEEN_SCHEMA)
        con.commit()
        only = {p for p in paths} if paths is not None else None
        cands = _candidates(con, list(folders) if folders else DEFAULT_FOLDERS, only)
        counts["candidates"] = len(cands)
        seen = {p: (s, m) for p, s, m in con.execute("SELECT path, size, mtime FROM ocr_seen")}
        todo = [p for p in sorted(cands) if seen.get(p) != cands[p]]
        counts["skipped_unchanged"] = len(cands) - len(todo)
        if todo:
            try:
                _scan(adb, con, todo, cands, counts, max_side)
            finally:
                adb.shell(f"rm -f {_stream.PHONE_TODO}")
    finally:
        con.close()
    return counts


BATCH = 150  # images per tar stream: a dropped connection costs at most one batch


def _scan(adb, con, todo, cands, counts, max_side) -> None:
    from ..review import detect as detect_mod
    engine = _make_ocr()
    for i in range(0, len(todo), BATCH):
        batch = todo[i:i + BATCH]
        _scan_batch(adb, con, batch, cands, counts, max_side, engine, detect_mod)
        if counts["truncated"]:
            return  # stop; everything read so far is saved and is skipped next run


def _scan_batch(adb, con, todo, cands, counts, max_side, engine, detect_mod) -> None:
    _stream._push_todo(adb, todo)
    proc = adb.exec_out(f"tar -cf - -T {_stream.PHONE_TODO} 2>/dev/null")
    got = 0
    try:
        with tarfile.open(fileobj=proc.stdout, mode="r|") as tf:
            for m in tf:
                if not m.isfile():
                    continue
                path = "/" + m.name.lstrip("/")
                data = tf.extractfile(m).read()
                got += 1
                if path not in cands:
                    continue
                size, mtime = cands[path]
                try:
                    mat = detect_mod.decode(data)
                    if mat is None:
                        raise ValueError("undecodable")
                    mat = detect_mod.downscale(mat, max_side)
                except Exception:
                    counts["unreadable"] += 1
                    _record(con, path, size, mtime, set())  # do not retry a broken file forever
                    continue
                try:
                    lines, coverage = _ocr_lines(engine, mat)
                    tags = classify(lines, coverage)
                except Exception:
                    counts["unreadable"] += 1
                    continue
                finally:
                    lines = None  # drop recognized text
                _record(con, path, size, mtime, tags)
                counts["scanned"] += 1
                counts["tagged_id"] += any(t.startswith("id-") for t in tags)
                counts["tagged_document"] += "document" in tags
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
    if got < len(todo):
        counts["truncated"] = True


def _record(con, path, size, mtime, tags: set[str]) -> None:
    """Replace this path's ocr tags (other sources and other paths untouched), mark it seen."""
    con.execute("DELETE FROM tags WHERE path = ? AND source = 'ocr'", (path,))
    con.executemany("INSERT OR REPLACE INTO tags(path, tag, source) VALUES (?, ?, 'ocr')",
                    [(path, t) for t in sorted(tags)])
    con.execute("INSERT OR REPLACE INTO ocr_seen(path, size, mtime) VALUES (?,?,?)", (path, size, mtime))
    con.commit()


def id_documents(index_db: str, paths) -> set:
    """Which of `paths` are tagged as an ID document (any id-* tag). Read-only."""
    con = indexdb.connect(index_db)
    try:
        want = set(paths)
        return {p for (p,) in con.execute("SELECT DISTINCT path FROM tags WHERE tag LIKE 'id-%'") if p in want}
    finally:
        con.close()

import sys
import types

import pytest

from cyp import idguard, indexdb


def seed(db, rows, tags=()):
    con = indexdb.connect(db)
    con.executemany("INSERT INTO files VALUES (?,?,?,?,?,?,?)",
                    [(p, 100, 1, p.rsplit("/", 1)[0], "whatsapp", k, 1) for p, k in rows])
    indexdb.set_tags(con, tags)
    con.close()


@pytest.fixture
def fake_docs(monkeypatch):
    """Stand-in for cyp.tags.docs: records which paths were 'read' and tags configured IDs."""
    calls = {"paths": None}
    ids = set()
    mod = types.ModuleType("cyp.tags.docs")

    def tag_documents(adb, db, *, folders=None, paths=None, max_side=1280):
        calls["paths"] = sorted(paths)
        con = indexdb.connect(db)
        indexdb.set_tags(con, [(p, "id-aadhaar", "ocr") for p in paths if p in ids])
        con.close()
        return {"candidates": len(paths), "scanned": len(paths), "skipped_unchanged": 0, "truncated": False}

    def id_documents(db, paths):
        con = indexdb.connect(db)
        got = {p for (p,) in con.execute("SELECT path FROM tags WHERE tag LIKE 'id-%'")}
        con.close()
        return got & set(paths)

    mod.tag_documents, mod.id_documents = tag_documents, id_documents
    mod.pending = lambda db, paths: (len(set(paths)), None)
    monkeypatch.setitem(sys.modules, "cyp.tags.docs", mod)
    return calls, ids


def test_guard_removes_ids_and_reads_only_listed_images(tmp_path, fake_docs):
    calls, ids = fake_docs
    db = str(tmp_path / "i.db")
    a, b, v, other = "/sdcard/W/a.jpg", "/sdcard/W/b.jpg", "/sdcard/W/v.mp4", "/sdcard/W/not-listed.jpg"
    seed(db, [(a, "image"), (b, "image"), (v, "video"), (other, "image")])
    ids.add(b)
    keep, removed = idguard.guard(None, db, [a, b, v], out=lambda s: None)
    assert keep == [a, v] and removed == [b]
    assert calls["paths"] == [a, b]          # only the listed images, never videos or other files


def test_guard_skips_when_no_images(tmp_path, fake_docs):
    calls, _ = fake_docs
    keep, removed = idguard.guard(None, str(tmp_path / "i.db"), ["/sdcard/x.pdf"], out=lambda s: None)
    assert keep == ["/sdcard/x.pdf"] and removed == [] and calls["paths"] is None


def test_guard_unavailable_without_ocr(tmp_path, monkeypatch):
    monkeypatch.setitem(sys.modules, "cyp.tags.docs", None)   # import fails
    with pytest.raises(idguard.GuardUnavailable):
        idguard.guard(None, str(tmp_path / "i.db"), ["/sdcard/a.jpg"], out=lambda s: None)


def test_truncated_stream_refuses(tmp_path, monkeypatch):
    db = str(tmp_path / "i.db")
    seed(db, [("/sdcard/a.jpg", "image")])
    mod = types.ModuleType("cyp.tags.docs")
    mod.tag_documents = lambda *a, **k: {"candidates": 1, "scanned": 0, "skipped_unchanged": 0, "truncated": True}
    mod.pending = lambda db, paths: (1, None)
    monkeypatch.setitem(sys.modules, "cyp.tags.docs", mod)
    with pytest.raises(idguard.GuardUnavailable):
        idguard.guard(None, db, ["/sdcard/a.jpg"], out=lambda s: None)


def test_image_targets_ignores_content_tags(tmp_path):
    from cyp.find import image_targets
    db = str(tmp_path / "i.db")
    seed(db, [("/sdcard/W/a.jpg", "image"), ("/sdcard/W/v.mp4", "video")])
    assert image_targets(db, apps=["whatsapp"], tags=["document"], not_tags=["id-*"]) == ["/sdcard/W/a.jpg"]
    assert image_targets(db, kinds=["video"]) == []


def test_estimate_and_narrow_hint(tmp_path, fake_docs, monkeypatch):
    db = str(tmp_path / "i.db")
    paths = [f"/sdcard/W/{i}.jpg" for i in range(5)]
    seed(db, [(p, "image") for p in paths])
    sys.modules["cyp.tags.docs"].pending = lambda db, ps: (5, 0.05)   # 100 s
    monkeypatch.setattr(idguard, "NARROW_HINT", 3)
    lines = []
    idguard.check_content(None, db, paths, out=lines.append)
    assert any("5 of 5 images not read before, about 2 min" in ln for ln in lines)
    assert any("narrow the query" in ln for ln in lines)


def test_failed_ocr_refuses(tmp_path, monkeypatch):
    db = str(tmp_path / "i.db")
    seed(db, [("/sdcard/a.jpg", "image")])
    mod = types.ModuleType("cyp.tags.docs")
    mod.tag_documents = lambda *a, **k: {"candidates": 1, "scanned": 0, "skipped_unchanged": 0,
                                         "truncated": False, "failed": 1}
    mod.pending = lambda db, paths: (1, None)
    monkeypatch.setitem(sys.modules, "cyp.tags.docs", mod)
    with pytest.raises(idguard.GuardUnavailable, match="could not be read"):
        idguard.guard(None, db, ["/sdcard/a.jpg"], out=lambda s: None)

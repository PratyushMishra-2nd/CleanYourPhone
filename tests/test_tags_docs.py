import io
import sqlite3
import tarfile
import time

import pytest

from cyp import indexdb
from cyp.tags import docs
from cyp.tags.docs import classify

cv2 = pytest.importorskip("cv2")
np = pytest.importorskip("numpy")

MRZ1 = "P<INDDOE<<JANE<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<"
MRZ2 = "X0000000<0IND0001018F3001018<<<<<<<<<<<<<<00"


# ---------- rule unit tests (strings only, no OCR) ----------
def test_aadhaar():
    # card front: Government of India + a card field + the number
    assert {"id-aadhaar", "document"} <= classify(["GOVERNMENT OF INDIA", "DOB: 01/01/2000", "MALE", "1234 5678 9012"])
    assert "id-aadhaar" in classify(["Aadhaar", "1234-5678-9012"])
    assert "id-aadhaar" in classify(["Unique Identification Authority of India", "1234 5678 9012"])  # card back
    assert "id-aadhaar" in classify(["Gover nment of India", "Fe male", "1234 56789012"])  # noisy spacing
    # official memos and letters: Government of India + a number but no card field -> not an Aadhaar
    assert "id-aadhaar" not in classify(["GOVERNMENT OF INDIA", "Delivery Memo", "Ref 1234 5678 9012"])
    assert "id-aadhaar" not in classify(["GOVERNMENT OF INDIA", "notice"])
    assert "id-aadhaar" not in classify(["Aadhaar", "123 4567 890"])
    assert "id-aadhaar" not in classify(["order 1234 5678 9012"])


def test_pan():
    assert "id-pan" in classify(["INCOME TAX DEPARTMENT", "ABCDE1234F"])
    assert "id-pan" in classify(["Permanent Account Number", "abcde1234f"])
    assert "id-pan" not in classify(["INCOME TAX DEPARTMENT", "refund notice"])
    assert "id-pan" not in classify(["ABCDE1234F"])


def test_passport():
    assert "id-passport" in classify(["PASSPORT", "REPUBLIC OF INDIA"])
    assert "id-passport" in classify(["Passport", MRZ1, MRZ2])
    assert "id-passport" in classify([MRZ1])  # P<IND line alone
    assert "id-passport" in classify([MRZ1.replace("IND", "GBR"), MRZ2])  # other country, two MRZ lines
    assert "id-passport" not in classify(["PASSPORT office queue timings"])
    assert "id-passport" not in classify(["REPUBLIC OF INDIA"])


def test_license_voter():
    assert "id-license" in classify(["Driving Licence", "Transport Department"])
    assert "id-license" in classify(["UNION OF INDIA", "Ministry of Road Transport"])
    assert "id-license" not in classify(["Driving licence renewal"])
    assert "id-voter" in classify(["ELECTION COMMISSION OF INDIA", "Identity Card"])
    assert "id-voter" not in classify(["Election news"])


def test_document_only_for_text_heavy():
    letter = " ".join(f"word{i}" for i in range(40))
    assert classify([letter]) == {"document"}
    receipt = ["Total 420", "Tax 20"] * 14
    assert classify(receipt) == {"document"}
    assert classify(["Hello", "world"]) == set()
    assert classify([]) == set()
    assert classify(["a"] * 9, coverage=0.4) == {"document"}
    assert classify(["a"] * 3, coverage=0.9) == set()


# ---------- end-to-end with FakeAdb and drawn images ----------
def _img(lines, size=(640, 1000), scale=1.4):
    im = np.full((size[0], size[1], 3), 255, np.uint8)
    y = 70
    for ln in lines:
        cv2.putText(im, ln, (30, y), cv2.FONT_HERSHEY_SIMPLEX, scale, (0, 0, 0), 2, cv2.LINE_AA)
        y += int(scale * 55)
    ok, buf = cv2.imencode(".jpg", im)
    return buf.tobytes()


def _tar(files, mtime=1000):
    bio = io.BytesIO()
    with tarfile.open(fileobj=bio, mode="w") as tf:
        for name, data in files.items():
            ti = tarfile.TarInfo(name.lstrip("/"))
            ti.size = len(data)
            ti.mtime = mtime
            tf.addfile(ti, io.BytesIO(data))
    return bio.getvalue()


CARD = "/sdcard/DCIM/card.jpg"
PAGE = "/sdcard/Download/page.jpg"
BLANK = "/sdcard/Pictures/blank.jpg"
OUT = "/sdcard/Music/cover.jpg"
VID = "/sdcard/DCIM/clip.mp4"


@pytest.fixture(scope="module")
def images():
    pytest.importorskip("rapidocr_onnxruntime")
    words = "the quick brown fox jumps over the lazy dog again and again today".split()
    page = [" ".join(words[i:i + 4]) for i in range(0, 12, 4)] * 4
    return {
        CARD: _img(["GOVERNMENT OF INDIA", "Jane Doe", "DOB 01 01 2000", "1234 5678 9012"]),
        PAGE: _img(page, scale=0.9),
        BLANK: _img([]),
    }


@pytest.fixture
def db(tmp_path):
    path = str(tmp_path / "index.db")
    con = indexdb.connect(path)
    now = int(time.time())
    rows = [(CARD, 100, 1000, "/sdcard/DCIM", "camera", "image", now),
            (PAGE, 100, 1000, "/sdcard/Download", "downloads", "image", now),
            (BLANK, 100, 1000, "/sdcard/Pictures", "other", "image", now),
            (OUT, 100, 1000, "/sdcard/Music", "music", "image", now),
            (VID, 100, 1000, "/sdcard/DCIM", "camera", "video", now)]
    con.executemany("INSERT INTO files VALUES (?,?,?,?,?,?,?)", rows)
    con.commit()
    con.close()
    return path


def _tags(db):
    con = sqlite3.connect(db)
    try:
        return {(p, t, s) for p, t, s in con.execute("SELECT path, tag, source FROM tags")}
    finally:
        con.close()


def _setup(fake, images, subset=None):
    fake.on_exec_out(r"tar -cf - -T", _tar({k: v for k, v in images.items() if subset is None or k in subset}))


def test_end_to_end_and_incremental(fake, db, images):
    _setup(fake, images)
    t0 = time.time()
    c = docs.tag_documents(fake, db)
    per_image = (time.time() - t0) / 3
    print(f"ocr seconds/image (incl. model load): {per_image:.2f}")
    assert c["candidates"] == 3 and c["scanned"] == 3 and c["skipped_unchanged"] == 0
    assert c["tagged_id"] == 1 and c["tagged_document"] == 2 and not c["truncated"]
    tags = _tags(db)
    assert (CARD, "id-aadhaar", "ocr") in tags and (CARD, "document", "ocr") in tags
    assert (PAGE, "document", "ocr") in tags and not any(t[1].startswith("id-") for t in tags if t[0] == PAGE)
    assert not any(t[0] == BLANK for t in tags)
    assert not any(t[0] in (OUT, VID) for t in tags)
    # the todo list contained only candidates
    todo = next(v for k, v in fake.pushed.items() if k.endswith(".txt")).decode()
    assert OUT not in todo and VID not in todo and CARD in todo
    # no OCR text anywhere in the DB
    con = sqlite3.connect(db)
    blob = " ".join(str(v) for (tbl,) in con.execute("SELECT name FROM sqlite_master WHERE type='table'")
                    for row in con.execute(f"SELECT * FROM {tbl}") for v in row).lower()
    con.close()
    for secret in ("1234", "5678", "9012", "jane", "quick", "government"):
        assert secret not in blob

    # second run: nothing re-scanned, tags kept
    fake.calls.clear()
    c2 = docs.tag_documents(fake, db)
    assert c2["scanned"] == 0 and c2["skipped_unchanged"] == 3
    assert not any("tar -cf" in " ".join(a) for a in fake.calls)
    assert (CARD, "id-aadhaar", "ocr") in _tags(db)

    # one image changed on the phone: only it is rescanned and its old tags replaced
    con = sqlite3.connect(db)
    con.execute("UPDATE files SET mtime = 2000 WHERE path = ?", (CARD,))
    con.commit()
    con.close()
    fake.on_exec_out(r"tar -cf - -T", _tar({CARD: _img(["Just a cat", "photo"])}))
    c3 = docs.tag_documents(fake, db)
    assert c3["scanned"] == 1 and c3["skipped_unchanged"] == 2
    tags = _tags(db)
    assert not any(t[0] == CARD for t in tags)
    assert (PAGE, "document", "ocr") in tags


def test_other_sources_untouched(fake, db, images):
    con = sqlite3.connect(db)
    con.execute("INSERT INTO tags VALUES (?, 'screenshot', 'path')", (CARD,))
    con.commit()
    con.close()
    _setup(fake, images)
    docs.tag_documents(fake, db)
    assert (CARD, "screenshot", "path") in _tags(db)


def test_folders_filter(fake, db, images):
    _setup(fake, images)
    c = docs.tag_documents(fake, db, folders=["/sdcard/DCIM/"])
    assert c["candidates"] == 1


def test_empty_index_errors(fake, tmp_path):
    p = str(tmp_path / "e.db")
    indexdb.connect(p).close()
    with pytest.raises(docs.NoIndexError, match="cyp index"):
        docs.tag_documents(fake, p)


def test_cleanup_on_error(fake, db, monkeypatch):
    monkeypatch.setattr(docs, "_make_ocr", lambda: (_ for _ in ()).throw(RuntimeError("boom")))
    with pytest.raises(RuntimeError):
        docs.tag_documents(fake, db)
    assert any(c[-2:-1] == ["shell"] and "rm -f" in c[-1] for c in fake.calls)


def test_truncated_and_unreadable(fake, db, monkeypatch):
    monkeypatch.setattr(docs, "WAIT_FOR_PHONE_S", 0)   # fake phone never comes back
    class Eng:
        def __call__(self, mat):
            return None, None
    monkeypatch.setattr(docs, "_make_ocr", lambda: Eng())
    good = _img(["x"])
    data = _tar({CARD: good, PAGE: b"not an image"})
    fake.on_exec_out(r"tar -cf - -T", data[:len(data) - 1500])  # cut into the stream
    c = docs.tag_documents(fake, db)
    assert c["truncated"] is True
    assert c["scanned"] + c["unreadable"] >= 1
    assert any("rm -f" in x[-1] for x in fake.calls if x[-2:-1] == ["shell"])


def test_real_ocr_reads_line():
    pytest.importorskip("rapidocr_onnxruntime")
    engine = docs._make_ocr()
    im = np.full((560, 900, 3), 255, np.uint8)
    for i, t in enumerate(["HELLO WORLD", "SECOND LINE", "THIRD LINE", "FOURTH LINE"]):
        cv2.putText(im, t, (30, 100 + i * 120), cv2.FONT_HERSHEY_SIMPLEX, 2, (0, 0, 0), 3, cv2.LINE_AA)
    lines, cov = docs._ocr_lines(engine, im)
    assert "helloworld" in docs._squash(" ".join(lines))
    assert cov > 0
    # one short line is below the quick-pass threshold: skipped without reading
    one = np.full((200, 800, 3), 255, np.uint8)
    cv2.putText(one, "HELLO", (30, 120), cv2.FONT_HERSHEY_SIMPLEX, 2, (0, 0, 0), 3, cv2.LINE_AA)
    assert docs._ocr_lines(engine, one) == ([], 0.0)


def test_streams_in_batches_and_paths_limits_reading(fake, db, images, monkeypatch):
    _setup(fake, images)
    monkeypatch.setattr(docs, "BATCH", 2)
    first = sorted(images)[0]
    c = docs.tag_documents(fake, db, paths=[first])        # targeted: exactly one image
    assert c["candidates"] == 1
    fake.calls.clear()
    docs.tag_documents(fake, db)                           # the other 2 images, in batches of 2 -> 1 stream
    streams = [c for c in fake.calls if "tar -cf - -T" in c[-1]]
    assert len(streams) == 1
    monkeypatch.setattr(docs, "BATCH", 1)
    con = sqlite3.connect(db); con.execute("DELETE FROM ocr_seen"); con.commit(); con.close()
    fake.calls.clear()
    docs.tag_documents(fake, db)                           # 3 images, batches of 1 -> 3 streams
    assert len([c for c in fake.calls if "tar -cf - -T" in c[-1]]) == 3


def test_resumes_after_phone_drops(fake, db, images, monkeypatch):
    """Stream cut, phone gone for a moment, then back: the scan waits and finishes the rest."""
    monkeypatch.setattr(docs, "WAIT_FOR_PHONE_S", 5)
    monkeypatch.setattr(docs.time, "sleep", lambda s: None)
    full = _tar(images)
    streams = {"n": 0}
    orig = fake._popen

    def popen(args):
        if "tar -cf - -T" in args[-1]:
            streams["n"] += 1
            fake.exec_rules.clear()
            fake.on_exec_out(r"tar -cf - -T", full[:len(full) // 3] if streams["n"] == 1 else full)
        return orig(args)

    polls = {"n": 0}

    def devices(arg):
        polls["n"] += 1
        return "List of devices attached\n" + ("" if polls["n"] == 1 else "FAKE123\tdevice\n")

    monkeypatch.setattr(fake, "_popen", popen)
    fake.on_host(r"devices", devices)
    c = docs.tag_documents(fake, db)
    assert streams["n"] == 2 and not c["truncated"]
    assert c["scanned"] + c["unreadable"] == 3


def test_pending_counts_unread(fake, db, images):
    todo, rate = docs.pending(db, [CARD, PAGE, OUT, "/sdcard/not-indexed.jpg"])
    assert todo == 3 and rate is None
    _setup(fake, images)
    docs.tag_documents(fake, db, paths=[CARD])
    assert docs.pending(db, [CARD, PAGE])[0] == 1


def test_ocr_failure_is_not_counted_as_read(fake, db, images, monkeypatch):
    """An image whose OCR fails must not look checked: counted as failed, not marked seen."""
    _setup(fake, images)

    class Broken:
        def __call__(self, *a, **k):
            raise RuntimeError("CUDA failure 2: out of memory")
    monkeypatch.setattr(docs, "_make_ocr", lambda: Broken())
    c = docs.tag_documents(fake, db)
    assert c["failed"] == 3 and c["scanned"] == 0
    assert docs.pending(db, list(images))[0] == 3      # all still to read next run


def test_gpu_failure_falls_back_to_cpu(fake, db, images, monkeypatch):
    _setup(fake, images)
    real = docs._make_ocr()

    class Gpu:
        def __call__(self, *a, **k):
            raise RuntimeError("CUDA failure 2: out of memory")
    gpu = Gpu()
    monkeypatch.setattr(docs, "_make_ocr", lambda: gpu)
    monkeypatch.setattr(docs, "_on_gpu", lambda e: e is gpu)
    monkeypatch.setattr(docs, "_cpu_ocr", lambda: real)
    c = docs.tag_documents(fake, db)
    assert c["failed"] == 0 and c["scanned"] == 3 and c["tagged_id"] == 1


def test_gpu_failure_on_one_image_keeps_gpu_for_the_rest(fake, db, images, monkeypatch):
    _setup(fake, images)
    real = docs._make_ocr()
    used = {"gpu": 0, "cpu": 0}

    class Gpu:
        def __init__(self):
            self.n = 0

        def __call__(self, mat, **k):
            if not k.get("use_rec", True):    # quick pass on the first image fails, later ones work
                self.n += 1
                if self.n == 1:
                    raise RuntimeError("CUDA failure 2: out of memory")
            used["gpu"] += 1
            return real(mat, **k)

    class Cpu:
        def __call__(self, mat, **k):
            used["cpu"] += 1
            return real(mat, **k)
    gpu = Gpu()
    monkeypatch.setattr(docs, "_make_ocr", lambda: gpu)
    monkeypatch.setattr(docs, "_on_gpu", lambda e: e is gpu)
    monkeypatch.setattr(docs, "_cpu_ocr", lambda: Cpu())
    c = docs.tag_documents(fake, db)
    assert c["failed"] == 0 and c["scanned"] == 3 and c["cpu_fallback"] == 1
    assert used["gpu"] > used["cpu"] > 0


def test_same_bytes_read_once(fake, db, images, monkeypatch):
    """A byte-identical copy (e.g. the WhatsApp copy of a photo you sent) reuses the first result."""
    copy = "/sdcard/Pictures/card-copy.jpg"
    con = indexdb.connect(db)
    con.execute("INSERT INTO files VALUES (?,?,?,?,?,?,?)", (copy, 100, 1000, "/sdcard/Pictures", "other", "image", 1))
    con.commit(); con.close()
    data = dict(images); data[copy] = images[CARD]
    fake.on_exec_out(r"tar -cf - -T", _tar(data))
    real = docs._make_ocr()
    reads = {"n": 0}

    class Counting:
        def __call__(self, mat, **k):
            if k.get("use_rec", True):
                reads["n"] += 1
            return real(mat, **k)
    monkeypatch.setattr(docs, "BATCH", 10)
    monkeypatch.setattr(docs, "_make_ocr", lambda: Counting())
    c = docs.tag_documents(fake, db)
    assert c["same_copy"] == 1 and c["tagged_id"] == 2          # both copies tagged as an ID
    assert ("/sdcard/Pictures/card-copy.jpg", "id-aadhaar", "ocr") in _tags(db)
    # a later run with new rules must not reuse old results
    monkeypatch.setattr(docs, "RULES_VERSION", docs.RULES_VERSION + 1)
    assert docs._known_hashes(sqlite3.connect(db)) == {}


def test_tiny_images_skipped(fake, db, monkeypatch):
    tiny = cv2.imencode(".png", np.full((60, 120, 3), 255, np.uint8))[1].tobytes()
    fake.on_exec_out(r"tar -cf - -T", _tar({CARD: tiny}))
    monkeypatch.setattr(docs, "_make_ocr", lambda: (lambda *a, **k: (_ for _ in ()).throw(AssertionError("read"))))
    c = docs.tag_documents(fake, db, paths=[CARD])
    assert c["tiny"] == 1 and c["failed"] == 0
    assert docs.pending(db, [CARD])[0] == 0


def test_reduced_jpeg_decode_keeps_max_side():
    from cyp.review import detect
    big = cv2.imencode(".jpg", np.full((3000, 4000, 3), 200, np.uint8))[1].tobytes()
    mat, tiny = docs._decode(big, 1280, detect)
    assert not tiny and max(mat.shape[:2]) == 1280            # 4000/2 = 2000 decoded, then down to 1280
    small = cv2.imencode(".jpg", np.full((900, 1200, 3), 200, np.uint8))[1].tobytes()
    assert max(docs._decode(small, 1280, detect)[0].shape[:2]) == 1200

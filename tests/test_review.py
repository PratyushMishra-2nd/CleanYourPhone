import csv
import io
import tarfile

import pytest

cv2 = pytest.importorskip("cv2")
np = pytest.importorskip("numpy")

from cyp.review import blur, detect, neardup, run_review  # noqa: E402
from cyp.review import stream  # noqa: E402
from fakeadb import FakeAdb  # noqa: E402


def _scene(seed, size=(240, 320)):
    rng = np.random.default_rng(seed)
    small = rng.integers(0, 256, (6, 8, 3), dtype=np.uint8)
    return cv2.resize(small, (size[1], size[0]), interpolation=cv2.INTER_CUBIC)


def _jpg(img, q=90):
    ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, q])
    return buf.tobytes()


def _red():
    img = np.zeros((100, 100, 3), np.uint8)
    img[..., 2] = 255
    return img


def _noise(seed):
    return np.random.default_rng(seed).integers(0, 256, (200, 200, 3), dtype=np.uint8)


def _make_tar(files, truncate=None):
    bio = io.BytesIO()
    with tarfile.open(fileobj=bio, mode="w") as tf:
        for name, data, mtime in files:
            ti = tarfile.TarInfo(name.lstrip("/"))
            ti.size, ti.mtime = len(data), mtime
            tf.addfile(ti, io.BytesIO(data))
    b = bio.getvalue()
    return b[:truncate] if truncate else b


def _setup(files, truncate=None, fail_exec=False):
    fake = FakeAdb()
    stat = "".join(f"{len(d)}|{m}|{n}\n" for n, d, m in files)
    fake.on_shell(r"find /sdcard/", stat)
    fake.on_shell(r"rm -f", "")
    fake.on_exec_out(r"tar -cf - -T", _make_tar(files, truncate))
    return fake


@pytest.fixture(autouse=True)
def stub_detector(monkeypatch):
    monkeypatch.setattr(detect, "load_detector", lambda: (lambda mat: float(mat[..., 2].mean()) > 200 and float(mat[..., 0].mean()) < 50))


FILES = [
    ("/sdcard/DCIM/a.jpg", _jpg(_noise(1)), 1000),
    ("/sdcard/DCIM/b.jpg", _jpg(_red()), 2000),
    ("/sdcard/Pictures/c.jpg", _jpg(_noise(2)), 3000),
]


def _rows(p):
    with open(p, newline="") as fh:
        return list(csv.reader(fh))


def test_end_to_end_and_columns(tmp_path):
    fake = _setup(FILES)
    out = tmp_path / "o.csv"
    c = run_review(fake, str(out), str(tmp_path / "c.db"))
    assert c["listed"] == 3 and c["scanned"] == 3 and c["flagged"] == 1 and c["cached"] == 0
    rows = _rows(out)
    assert rows[0] == ["phone_path", "bytes", "mtime"]
    assert rows[1] == ["/sdcard/DCIM/b.jpg", str(len(FILES[1][1])), "2000"]
    assert len(rows) == 2


def test_cache_skips_and_still_reports_flagged(tmp_path):
    db = str(tmp_path / "c.db")
    run_review(_setup(FILES), str(tmp_path / "o1.csv"), db)
    fake = _setup(FILES)
    c = run_review(fake, str(tmp_path / "o2.csv"), db)
    assert c["cached"] == 3 and c["scanned"] == 0 and c["flagged"] == 1
    assert not any("tar -cf" in " ".join(a) for a in fake.calls)  # nothing streamed
    assert _rows(tmp_path / "o2.csv")[1][0] == "/sdcard/DCIM/b.jpg"


def test_changed_file_rescanned(tmp_path):
    db = str(tmp_path / "c.db")
    run_review(_setup(FILES), str(tmp_path / "o1.csv"), db)
    changed = FILES[:2] + [("/sdcard/Pictures/c.jpg", _jpg(_red()), 9999)]
    fake = _setup(changed)
    fake.on_exec_out(r"tar -cf - -T", _make_tar(changed[2:]))  # phone tars only the todo list
    c = run_review(fake, str(tmp_path / "o2.csv"), db)
    assert c["scanned"] == 1 and c["cached"] == 2 and c["flagged"] == 2


def test_cache_stores_no_labels(tmp_path):
    import sqlite3
    db = str(tmp_path / "c.db")
    run_review(_setup(FILES), str(tmp_path / "o.csv"), db)
    cols = [r[1] for r in sqlite3.connect(db).execute("PRAGMA table_info(images)")]
    assert cols == ["phone_path", "bytes", "mtime", "flagged", "dhash", "blur", "scanned_at"]


def test_truncated_tar_saves_partial(tmp_path):
    full = _make_tar(FILES)
    cut = len(_make_tar(FILES[:1])) - 1024 + 300  # inside second member
    fake = _setup(FILES, truncate=cut)
    c = run_review(fake, str(tmp_path / "o.csv"), str(tmp_path / "c.db"))
    assert c["truncated"] is True
    assert c["scanned"] < 3 and len(full) > cut
    assert _rows(tmp_path / "o.csv")[0] == ["phone_path", "bytes", "mtime"]


def test_unreadable_counted(tmp_path):
    files = FILES + [("/sdcard/DCIM/bad.jpg", b"not an image", 5)]
    c = run_review(_setup(files), str(tmp_path / "o.csv"), str(tmp_path / "c.db"))
    assert c["unreadable"] == 1 and c["scanned"] == 3


def test_phone_cleanup_on_error(tmp_path, monkeypatch):
    fake = _setup(FILES)

    def boom():
        raise RuntimeError("no model")
    monkeypatch.setattr(detect, "load_detector", boom)
    with pytest.raises(RuntimeError):
        run_review(fake, str(tmp_path / "o.csv"), str(tmp_path / "c.db"))
    rm = [a for a in fake.calls if a[-2:-1] == ["shell"] and a[-1].startswith("rm -f")]
    assert rm and stream.PHONE_LIST in rm[-1][-1] and stream.PHONE_TODO in rm[-1][-1]


def test_near_dups_and_blur_csv(tmp_path):
    base = _scene(7)
    small = cv2.resize(base, (160, 120), interpolation=cv2.INTER_AREA)
    files = [
        ("/sdcard/WhatsApp/Media/copy.jpg", _jpg(small, 40), 1),
        ("/sdcard/DCIM/orig.jpg", _jpg(base, 95), 2),
        ("/sdcard/DCIM/other.jpg", _jpg(_scene(99), 95), 3),
    ]
    c = run_review(_setup(files), str(tmp_path / "o.csv"), str(tmp_path / "c.db"),
                   near_dups_csv=str(tmp_path / "nd.csv"), blur_csv=str(tmp_path / "bl.csv"))
    assert c["near_dup_groups"] == 1
    rows = _rows(tmp_path / "nd.csv")
    assert rows[0] == ["group_id", "phone_path", "bytes", "mtime"]
    assert [r[1] for r in rows[1:]] == ["/sdcard/DCIM/orig.jpg", "/sdcard/WhatsApp/Media/copy.jpg"]
    assert _rows(tmp_path / "bl.csv")[0] == ["phone_path", "bytes", "mtime"]


def test_dhash_groups_recompressed_not_different():
    g = lambda im: cv2.cvtColor(im, cv2.COLOR_BGR2GRAY)
    a = _scene(3)
    b = cv2.imdecode(np.frombuffer(_jpg(cv2.resize(a, (160, 120)), 30), np.uint8), 1)
    d = _scene(4)
    ha, hb, hd = (neardup.dhash(g(x)) for x in (a, b, d))
    assert neardup.hamming(ha, hb) <= 6
    assert neardup.hamming(ha, hd) > 6
    groups = neardup.group([("a", ha), ("b", hb), ("d", hd)])
    assert [sorted(x) for x in groups] == [["a", "b"]]


def test_blur_flags_blurred_not_sharp():
    sharp = cv2.cvtColor(_noise(5), cv2.COLOR_BGR2GRAY)
    soft = cv2.GaussianBlur(sharp, (0, 0), 6)
    assert blur.laplacian_var(sharp) > blur.BLUR_THRESHOLD > blur.laplacian_var(soft)


def test_downscale():
    big = np.zeros((2000, 1000, 3), np.uint8)
    assert max(detect.downscale(big, 640).shape[:2]) == 640
    assert detect.downscale(np.zeros((100, 50, 3), np.uint8), 640).shape[:2] == (100, 50)


def test_real_detector_smoke():
    det = detect.load_detector()
    flat = np.full((300, 300, 3), 128, np.uint8)
    assert det(flat) is False

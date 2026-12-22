import time
from datetime import datetime

import pytest

from cyp import find
from cyp.indexdb import connect, set_meta, set_tags

NOW = 1_800_000_000
DAY = 86400
M = 1048576

FILES = [
    # path, size, age in days, app, kind
    ("/sdcard/Android/media/com.whatsapp/WhatsApp/Media/WhatsApp Video/Sent/old.mp4", 50 * M, 300, "whatsapp", "video"),
    ("/sdcard/Android/media/com.whatsapp/WhatsApp/Media/WhatsApp Video/new.mp4", 20 * M, 5, "whatsapp", "video"),
    ("/sdcard/Android/media/com.whatsapp/WhatsApp/Media/WhatsApp Images/Sent/pic.jpg", 2 * M, 200, "whatsapp", "image"),
    ("/sdcard/DCIM/Camera/IMG_0001.JPG", 4 * M, 40, "camera", "image"),
    ("/sdcard/DCIM/Screenshots/Screenshot_1.png", M // 2, 3, "screenshots", "image"),
    ("/sdcard/Download/scan_a.jpg", M, 10, "downloads", "image"),
    ("/sdcard/Download/scan_b.jpg", M, 10, "downloads", "image"),
    ("/sdcard/Download/Reports/q.pdf", 3 * M, 100, "downloads", "document"),
    ("/sdcard/Downloads2/x.bin", 100, 1, "other", "other"),
    ("/sdcard/Android/media/com.whatsapp/WhatsApp/Databases/msgstore.db.crypt14", 9 * M, 1, "whatsapp", "other"),
]
TAGS = [
    ("/sdcard/Android/media/com.whatsapp/WhatsApp/Media/WhatsApp Video/Sent/old.mp4", "sent-copy"),
    ("/sdcard/Android/media/com.whatsapp/WhatsApp/Media/WhatsApp Images/Sent/pic.jpg", "sent-copy"),
    ("/sdcard/DCIM/Screenshots/Screenshot_1.png", "screenshot"),
    ("/sdcard/Download/scan_a.jpg", "document"),
    ("/sdcard/Download/scan_b.jpg", "document"),
    ("/sdcard/Download/scan_b.jpg", "id-passport"),
    ("/sdcard/Download/Reports/q.pdf", "document"),
]


@pytest.fixture
def db(tmp_path):
    p = tmp_path / "idx.db"
    con = connect(p)
    for path, size, age, app, kind in FILES:
        con.execute("INSERT INTO files VALUES (?,?,?,?,?,?,?)",
                    (path, size, NOW - age * DAY, path.rsplit("/", 1)[0], app, kind, NOW))
    set_tags(con, [(p_, t, "ocr") for p_, t in TAGS])
    set_meta(con, "last_index_at", str(NOW - 3600))
    con.close()
    return str(p)


def q(db, capsys, **kw):
    kw.setdefault("now", NOW)
    kw.setdefault("sort", "size")
    rc = find.run_find(db, **kw)
    return rc, capsys.readouterr().out


def listed(out):
    return [ln.split("  ", 2)[-1] for ln in out.splitlines() if " MB  " in ln]


def test_parsing():
    assert find.parse_size("10M") == 10 * M and find.parse_size("1G") == 1024 * M
    assert find.parse_size("1.5k") == 1536 and find.parse_size("500") == 500
    with pytest.raises(find.FindError):
        find.parse_size("big")
    assert find.parse_when("30d", NOW) == NOW - 30 * DAY
    assert find.parse_when("2w", NOW) == NOW - 14 * DAY
    assert find.parse_when("6m", NOW) == NOW - 180 * DAY
    assert find.parse_when("1y", NOW) == NOW - 365 * DAY
    assert find.parse_when("2026-03-01") == int(datetime(2026, 3, 1).timestamp())
    with pytest.raises(find.FindError):
        find.parse_when("last month")


def test_since_before(db, capsys):
    _, out = q(db, capsys, since="30d")
    assert "total: 6 files" in out
    _, out = q(db, capsys, before="6m")
    assert "total: 2 files" in out and "old.mp4" in out


def test_since_before_range_exact(db, capsys):
    _, out = q(db, capsys, since="1y", before="90d")
    assert sorted(p.rsplit("/", 1)[-1] for p in listed(out)) == ["old.mp4", "pic.jpg", "q.pdf"]


def test_app_kind_in_name_size(db, capsys):
    _, out = q(db, capsys, apps=["whatsapp"], kinds=["video"])
    assert "total: 2 files" in out
    _, out = q(db, capsys, apps=["camera", "screenshots"])
    assert "total: 2 files" in out
    _, out = q(db, capsys, prefixes=["/sdcard/Download"])  # not Downloads2
    assert "total: 3 files" in out
    _, out = q(db, capsys, prefixes=["/sdcard/Download/"])
    assert "total: 3 files" in out
    _, out = q(db, capsys, name="img_*.jpg")
    assert "total: 1 files" in out and "IMG_0001.JPG" in out
    _, out = q(db, capsys, name="SCAN_?.jpg")
    assert "total: 2 files" in out
    _, out = q(db, capsys, min_size="10M")
    assert "total: 2 files" in out
    _, out = q(db, capsys, max_size="1M", min_size="1M")
    assert "total: 2 files" in out


def test_not_in_leaves_out_a_folder_and_what_is_inside(db, capsys):
    wa = "/sdcard/Android/media/com.whatsapp/WhatsApp/Media/WhatsApp Images"
    _, out = q(db, capsys, apps=["whatsapp"], kinds=["image"], not_prefixes=[wa + "/Sent"])
    assert "total: 0 files" in out                       # the only WhatsApp image lives under Sent/
    _, out = q(db, capsys, prefixes=["/sdcard/Download"], not_prefixes=["/sdcard/Download/Reports"])
    assert "total: 2 files" in out and "q.pdf" not in out
    _, out = q(db, capsys, prefixes=["/sdcard/Download"], not_prefixes=["/sdcard/Download/Rep"])
    assert "total: 3 files" in out                       # a partial folder name is not a prefix match
    _, out = q(db, capsys, not_prefixes=["/sdcard/Download/", "/sdcard/DCIM"])
    assert "total: 5 files" in out and "Downloads2/x.bin" in out   # sibling folder is not excluded


def test_tags_and_wildcards(db, capsys):
    _, out = q(db, capsys, tags=["document"])
    assert "total: 3 files" in out
    _, out = q(db, capsys, tags=["document"], not_tags=["id-*"])
    assert "total: 2 files" in out and "scan_b" not in out
    _, out = q(db, capsys, tags=["ID-*"])
    assert "total: 1 files" in out and "scan_b" in out
    _, out = q(db, capsys, tags=["document", "id-passport"])
    assert "total: 1 files" in out
    _, out = q(db, capsys, not_tags=["sent-copy", "document", "screenshot"])
    assert "total: 4 files" in out


def test_combined_whatsapp_sent_old_video(db, capsys):
    _, out = q(db, capsys, apps=["whatsapp"], kinds=["video"], tags=["sent-copy"], before="6m")
    assert "total: 1 files, 50.0 MB" in out


def test_group_by(db, capsys):
    _, out = q(db, capsys, group_by="app")
    lines = out.splitlines()
    assert lines[0].split() == ["files", "MB", "app"]
    assert lines[1].split() == ["4", "81.0", "whatsapp"]
    assert [l.split()[-1] for l in lines[1:-1]] == ["whatsapp", "downloads", "camera", "screenshots", "other"]
    _, out = q(db, capsys, group_by="kind", apps=["downloads"])
    assert out.splitlines()[1].split()[-1] == "document"
    _, out = q(db, capsys, group_by="folder", apps=["downloads"])
    assert "/sdcard/Download/Reports" in out
    _, out = q(db, capsys, group_by="month")
    assert "-" in out.splitlines()[1].split()[-1]
    _, out = q(db, capsys, group_by="tag", apps=["downloads", "screenshots"])
    keys = [l.split()[-1] for l in out.splitlines()[1:-1]]
    assert set(keys) == {"document", "id-passport", "screenshot"}


def test_top_and_sort(db, capsys):
    _, out = q(db, capsys, top=2)
    assert [p.rsplit("/", 1)[-1] for p in listed(out)] == ["old.mp4", "new.mp4"]
    assert "showing 2 of 10" in out
    _, out = q(db, capsys, top=2, sort="date")
    assert listed(out)[0].endswith(("x.bin", "msgstore.db.crypt14"))


def test_out_excludes_refused_paths(db, capsys, tmp_path):
    con = connect(db)
    con.execute("INSERT INTO files VALUES (?,?,?,?,?,?,?)",
                ("/sdcard/Android/data/com.x/f.bin", 1, NOW, "/sdcard/Android/data/com.x", "other", "other", NOW))
    con.commit(); con.close()
    out_file = tmp_path / "sub" / "list.txt"
    rc, out = q(db, capsys, apps=["whatsapp", "other"], out=str(out_file))
    assert rc == 0
    paths = out_file.read_text(encoding="utf-8").splitlines()
    assert not any("msgstore.db.crypt14" in p or "Android/data" in p for p in paths)
    assert len(paths) == 4 and all(p.startswith("/sdcard/") for p in paths)
    assert "excluded 2 refused" in out and "total: 6 files" in out


def test_stale_warning_and_no_index(db, tmp_path, capsys):
    con = connect(db)
    set_meta(con, "last_index_at", str(NOW - 30 * 3600)); con.close()
    _, out = q(db, capsys)
    assert "warning: index is 30h old" in out and "cyp index" in out
    _, out = q(db, capsys, stale_ok=True)
    assert "warning" not in out
    con = connect(db)
    set_meta(con, "last_index_at", str(NOW - 60)); con.close()
    _, out = q(db, capsys)
    assert "warning" not in out
    rc, out = q(str(tmp_path / "missing.db"), capsys)
    assert rc == 1 and "cyp index" in out
    assert not (tmp_path / "missing.db").exists()


def test_bad_group_by(db):
    with pytest.raises(find.FindError):
        find.run_find(db, group_by="size", now=NOW)

import csv
import sqlite3
import time

import pytest

from cyp import index
from cyp.adb import AdbError
from cyp.indexdb import connect, get_meta


def listing(*entries):
    return "".join(f"{s}|{m}|{p}\n" for p, s, m in entries)


def run(fake, entries, db, **kw):
    fake.on_shell(r"^find /sdcard/ ", listing(*entries))
    fake.on_shell(r"getprop ro\.product\.model", "Pixel Test\n")
    return index.build_index(fake, str(db), **kw)


def rows(db, sql="SELECT path, app, kind FROM files ORDER BY path"):
    con = sqlite3.connect(str(db))
    try:
        return con.execute(sql).fetchall()
    finally:
        con.close()


@pytest.mark.parametrize("path,app,kind", [
    ("/sdcard/Android/media/com.whatsapp/WhatsApp/Media/WhatsApp Images/a.jpg", "whatsapp", "image"),
    ("/sdcard/WhatsApp/Media/WhatsApp Video/Sent/v.mp4", "whatsapp", "video"),
    ("/sdcard/Android/media/com.whatsapp.w4b/WhatsApp Business/Media/x.opus", "whatsapp-business", "audio"),
    ("/sdcard/Telegram/Telegram Documents/a.PDF", "telegram", "document"),
    ("/sdcard/Download/Telegram/z.zip", "telegram", "archive"),
    ("/sdcard/DCIM/Camera/IMG_1.HEIC", "camera", "image"),
    ("/sdcard/DCIM/Screenshots/s.png", "screenshots", "image"),
    ("/sdcard/Pictures/Screenshots/s.png", "screenshots", "image"),
    ("/sdcard/Download/app.apk", "downloads", "apk"),
    ("/sdcard/Documents/n.txt", "documents", "document"),
    ("/sdcard/Pictures/Instagram/i.jpg", "instagram", "image"),
    ("/sdcard/Snapchat/s.mp4", "snapchat", "video"),
    ("/sdcard/Music/a.mp3", "music", "audio"),
    ("/sdcard/Recordings/r.m4a", "music", "audio"),
    ("/sdcard/Movies/m.mkv", "movies", "video"),
    ("/sdcard/Random/noext", "other", "other"),
])
def test_app_and_kind_rules(path, app, kind):
    assert index.app_of(path) == app
    assert index.kind_of(path) == kind


def test_build_tags_and_exclusions(fake, tmp_path):
    db = tmp_path / "i.db"
    entries = [
        ("/sdcard/DCIM/Screenshots/s.png", 10, 100),
        ("/sdcard/WhatsApp/Media/WhatsApp Video/Sent/v.mp4", 20, 200),
        ("/sdcard/WhatsApp/Media/WhatsApp Video/v2.mp4", 30, 300),
        ("/sdcard/Android/data/com.x/f.bin", 5, 1),
        ("/sdcard/Android/obb/com.x/f.obb", 5, 1),
        ("/sdcard/.thumbnails/t.jpg", 5, 1),
        ("/sdcard/DCIM/.trashed/x.jpg", 5, 1),
        ("/sdcard/Android/media/com.whatsapp/WhatsApp/.Statuses/s.mp4", 5, 1),
        ("/sdcard/Android/media/com.whatsapp/WhatsApp/Media/a.jpg", 7, 5),
    ]
    r = run(fake, entries, db)
    assert r["files"] == 4
    paths = [x[0] for x in rows(db)]
    assert not any("/Android/data" in p or "/." in p or "/Android/obb" in p for p in paths)
    tags = set(rows(db, "SELECT path, tag, source FROM tags"))
    assert ("/sdcard/DCIM/Screenshots/s.png", "screenshot", "path") in tags
    assert ("/sdcard/WhatsApp/Media/WhatsApp Video/Sent/v.mp4", "sent-copy", "path") in tags
    assert len(tags) == 2
    con = connect(db)
    assert get_meta(con, "device") == "Pixel Test"
    assert abs(int(get_meta(con, "last_index_at")) - time.time()) < 10
    # the phone-side command also filters hidden and private folders
    cmd = [c[-1] for c in fake.calls if "find /sdcard/" in c[-1]][0]
    assert "-not -path '*/.*'" in cmd and "xargs -0 stat" in cmd and "-exec" not in cmd


def test_rerun_removes_stale_rows_and_tags(fake, tmp_path):
    db = tmp_path / "i.db"
    run(fake, [("/sdcard/DCIM/Screenshots/a.png", 1, 1), ("/sdcard/DCIM/Screenshots/b.png", 1, 1)], db)
    r = run(fake, [("/sdcard/DCIM/Screenshots/a.png", 2, 2)], db)
    assert r["removed"] == 1
    assert rows(db, "SELECT path, size FROM files") == [("/sdcard/DCIM/Screenshots/a.png", 2)]
    assert [x[0] for x in rows(db, "SELECT path FROM tags")] == ["/sdcard/DCIM/Screenshots/a.png"]


def test_empty_listing_leaves_index_unchanged(fake, tmp_path):
    db = tmp_path / "i.db"
    run(fake, [("/sdcard/a.txt", 1, 1)], db)
    with pytest.raises(AdbError):
        run(fake, [], db)
    assert len(rows(db)) == 1


def test_awkward_filenames(fake, tmp_path):
    db = tmp_path / "i.db"
    names = ["/sdcard/Download/my file.pdf", "/sdcard/Download/it's \"q\".pdf", "/sdcard/Download/a|b|c.pdf",
             "/sdcard/Download/रिपोर्ट é 📷.jpg"]
    run(fake, [(n, 11, 22) for n in names], db)
    assert sorted(x[0] for x in rows(db)) == sorted(names)


def test_import_review_neardup_blur(fake, tmp_path):
    db = tmp_path / "i.db"
    a, b, c, d = (f"/sdcard/Pictures/{x}.jpg" for x in "abcd")
    rc = tmp_path / "rc.db"
    con = sqlite3.connect(str(rc))
    con.execute("CREATE TABLE images (phone_path TEXT PRIMARY KEY, bytes INTEGER, mtime INTEGER, flagged INTEGER, "
                "dhash INTEGER, blur REAL, scanned_at INTEGER)")
    con.executemany("INSERT INTO images VALUES (?,?,?,?,?,?,?)",
                    [(a, 1, 1, 1, 5, 1.0, 1), (b, 1, 1, 0, 5, 1.0, 1), ("/sdcard/gone.jpg", 1, 1, 1, 5, 1.0, 1)])
    con.commit(); con.close()
    nd, bl = tmp_path / "nd.csv", tmp_path / "bl.csv"
    with open(nd, "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["group_id", "phone_path", "bytes", "mtime"])
        w.writerows([[1, a, 1, 1], [1, b, 1, 1], [1, c, 1, 1], [2, d, 1, 1]])
    with open(bl, "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["phone_path", "bytes", "mtime"])
        w.writerow([d, 1, 1])
    entries = [(x, 1, 1) for x in (a, b, c, d)]
    r = run(fake, entries, db, review_db=str(rc), near_dups_csv=str(nd), blur_csv=str(bl))
    assert (r["review"], r["near-dup"], r["blurry"]) == (1, 2, 1)
    tags = set(rows(db, "SELECT path, tag, source FROM tags"))
    assert (a, "review", "review") in tags and (b, "near-dup", "neardup") in tags
    assert (c, "near-dup", "neardup") in tags and (a, "near-dup", "neardup") not in tags
    assert (d, "blurry", "blur") in tags
    # replace per source: a re-run without imports keeps them, a re-import replaces them
    run(fake, entries, db)
    assert len(rows(db, "SELECT * FROM tags")) == 4
    run(fake, entries, db, blur_csv=str(bl))
    assert len(rows(db, "SELECT * FROM tags WHERE tag='blurry'")) == 1

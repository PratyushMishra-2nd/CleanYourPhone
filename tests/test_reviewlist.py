import csv

from cyp.reviewlist import build_review

MB = 1 << 20


def test_review_list_is_neutral_and_skips_databases(tmp_path):
    (tmp_path / "big-files.txt").write_text(
        f"{200 * MB}|1700000000|/sdcard/Movies/big one.mp4\n"
        f"{181 * MB}|1700000000|/sdcard/Android/media/com.whatsapp/WhatsApp/Databases/msgstore.db.crypt14\n"
        f"{150 * MB}|1700000001|/storage/emulated/0/Download/x|y.zip\njunk\n", encoding="utf-8")
    cand = tmp_path / "cand.csv"
    with open(cand, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["phone_path", "bytes", "mtime", "score", "label", "reason"])   # extra columns must not leak
        w.writerow(["/sdcard/DCIM/a.jpg", 2 * MB, 1700000002, "0.99", "LABEL", "REASON"])
        w.writerow(["/sdcard/Movies/big one.mp4", 1, 1, "x", "y", "z"])            # already present: big file wins
        w.writerow(["/sdcard/WhatsApp/Databases/wa.db", 5, 1, "", "", ""])
    n, total = build_review(tmp_path, cand)
    assert n == 3 and total == (200 + 150 + 2) * MB
    rows = list(csv.reader(open(tmp_path / "review.csv", encoding="utf-8", newline="")))
    assert rows[0] == ["n", "phone_path", "size_mb", "date", "decision"]
    paths = [r[1] for r in rows[1:]]
    assert sorted(paths) == ["/sdcard/DCIM/a.jpg", "/sdcard/Download/x|y.zip", "/sdcard/Movies/big one.mp4"]
    assert not any("Databases" in p for p in paths)
    assert all(len(r) == 5 and r[4] == "" for r in rows[1:])
    md = (tmp_path / "review.md").read_text(encoding="utf-8")
    for bad in ("LABEL", "REASON", "0.99", "score", "Databases"):
        assert bad not in md
    assert "| # | File | Size | Date |" in md


def test_review_list_without_candidates(tmp_path):
    (tmp_path / "big-files.txt").write_text(f"{MB}|1700000000|/sdcard/a.bin\n")
    assert build_review(tmp_path)[0] == 1

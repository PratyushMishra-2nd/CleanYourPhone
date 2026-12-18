import json

from cyp import scan
from cyp.scan import MB

DISKSTATS = (
    "Data-Free: 1\nPackage Names: " + json.dumps(["com.big", "com.small", "com.cachey"]) + "\n"
    "App Sizes: " + json.dumps([100 * MB, 1 * MB, 2 * MB]) + "\n"
    "App Data Sizes: " + json.dumps([900 * MB, 2 * MB, 5 * MB]) + "\n"
    "Cache Sizes: " + json.dumps([10 * MB, 1 * MB, 400 * MB]) + "\nCache Size: 411\n")


def test_diskstats():
    out = scan.parse_diskstats(DISKSTATS, 2)
    rows = out.splitlines()
    assert rows[1].startswith("com.big") and rows[2].startswith("com.cachey")
    assert "com.small" not in "\n".join(rows[:3])
    assert "TOTAL_CACHE_MB 411" in out
    assert "TOP_CACHES com.cachey=400MB, com.big=10MB" in out
    assert scan.parse_diskstats("garbage").count("\n") == 2   # no data: header + totals, no crash


def test_age_bucket_and_backups_and_partial():
    assert scan.parse_age_bucket(f"{MB}\n{3 * MB}\n\nerr\n", 90) == "older than 90 days: 2 files, 4 MB"
    assert scan.parse_age_bucket("", 365) == "older than 365 days: 0 files, 0 MB"
    ls = ("total 9\n-rw-rw---- 1 u0_a1 media_rw 188743680 2024-05-01 10:00 msgstore.db.crypt14\n"
          "-rw-rw---- 1 u0_a1 media_rw 1048576 2024-04-30 10:00 msgstore-2024-04-30.1.db.crypt14\n")
    assert scan.parse_backups(ls) == ["   180 MB  msgstore.db.crypt14", "     1 MB  msgstore-2024-04-30.1.db.crypt14"]
    p = scan.parse_partial(f"{20 * MB} /sdcard/Download/Tera Box/a b.downloading\n{MB} /sdcard/x.tmp\nnoise\n")
    assert p == ["  /sdcard/Download/Tera Box/a b.downloading", "  /sdcard/x.tmp", "2 files, 21 MB"]


def test_packages_filters_errors():
    out = "package:com.a\nError: Shell does not have permission to access user 10\npackage:com.b\n"
    assert scan.packages(out) == ["com.a", "com.b"]


def test_run_scan(tmp_path, fake, lists_dir):
    fake.on_shell(r"^getprop ro.product.model$", "moto g\n")
    fake.on_shell(r"^getprop ro.product.brand$", "motorola\n")
    fake.on_shell(r"^getprop ro.build.version.release$", "16\n")
    fake.on_shell(r"mtime \+365", f"{MB}\n")
    fake.on_shell(r"mtime \+180", f"{MB}\n{MB}\n")
    fake.on_shell(r"mtime \+90 -print0", f"{MB}\n{MB}\n{MB}\n")
    fake.on_shell(r"^dumpsys diskstats", DISKSTATS)
    fake.on_shell(r"^ls -l", "-rw-rw---- 1 u media_rw 1048576 2024-05-01 10:00 msgstore.db.crypt14\n")
    fake.on_shell(r"-iname '\*\.apk'", "/sdcard/Download/a.apk\n")
    fake.on_shell(r"find /sdcard/Download/ -type f -mtime \+90", "/sdcard/Download/o1\n/sdcard/Download/o2\n")
    fake.on_shell(r"^pm list packages -s -e --user 0$", "package:com.facebook.system\npackage:com.google.android.gms\n")
    fake.on_shell(r"^pm list packages -3 --user 0$", "package:com.user.one\npackage:com.user.two\n")
    fake.on_shell(r"-size \+100M", f"{200 * MB}|1700000000|/sdcard/Movies/big.mp4\n")
    out = []
    report = scan.run_scan(fake, tmp_path, lists_dir, out=out.append)
    text = (report / "scan.txt").read_text()
    assert report.name.startswith("motorola-moto-g-")
    assert (tmp_path / "reports" / "LATEST").read_text().strip() == report.relative_to(tmp_path).as_posix()
    for want in ("# Scan: motorola moto g, Android 16", "older than 365 days: 1 files, 1 MB",
                 "older than 180 days: 2 files, 2 MB", "older than 90 days: 3 files, 3 MB",
                 "msgstore.db.crypt14", "TOTAL_CACHE_MB 411", "apk: /sdcard/Download/a.apk",
                 "old downloads: 2", "safe     com.facebook.system", "user-installed apps: 2"):
        assert want in text, want
    assert "com.google.android.gms" not in text.split("Preinstalled")[1]
    assert (report / "system-enabled.txt").read_text().split() == ["com.facebook.system", "com.google.android.gms"]
    assert (report / "big-files.txt").read_text().strip() == f"{200 * MB}|1700000000|/sdcard/Movies/big.mp4"
    assert out and out[-1].startswith("Saved:")


def test_scan_commands_follow_toybox_rules(tmp_path, fake, lists_dir):
    scan.run_scan(fake, tmp_path, lists_dir, out=lambda s: None)
    scripts = [c[-1] for c in fake.calls if c[-2:-1] == ["shell"]]
    assert not any("-exec" in s and "+" in s.split("-exec")[1] for s in scripts)
    assert any("pm list packages -s -e --user 0" == s for s in scripts)
    assert any("pm list packages -3 --user 0" == s for s in scripts)
    assert all("find /sdcard " not in s for s in scripts)   # trailing slash needed

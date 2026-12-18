import os

import pytest

from cyp import clean
from cyp.adb import q
from conftest import mutating_calls

NASTY = ["/sdcard/Download/my file.txt", "/sdcard/Download/it's.txt", '/sdcard/Download/say "hi".txt',
         "/sdcard/Download/$HOME `id`.txt", "/sdcard/Download/a|b.txt", "/sdcard/Download/café 日本.jpg"]


def write(tmp_path, lines, name="list.txt"):
    f = tmp_path / name
    f.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return str(f)


# ---- check_paths ----
@pytest.mark.parametrize("p", [
    "/data/data/com.x/db", "/etc/passwd", "relative/path", "/sdcard", "/storage/emulated/10/DCIM/a.jpg",
    "/sdcard/DCIM/../Android/data/x", "/sdcard/Android/data/com.x/f", "/sdcard/Android/obb/com.g/main.obb",
    "/storage/emulated/0/Android/data/com.x/f",
    "/sdcard/Android/media/com.whatsapp/WhatsApp/Databases/msgstore.db.crypt14",
    "/sdcard/WhatsApp/Databases/msgstore.db.crypt12", "/sdcard/WhatsApp/Databases/wa.db",
])
def test_check_paths_refuses(p):
    with pytest.raises(clean.Refused):
        clean.check_paths(["/sdcard/ok.txt", p])


def test_check_paths_allows_dated_backups_and_normal_files():
    clean.check_paths([
        "/sdcard/Android/media/com.whatsapp/WhatsApp/Databases/msgstore-2024-05-01.1.db.crypt14",
        "/storage/emulated/0/Download/x.zip", "/sdcard/Android/media/com.whatsapp/WhatsApp/Media/a.jpg"] + NASTY)


def test_files_refused_makes_no_call(tmp_path, fake):
    lst = write(tmp_path, ["/sdcard/ok.txt", "/sdcard/Android/data/x/y"])
    with pytest.raises(clean.Refused):
        clean.clean_files(fake, lst, tmp_path / "logs")
    assert fake.calls == []


# ---- quoting ----
def test_files_quotes_every_path_and_processes_all(tmp_path, fake):
    paths = NASTY + [f"/sdcard/Download/n{i}.bin" for i in range(120)]   # several batches
    fake.on_shell(r"^for p in ", lambda s: "".join(
        f"deleted {p}\n" for p in paths if q(p) in s))
    res = clean.clean_files(fake, write(tmp_path, paths), tmp_path / "logs", stamp="t1")
    assert res["deleted"] == len(paths)
    scripts = " ".join(c[-1] for c in fake.calls if "rm -f" in c[-1])
    for p in NASTY:
        assert q(p) in scripts
    assert "'/sdcard/Download/it'\"'\"'s.txt'" in scripts
    log = (tmp_path / "logs" / "t1-files.log").read_text(encoding="utf-8")
    assert f"total deleted: {len(paths)}" in log


def test_files_dry_run_changes_nothing(tmp_path, fake):
    paths = NASTY[:3]
    fake.on_shell(r"^for p in ", lambda s: "file 1048576\n" * 2 + "missing /sdcard/x\n")
    res = clean.clean_files(fake, write(tmp_path, paths), tmp_path / "logs", dry_run=True)
    assert res["deleted"] == 2 and res["missing"] == 1
    assert mutating_calls(fake) == []
    assert not (tmp_path / "logs").exists()


def test_caches_dry_run_and_real(tmp_path, fake):
    clean.clean_caches(fake, tmp_path / "logs", dry_run=True)
    assert fake.calls == []
    clean.clean_caches(fake, tmp_path / "logs", stamp="t")
    assert any(c[-1] == "pm trim-caches 999G" for c in fake.calls)
    assert (tmp_path / "logs" / "t-caches.log").exists()


# ---- move ----
def test_move_every_item_quotes_and_verifies(tmp_path, fake, monkeypatch):
    paths = NASTY[:5]
    sizes = {}

    def pull(remote, local):
        data = b"x" * (len(sizes) + 3)
        sizes[remote] = len(data)
        open(local, "wb").write(data)
        return True
    fake.pull = pull
    fake.on_shell(r"^stat -c ", lambda s: next(str(v) for k, v in sizes.items() if q(k) in s) + "\n")
    res = clean.clean_move(fake, write(tmp_path, paths), str(tmp_path / "pc"), tmp_path / "logs", stamp="m")
    assert res["moved"] == 5
    rms = [c[-1] for c in fake.calls if c[-1].startswith("rm -f -- ")]
    assert len(rms) == 5
    for p in paths:
        assert f"rm -f -- {q(p)}" in rms
    assert os.path.exists(tmp_path / "pc" / "Download" / "my file.txt")


def test_move_keeps_on_size_mismatch_and_pull_failure(tmp_path, fake):
    def pull(remote, local):
        if "bad" in remote:
            return False
        open(local, "wb").write(b"abc")
        return True
    fake.pull = pull
    fake.on_shell(r"^stat -c ", "999\n")
    lst = write(tmp_path, ["/sdcard/a.txt", "/sdcard/bad.txt", "/sdcard/c.txt"])
    res = clean.clean_move(fake, lst, str(tmp_path / "pc"), tmp_path / "logs", stamp="m")
    assert res == {"moved": 0, "kept": 3}
    assert not [c for c in fake.calls if "rm -f" in c[-1]]


def test_move_dry_run(tmp_path, fake):
    clean.clean_move(fake, write(tmp_path, NASTY), str(tmp_path / "pc"), tmp_path / "logs", dry_run=True)
    assert fake.calls == []


# ---- disable ----
def pkgfile(tmp_path, pkgs):
    return write(tmp_path, ["# comment"] + [f"{p}   safe  note" for p in pkgs], "pkgs.txt")


def test_disable_blocks_never_touch_roles_and_ime(tmp_path, fake, lists_dir):
    fake.on_shell(r"^pm disable-user", lambda s: f"Package {s.split()[-1]} new state: disabled-user\n")
    pk = pkgfile(tmp_path, ["com.android.providers.media", "com.google.android.gms", "com.launcher.home",
                            "com.sms.app", "com.keyboard.ime", "com.facebook.system", "com.dti.motorola"])
    res = clean.clean_disable(fake, pk, lists_dir, tmp_path / "logs", stamp="d")
    assert res["blocked"] == 5 and res["disabled"] == 2
    disabled = [c[-1].split()[-1] for c in fake.calls if "pm disable-user" in c[-1]]
    assert disabled == ["com.facebook.system", "com.dti.motorola"]
    assert (tmp_path / "logs" / "d-disabled.txt").read_text().split() == disabled


def test_disable_rejects_bad_names(tmp_path, fake, lists_dir):
    res = clean.clean_disable(fake, pkgfile(tmp_path, ["a;reboot", "$(x)"]), lists_dir, tmp_path / "logs")
    assert res["blocked"] == 2
    assert not [c for c in fake.calls if "pm disable-user" in c[-1]]


def test_disable_dry_run_no_mutation(tmp_path, fake, lists_dir):
    res = clean.clean_disable(fake, pkgfile(tmp_path, ["com.facebook.system", "com.dti.motorola"]), lists_dir,
                              tmp_path / "logs", dry_run=True)
    assert mutating_calls(fake) == []
    assert res["disabled"] == 0
    assert not (tmp_path / "logs").exists()


def test_disable_reports_failure(tmp_path, fake, lists_dir):
    fake.on_shell(r"^pm disable-user", "Exception: nope\n")
    res = clean.clean_disable(fake, pkgfile(tmp_path, ["com.facebook.system"]), lists_dir, tmp_path / "logs")
    assert res["failed"] == 1
    assert not list((tmp_path / "logs").glob("*-disabled.txt"))  # nothing to undo
    assert list((tmp_path / "logs").glob("*-disable-manifest.json"))  # but the failure is recorded


def test_manifest_written_for_real_run_not_dry_run(tmp_path):
    import json
    from fakeadb import FakeAdb
    from cyp import clean
    fake = FakeAdb()
    fake.on_shell(r"^df ", "Filesystem Size Used Avail Use% Mounted\n/dev/fuse 108G 61G 46G 58% /storage/emulated\n")
    fake.on_shell(r"rm -f", "deleted /sdcard/Download/a.txt\n")
    lst = tmp_path / "l.txt"
    lst.write_text("/sdcard/Download/a.txt\n", encoding="utf-8")
    logs = tmp_path / "logs"
    clean.clean_files(fake, str(lst), logs, dry_run=True, out=lambda s: None)
    assert not list(logs.glob("*manifest.json")) if logs.exists() else True
    clean.clean_files(fake, str(lst), logs, dry_run=False, out=lambda s: None, stamp="T1")
    m = json.loads((logs / "T1-files-manifest.json").read_text(encoding="utf-8"))
    assert m["action"] == "files" and m["result"]["deleted"] == 1 and m["undo"] is None

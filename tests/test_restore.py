from cyp.restore import restore
from conftest import mutating_calls


def mk(tmp_path):
    logs = tmp_path / "logs"
    logs.mkdir()
    (logs / "1-disabled.txt").write_text("com.a.one\ncom.a.two\n")
    (logs / "2-disabled.txt").write_text("com.a.two\ncom.b.three\ncom.b.four\n")
    return logs


def test_restore_all_processes_every_package(tmp_path, fake):
    logs = mk(tmp_path)
    fake.on_shell(r"^pm enable", lambda s: f"Package {s.split()[-1]} new state: enabled\n")
    res = restore(fake, "all", logs)
    assert res["enabled"] == 4
    assert sorted(c[-1].split()[-1] for c in fake.calls) == ["com.a.one", "com.a.two", "com.b.four", "com.b.three"]


def test_restore_single_log_and_failure(tmp_path, fake):
    logs = mk(tmp_path)
    fake.on_shell(r"^pm enable", "Error\n")
    res = restore(fake, str(logs / "1-disabled.txt"), logs)
    assert res == {"enabled": 0, "failed": 2}


def test_restore_dry_run(tmp_path, fake):
    out = []
    restore(fake, "all", mk(tmp_path), dry_run=True, out=out.append)
    assert len(out) == 4 and all(o.startswith("would enable") for o in out)
    assert mutating_calls(fake) == [] and fake.calls == []

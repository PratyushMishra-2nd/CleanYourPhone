import pytest

from cyp import cli
from cyp.adb import q
from conftest import mutating_calls


def test_help_for_every_subcommand(capsys):
    for argv in ([], ["connect"], ["scan"], ["dupes"], ["review-list"], ["clean"], ["clean", "files"],
                 ["restore"], ["review"]):
        with pytest.raises(SystemExit) as e:
            cli.main(argv + ["--help"])
        assert e.value.code == 0
    assert "usage" in capsys.readouterr().out


def test_clean_dry_run_flag_either_position(tmp_path, fake, lists_dir, capsys):
    lst = tmp_path / "l.txt"
    lst.write_text("/sdcard/a b.txt\n")
    fake.on_shell(r"^for p in ", "file 10\n")
    for argv in (["clean", "--dry-run", "files", str(lst)], ["clean", "files", str(lst), "--dry-run"]):
        assert cli.main(["--root", str(tmp_path)] + argv, adb=fake) == 0
    assert mutating_calls(fake) == []
    assert "would delete 1 files" in capsys.readouterr().out


def test_clean_files_refusal_exit_code(tmp_path, fake, capsys):
    lst = tmp_path / "l.txt"
    lst.write_text("/sdcard/Android/data/x\n")
    assert cli.main(["--root", str(tmp_path), "clean", "files", str(lst)], adb=fake) == 1
    assert "Refusing" in capsys.readouterr().out and fake.calls == []


def test_disable_and_restore_roundtrip(tmp_path, fake, lists_dir):
    fake.on_shell(r"^pm disable-user", lambda s: "Package x new state: disabled-user\n")
    fake.on_shell(r"^pm enable", lambda s: "Package x new state: enabled\n")
    pk = tmp_path / "p.txt"
    pk.write_text("com.facebook.system\ncom.dti.motorola\ncom.android.settings\n")
    base = ["--root", str(tmp_path), "--lists", str(lists_dir)]
    assert cli.main(base + ["clean", "disable", str(pk)], adb=fake) == 0
    assert cli.main(base + ["restore"], adb=fake) == 0
    enabled = [c[-1].split()[-1] for c in fake.calls if "pm enable" in c[-1]]
    assert enabled == ["com.dti.motorola", "com.facebook.system"]


def test_review_without_extras_prints_install_hint(tmp_path, fake, monkeypatch, capsys):
    import builtins
    real = builtins.__import__

    def fail(name, *a, **k):
        if name == "cyp.review" or (name == "review" and k.get("level") == 1) or name == "review":
            raise ImportError("no module named nudenet")
        return real(name, *a, **k)
    monkeypatch.setattr(builtins, "__import__", fail)
    assert cli.main(["--root", str(tmp_path), "review", "--out", str(tmp_path / "o.csv")], adb=fake) == 2
    assert "pip install .[review]" in capsys.readouterr().err


def test_review_calls_run_review(tmp_path, fake, monkeypatch):
    import cyp.review as rv
    seen = {}
    monkeypatch.setattr(rv, "run_review", lambda adb, out, cache, **kw: seen.update(out=out, cache=cache, kw=kw) or {"n": 1})
    assert cli.main(["--root", str(tmp_path), "review", "--out", "o.csv", "--blur", "b.csv"], adb=fake) == 0
    assert seen["out"] == "o.csv" and seen["kw"]["blur_csv"] == "b.csv" and seen["kw"]["near_dups_csv"] is None


def test_adb_quoting_helper():
    assert q("a b") == "'a b'"
    assert q("it's") == "'it'\"'\"'s'"
    assert q("$x`y`") == "'$x`y`'"
    assert q("a|b") == "'a|b'"
    assert q("plain/path.txt") == "plain/path.txt"


def test_new_subcommand_help():
    for argv in (["index"], ["find"], ["tag-docs"], ["wa-chats"]):
        with pytest.raises(SystemExit) as e:
            cli.main(argv + ["--help"])
        assert e.value.code == 0


def test_index_then_find_end_to_end(tmp_path, fake, capsys):
    fake.on_shell(r"^find /sdcard/ ", "1048576|1700000000|/sdcard/Download/a b.pdf\n2048|1700000000|/sdcard/.hid/x\n")
    base = ["--root", str(tmp_path)]
    assert cli.main(base + ["index"], adb=fake) == 0
    assert "indexed 1 files" in capsys.readouterr().out
    lst = tmp_path / "l.txt"
    assert cli.main(base + ["find", "--app", "downloads", "--kind", "document", "--out", str(lst)], adb=fake) == 0
    assert lst.read_text(encoding="utf-8") == "/sdcard/Download/a b.pdf\n"
    assert "total: 1 files, 1.0 MB" in capsys.readouterr().out
    assert cli.main(base + ["find", "--since", "banana"]) == 2
    assert [c for c in fake.calls if "rm" in c[-1].split()] == []


def test_find_needs_no_phone(tmp_path, capsys):
    assert cli.main(["--root", str(tmp_path), "find"]) == 1
    assert "cyp index" in capsys.readouterr().out


def test_tag_docs_and_wa_chats_hints_when_modules_missing(tmp_path, fake, monkeypatch, capsys):
    import sys
    monkeypatch.setitem(sys.modules, "cyp.tags.docs", None)
    monkeypatch.setitem(sys.modules, "cyp.whatsapp", None)
    assert cli.main(["--root", str(tmp_path), "tag-docs"], adb=fake) == 2
    assert "tag-docs needs" in capsys.readouterr().err
    assert cli.main(["--root", str(tmp_path), "wa-chats"], adb=fake) == 2
    assert "wa-chats needs" in capsys.readouterr().err


def test_tag_docs_and_wa_chats_call_modules(tmp_path, fake, monkeypatch, capsys):
    import sys
    import types
    seen = {}
    docs = types.ModuleType("cyp.tags.docs")
    docs.tag_documents = lambda adb, db, *, folders=None, max_side=1280: seen.update(db=db, folders=folders) or {"tagged": 3}
    wa = types.ModuleType("cyp.whatsapp")
    wa.chat_storage = lambda adb: [{"name": "Small", "size_bytes": 1048576}, {"name": "Big Group", "size_bytes": 5 * 1048576, "size_text": "5 MB"}]
    monkeypatch.setitem(sys.modules, "cyp.tags.docs", docs)
    monkeypatch.setitem(sys.modules, "cyp.whatsapp", wa)
    base = ["--root", str(tmp_path)]
    assert cli.main(base + ["tag-docs", "--folders", "/sdcard/Download"], adb=fake) == 0
    assert seen["folders"] == ["/sdcard/Download"] and seen["db"].endswith("index.db")
    assert cli.main(base + ["wa-chats"], adb=fake) == 0
    out = capsys.readouterr().out
    assert out.index("Big Group") < out.index("Small") and "total: 2 chats, 6 MB" in out

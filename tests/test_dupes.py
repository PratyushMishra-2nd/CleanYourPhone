from cyp import dupes
from cyp.dupes import group_dupes, parse_hashes, parse_sized_list, rank

H1, H2 = "a" * 32, "b" * 32


def test_rank_order():
    order = ["/sdcard/DCIM/a.jpg", "/sdcard/Pictures/a.jpg", "/sdcard/Documents/a", "/sdcard/Download/a",
             "/sdcard/Movies/a", "/sdcard/Android/media/com.whatsapp/WhatsApp/Media/WhatsApp Images/a.jpg",
             "/sdcard/Android/media/com.whatsapp/WhatsApp/Media/WhatsApp Images/Sent/a.jpg", "/sdcard/Other/a"]
    assert [rank(p) for p in order] == [0, 1, 2, 3, 4, 5, 6, 7]


def test_keeps_dcim_over_whatsapp_and_shortest_path():
    wa = "/sdcard/Android/media/com.whatsapp/WhatsApp/Media/WhatsApp Images/IMG-1.jpg"
    sent = "/sdcard/Android/media/com.whatsapp/WhatsApp/Media/WhatsApp Images/Sent/IMG-1.jpg"
    dcim = "/sdcard/DCIM/Camera/IMG_1.jpg"
    lines, extras = group_dupes([(10, H1, wa), (10, H1, sent), (10, H1, dcim)])
    assert sorted(extras) == sorted([wa, sent])
    assert len(lines) == 3
    # tie on rank: shortest path wins
    _, extras = group_dupes([(5, H2, "/sdcard/Other/long/name/x.bin"), (5, H2, "/sdcard/Other/x.bin")])
    assert extras == ["/sdcard/Other/long/name/x.bin"]


def test_singletons_and_bad_hashes_never_grouped():
    lines, extras = group_dupes([(1, "", "/sdcard/a"), (1, "", "/sdcard/b"), (1, "xyz", "/sdcard/c"),
                                 (1, "Z" * 32, "/sdcard/d"), (1, "Z" * 32, "/sdcard/e"), (2, H1, "/sdcard/f")])
    assert lines == [] and extras == []


def test_pipe_in_names():
    out = "100|DCIM/a|b.jpg\n100|Download/x.jpg\nbad line\n"
    assert parse_sized_list(out) == {100: ["DCIM/a|b.jpg", "Download/x.jpg"]}
    assert parse_hashes(f"{H1}|DCIM/a|b.jpg\n|DCIM/x\nshort|DCIM/y\n") == [(H1, "DCIM/a|b.jpg")]
    lines, extras = group_dupes([(7, H1, "/sdcard/Download/a|b|c.jpg"), (7, H1, "/sdcard/DCIM/z.jpg")])
    assert extras == ["/sdcard/Download/a|b|c.jpg"]
    assert f"7|{H1}|/sdcard/Download/a|b|c.jpg" in lines


def test_hidden_dirs_excluded():
    out = ("100|DCIM/.thumbnails/a.jpg\n100|Android/media/com.whatsapp/WhatsApp/Media/.Links/abc\n"
           "100|Android/media/com.whatsapp/WhatsApp/.Shared/x\n100|DCIM/Camera/a.jpg\n100|Download/a.jpg\n")
    assert parse_sized_list(out) == {100: ["DCIM/Camera/a.jpg", "Download/a.jpg"]}


def test_run_dupes_end_to_end(tmp_path, fake):
    fake.on_shell(r"xargs -0 stat -c '%s\|%n'", "100|DCIM/Camera/a.jpg\n100|Download/a copy.jpg\n100|.Links/zz\n"
                  "55|Download/unique.bin\n300|Download/p|q.mp4\n300|Pictures/p|q.mp4\n")

    def hashes(script):
        pushed = fake.pushed[dupes.REMOTE_LIST].decode()
        assert "\r" not in pushed and "unique.bin" not in pushed and ".Links" not in pushed
        h = {"DCIM/Camera/a.jpg": H1, "Download/a copy.jpg": H1, "Download/p|q.mp4": H2, "Pictures/p|q.mp4": "oops"}
        return "".join(f"{h[n]}|{n}\n" for n in pushed.splitlines())
    fake.on_shell(r"md5sum", hashes)
    res = dupes.run_dupes(fake, tmp_path, out=lambda s: None)
    assert res == (1, 1, 100)
    assert (tmp_path / "dupes-extra-copies.txt").read_text().splitlines() == ["/sdcard/Download/a copy.jpg"]
    assert (tmp_path / "dupes.txt").read_text().splitlines() == [
        f"100|{H1}|/sdcard/DCIM/Camera/a.jpg", f"100|{H1}|/sdcard/Download/a copy.jpg"]


def test_run_dupes_no_candidates_skips_hashing(tmp_path, fake):
    fake.on_shell(r"xargs -0 stat", "10|DCIM/a\n20|DCIM/b\n")
    assert dupes.run_dupes(fake, tmp_path, out=lambda s: None)[:2] == (0, 0)
    assert fake.pushed == {}

import re

from cyp.lists import load_bloat, load_never_touch, matches_never_touch, valid_package


def test_never_touch_globs(lists_dir):
    nt = load_never_touch(lists_dir)
    assert matches_never_touch("com.android.providers.contacts", nt)
    assert matches_never_touch("android", nt)
    assert matches_never_touch("com.qualcomm.qti.foo", nt)
    assert matches_never_touch("com.oplus.vendor.framework.x", nt)
    assert not matches_never_touch("com.facebook.system", nt)
    assert not matches_never_touch("androidx.fake", nt)


def test_bloat_lists_lint(lists_dir):
    nt = load_never_touch(lists_dir)
    entries = load_bloat(lists_dir)
    assert entries
    seen = set()
    for b in entries:
        assert valid_package(b.package), b
        assert b.verdict in ("safe", "ask"), b
        assert not matches_never_touch(b.package, nt), f"{b.package} is in never-touch"
        assert b.package not in seen, f"duplicate {b.package}"
        seen.add(b.package)


def test_valid_package():
    assert valid_package("com.a.b_c1")
    for bad in ("", "a b", "com.a;rm", "$(x)", "-c", ".a", "com..a"):
        assert not valid_package(bad), bad
    assert re.match(r"^[a-z]", "x")

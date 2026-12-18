import os
import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, os.path.dirname(__file__))  # `from fakeadb import FakeAdb`
from fakeadb import FakeAdb  # noqa: E402

REPO = Path(__file__).resolve().parent.parent
LISTS = REPO / "lists"

# phone commands that change something; a dry run must never issue these
MUTATING = re.compile(r"\brm\b|pm disable-user|pm enable|pm trim-caches|media\.scanner|\bmv\b|\bpush\b")


@pytest.fixture
def fake():
    f = FakeAdb()
    f.on_shell(r"get-role-holders android\.app\.role\.HOME", "com.launcher.home\n")
    f.on_shell(r"get-role-holders android\.app\.role\.SMS", "com.sms.app\n")
    f.on_shell(r"settings get secure default_input_method", "com.keyboard.ime/.Service\n")
    f.on_shell(r"df -h", "Filesystem Size Used Avail Use% Mounted on\n/dev/fuse 100G 40G 60G 40% /storage/emulated\n")
    return f


@pytest.fixture
def lists_dir():
    return LISTS


def mutating_calls(fake):
    out = []
    for c in fake.calls:
        a = c[2:] if c[:1] == ["-s"] else c
        if a[0] in ("push", "pull"):
            out.append(a)
        elif a[0] == "shell" and MUTATING.search(a[1]):
            out.append(a)
    return out

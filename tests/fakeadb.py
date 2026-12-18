"""Fake Adb for tests: no phone, no adb binary.

Register responses by regex on the phone script (shell) or host args. Every call is recorded,
so tests can assert exactly what would have run on the phone.

    fake = FakeAdb()
    fake.on_shell(r"^getprop ro.product.model$", "moto g\n")
    fake.on_shell(r"pm disable-user", "Package x new state: disabled-user\n")
"""
from __future__ import annotations

import io
import re
import subprocess
from typing import Callable, Union

from cyp.adb import Adb

Resp = Union[str, bytes, Callable[[str], Union[str, bytes]]]


class _Proc:
    def __init__(self, data: bytes):
        self.stdout = io.BytesIO(data)
        self.returncode = 0

    def wait(self, timeout=None):
        return 0

    def kill(self):
        pass


class FakeAdb(Adb):
    def __init__(self, serial: str = "FAKE123"):
        super().__init__(serial=serial, adb_path="adb")
        self.shell_rules: list[tuple[re.Pattern, Resp]] = []
        self.host_rules: list[tuple[re.Pattern, Resp]] = []
        self.exec_rules: list[tuple[re.Pattern, bytes]] = []
        self.calls: list[list[str]] = []
        self.pushed: dict[str, bytes] = {}
        self.host_rules.append((re.compile(r"^devices$"), f"List of devices attached\n{serial}\tdevice\n"))

    def on_shell(self, pattern: str, resp: Resp) -> None:
        self.shell_rules.insert(0, (re.compile(pattern, re.S), resp))

    def on_host(self, pattern: str, resp: Resp) -> None:
        self.host_rules.insert(0, (re.compile(pattern), resp))

    def on_exec_out(self, pattern: str, data: bytes) -> None:
        self.exec_rules.insert(0, (re.compile(pattern, re.S), data))

    @staticmethod
    def _out(resp: Resp, arg: str) -> bytes:
        r = resp(arg) if callable(resp) else resp
        return r.encode() if isinstance(r, str) else r

    def _run(self, args, timeout=None):
        self.calls.append(list(args))
        a = list(args)
        if a[:1] == ["-s"]:
            a = a[2:]
        out = b""
        if a[0] == "shell":
            for pat, resp in self.shell_rules:
                if pat.search(a[1]):
                    out = self._out(resp, a[1])
                    break
        elif a[0] == "push":
            with open(a[1], "rb") as fh:
                self.pushed[a[2]] = fh.read()
        elif a[0] == "pull":
            pass
        else:
            joined = " ".join(a)
            for pat, resp in self.host_rules:
                if pat.search(joined):
                    out = self._out(resp, joined)
                    break
        return subprocess.CompletedProcess(args, 0, out, b"")

    def _popen(self, args):
        self.calls.append(list(args))
        for pat, data in self.exec_rules:
            if pat.search(args[-1]):
                return _Proc(data)
        return _Proc(b"")

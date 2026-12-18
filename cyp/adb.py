"""Thin, testable wrapper around the adb binary.

Every call uses a list of arguments (no host shell, so no quoting or Git Bash path rewriting),
stdin is always DEVNULL (adb can't swallow a caller's input), and CRLF is stripped.

Phone-side gotchas every caller must respect (learned on real devices):
- toybox `find -exec cmd {} +` silently drops batches on big trees: use `-print0 | xargs -0`.
- mksh treats a bare `|` inside ${var%%|*} as "or": escape it as `\\|`.
- /sdcard is a symlink: `find /sdcard/` needs the trailing slash.
- `find /sdcard/` exits 1 on protected folders: never treat that as fatal.
- `pm list packages` needs `--user 0` on phones with clone/work profiles.
"""
from __future__ import annotations

import re
import shlex
import shutil
import subprocess
import time
from typing import IO, Iterable, Optional


class AdbError(RuntimeError):
    pass


def q(s: str) -> str:
    """Quote one value for the phone's shell (mksh/toybox sh)."""
    return shlex.quote(s)


class Adb:
    """Run adb against one device. Subclass or replace `_run` / `_popen` in tests."""

    def __init__(self, serial: Optional[str] = None, adb_path: Optional[str] = None):
        self.adb_path = adb_path or shutil.which("adb") or "adb"
        self.serial = serial

    # ---- low level (the only two methods that touch the real binary) ----
    def _run(self, args: list[str], timeout: Optional[float] = None) -> subprocess.CompletedProcess:
        return subprocess.run([self.adb_path, *args], stdin=subprocess.DEVNULL, capture_output=True,
                              timeout=timeout)

    def _popen(self, args: list[str]) -> subprocess.Popen:
        return subprocess.Popen([self.adb_path, *args], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL)

    # ---- helpers ----
    def _dev(self) -> list[str]:
        return ["-s", self.serial] if self.serial else []

    @staticmethod
    def _text(b: bytes) -> str:
        return b.decode("utf-8", "replace").replace("\r\n", "\n").replace("\r", "")

    def host(self, *args: str, timeout: Optional[float] = 60) -> str:
        """adb command not bound to a device (devices, mdns, connect, pair)."""
        return self._text(self._run(list(args), timeout).stdout)

    def shell(self, script: str, timeout: Optional[float] = 600, check: bool = False) -> str:
        """Run a phone-side sh script; return stdout text. Non-zero exit is ignored unless check=True."""
        p = self._run([*self._dev(), "shell", script], timeout)
        if check and p.returncode != 0:
            raise AdbError(f"adb shell failed ({p.returncode}): {self._text(p.stderr).strip()}")
        return self._text(p.stdout)

    def shell_args(self, *argv: str, timeout: Optional[float] = 600) -> str:
        """Run one phone command with each argument quoted for the phone shell."""
        return self.shell(" ".join(q(a) for a in argv), timeout)

    def push(self, local: str, remote: str) -> None:
        p = self._run([*self._dev(), "push", local, remote], 600)
        if p.returncode != 0:
            raise AdbError(f"adb push failed: {self._text(p.stderr).strip()}")

    def pull(self, remote: str, local: str) -> bool:
        return self._run([*self._dev(), "pull", remote, local], None).returncode == 0

    def exec_out(self, script: str) -> subprocess.Popen:
        """Binary-safe streaming stdout (e.g. `tar -cf - ...`). Caller reads .stdout and waits."""
        return self._popen([*self._dev(), "exec-out", script])

    def getprop(self, name: str) -> str:
        return self.shell_args("getprop", name).strip()

    # ---- connection ----
    def devices(self) -> list[str]:
        out = self.host("devices")
        return [ln.split()[0] for ln in out.splitlines()[1:] if ln.strip().endswith("device")]

    def connect(self, tries: int = 5) -> str:
        """Pick a connected device (USB or Wi-Fi), else find the Wireless debugging port over mDNS."""
        if self.serial and self.serial in self.devices():
            return self.serial
        devs = self.devices()
        if devs:
            # prefer a real serial or IP:PORT over the duplicate mDNS alias of the same phone
            devs.sort(key=lambda d: "_adb-tls-connect" in d)
            self.serial = devs[0]
            return self.serial
        for _ in range(tries):
            m = re.search(r"_adb-tls-connect\._tcp\s+(\S+:\d+)", self.host("mdns", "services"))
            if m:
                self.host("connect", m.group(1))
                time.sleep(2)
                if m.group(1) in self.devices():
                    self.serial = m.group(1)
                    return self.serial
            time.sleep(3)
        raise AdbError(
            "No phone found. Turn on Developer options > Wireless debugging (it switches off when the screen "
            "locks on many phones) or plug in USB with USB debugging on and File transfer mode selected. "
            "Never paired? adb pair <IP:PORT> <CODE>."
        )


def lines(text: str) -> Iterable[str]:
    return (ln for ln in text.splitlines() if ln.strip())

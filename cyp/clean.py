"""Run ONLY an approved action. Every action is logged to logs/.

  caches                      clear all app caches (no user files touched)
  files   <list.txt>          delete phone paths listed one per line
  move    <list.txt> <pcdir>  copy to this computer, verify size, then delete on the phone
  disable <pkgs.txt>          pm disable-user (undo with `restore`)

Every action takes dry_run=True: it reports what would happen and makes no changing call on the phone.
Paths are never spliced into a command unquoted: each one goes through adb.q() (shlex.quote).
"""
from __future__ import annotations

import json
import os
import re
from datetime import datetime
from pathlib import Path
from typing import Callable, Iterable, List, Optional

from .adb import Adb, q
from .lists import load_never_touch, matches_never_touch, valid_package
from .report import MB, free_space, log_stamp

Out = Callable[[str], None]
ROLES = ("HOME", "SMS", "DIALER", "BROWSER", "ASSISTANT")
BATCH = 50

_ROOT_RE = re.compile(r"^(/sdcard|/storage/emulated/0)/")
_PRIVATE_RE = re.compile(r"^(/sdcard|/storage/emulated/0)/Android/(data|obb)(/|$)")
# the live WhatsApp chat database (no date in the name) is never deletable; dated backups are fine
_LIVE_DB_RE = re.compile(r"/Databases/msgstore\.db\.crypt[0-9]*$|/Databases/wa\.db")


class Refused(Exception):
    """A list contained a path that must never be deleted or moved."""


def read_list(path: str) -> List[str]:
    with open(path, encoding="utf-8-sig") as fh:
        return [ln.rstrip("\r\n") for ln in fh if ln.strip()]


def path_problem(p: str) -> Optional[str]:
    """Why a path may not be touched, or None. Only shared storage; never app-private or system paths."""
    if not _ROOT_RE.match(p):
        return "outside shared storage"
    if "/../" in p or p.endswith("/.."):
        return "contains .."
    if _PRIVATE_RE.match(p):
        return "app-private folder (Android/data, Android/obb)"
    if _LIVE_DB_RE.search(p):
        return "live WhatsApp database"
    return None


def check_paths(paths: Iterable[str]) -> None:
    bad = [f"{p}   ({why})" for p in paths if (why := path_problem(p))]
    if bad:
        raise Refused("Refusing: paths outside shared storage or protected:\n" + "\n".join(bad))


def write_manifest(logs: Path, stamp: str, action: str, result: dict, **extra) -> Path:
    """Machine-readable record of one real run: logs/<stamp>-<action>-manifest.json."""
    logs.mkdir(parents=True, exist_ok=True)
    f = logs / f"{stamp}-{action}-manifest.json"
    data = {"action": action, "stamp": stamp, "finished": datetime.now().isoformat(timespec="seconds"),
            "result": result, **extra}
    f.write_text(json.dumps(data, indent=2, default=str), encoding="utf-8")
    return f


def _write_log(logs: Path, name: str, lines: Iterable[str]) -> Path:
    logs.mkdir(parents=True, exist_ok=True)
    f = logs / name
    with open(f, "a", encoding="utf-8", newline="\n") as fh:
        for ln in lines:
            fh.write(ln + "\n")
    return f


# ---------------- caches ----------------
def clean_caches(adb: Adb, logs: Path, dry_run: bool = False, out: Out = print, stamp: str = "") -> None:
    if dry_run:
        out("would run: pm trim-caches 999G (clears every app's cache)")
        return
    stamp = stamp or log_stamp()
    before = free_space(adb)
    out(f"before: {before}")
    adb.shell("pm trim-caches 999G")
    _write_log(logs, f"{stamp}-caches.log", ["caches cleared"])
    after = free_space(adb)
    out("caches cleared")
    out(f"after: {after}")
    write_manifest(logs, stamp, "caches", {}, free_before=before, free_after=after, undo=None)


# ---------------- files ----------------
_DEL_SCRIPT = ('for p in {paths}; do if [ -f "$p" ]; then if rm -f -- "$p"; then printf \'deleted %s\\n\' "$p"; '
               'else printf \'failed %s\\n\' "$p"; fi; else printf \'missing %s\\n\' "$p"; fi; done')
_DRY_SCRIPT = ('for p in {paths}; do if [ -f "$p" ]; then printf \'file %s\\n\' "$(stat -c %s -- "$p")"; '
               'else printf \'missing %s\\n\' "$p"; fi; done')


def _batches(items: List[str], n: int = BATCH):
    for i in range(0, len(items), n):
        yield items[i:i + n]


def clean_files(adb: Adb, list_file: str, logs: Path, dry_run: bool = False, out: Out = print,
                stamp: str = "") -> dict:
    paths = read_list(list_file)
    check_paths(paths)
    res = {"deleted": 0, "missing": 0, "failed": 0, "bytes": 0}
    if dry_run:
        for chunk in _batches(paths):
            txt = adb.shell(_DRY_SCRIPT.format(paths=" ".join(q(p) for p in chunk)))
            for ln in txt.splitlines():
                kind, _, rest = ln.partition(" ")
                if kind == "file" and rest.strip().isdigit():
                    res["deleted"] += 1
                    res["bytes"] += int(rest)
                elif kind == "missing":
                    res["missing"] += 1
                    out(f"missing {rest}")
        out(f"would delete {res['deleted']} files, {res['bytes'] // MB} MB")
        return res

    stamp = stamp or log_stamp()
    out(f"before: {free_space(adb)}")
    log: List[str] = []
    for chunk in _batches(paths):
        txt = adb.shell(_DEL_SCRIPT.format(paths=" ".join(q(p) for p in chunk)))
        for ln in txt.splitlines():
            kind = ln.partition(" ")[0]
            if kind in ("deleted", "missing", "failed"):
                res[kind] += 1
                log.append(ln)
    log.append(f"total deleted: {res['deleted']}")
    f = _write_log(logs, f"{stamp}-files.log", log)
    adb.shell("cmd media.scanner 2>/dev/null; true")
    for ln in log[-3:]:
        out(ln)
    after = free_space(adb)
    out(f"after: {after}   log: {f}")
    write_manifest(logs, stamp, "files", res, list=str(list_file), log=str(f), free_after=after,
                   undo=None, note="deleted files cannot be restored")
    return res


# ---------------- move ----------------
_WIN_BAD = re.compile(r'[<>:"|?*\x00-\x1f]')


def local_path(dest: str, rel: str) -> str:
    """Where a phone path lands on this computer. Windows can't store <>:"|?* in names: swap for _."""
    parts = rel.split("/")
    if os.name == "nt":
        parts = [_WIN_BAD.sub("_", x).rstrip(". ") or "_" for x in parts]
    return os.path.join(dest, *parts)


def clean_move(adb: Adb, list_file: str, dest: str, logs: Path, dry_run: bool = False, out: Out = print,
               stamp: str = "") -> dict:
    paths = read_list(list_file)
    check_paths(paths)
    res = {"moved": 0, "kept": 0}
    log: List[str] = []

    def say(s: str) -> None:
        log.append(s)
        out(s)

    for p in paths:
        rel = p[len("/sdcard/"):] if p.startswith("/sdcard/") else p[len("/storage/emulated/0/"):]
        local = local_path(dest, rel)
        if dry_run:
            say(f"would move {p} -> {local}")
            continue
        os.makedirs(os.path.dirname(local), exist_ok=True)
        if not adb.pull(p, local):
            say(f"pull failed, kept {p}")
            res["kept"] += 1
            continue
        phone = adb.shell_args("stat", "-c", "%s", "--", p).strip()
        pc = os.path.getsize(local) if os.path.exists(local) else -1
        if phone.isdigit() and int(phone) == pc:
            adb.shell_args("rm", "-f", "--", p)
            say(f"moved {p}")
            res["moved"] += 1
        else:
            say(f"size mismatch, kept {p}")
            res["kept"] += 1
    if not dry_run:
        stamp = stamp or log_stamp()
        f = _write_log(logs, f"{stamp}-move.log", log)
        out(f"log: {f}")
        write_manifest(logs, stamp, "move", res, list=str(list_file), log=str(f), destination=str(dest),
                       undo=f"copies are in {dest}; push them back with adb push if needed")
    return res


# ---------------- disable ----------------
def role_holders(adb: Adb) -> List[str]:
    held: List[str] = []
    for r in ROLES:
        held += [ln.strip() for ln in adb.shell(f"cmd role get-role-holders android.app.role.{r} 2>/dev/null").splitlines()
                 if ln.strip()]
    return held


def default_ime(adb: Adb) -> str:
    return adb.shell("settings get secure default_input_method").strip().split("/")[0]


def clean_disable(adb: Adb, pkgs_file: str, lists_dir: Optional[Path], logs: Path, dry_run: bool = False,
                  out: Out = print, stamp: str = "") -> dict:
    never = load_never_touch(lists_dir)
    roles = set(role_holders(adb))
    ime = default_ime(adb)
    pkgs: List[str] = []
    with open(pkgs_file, encoding="utf-8-sig") as fh:
        for raw in fh:
            ln = raw.strip()
            if ln and not ln.startswith("#"):
                pkgs.append(ln.split()[0])
    res = {"disabled": 0, "blocked": 0, "failed": 0}
    stamp = stamp or log_stamp()
    for pkg in pkgs:
        if not valid_package(pkg):
            out(f"BLOCKED (not a package name): {pkg}")
            res["blocked"] += 1
        elif matches_never_touch(pkg, never) or pkg in roles or (ime and pkg == ime):
            out(f"BLOCKED (never-touch or default app): {pkg}")
            res["blocked"] += 1
        elif dry_run:
            out(f"would disable {pkg}")
        else:
            txt = adb.shell_args("pm", "disable-user", "--user", "0", pkg)
            if "new state: disabled" in txt:
                _write_log(logs, f"{stamp}-disabled.txt", [pkg])
                out(f"disabled {pkg}")
                res["disabled"] += 1
            else:
                out(f"failed {pkg}")
                res["failed"] += 1
    if not dry_run:
        undo = f"python -m cyp restore {logs / (stamp + '-disabled.txt')}" if res["disabled"] else None
        if undo:
            out(f"undo: {undo}")
        write_manifest(logs, stamp, "disable", res, list=str(pkgs_file), undo=undo)
    return res

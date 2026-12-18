"""Command line: python -m cyp <command>  (or `cyp <command>` after pip install)."""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path
from typing import List, Optional

from . import __version__
from .adb import Adb, AdbError
from .clean import Refused


def make_adb(args: argparse.Namespace) -> Adb:
    adb = Adb(serial=args.serial or os.environ.get("ANDROID_SERIAL") or None)
    adb.connect()
    return adb


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="cyp", description="Free up space and strip bloat from an Android phone over ADB, no root.")
    p.add_argument("--version", action="version", version=f"cyp {__version__}")
    p.add_argument("--serial", help="adb serial (default: $ANDROID_SERIAL, else the connected device)")
    p.add_argument("--root", default=".", help="folder holding reports/ and logs/ (default: current folder)")
    p.add_argument("--lists", help="folder with never-touch.txt and bloat-*.txt (default: ./lists or $CYP_LISTS)")
    sub = p.add_subparsers(dest="cmd", required=True, metavar="command")

    sub.add_parser("connect", help="find the phone (USB or Wireless debugging) and print its serial")
    sub.add_parser("scan", help="read-only scan -> reports/<phone>-<date>/scan.txt")
    sub.add_parser("dupes", help="find byte-identical files (hashed on the phone) in the latest report")

    rl = sub.add_parser("review-list", help="merge big files + classifier candidates into a neutral review list")
    rl.add_argument("--report", help="report folder (default: reports/LATEST)")
    rl.add_argument("--candidates", help="candidates CSV written by `cyp review`")

    c = sub.add_parser("clean", help="run an approved action (always logged)")
    c.add_argument("--dry-run", action="store_true", default=False, help="show what would happen, change nothing")
    cs = c.add_subparsers(dest="action", required=True, metavar="action")
    dry = dict(action="store_true", default=argparse.SUPPRESS, help="show what would happen, change nothing")
    cs.add_parser("caches", help="clear all app caches").add_argument("--dry-run", **dry)
    f = cs.add_parser("files", help="delete the phone paths listed in a file")
    f.add_argument("list")
    f.add_argument("--dry-run", **dry)
    m = cs.add_parser("move", help="copy listed files to this computer, verify size, then delete on the phone")
    m.add_argument("list")
    m.add_argument("dest", help="folder on this computer")
    m.add_argument("--dry-run", **dry)
    d = cs.add_parser("disable", help="pm disable-user the packages in a file (undo with `restore`)")
    d.add_argument("packages")
    d.add_argument("--dry-run", **dry)

    r = sub.add_parser("restore", help="re-enable packages disabled by `clean disable`")
    r.add_argument("target", nargs="?", default="all", help="logs/<stamp>-disabled.txt, or 'all' (default)")
    r.add_argument("--dry-run", action="store_true", help="list what would be re-enabled")

    v = sub.add_parser("review", help="stream images to the local classifier (needs: pip install .[review])")
    v.add_argument("--out", required=True, help="output CSV (path, bytes, mtime only)")
    v.add_argument("--cache", help="cache database (default: <root>/reports/review-cache.db)")
    v.add_argument("--near-dups", help="optional CSV for near-duplicate pairs")
    v.add_argument("--blur", help="optional CSV for blurry photos")
    return p


def _lists(args) -> Optional[Path]:
    return Path(args.lists) if args.lists else None


def main(argv: Optional[List[str]] = None, adb: Optional[Adb] = None) -> int:
    args = build_parser().parse_args(argv)
    root = Path(args.root)
    try:
        if args.cmd == "review-list":
            from .report import latest_report
            from .reviewlist import build_review
            report = Path(args.report) if args.report else latest_report(root)
            n, total = build_review(report, Path(args.candidates) if args.candidates else None)
            print(f"review list: {n} files, {total / 1048576:.0f} MB -> {report / 'review.csv'}")
            return 0

        adb = adb or make_adb(args)
        if args.cmd == "connect":
            print(adb.serial)
        elif args.cmd == "scan":
            from .scan import run_scan
            run_scan(adb, root, _lists(args))
        elif args.cmd == "dupes":
            from .dupes import run_dupes
            from .report import latest_report
            run_dupes(adb, latest_report(root))
        elif args.cmd == "clean":
            from . import clean
            logs = root / "logs"
            dry = args.dry_run
            if dry:
                print("DRY RUN: nothing will be changed")
            if args.action == "caches":
                clean.clean_caches(adb, logs, dry)
            elif args.action == "files":
                clean.clean_files(adb, args.list, logs, dry)
            elif args.action == "move":
                clean.clean_move(adb, args.list, args.dest, logs, dry)
            else:
                from .lists import default_lists_dir
                clean.clean_disable(adb, args.packages, _lists(args) or default_lists_dir(), logs, dry)
        elif args.cmd == "restore":
            from .restore import restore
            restore(adb, args.target, root / "logs", args.dry_run)
        elif args.cmd == "review":
            try:
                from .review import run_review
            except ImportError as e:
                print(f"The review command needs extra packages ({e}).\nInstall them with: pip install .[review]",
                      file=sys.stderr)
                return 2
            cache = args.cache or str(root / "reports" / "review-cache.db")
            Path(cache).parent.mkdir(parents=True, exist_ok=True)
            counts = run_review(adb, args.out, cache, near_dups_csv=args.near_dups, blur_csv=args.blur)
            print(f"review candidates -> {args.out}: {counts}")
        return 0
    except AdbError as e:
        print(str(e), file=sys.stderr)
        return 1
    except Refused as e:
        print(e)
        return 1
    except OSError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())

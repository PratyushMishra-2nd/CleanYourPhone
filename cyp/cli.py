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
    f = cs.add_parser("files", help="delete the phone paths listed in a file (ID documents are kept out automatically)")
    f.add_argument("--no-id-guard", action="store_true",
                   help="skip reading the listed images for ID documents (Aadhaar, PAN, passport...) before deleting")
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

    ix = sub.add_parser("index", help="list every file on the phone into a local index (metadata only)")
    ix.add_argument("--db", help="index file (default: <root>/reports/index.db)")
    ix.add_argument("--import-review", metavar="REVIEW_CACHE_DB", help="tag files flagged in the review cache `review`")
    ix.add_argument("--near-dups", metavar="CSV", help="tag near-duplicates (all but the first of each group)")
    ix.add_argument("--blur", metavar="CSV", help="tag blurry photos")

    fd = sub.add_parser("find", help="query the index (read-only); --out writes a list for `clean files`")
    fd.add_argument("--db", help="index file (default: <root>/reports/index.db)")
    fd.add_argument("--since", metavar="DUR|DATE", help="modified within 30d, 2w, 6m, 1y or since YYYY-MM-DD")
    fd.add_argument("--before", metavar="DUR|DATE", help="modified longer ago than 30d, 6m... or before YYYY-MM-DD")
    fd.add_argument("--app", action="append", default=[], help="whatsapp, telegram, camera, screenshots... (repeatable)")
    fd.add_argument("--kind", action="append", default=[], help="image, video, audio, document, archive, apk, other (repeatable)")
    fd.add_argument("--in", dest="prefix", action="append", default=[], metavar="PATH", help="/sdcard/... prefix (repeatable)")
    fd.add_argument("--name", help="glob on the file name, case-insensitive, e.g. 'IMG_*.jpg'")
    fd.add_argument("--min-size", help="e.g. 10M, 1G")
    fd.add_argument("--max-size", help="e.g. 500K")
    fd.add_argument("--tag", action="append", default=[], help="required tag; trailing * allowed (repeatable)")
    fd.add_argument("--not-tag", action="append", default=[], help="excluded tag; trailing * allowed (repeatable)")
    fd.add_argument("--stale-ok", action="store_true", help="do not warn when the index is older than 24h")
    fd.add_argument("--group-by", choices=["app", "kind", "folder", "month", "tag"], help="summary table by MB")
    fd.add_argument("--top", type=int, metavar="N", help="only the largest N files")
    fd.add_argument("--sort", choices=["size", "date"], default="size")
    fd.add_argument("--out", metavar="LIST", help="write matching paths for `cyp clean files`")
    fd.add_argument("--check-content", action="store_true",
                    help="first read the matching images (only those, each at most once) so content tags like "
                         "document / id-* are complete; needs the phone and pip install .[review]")

    td = sub.add_parser("tag-docs", help="tag document scans and ID documents in the index (local OCR, no text stored)")
    td.add_argument("--db", help="index file (default: <root>/reports/index.db)")
    td.add_argument("--folders", nargs="+", help="phone folders to look at (default: the module's choice)")

    sub.add_parser("wa-chats", help="WhatsApp storage per chat, largest first")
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

        if args.cmd == "find":
            from .find import FindError, run_find
            db = args.db or str(root / "reports" / "index.db")
            filters = dict(since=args.since, before=args.before, apps=args.app, kinds=args.kind,
                           prefixes=args.prefix, name=args.name, min_size=args.min_size, max_size=args.max_size,
                           tags=args.tag, not_tags=args.not_tag)
            if args.check_content:
                from .find import image_targets
                from .idguard import GuardUnavailable, check_content
                try:
                    targets = image_targets(db, **filters)
                    print(f"reading content of {len(targets)} matching images (only these)...")
                    check_content(adb or make_adb(args), db, targets)
                except (GuardUnavailable, FindError) as e:
                    print(f"error: {e}", file=sys.stderr)
                    return 2
            try:
                return run_find(db, group_by=args.group_by, top=args.top, out=args.out, sort=args.sort,
                                stale_ok=args.stale_ok, since=args.since, before=args.before, apps=args.app,
                                kinds=args.kind, prefixes=args.prefix, name=args.name, min_size=args.min_size,
                                max_size=args.max_size, tags=args.tag, not_tags=args.not_tag)
            except FindError as e:
                print(f"error: {e}", file=sys.stderr)
                return 2

        adb = adb or make_adb(args)
        if args.cmd == "connect":
            print(adb.serial)
        elif args.cmd == "scan":
            from .scan import run_scan
            run_scan(adb, root, _lists(args))
        elif args.cmd == "index":
            from .index import build_index
            db = args.db or str(root / "reports" / "index.db")
            r = build_index(adb, db, review_db=args.import_review, near_dups_csv=args.near_dups, blur_csv=args.blur)
            print(f"indexed {r['files']} files, {r['bytes'] / 1048576:,.0f} MB ({r['removed']} stale removed) -> {db}")
            for k in ("review", "near-dup", "blurry"):
                if k in r:
                    print(f"  tagged {r[k]} files {k}")
        elif args.cmd == "tag-docs":
            try:
                from .tags.docs import tag_documents
            except ImportError as e:
                print(f"tag-docs needs the document tagger, which is not available here ({e}).\n"
                      "Update the repo, and install the review extras: pip install .[review]", file=sys.stderr)
                return 2
            db = args.db or str(root / "reports" / "index.db")
            res = tag_documents(adb, db, folders=args.folders)
            print(f"tag-docs: {res}")
        elif args.cmd == "wa-chats":
            try:
                from .whatsapp import chat_storage
            except ImportError as e:
                print(f"wa-chats needs the WhatsApp module, which is not available here ({e}).\n"
                      "Update the repo (git pull).", file=sys.stderr)
                return 2
            print("Heads-up: WhatsApp will open on the phone, go to Storage > Free up storage > See all, and\n"
                  "scroll by itself for 1-3 minutes, then go back. It only reads the screen; nothing is deleted.\n"
                  "Don't touch the phone until it finishes. Unlock WhatsApp first if it has a fingerprint lock.",
                  file=sys.stderr, flush=True)
            chats = sorted(chat_storage(adb), key=lambda c: -(c.get("size_bytes") or 0))
            print(f"{'size':>10}  chat")
            for c in chats:
                b = c.get("size_bytes") or 0
                print(f"{c.get('size_text') or f'{b / 1048576:,.1f} MB':>10}  {c.get('name', '?')}")
            print(f"total: {len(chats)} chats, {sum(c.get('size_bytes') or 0 for c in chats) / 1048576:,.0f} MB")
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
                lst = args.list
                if not args.no_id_guard:
                    from .idguard import GuardUnavailable, guard
                    paths = clean.read_list(lst)
                    clean.check_paths(paths)
                    try:
                        keep, removed = guard(adb, str(root / "reports" / "index.db"), paths)
                    except GuardUnavailable as e:
                        print(f"Refusing: the ID guard could not check the images in this list ({e}).\n"
                              "Fix that, or pass --no-id-guard if you are sure there are no ID documents.",
                              file=sys.stderr)
                        return 2
                    if removed:
                        from .report import log_stamp
                        logs.mkdir(parents=True, exist_ok=True)
                        lst = str(logs / f"{log_stamp()}-guarded-list.txt")
                        with open(lst, "w", encoding="utf-8", newline="\n") as fh:
                            fh.writelines(p + "\n" for p in keep)
                clean.clean_files(adb, lst, logs, dry)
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

"""`cyp find`: query the local phone index (cyp/indexdb.py). Read-only: never touches the phone, never deletes.

`--out list.txt` writes matching paths, one per line, for `cyp clean files` (which stays the only delete path).
Paths `clean.path_problem()` refuses are left out of the list and counted.
Durations: Nd days, Nw weeks, Nm months (30 days), Ny years (365 days). Dates: YYYY-MM-DD (local midnight).
Sizes: bytes, or K/M/G (1024-based), e.g. 10M, 1.5G.
"""
from __future__ import annotations

import fnmatch
import re
import sqlite3
import time
from datetime import datetime
from pathlib import Path
from typing import List, Optional, Sequence

from .clean import path_problem
from .indexdb import connect, get_meta

MB = 1048576
STALE_AFTER = 24 * 3600
GROUPS = ("app", "kind", "folder", "month", "tag")
_UNIT = {"d": 86400, "w": 7 * 86400, "m": 30 * 86400, "y": 365 * 86400}


class FindError(ValueError):
    pass


def parse_when(s: str, now: Optional[float] = None) -> int:
    """'30d' -> unix time that long ago; 'YYYY-MM-DD' -> local midnight of that date."""
    now = time.time() if now is None else now
    m = re.fullmatch(r"(\d+)([dwmy])", s.strip().lower())
    if m:
        return int(now - int(m.group(1)) * _UNIT[m.group(2)])
    try:
        return int(datetime.strptime(s.strip(), "%Y-%m-%d").timestamp())
    except ValueError:
        raise FindError(f"bad duration or date {s!r}: use 30d, 2w, 6m, 1y or YYYY-MM-DD")


def parse_size(s: str) -> int:
    m = re.fullmatch(r"(\d+(?:\.\d+)?)\s*([kmgKMG]?)[bB]?", s.strip())
    if not m:
        raise FindError(f"bad size {s!r}: use bytes or 500K, 10M, 1.5G")
    return int(float(m.group(1)) * {"": 1, "k": 1024, "m": MB, "g": MB * 1024}[m.group(2).lower()])


def _like(pattern: str) -> tuple[str, str]:
    """tag pattern with optional trailing * -> (LIKE pattern, ESCAPE-aware)."""
    esc = lambda t: t.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    p = pattern.lower()
    return (esc(p[:-1]) + "%") if p.endswith("*") else esc(p)


def _under(prefixes) -> tuple[str, list]:
    """SQL for 'path is one of these folders or inside them' (a prefix never matches a sibling like /Download2)."""
    parts, a = [], []
    for p in prefixes:
        p = p.rstrip("/")
        parts.append("(path = ? OR substr(path, 1, ?) = ?)")
        a += [p, len(p) + 1, p + "/"]
    return "(" + " OR ".join(parts) + ")", a


def build_where(*, since=None, before=None, apps=(), kinds=(), prefixes=(), not_prefixes=(), name=None,
                min_size=None, max_size=None, tags=(), not_tags=(), now=None) -> tuple[str, list]:
    w, a = [], []
    if since:
        w.append("mtime >= ?"); a.append(parse_when(since, now))
    if before:
        w.append("mtime < ?"); a.append(parse_when(before, now))
    for col, vals in (("app", apps), ("kind", kinds)):
        if vals:
            w.append(f"{col} IN ({','.join('?' * len(vals))})"); a += [v.lower() for v in vals]
    if prefixes:
        sql, args = _under(prefixes)
        w.append(sql); a += args
    if not_prefixes:
        sql, args = _under(not_prefixes)
        w.append("NOT " + sql); a += args
    if name:
        w.append("globmatch(?, path)"); a.append(name.lower())
    if min_size is not None:
        w.append("size >= ?"); a.append(parse_size(min_size))
    if max_size is not None:
        w.append("size <= ?"); a.append(parse_size(max_size))
    for t in tags:
        w.append("EXISTS (SELECT 1 FROM tags t WHERE t.path = files.path AND t.tag LIKE ? ESCAPE '\\')"); a.append(_like(t))
    for t in not_tags:
        w.append("NOT EXISTS (SELECT 1 FROM tags t WHERE t.path = files.path AND t.tag LIKE ? ESCAPE '\\')"); a.append(_like(t))
    return (" WHERE " + " AND ".join(w)) if w else "", a


def _open(db: str) -> sqlite3.Connection:
    con = connect(db)
    con.create_function("globmatch", 2, lambda pat, path: int(fnmatch.fnmatchcase(path.rsplit("/", 1)[-1].lower(), pat)))
    return con


def _fmt_mb(n: int) -> str:
    return f"{n / MB:,.1f}"


def run_find(db: str, *, group_by: Optional[str] = None, top: Optional[int] = None, out: Optional[str] = None,
             sort: str = "size", stale_ok: bool = False, now: Optional[float] = None, **filters) -> int:
    if group_by and group_by not in GROUPS:
        raise FindError(f"--group-by must be one of {', '.join(GROUPS)}")
    now = time.time() if now is None else now
    if not Path(db).exists():
        print("No index yet: run `cyp index` first.")
        return 1
    con = _open(db)
    try:
        last = get_meta(con, "last_index_at")
        if not last:
            print("No index yet: run `cyp index` first.")
            return 1
        if not stale_ok and now - int(last) > STALE_AFTER:
            hours = int((now - int(last)) // 3600)
            print(f"warning: index is {hours}h old; run `cyp index` for current results (--stale-ok hides this).")
        where, args = build_where(now=now, **filters)
        n, total = con.execute(f"SELECT COUNT(*), COALESCE(SUM(size),0) FROM files{where}", args).fetchone()

        if group_by:
            _print_groups(con, group_by, where, args)
        else:
            order = "mtime DESC, size DESC" if sort == "date" else "size DESC, path"
            limit = top if top is not None else (None if out else 50)
            sql = f"SELECT path, size, mtime FROM files{where} ORDER BY {order}" + (f" LIMIT {int(limit)}" if limit is not None else "")
            rows = con.execute(sql, args).fetchall()
            if not out:
                for p, s, m in rows:
                    print(f"{_fmt_mb(s):>10} MB  {datetime.fromtimestamp(m):%Y-%m-%d}  {p}")
                if limit is not None and n > len(rows):
                    print(f"... showing {len(rows)} of {n}; use --top, --group-by or --out")
            else:
                ok, refused = [], 0
                for p, s, m in rows:
                    if path_problem(p) or "\n" in p:
                        refused += 1
                    else:
                        ok.append(p)
                Path(out).parent.mkdir(parents=True, exist_ok=True)
                Path(out).write_text("".join(p + "\n" for p in ok), encoding="utf-8")
                print(f"wrote {len(ok)} paths to {out} for `cyp clean files`; excluded {refused} refused by the safety rules")
        print(f"total: {n} files, {_fmt_mb(total)} MB")
        return 0
    finally:
        con.close()


def _print_groups(con, group_by, where, args) -> None:
    if group_by == "tag":
        sql = (f"SELECT COALESCE(t.tag,'(none)') k, COUNT(*), COALESCE(SUM(files.size),0) s FROM files "
               f"LEFT JOIN tags t ON t.path = files.path{where} GROUP BY k ORDER BY s DESC, k")
    else:
        expr = "strftime('%Y-%m', mtime, 'unixepoch', 'localtime')" if group_by == "month" else group_by
        order = "k DESC" if group_by == "month" else "s DESC, k"  # months read best newest-first
        sql = f"SELECT {expr} k, COUNT(*), COALESCE(SUM(size),0) s FROM files{where} GROUP BY k ORDER BY {order}"
    rows = con.execute(sql, args).fetchall()
    print(f"{'files':>8} {'MB':>12}  {group_by}")
    for k, c, s in rows:
        print(f"{c:>8} {_fmt_mb(s):>12}  {k}")


def image_targets(db: str, *, now: Optional[float] = None, **filters) -> List[str]:
    """Images matching every filter except content tags (--tag/--not-tag): what --check-content must read
    so that content-tag filters give a complete answer. Never the whole library unless asked."""
    filters = {k: v for k, v in filters.items() if k not in ("tags", "not_tags")}
    kinds = [k for k in (filters.pop("kinds", None) or []) if k] or ["image"]
    if "image" not in [k.lower() for k in kinds]:
        return []
    where, args = build_where(now=time.time() if now is None else now, kinds=["image"], **filters)
    con = _open(db)
    try:
        return [p for (p,) in con.execute(f"SELECT path FROM files{where}", args)]
    finally:
        con.close()

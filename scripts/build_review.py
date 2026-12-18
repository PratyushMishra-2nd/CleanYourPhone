"""Merge big files + classifier picks into one neutral review list.

Every row looks the same (path, size, date). The user decides keep/delete per row.
Writes <report>/review.csv and <report>/review.md.

usage: python -I build_review.py <report_dir> [review_candidates.csv]
"""
import csv
import os
import sys
from datetime import datetime


def load_big(path):
    rows = {}
    if os.path.exists(path):
        for line in open(path, encoding="utf-8"):
            parts = line.rstrip("\n").split("|", 2)
            if len(parts) == 3 and parts[0].isdigit() and "/Databases/" not in parts[2]:
                rows[norm(parts[2])] = (int(parts[0]), int(parts[1]))
    return rows


def norm(p):
    for pre in ("/storage/emulated/0/", "/sdcard/"):
        if p.startswith(pre):
            return "/sdcard/" + p[len(pre):]
    return p


def main(report, cand=None):
    rows = load_big(os.path.join(report, "big-files.txt"))
    if cand and os.path.exists(cand):
        for r in csv.DictReader(open(cand, encoding="utf-8")):
            rows.setdefault(norm(r["phone_path"]), (int(r["bytes"]), int(r["mtime"])))

    ordered = sorted(rows.items(), key=lambda kv: (os.path.dirname(kv[0]), -kv[1][0]))
    with open(os.path.join(report, "review.csv"), "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["n", "phone_path", "size_mb", "date", "decision"])
        for i, (p, (s, t)) in enumerate(ordered, 1):
            w.writerow([i, p, f"{s / 1048576:.1f}", datetime.fromtimestamp(t).date(), ""])

    total = sum(s for s, _ in rows.values())
    with open(os.path.join(report, "review.md"), "w", encoding="utf-8") as fh:
        fh.write(f"# Files to review\n\n{len(rows)} files, {total / 1048576:.0f} MB. "
                 "Nothing here is deleted unless you mark it.\n\n| # | File | Size | Date |\n|---|---|---|---|\n")
        for i, (p, (s, t)) in enumerate(ordered, 1):
            fh.write(f"| {i} | `{p}` | {s / 1048576:.1f} MB | {datetime.fromtimestamp(t).date()} |\n")
    print(f"review list: {len(rows)} files, {total / 1048576:.0f} MB -> {report}/review.csv")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else None)

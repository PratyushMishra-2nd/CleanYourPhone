"""Near-duplicate grouping with a 64-bit dHash (cv2/numpy only)."""
from __future__ import annotations

import csv
from collections import defaultdict

MAX_DISTANCE = 6


def dhash(gray) -> int:
    """64-bit difference hash of a grayscale uint8 image."""
    import cv2
    small = cv2.resize(gray, (9, 8), interpolation=cv2.INTER_AREA)
    bits = (small[:, 1:] > small[:, :-1]).flatten()
    v = 0
    for b in bits:
        v = (v << 1) | int(b)
    return v


def hamming(a: int, b: int) -> int:
    return bin(a ^ b).count("1")


def group(items: list[tuple[str, int]], max_dist: int = MAX_DISTANCE) -> list[list[str]]:
    """items: (key, hash). Returns groups (size >= 2) of keys within max_dist bits.

    Pigeonhole: with max_dist differing bits split into max_dist+1 chunks, at least one
    chunk is identical, so only images sharing a chunk value need comparing.
    """
    n = len(items)
    parent = list(range(n))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    k = max_dist + 1
    bounds = [(i * 64 // k, (i + 1) * 64 // k) for i in range(k)]
    for ci, (lo, hi) in enumerate(bounds):
        mask = (1 << (hi - lo)) - 1
        buckets = defaultdict(list)
        for idx, (_, h) in enumerate(items):
            buckets[(h >> lo) & mask].append(idx)
        for members in buckets.values():
            for i in range(len(members)):
                a = members[i]
                for j in range(i + 1, len(members)):
                    b = members[j]
                    ra, rb = find(a), find(b)
                    if ra != rb and hamming(items[a][1], items[b][1]) <= max_dist:
                        parent[rb] = ra
    groups = defaultdict(list)
    for i in range(n):
        groups[find(i)].append(items[i][0])
    return [g for g in groups.values() if len(g) > 1]


def _rank(path: str, size: int):
    parts = path.split("/")
    tier = 0 if "DCIM" in parts else 1 if "Pictures" in parts else 2
    return (tier, -size, path)


def write_near_dups_csv(path: str, rows: dict[str, tuple[int, int, int]]) -> int:
    """rows: phone_path -> (bytes, mtime, dhash). Returns number of groups written."""
    groups = group([(p, v[2]) for p, v in sorted(rows.items())])
    ordered = [sorted(g, key=lambda p: _rank(p, rows[p][0])) for g in groups]
    ordered.sort(key=lambda g: g[0])
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["group_id", "phone_path", "bytes", "mtime"])
        for gid, g in enumerate(ordered, 1):
            for p in g:
                w.writerow([gid, p, rows[p][0], rows[p][1]])
    return len(ordered)

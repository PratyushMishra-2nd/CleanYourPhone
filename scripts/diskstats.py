"""Parse `adb shell dumpsys diskstats` from stdin: per-app sizes and total cache.

usage: adb shell dumpsys diskstats | python -I diskstats.py [top_n]
"""
import json
import re
import sys

MB = 1 << 20


def arr(text, key):
    m = re.search(key + r": (\[.*?\])", text)
    return json.loads(m.group(1)) if m else []


def main():
    top = int(sys.argv[1]) if len(sys.argv) > 1 else 15
    t = sys.stdin.read()
    names = [n.strip('"') for n in arr(t, "Package Names")]
    apk, data, cache = arr(t, "App Sizes"), arr(t, "App Data Sizes"), arr(t, "Cache Sizes")
    rows = sorted(zip(names, apk, data, cache), key=lambda r: -(r[1] + r[2]))[:top]
    print(f"{'app':45} {'apk MB':>7} {'data MB':>8} {'cache MB':>9}")
    for n, a, d, c in rows:
        print(f"{n:45} {a // MB:7} {d // MB:8} {c // MB:9}")
    print(f"TOTAL_CACHE_MB {sum(cache) // MB}")
    print("TOP_CACHES " + ", ".join(f"{n}={c // MB}MB" for n, _, _, c in sorted(zip(names, apk, data, cache), key=lambda r: -r[3])[:8]))


if __name__ == "__main__":
    main()

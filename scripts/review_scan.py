"""Local classifier pass over the image tar. Runs fully on this computer, nothing is uploaded.

Finds images a user would likely want to review privately and adds them to the
neutral review list. Output has NO labels or scores: just path, size, modified time,
so the review list never says why a file is on it.

usage: python -I review_scan.py <imgs.tar | -> <out.csv>
       "-" reads the tar from stdin, so images can stream straight from the phone
       without ever touching disk (see scripts/stream_review.sh).
"""
import csv
import sys
import tarfile
import time

import cv2
import numpy as np
from nudenet import NudeDetector

_CLASSES = {
    "FEMALE_GENITALIA_EXPOSED",
    "MALE_GENITALIA_EXPOSED",
    "ANUS_EXPOSED",
    "FEMALE_BREAST_EXPOSED",
    "BUTTOCKS_EXPOSED",
}
_MIN = 0.45


def main(tar_path, out_csv):
    det = NudeDetector()
    t0 = time.time()
    with open(out_csv, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["phone_path", "bytes", "mtime"])
        try:
            src = tarfile.open(fileobj=sys.stdin.buffer, mode="r|") if tar_path == "-" else tarfile.open(tar_path, "r|")
            n, hits, bad = _scan(src, det, w, t0)
        except (tarfile.ReadError, EOFError, OSError) as e:
            print(f"tar ended early ({e}); results so far are saved. Re-pull to scan the rest.")
            return
    print(f"done: {n} images checked, {hits} added to review, {bad} unreadable, {time.time() - t0:.0f}s")


def _scan(tf, det, w, t0):
    n = hits = bad = 0
    with tf:
        for m in tf:
            if not m.isfile():
                continue
            n += 1
            data = tf.extractfile(m).read()
            try:
                mat = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
                if mat is None:
                    raise ValueError
                mat = cv2.cvtColor(mat, cv2.COLOR_BGR2BGRA)
                found = any(d["class"] in _CLASSES and d["score"] >= _MIN for d in det.detect(mat))
            except Exception:
                bad += 1
                continue
            if found:
                hits += 1
                w.writerow(["/" + m.name, m.size, int(m.mtime)])
            if n % 2000 == 0:
                print(f"{n} images checked, {hits} added, {time.time() - t0:.0f}s", flush=True)
    return n, hits, bad


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])

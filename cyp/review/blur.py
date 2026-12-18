"""Blur / pocket-shot detection: variance of the Laplacian on the downscaled gray image."""
from __future__ import annotations

import csv

BLUR_THRESHOLD = 60.0


def laplacian_var(gray) -> float:
    import cv2
    return float(cv2.Laplacian(gray, cv2.CV_64F).var())


def write_blur_csv(path: str, rows, threshold: float = BLUR_THRESHOLD) -> int:
    """rows: iterable of (phone_path, bytes, mtime, blur). Writes those below threshold."""
    n = 0
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["phone_path", "bytes", "mtime"])
        for p, b, m, bl in sorted(rows):
            if bl is not None and bl < threshold:
                w.writerow([p, b, m])
                n += 1
    return n

"""NudeNet detection with downscaling and automatic ONNX Runtime provider choice.

The detector returns only a boolean; class names and scores never leave this module.
"""
from __future__ import annotations

_CLASSES = {
    "FEMALE_GENITALIA_EXPOSED",
    "MALE_GENITALIA_EXPOSED",
    "ANUS_EXPOSED",
    "FEMALE_BREAST_EXPOSED",
    "BUTTOCKS_EXPOSED",
}
_MIN = 0.45


def decode(data: bytes):
    """bytes -> BGR matrix, or None if unreadable."""
    import cv2
    import numpy as np
    return cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)


def downscale(mat, max_side: int):
    import cv2
    h, w = mat.shape[:2]
    s = max(h, w)
    if max_side and s > max_side:
        f = max_side / s
        mat = cv2.resize(mat, (max(1, round(w * f)), max(1, round(h * f))), interpolation=cv2.INTER_AREA)
    return mat


def pick_providers() -> list[str]:
    try:
        import onnxruntime as ort
        avail = set(ort.get_available_providers())
    except Exception:
        return ["CPUExecutionProvider"]
    order = ["CUDAExecutionProvider", "DmlExecutionProvider", "CoreMLExecutionProvider"]
    return [p for p in order if p in avail] + ["CPUExecutionProvider"]


def _make_nudenet(providers: list[str]):
    from nudenet import NudeDetector
    try:
        return NudeDetector(providers=providers)
    except TypeError:
        return NudeDetector()  # older NudeNet without a providers argument


class Detector:
    """Callable: BGR image -> bool (True when the image should go on the review list)."""

    def __init__(self):
        import cv2
        self._cv2 = cv2
        providers = pick_providers()
        try:
            self._det = _make_nudenet(providers)
            self._warm()
        except Exception:
            if providers == ["CPUExecutionProvider"]:
                raise
            self._det = _make_nudenet(["CPUExecutionProvider"])

    def _warm(self):
        import numpy as np
        self._det.detect(np.zeros((64, 64, 4), np.uint8))

    def __call__(self, bgr) -> bool:
        bgra = self._cv2.cvtColor(bgr, self._cv2.COLOR_BGR2BGRA)
        try:
            found = self._det.detect(bgra)
        except Exception:
            # provider failed at run time: rebuild on CPU once and retry
            self._det = _make_nudenet(["CPUExecutionProvider"])
            found = self._det.detect(bgra)
        return any(d["class"] in _CLASSES and d["score"] >= _MIN for d in found)


def load_detector() -> Detector:
    return Detector()

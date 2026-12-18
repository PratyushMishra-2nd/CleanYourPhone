"""Local image review pipeline. Heavy deps (nudenet, cv2, numpy) are imported lazily."""
from .stream import run_review

__all__ = ["run_review"]

"""Read WhatsApp's own per-chat storage list ("Free up storage" / "Manage storage") over ADB. Read-only.

Without root, WhatsApp's chat database is encrypted, so no tool can map a media file to its chat.
WhatsApp itself can: its Storage screen lists every chat with the space its media uses. This module
opens that screen, reads it with `uiautomator dump`, scrolls to the end, and goes back. It never taps
anything except the button that opens the list, and never deletes.

Works for WhatsApp (com.whatsapp) and WhatsApp Business (com.whatsapp.w4b). If WhatsApp has its own
fingerprint/PIN lock on, the user must unlock it first; we never try to get past it.
"""
from __future__ import annotations

import html
import re
import time
from typing import Dict, List, Optional, Tuple

from .adb import Adb, AdbError

DUMP = "/data/local/tmp/cyp-ui.xml"
STORAGE_ACTIVITY = ".settings.ui.SettingsDataUsageActivity"
OPEN_LIST_TEXTS = ("Free up storage", "Manage storage")
NAME_ID = "storage_usage_chat_contact_name"
SIZE_ID = "storage_usage_chat_used_space"
# The overview shows only the top chats; "See all" opens the full list. Matched ONLY by this exact
# resource-id: the same screen has "Clear all app data" and other destructive rows nearby.
SEE_ALL_ID = "storage_usage_see_all_button"

_NODE = re.compile(r"<node\b[^>]*>")
_ATTR = re.compile(r'(\w[\w-]*)="([^"]*)"')
_BOUNDS = re.compile(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]")
_UNITS = {"B": 1, "KB": 1 << 10, "MB": 1 << 20, "GB": 1 << 30, "TB": 1 << 40}


class WhatsAppLocked(AdbError):
    pass


def parse_size(text: str) -> int:
    """'3.1 GB' / '958.2 MB' / '0 kB' -> bytes (approximate; WhatsApp rounds)."""
    m = re.match(r"\s*([\d.,]+)\s*([kKMGT]?B)\s*$", text.replace(" ", " ").replace("\xa0", " "))
    if not m:
        return 0
    return int(float(m.group(1).replace(",", "")) * _UNITS[m.group(2).upper()])


def nodes(xml: str) -> List[Dict[str, str]]:
    out = []
    for tag in _NODE.findall(xml):
        a = dict(_ATTR.findall(tag))
        a["text"] = html.unescape(a.get("text", ""))
        out.append(a)
    return out


def center(bounds: str) -> Optional[Tuple[int, int]]:
    m = _BOUNDS.search(bounds or "")
    if not m:
        return None
    x1, y1, x2, y2 = map(int, m.groups())
    return (x1 + x2) // 2, (y1 + y2) // 2


def parse_chats(xml: str) -> List[Tuple[str, str]]:
    """(name, size_text) pairs in screen order.

    A name is paired only with the size on the same row (vertical centres within 60 px), so a row cut
    off at the screen edge (name visible, size not, or the reverse) is skipped instead of shifting
    every later pair.
    """
    names, sizes = [], []
    for n in nodes(xml):
        rid = n.get("resource-id", "")
        c = center(n.get("bounds", ""))
        if c is None:
            continue
        if rid.endswith(NAME_ID):
            names.append((c[1], n["text"]))
        elif rid.endswith(SIZE_ID):
            sizes.append((c[1], n["text"]))
    pairs = []
    for y, name in names:
        best = min(sizes, key=lambda s: abs(s[0] - y), default=None)
        if best is not None and abs(best[0] - y) <= 60:
            pairs.append((name, best[1]))
    return pairs


def _dump(adb: Adb) -> str:
    return adb.shell(f"uiautomator dump {DUMP} >/dev/null 2>&1; cat {DUMP}; rm -f {DUMP}")


def _screen_size(adb: Adb) -> Tuple[int, int]:
    out = adb.shell("wm size").strip()
    m = re.search(r"(\d+)x(\d+)", out.splitlines()[-1] if out else "")
    return (int(m.group(1)), int(m.group(2))) if m else (1080, 2400)


def chat_storage(adb: Adb, package: str = "com.whatsapp", max_scrolls: int = 60, pause: float = 1.2) -> List[dict]:
    """Every chat with the space its media uses, biggest first: [{name, size_text, size_bytes}]."""
    adb.shell(f"am start -n {package}/{STORAGE_ACTIVITY}")
    time.sleep(2.5)
    xml = _dump(adb)
    if "Unlock to use WhatsApp" in xml or "Touch the fingerprint sensor" in xml:
        raise WhatsAppLocked("WhatsApp is locked with its own fingerprint/PIN. Unlock it on the phone, then run again.")
    target = next((n for n in nodes(xml) if n["text"] in OPEN_LIST_TEXTS), None)
    if not target or not center(target.get("bounds", "")):
        raise AdbError("Could not find WhatsApp's 'Free up storage' / 'Manage storage' button on screen.")
    x, y = center(target["bounds"])
    adb.shell(f"input tap {x} {y}")
    time.sleep(3)

    w, h = _screen_size(adb)
    seen: Dict[str, str] = {}
    order: List[str] = []

    def collect(xml: str) -> int:
        new = 0
        for name, size in parse_chats(xml):
            if name not in seen:
                seen[name] = size
                order.append(name)
                new += 1
        return new

    swipe = f"input swipe {w // 2} {int(h * 0.80)} {w // 2} {int(h * 0.30)} 350"
    backs = 2
    for _ in range(4):  # find "See all" below the top chats (absent when there are only a few chats)
        xml = _dump(adb)
        collect(xml)  # the overview's top chats count too
        btn = next((n for n in nodes(xml) if n.get("resource-id", "").endswith("/" + SEE_ALL_ID)), None)
        if btn and center(btn.get("bounds", "")):
            bx, by = center(btn["bounds"])
            adb.shell(f"input tap {bx} {by}")
            time.sleep(2.5)
            backs = 3
            break
        adb.shell(swipe)
        time.sleep(pause)
    still = 0
    try:
        for _ in range(max_scrolls):
            new = collect(_dump(adb))
            still = still + 1 if new == 0 else 0
            if still >= 2:
                break
            adb.shell(swipe)
            time.sleep(pause)
    finally:
        for _ in range(backs):
            adb.shell("input keyevent KEYCODE_BACK")
            time.sleep(0.5)

    rows = [{"name": n, "size_text": seen[n], "size_bytes": parse_size(seen[n])} for n in order]
    rows.sort(key=lambda r: -r["size_bytes"])
    return rows

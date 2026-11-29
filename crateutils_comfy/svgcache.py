"""Browser-rendered SVG cache and the render requests the SVG node waits on.

The browser is the only renderer (an SVGs Inkscape features -- gradients, filters,
masks, text -- need a real SVG engine). The frontend draws the page to a canvas,
POSTs the PNG to a route, and this module stores it under ComfyUI's temp folder
keyed by file content plus the page and size that were drawn. The node loads that
PNG through the pack's own PNG-to-tensor helper, so the preview and the output are
the same pixels by construction.

The key format is shared with ``web/crateutils_comfy.js``; change one, change the
other. Keeping it a plain string (no JSON, no hashing of parameters) makes the two
sides easy to keep identical during a review.
"""

from __future__ import annotations

import hashlib
import os
import re
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path

MAX_SVG_BYTES = 32 * 1024 * 1024
MAX_PNG_BYTES = 64 * 1024 * 1024
KEEP = 300  # cache entries; the oldest go first once there are more
MAX_AGE = 30 * 24 * 3600  # seconds; a page not drawn for a month is not worth keeping
MAX_PENDING = 16
PENDING_TTL = 120.0  # a request older than this is not answered; the node has given up

BACKGROUNDS = ["transparent", "white", "page colour"]
BACKGROUND_KEY = {"transparent": "transparent", "white": "white", "page colour": "page"}

# How text is drawn. "as drawn" embeds the library fonts in the page before the
# browser draws it, so the picture on the node and the picture in the graph stay
# the same pixels. The key format carries this, and a hash of the font folder, so
# adding or replacing a font redraws the pages that used it.
FONT_MODES = ["as drawn"]
FONT_KEY = {"as drawn": "f0"}

KEY_RE = re.compile(r"^v3_[0-9a-f]{16}_p\d+_l[a-z0-9-]*_\d+x\d+_(transparent|white|page)_f\d+_[0-9a-f]{8}_m[0-9a-f]{8}$")


def cache_dir() -> Path:
    import folder_paths

    d = Path(folder_paths.get_temp_directory()) / "crateutils-svg"
    d.mkdir(parents=True, exist_ok=True)
    return d


def file_hash(path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def label_slug(label: str) -> str:
    """Same rule as ``slugLabel`` in the frontend: "Über uns" -> "ber-uns"."""
    s = re.sub(r"[^a-z0-9]+", "-", (label or "").strip().lower()).strip("-")
    return s[:24] or "x"


def cache_key(digest: str, page: int, page_label: str, width: int, height: int, background: str,
              fonts: str = "as drawn", font_sig: str = "", map_sig: str = "") -> str:
    bg = BACKGROUND_KEY.get(background, "transparent")
    mode = FONT_KEY.get(fonts, FONT_KEY["as drawn"])
    return (f"v3_{digest[:16]}_p{max(1, int(page))}_l{label_slug(page_label)}"
            f"_{int(width)}x{int(height)}_{bg}_{mode}_{_hex8(font_sig)}_m{_hex8(map_sig)}")


def _hex8(value: str) -> str:
    """Eight hex digits, or zeroes: "no folder" and "no map" are both all zeroes."""
    return re.sub(r"[^0-9a-f]", "", (value or "").lower())[:8].ljust(8, "0")


def cache_path(key: str) -> Path:
    if not KEY_RE.match(key):
        raise ValueError(f"not a CrateUtils-Comfy SVG cache key: {key[:60]}")
    return cache_dir() / f"{key}.png"


def prune(keep: int = KEEP) -> int:
    """Drop the oldest entries. Never touches a file that was just written."""
    d = cache_dir()
    files = []
    for p in d.glob("*.png"):
        try:
            st = p.stat()
        except OSError:
            continue
        files.append((st.st_mtime, p))
    files.sort(reverse=True)
    now = time.time()
    removed = 0
    for i, (mtime, p) in enumerate(files):
        if i < keep and now - mtime < MAX_AGE:
            continue
        try:
            p.unlink()
            removed += 1
        except OSError:
            pass
    return removed


def store(key: str, png: bytes) -> Path:
    """Write a rendered page, resolving anyone waiting on it. Raises ValueError on bad input."""
    if not KEY_RE.match(key):
        raise ValueError(f"not a CrateUtils-Comfy SVG cache key: {key[:60]}")
    if not png:
        raise ValueError("the render was empty")
    if len(png) > MAX_PNG_BYTES:
        raise ValueError(f"the render is {len(png) // (1024 * 1024)} MB, over the {MAX_PNG_BYTES // (1024 * 1024)} MB limit")
    if png[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("the render is not a PNG")
    path = cache_path(key)
    tmp = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    tmp.write_bytes(png)
    os.replace(tmp, path)
    resolve(key)
    prune()
    return path


@dataclass
class Render:
    key: str
    path: str
    page: int
    page_label: str
    width: int
    height: int
    background: str
    fonts: str = "as drawn"
    font_map: list = field(default_factory=list)
    created: float = field(default_factory=time.time)
    done: threading.Event = field(default_factory=threading.Event, repr=False)

    def as_request(self) -> dict:
        return {"key": self.key, "path": self.path, "page": self.page, "page_label": self.page_label,
                "width": self.width, "height": self.height, "background": self.background,
                "fonts": self.fonts, "font_map": self.font_map}


_lock = threading.Lock()
_pending: dict[str, Render] = {}


def request(key: str, path: str, page: int, page_label: str, width: int, height: int,
            background: str, fonts: str = "as drawn", font_map=None) -> Render:
    """Register a page to draw, or return the one already registered for this key."""
    now = time.time()
    with _lock:
        for k in [k for k, r in _pending.items() if now - r.created > PENDING_TTL]:
            _pending.pop(k, None)
        r = _pending.get(key)
        if r is None:
            while len(_pending) >= MAX_PENDING:
                oldest = min(_pending.values(), key=lambda x: x.created)
                _pending.pop(oldest.key, None)
            r = Render(key=key, path=str(path), page=int(page), page_label=str(page_label or ""),
                       width=int(width), height=int(height), background=str(background or "transparent"),
                       fonts=str(fonts or "as drawn"), font_map=list(font_map or []))
            _pending[key] = r
        return r


def resolve(key: str) -> None:
    with _lock:
        r = _pending.get(key)
    if r is not None:
        r.done.set()


def wait(key: str, timeout: float) -> Path | None:
    """Block until a browser has drawn this page, or the timeout runs out."""
    with _lock:
        r = _pending.get(key)
    if r is None:
        p = cache_path(key)
        return p if p.is_file() else None
    try:
        r.done.wait(timeout)
    finally:
        with _lock:
            _pending.pop(key, None)
    p = cache_path(key)
    return p if p.is_file() else None


def list_pending() -> list[dict]:
    now = time.time()
    with _lock:
        return [r.as_request() for r in _pending.values() if now - r.created <= PENDING_TTL]

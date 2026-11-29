"""Library fonts the SVG node can draw with.

An SVG loaded through ``<img>`` cannot reach the page's fonts, so the browser
embeds the font bytes *inside* the SVG as a ``data:`` URI before drawing. This
module is the server half of that: it lists the fonts in one folder and hands
back their bytes.

The folder is ``fonts_folder`` in ``<ComfyUI user folder>/crateutils-comfy/config.json``::

    {"fonts_folder": "M:/creative-workspace/fonts"}

Nothing here reads ``allowed_folders``: a font folder is its own grant, scoped to
font files, and must not widen what a workflow may read.

Names come from the font's own ``name`` table, so no metadata file has to be kept
in step. ``fontTools`` is used when it happens to be installed, otherwise a small
stdlib reader is used instead; the pack still has no hard dependency.

``.ttc`` collections are skipped on purpose: CSS cannot address a face inside a
collection, so listing one would promise something the browser cannot do. Name
the collection in the note instead, where the user can see why it is missing.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import struct
from pathlib import Path

from . import paths

MAX_FONT_BYTES = 64 * 1024 * 1024
FONT_SUFFIXES = {".ttf": "font/ttf", ".otf": "font/otf"}
COLLECTION_SUFFIXES = {".ttc", ".otc"}
SKIP_DIRS = {"_incoming"}  # a staging area, not part of the library
NO_FOLDER_OPTION = "(no fonts folder configured)"

# name IDs, from the OpenType `name` table
NAME_FAMILY, NAME_SUBFAMILY, NAME_TYPO_FAMILY, NAME_TYPO_SUBFAMILY = 1, 2, 16, 17

# The style groups the Font node's menu offers, in the order it shows them. The
# names come from the font library's own catalog.json where it has them; a font
# carries no usable style metadata of its own (measured: sFamilyClass is 0 on every
# file in the library, and panose is mostly zeroes).
GROUPS = ["serif", "slab", "sans", "display", "script", "mono", "decorative", "other"]
GROUP_LABELS = {"serif": "Serif", "slab": "Slab", "sans": "Sans", "display": "Display",
                "script": "Script", "mono": "Mono", "decorative": "Decorative", "other": "Other"}
CATALOG_NAME = "catalog.json"

# Only used for fonts the catalog does not know. Deliberately short: a wrong guess
# is worse than "Other", which at least tells the user the library does not say.
GROUP_KEYWORDS = [
    ("mono", ("mono", "code", "console", "courier")),
    ("script", ("script", "brush", "hand", "calligraph", "signature", "vibes", "caveat",
                "pinyon", "luxurious", "great vibes", "dancing")),
    ("slab", ("slab", "rockwell", "arvo", "clarendon")),
    ("serif", ("serif", "garamond", "baskerville", "caslon", "bodoni", "didot", "playfair",
               "cormorant", "fraunces", "georgia", "times", "instrument", "bodoni", "libre")),
    ("display", ("display", "black", "ultra", "bebas", "anton", "staatliches", "russo",
                 "righteous", "impact", "league gothic")),
]


# ---------------------------------------------------------------- the folder


def folder(config_file) -> Path | None:
    """The font folder from the config, or None when it is not set.

    A missing folder is not an error: the node simply keeps the browser's own
    fonts and the warning it already gives.
    """
    return paths.fonts_folder(config_file)


def catalog_categories(root: Path | None) -> tuple[dict[str, str], dict[str, str]]:
    """``({relative file: group}, {family: group})`` from the library's catalog.json.

    The catalog stores absolute paths, so they are made relative to the font folder
    before use. A missing or broken catalog is not an error: the listing falls back
    to guessing from the family name.
    """
    if root is None:
        return {}, {}
    f = root / CATALOG_NAME
    if not f.is_file():
        return {}, {}
    try:
        data = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}, {}
    by_file, by_family = {}, {}
    for entry in data if isinstance(data, list) else []:
        group = str(entry.get("category") or "").strip().lower()
        if group not in GROUP_LABELS:
            continue
        family = " ".join(str(entry.get("family") or "").split()).casefold()
        if family:
            by_family.setdefault(family, group)
        try:
            rel = Path(str(entry.get("path", ""))).resolve().relative_to(root.resolve()).as_posix()
        except (OSError, ValueError):
            continue
        if rel:
            by_file[rel] = group
    return by_file, by_family


def catalog_stamp(root: Path | None) -> str:
    """Changes when catalog.json changes, so the listing is rebuilt without a restart."""
    if root is None:
        return ""
    try:
        st = (root / CATALOG_NAME).stat()
    except OSError:
        return ""
    return f"{st.st_size}:{st.st_mtime_ns}"


def group_for(family: str, rel: str, catalog: tuple[dict, dict]) -> str:
    """The style group of one face.

    The exact file first, then any other face of the same family (so a copy in a
    second folder inherits what the catalog says about its siblings), then the
    family name, then Other. A wrong guess is worse than Other, which at least says
    the library does not know.
    """
    by_file, by_family = catalog
    if rel in by_file:
        return by_file[rel]
    known = by_family.get(" ".join(str(family or "").split()).casefold())
    if known:
        return known
    name = f" {str(family or '').lower()} "
    for group, words in GROUP_KEYWORDS:
        if any(w in name for w in words):
            return group
    return "other"


def group_order() -> dict[str, int]:
    return {g: i for i, g in enumerate(GROUPS)}


def signature(root: Path | None) -> str:
    """A short hash of every font file's name, size and modified time.

    The rendered page depends on which fonts are in the folder, so this goes into
    the SVG cache key: replace a font and every page drawn with it is redrawn
    instead of being served from the cache. Same rule on both sides of the wire --
    ``web/crateutils_comfy.js`` gets this value from ``/svg/fonts``.
    """
    if root is None:
        return ""
    h = hashlib.sha256()
    for p, rel in _walk(root):
        try:
            st = p.stat()
        except OSError:
            h.update(f"{rel}|?|?\n".encode())
            continue
        h.update(f"{rel}|{st.st_size}|{st.st_mtime_ns}\n".encode())
    return h.hexdigest()[:16]


def _walk(root: Path, suffixes=None):
    """Every font file under ``root`` as (path, path relative to root).

    Unreadable subfolders are skipped rather than failing the whole list, and
    ``_incoming``-style staging folders are left out: they hold copies of fonts
    that are already in the library, and serving both would make the browser pick
    between two faces with the same name.
    """
    wanted = FONT_SUFFIXES if suffixes is None else suffixes
    out = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames
                             if not d.startswith((".", "_")) and d not in SKIP_DIRS)
        for name in sorted(filenames):
            p = Path(dirpath) / name
            if p.suffix.lower() in wanted:
                out.append((p, p.relative_to(root).as_posix()))
    return out


def resolve(root: Path | None, rel: str) -> Path:
    """The file ``rel`` names, or ValueError if it is not a font inside the folder."""
    if root is None:
        raise ValueError("No fonts_folder is configured, so there are no library fonts to read.")
    raw = str(rel or "").strip().strip('"').strip("'")
    if not raw:
        raise ValueError("No font file was named.")
    # Treat a backslash as a separator on every platform: a Windows-style path in a
    # request must be refused as a traversal on Linux too, not read as one odd name.
    p = Path(os.path.expandvars(os.path.expanduser(raw.replace("\\", "/"))))
    if p.is_absolute():
        raise ValueError("Font names are relative to the fonts_folder, so an absolute path is not accepted.")
    full = paths._norm(root / p)
    if not paths.inside(full, root):
        # The name is not repeated back: it is untrusted input, and saying where it
        # resolved to would leak the layout this check exists to protect.
        raise ValueError("That path is outside the fonts folder, so it cannot be read.")
    if full.suffix.lower() not in FONT_SUFFIXES:
        raise ValueError("Only .ttf and .otf fonts can be read.")
    return full


# ---------------------------------------------------------------- the listing


def list_fonts(root: Path | None) -> dict:
    """``{"fonts": [...], "signature": ..., "note": ...}`` for the given folder."""
    if root is None:
        return {"fonts": [], "signature": "", "count": 0,
                "note": "No fonts_folder is configured, so there are no library fonts to draw with."}
    if not root.is_dir():
        return {"fonts": [], "signature": "", "count": 0,
                "note": f"The fonts_folder {root} does not exist."}

    sig = signature(root)
    stamp = catalog_stamp(root)
    cached = _CACHE.get(str(root))
    if cached and cached[0] == (sig, stamp):
        return cached[1]

    catalog = catalog_categories(root)
    items, skipped, unreadable, duplicates = [], [], [], []
    seen: dict[tuple, int] = {}
    for p, rel in _walk(root):
        try:
            face = read_face(p)
        except Exception as e:  # a broken font must not hide the working ones
            unreadable.append(f"{rel} ({_short(e)})")
            continue
        face["file"] = rel
        face["label"] = face_label(face)
        face["category"] = group_for(face["family"], rel, catalog)
        try:
            face["bytes"] = p.stat().st_size
        except OSError:
            face["bytes"] = 0
        # The same face can exist in two folders (condensed_display mirrors part of
        # commercial). Two faces with one name would leave the browser choosing
        # between them, so keep the shorter path and say what was left out.
        key = (face["family"].casefold(), face["weight"], face["italic"], tuple(face["weight_range"] or ()))
        if key in seen:
            kept = items[seen[key]]
            if rel.count("/") < kept["file"].count("/"):
                duplicates.append(kept["file"])
                items[seen[key]] = face
            else:
                duplicates.append(rel)
            continue
        seen[key] = len(items)
        items.append(face)

    for _p, rel in _walk(root, suffixes=COLLECTION_SUFFIXES):
        skipped.append(rel)

    note = []
    if not items:
        note.append(f"No .ttf or .otf fonts were found in {root}.")
    if unreadable:
        note.append(f"{len(unreadable)} font file(s) could not be read and are not listed: "
                    + ", ".join(unreadable[:3]) + ("..." if len(unreadable) > 3 else ""))
    if duplicates:
        note.append(f"{len(duplicates)} duplicate face(s) were left out (the same font in a second "
                    f"folder), for example {duplicates[0]}.")
    if skipped:
        note.append(f"{len(skipped)} font collection(s) are not used: CSS cannot pick a face inside a "
                    f".ttc, so {skipped[0]} and others like it are skipped.")

    out = {"fonts": items, "signature": sig, "count": len(items), "note": " ".join(note),
           "groups": groups_payload(items)}
    _CACHE[str(root)] = ((sig, stamp), out)
    return out


def groups_payload(items) -> list[dict]:
    """The groups that actually have faces, in display order, with their faces."""
    by = {}
    for face in items:
        by.setdefault(face.get("category") or "other", []).append(face["label"])
    return [{"key": g, "label": GROUP_LABELS[g], "fonts": by[g]} for g in GROUPS if g in by]


_CACHE: dict[str, tuple[tuple, dict]] = {}


def _short(e: Exception) -> str:
    text = str(e).strip().splitlines()[0] if str(e).strip() else type(e).__name__
    return text[:80]


# ---------------------------------------------------------------- one font


def read_face(path: Path) -> dict:
    """Family, style, weight and so on for one font file, from its name tables."""
    try:
        return _with_fonttools(path)
    except ImportError:
        return _without_fonttools(path)


def _with_fonttools(path: Path) -> dict:
    from io import BytesIO

    from fontTools.ttLib import TTFont

    # Read the bytes ourselves: fontTools opens the file lazily, and a font it
    # cannot parse would leave that handle open.
    f = TTFont(BytesIO(path.read_bytes()), fontNumber=0, lazy=True)
    try:
        family = f["name"].getBestFamilyName() or path.stem
        weight, italic = 400, False
        if "OS/2" in f:
            os2 = f["OS/2"]
            weight = int(getattr(os2, "usWeightClass", 400) or 400)
            italic = bool(int(getattr(os2, "fsSelection", 0) or 0) & 1)
        rng = None
        if "fvar" in f:
            for axis in f["fvar"].axes:
                if axis.axisTag == "wght":
                    rng = [int(round(axis.minValue)), int(round(axis.maxValue))]
                    weight = int(round(axis.defaultValue))
                    break
        return _face(family, weight, italic, rng)
    finally:
        f.close()


# The `name` table's style string is not reliable: Google Fonts' static exports of
# a variable family often still say "Thin" on every file (Montserrat-Black declares
# itself "Montserrat Thin" at weight 900). The weight class and the italic flag are
# what the browser actually matches on, so the label is derived from those.
STYLE_LABELS = [(100, "Thin"), (200, "ExtraLight"), (300, "Light"), (400, "Regular"),
                (500, "Medium"), (600, "SemiBold"), (700, "Bold"), (800, "ExtraBold"),
                (900, "Black")]


def style_label(weight: int, italic: bool, variable: bool = False) -> str:
    if variable:
        return "Variable Italic" if italic else "Variable"
    label = min(STYLE_LABELS, key=lambda x: abs(x[0] - (weight or 400)))[1]
    return f"{label} Italic" if italic else label


def _face(family: str, weight: int, italic: bool, weight_range=None) -> dict:
    weight = int(weight) if weight else 400
    return {"family": _clean(family), "style": style_label(weight, italic, weight_range is not None),
            "weight": weight, "italic": bool(italic), "variable": weight_range is not None,
            "weight_range": weight_range}


def face_label(face: dict) -> str:
    """How one face is named in the Font node's dropdown: "Montserrat — Bold"."""
    style = face.get("style") or "Regular"
    rng = face.get("weight_range")
    if rng:
        style = f"{style} {rng[0]}\u2013{rng[1]}"
    return f"{face.get('family') or '?'} \u2014 {style}"


def face_options(root: Path | None) -> list[str]:
    """Every face in the folder as a dropdown label, sorted the way people look for them."""
    if root is None or not root.is_dir():
        return [NO_FOLDER_OPTION]
    items = list_fonts(root)["fonts"]
    if not items:
        return [NO_FOLDER_OPTION]
    items.sort(key=lambda f: (f["family"].casefold(), f["variable"], f["weight"], f["italic"], f["file"]))
    return [f["label"] for f in items]


def find_face(root: Path | None, label: str) -> dict | None:
    """The face whose dropdown label is ``label``, or None."""
    if root is None or not root.is_dir():
        return None
    wanted = str(label or "").strip()
    for face in list_fonts(root)["fonts"]:
        if face["label"] == wanted:
            return face
    return None


def map_hash(rules) -> str:
    """A short hash of a substitution map, shared by the node and the browser.

    The rendered page depends on which family is replaced with which face, so this
    goes into the SVG cache key: change a rule and the page is drawn again instead
    of being served from the cache.

    FNV-1a rather than sha256 on purpose: the browser has to compute the same value
    synchronously, and ``crypto.subtle`` is async and unavailable on a plain-HTTP
    address. Same canonical form on both sides: sorted ``family=file`` lines, UTF-8.
    """
    lines = sorted(f"{str(r.get('family', '')).strip().lower()}={r.get('file', '')}"
                   for r in (rules or []))
    if not lines:
        return "0" * 8
    h = 2166136261
    for byte in "\n".join(lines).encode("utf-8"):
        h ^= byte
        h = (h * 16777619) & 0xFFFFFFFF
    return f"{h:08x}"


# ---------------------------------------------------------------- substitution
#
# A "rule" replaces every use of one font family with one face. "*" stands for
# every family in the page, and is expanded by the browser, which is the only side
# that has the document. The nodes only carry the decision.


def parse_rules(text: str, face: dict) -> list[dict]:
    """One rule per family named in ``text``; ``*`` stands for every family.

    Blank lines are ignored, matching is case-insensitive, and naming the same
    family twice keeps one rule. A face that cannot be identified raises, because a
    rule that quietly does nothing is worse than an error.
    """
    file = str((face or {}).get("file") or "").strip()
    if not file:
        raise ValueError("No font is connected, so there is nothing to replace with. "
                         "Connect a Font node to the font input.")
    rules, seen = [], set()
    for line in str(text or "").splitlines():
        name = line.strip().strip('"').strip("'")
        if not name:
            continue
        key = name.lower()
        if key in seen:
            continue
        seen.add(key)
        rules.append({"family": name, "file": file,
                      "label": str((face or {}).get("label") or file),
                      "face_family": str((face or {}).get("family") or "")})
    return rules


def merge(earlier, later) -> list[dict]:
    """Rules from two nodes, the later one winning for a family it also names."""
    out, at = [], {}
    for rule in list(earlier or []) + list(later or []):
        key = str(rule.get("family", "")).strip().lower()
        if not key:
            continue
        if key in at:
            out[at[key]] = rule
        else:
            at[key] = len(out)
            out.append(rule)
    return out


def _clean(s: str) -> str:
    return " ".join(str(s or "").split())


# ---------------------------------------------------------------- no fontTools
#
# Just enough of the sfnt format to read what the listing needs: the table
# directory, the `name` table, `OS/2` for the weight and italic flag, and `fvar`
# for a variable font's weight range. Anything unexpected raises ValueError, and
# the caller skips that one file.


def _without_fonttools(path: Path) -> dict:
    data = path.read_bytes()
    tables = _tables(data, path)
    names = _names(data, tables, path)
    family = names.get(NAME_TYPO_FAMILY) or names.get(NAME_FAMILY) or path.stem
    weight, italic = 400, False
    if "OS/2" in tables:
        off, size = tables["OS/2"]
        if size >= 64:
            weight = struct.unpack_from(">H", data, off + 4)[0] or 400
            italic = bool(struct.unpack_from(">H", data, off + 62)[0] & 1)
    rng = _weight_range(data, tables)
    if rng:
        weight = rng[2]
        rng = [rng[0], rng[1]]
    return _face(family, weight, italic, rng)


def _tables(data: bytes, path: Path) -> dict[str, tuple[int, int]]:
    if len(data) < 12:
        raise ValueError(f"{path.name} is not a font file (it is too short)")
    tag = data[:4]
    if tag == b"ttcf":
        raise ValueError(f"{path.name} is a font collection, which is not supported")
    if tag not in (b"\x00\x01\x00\x00", b"OTTO", b"true", b"typ1"):
        raise ValueError(f"{path.name} is not a TrueType or OpenType font")
    count = struct.unpack_from(">H", data, 4)[0]
    if len(data) < 12 + count * 16:
        raise ValueError(f"{path.name} is cut short in its table list")
    out = {}
    for i in range(count):
        off = 12 + i * 16
        name = data[off:off + 4].decode("latin-1")
        t_off, t_len = struct.unpack_from(">II", data, off + 8)
        if t_off + t_len > len(data):
            raise ValueError(f"{path.name} is cut short in its {name} table")
        out[name] = (t_off, t_len)
    return out


def _names(data: bytes, tables: dict, path: Path) -> dict[int, str]:
    if "name" not in tables:
        raise ValueError(f"{path.name} has no name table")
    off, size = tables["name"]
    if size < 6:
        raise ValueError(f"{path.name} has a cut-short name table")
    count, storage = struct.unpack_from(">HH", data, off + 2)
    best: dict[int, tuple[int, str]] = {}
    for i in range(count):
        rec = off + 6 + i * 12
        if rec + 12 > off + size:
            break
        platform, encoding, language, name_id, length, s_off = struct.unpack_from(">HHHHHH", data, rec)
        if name_id not in (NAME_FAMILY, NAME_SUBFAMILY, NAME_TYPO_FAMILY, NAME_TYPO_SUBFAMILY):
            continue
        start = off + storage + s_off
        if start + length > off + size:
            continue
        raw = data[start:start + length]
        if platform in (0, 3):
            try:
                text = raw.decode("utf-16-be")
            except UnicodeDecodeError:
                continue
            rank = 0 if (platform == 3 and language == 0x409) else (1 if platform == 3 else 2)
        elif platform == 1:
            text = raw.decode("mac_roman", "replace")
            rank = 3 if language == 0 else 4
        else:
            continue
        text = text.replace("\x00", "").strip()
        if text and (name_id not in best or rank < best[name_id][0]):
            best[name_id] = (rank, text)
    if not best:
        raise ValueError(f"{path.name} has no usable family name")
    return {k: v[1] for k, v in best.items()}


def _weight_range(data: bytes, tables: dict):
    """(min, max, default) of the weight axis, or None for a static font."""
    if "fvar" not in tables:
        return None
    off, size = tables["fvar"]
    if size < 16:
        return None
    axes_off, _, axis_count, axis_size = struct.unpack_from(">HHHH", data, off + 4)
    for i in range(axis_count):
        rec = off + axes_off + i * axis_size
        if rec + 20 > off + size:
            break
        if data[rec:rec + 4] != b"wght":
            continue
        lo, default, hi = struct.unpack_from(">iii", data, rec + 4)
        return (round(lo / 65536), round(hi / 65536), round(default / 65536))
    return None


# ---------------------------------------------------------------- responses
#
# The route handlers are three lines each; the decisions live here so they can be
# tested with the stdlib alone (aiohttp is only present inside ComfyUI).


def list_payload(config_file) -> tuple[int, dict]:
    """(status, JSON body) for GET /svg/fonts. Unconfigured is 200, not an error."""
    try:
        root = folder(config_file)
    except ValueError as e:
        return 400, {"fonts": [], "signature": "", "count": 0, "error": str(e)}
    return 200, list_fonts(root)


def font_payload(config_file, rel: str, as_b64: bool = False) -> tuple[int, dict, bytes]:
    """(status, headers, body) for GET /svg/font?file=..."""
    try:
        root = folder(config_file)
        p = resolve(root, rel)
    except ValueError as e:
        return _json_error(403, str(e))
    if not p.is_file():
        return _json_error(404, f"The font {p.name} is not in the fonts folder.")
    try:
        st = p.stat()
    except OSError:
        return _json_error(404, f"The font {p.name} could not be read.")
    if st.st_size > MAX_FONT_BYTES:
        return _json_error(413, f"The font {p.name} is {st.st_size // (1024 * 1024)} MB, over the "
                                f"{MAX_FONT_BYTES // (1024 * 1024)} MB limit.")
    try:
        body = p.read_bytes()
    except OSError:
        return _json_error(404, f"The font {p.name} could not be read.")
    if as_b64:
        body = base64.b64encode(body)
        ctype = "text/plain; charset=ascii"
    else:
        ctype = FONT_SUFFIXES.get(p.suffix.lower(), "application/octet-stream")
    headers = {"Content-Type": ctype, "Cache-Control": "public, max-age=31536000, immutable"}
    return 200, headers, body


def _json_error(status: int, message: str) -> tuple[int, dict, bytes]:
    return status, {"Content-Type": "application/json"}, json.dumps({"error": message}).encode("utf-8")

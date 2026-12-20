"""The author's own TrueType and OpenType fonts, kept on this computer.

Modelled on ``world/symbol_packs.py``: fonts live in ``<data_root>/fonts``,
never inside a world, a bundle or the application folder. A composition,
atlas lettering edit or manuscript style names a font by its stable token
(``font:font_<16hex>``); opening that world on another machine without the
font falls back quietly to CartoVox's built-in serif face instead of failing.

Every uploaded ``.ttf`` or ``.otf`` file is parsed in memory with the bundled
``fontTools`` library (and checked with Pillow) before anything is written to
disk. Broken, truncated, WOFF/WOFF2 or encrypted files are refused.

The font's OpenType ``OS/2`` ``fsType`` embedding flags are recorded on import
and re-checked before export:
* Restricted License embedding (low nibble ``0x0002``) or bitmap-only
  embedding (``0x0200``) forbids embedding in PDFs and vector exports.
* No-subsetting (``0x0100``) embeds the whole file rather than a subset.
"""

from __future__ import annotations

import base64
import binascii
import io
import os
import re
from functools import lru_cache
import secrets
import struct
import time
import zlib
from typing import Any, Mapping, Optional, Tuple

from .manifest import atomic_write_json, read_json
from .paths import data_root
from .ui_text import Text
from .windows_safe import replace_file

DIRNAME = "fonts"
MANIFEST = "manifest.json"
SCHEMA_VERSION = 1

FONT_ID_RE = re.compile(r"^font_[0-9a-f]{16}$")
FONT_SPEC_RE = re.compile(r"^font:(font_[0-9a-f]{16})$")

MAX_FONT_BYTES = 24 * 1024 * 1024      # 24 MiB per font file
MAX_FONTS = 120
MAX_TOTAL_BYTES = 256 * 1024 * 1024    # 256 MiB across all imported fonts
MAX_NAME_CHARS = 80

EXTENSIONS = frozenset({".ttf", ".otf"})
MIME_TYPES = {"ttf": "font/ttf", "otf": "font/otf"}
CSS_FORMATS = {"ttf": "truetype", "otf": "opentype"}
# Standard TrueType / OpenType sfnt headers; rejects WOFF/WOFF2, archives, DRM.
_SFNT_MAGICS = frozenset({b"\x00\x01\x00\x00", b"OTTO", b"true", b"typ1"})
_REQUIRED_TABLES = frozenset({"head", "hhea", "maxp", "name", "cmap"})
_OUTLINE_TABLES = frozenset({"glyf", "CFF ", "CFF2"})


class PdfEmbeddingForbiddenError(ValueError):
    """Raised when an export tries to embed a font whose OS/2 fsType forbids it."""


def is_author_font(value: Any) -> bool:
    """True when ``value`` is a well-formed author-font specifier ``font:font_<hex>``."""
    return isinstance(value, str) and bool(FONT_SPEC_RE.fullmatch(value))


def font_id_from_spec(value: Any) -> Optional[str]:
    """Extract ``font_<16hex>`` from either ``font:font_<hex>`` or ``font_<hex>``."""
    if not isinstance(value, str):
        return None
    match = FONT_SPEC_RE.fullmatch(value)
    if match:
        return match.group(1)
    if FONT_ID_RE.fullmatch(value):
        return value
    return None


def spec_for(font_id: str) -> str:
    """Canonical specifier stored in Render Studio, Atlas and Manuscript data."""
    if not FONT_ID_RE.fullmatch(str(font_id or "")):
        raise ValueError(Text("Unknown font."))
    return f"font:{font_id}"


def _root(base: Optional[str] = None) -> str:
    return os.path.join(os.path.realpath(base or data_root()), DIRNAME)


def _inside(parent: str, candidate: str) -> bool:
    parent_real = os.path.realpath(parent)
    return os.path.realpath(candidate).startswith(parent_real + os.sep)


def _clean_name(value: Any, fallback: str = "Font") -> str:
    text = re.sub(r"[\x00-\x1f\x7f]+", " ", str(value or ""))
    text = re.sub(r"\s+", " ", text).strip()
    if not text:
        text = fallback
    return text[:MAX_NAME_CHARS]


def _safe_css_family(value: Any, fallback: str) -> str:
    cleaned = re.sub(r'["\'\\;\r\n<>]+', "", str(value or "")).strip()
    return cleaned[:MAX_NAME_CHARS] or fallback


def _manifest_path(base: Optional[str] = None) -> str:
    return os.path.join(_root(base), MANIFEST)


def _load_manifest(base: Optional[str] = None) -> dict[str, Any]:
    data = read_json(_manifest_path(base), None)
    if not isinstance(data, dict) or not isinstance(data.get("fonts"), list):
        return {"version": SCHEMA_VERSION, "fonts": []}
    fonts = []
    seen = set()
    root = _root(base)
    for row in data["fonts"]:
        if not isinstance(row, Mapping):
            continue
        ident = str(row.get("id") or "")
        fmt = str(row.get("format") or "").lower()
        if not FONT_ID_RE.fullmatch(ident) or fmt not in MIME_TYPES or ident in seen:
            continue
        filename = f"{ident}.{fmt}"
        path = os.path.join(root, filename)
        if not os.path.isfile(path):
            continue
        seen.add(ident)
        fs_type = int(row.get("fs_type", 0) or 0)
        embeddable, subsettable = fs_type_permissions(fs_type)
        name = _clean_name(row.get("name"), fallback=ident)
        family = _clean_name(row.get("family"), fallback=name)
        subfamily = _clean_name(row.get("subfamily"), fallback="Regular")
        fonts.append({
            "id": ident,
            "spec": f"font:{ident}",
            "name": name,
            "family": family,
            "subfamily": subfamily,
            "css_family": _safe_css_family(name, ident),
            "format": fmt,
            "filename": filename,
            "fs_type": fs_type,
            "embeddable_pdf": embeddable,
            "subsettable": subsettable,
            "characters": row.get("characters"),
            "bytes": int(row.get("bytes") or os.path.getsize(path)),
            "added_at": int(row.get("added_at") or 0),
        })
    fonts.sort(key=lambda item: (item["name"].casefold(), item["id"]))
    return {"version": SCHEMA_VERSION, "fonts": fonts}


def _save_manifest(manifest: Mapping[str, Any], base: Optional[str] = None) -> None:
    root = _root(base)
    os.makedirs(root, exist_ok=True)
    atomic_write_json(_manifest_path(base), {
        "version": SCHEMA_VERSION,
        "fonts": list(manifest.get("fonts") or []),
    })


def fs_type_permissions(fs_type: int) -> Tuple[bool, bool]:
    """Return ``(embeddable_pdf, subsettable)`` for an OpenType ``OS/2.fsType``.

    Per the OpenType specification:
    * Usage permission bits are bits 0..3 (``fs_type & 0x000F``). When the
      value is ``0x0002`` (Restricted License embedding alone), the font must
      not be embedded in documents. When multiple bits are set, the least
      restrictive applies.
    * Bit 8 (``0x0100``) is No Subsetting.
    * Bit 9 (``0x0200``) is Bitmap Embedding Only (outlines cannot be embedded).
    """
    usage = int(fs_type) & 0x000F
    restricted = usage == 0x0002
    bitmap_only = bool(int(fs_type) & 0x0200)
    no_subsetting = bool(int(fs_type) & 0x0100)
    embeddable = (not restricted) and (not bitmap_only)
    subsettable = embeddable and (not no_subsetting)
    return embeddable, subsettable


def _name_record(name_table: Any, *ids: int) -> str:
    for name_id in ids:
        # Prefer Unicode/Windows English, then any readable record.
        for platform_id, enc_id, lang_id in ((3, 1, 0x0409), (3, 10, 0x0409), (0, 3, 0), (1, 0, 0)):
            record = name_table.getName(name_id, platform_id, enc_id, lang_id)
            if record is not None:
                try:
                    value = record.toUnicode().strip()
                except Exception:
                    continue
                if value:
                    return value
        for record in getattr(name_table, "names", ()):
            if record.nameID == name_id:
                try:
                    value = record.toUnicode().strip()
                except Exception:
                    continue
                if value:
                    return value
    return ""


def inspect_font_bytes(raw: bytes, filename: str = "font.ttf") -> dict[str, Any]:
    """Validate raw `.ttf` / `.otf` bytes with fontTools and Pillow.

    Raises ``ValueError`` with a plain message if the file is too large,
    not a `.ttf`/`.otf`, broken, truncated or encrypted.
    """
    ext = os.path.splitext(str(filename or "").strip())[1].lower()
    if ext not in EXTENSIONS:
        raise ValueError(Text("Choose a TrueType (.ttf) or OpenType (.otf) font file."))
    if not isinstance(raw, (bytes, bytearray)) or len(raw) < 12:
        raise ValueError(Text("This file is not a valid TrueType (.ttf) or OpenType (.otf) font."))
    if len(raw) > MAX_FONT_BYTES:
        raise ValueError(Text("This font file is larger than {limit} MiB.", limit=MAX_FONT_BYTES // (1024 * 1024)))
    magic = bytes(raw[:4])
    if magic not in _SFNT_MAGICS:
        raise ValueError(Text("This file is not a valid TrueType (.ttf) or OpenType (.otf) font."))

    from fontTools.ttLib import TTFont, TTLibError
    from PIL import ImageFont

    try:
        with TTFont(io.BytesIO(raw), lazy=False) as tt:
            tags = set(tt.keys())
            if not _REQUIRED_TABLES.issubset(tags) or not (tags & _OUTLINE_TABLES):
                raise ValueError(Text("This font file is incomplete or damaged."))
            cmap = tt.getBestCmap()
            if not cmap:
                raise ValueError(Text("This font file has no readable character map."))
            # Touch head + glyph order so corrupt/encrypted tables fail here.
            _ = tt["head"].unitsPerEm
            if not tt.getGlyphOrder():
                raise ValueError(Text("This font file contains no glyphs."))
            name_table = tt["name"]
            family = _name_record(name_table, 16, 1)
            subfamily = _name_record(name_table, 17, 2) or "Regular"
            full_name = _name_record(name_table, 4) or family
            fs_type = int(tt["OS/2"].fsType) if "OS/2" in tt else 0
            actual_format = "otf" if ("CFF " in tags or "CFF2" in tags) else "ttf"
    except ValueError:
        raise
    except (TTLibError, OSError, struct.error, zlib.error, KeyError, IndexError, AssertionError, TypeError) as exc:
        raise ValueError(Text("This font file could not be read; it may be damaged or encrypted.")) from exc

    try:
        pil_font = ImageFont.truetype(io.BytesIO(raw), 16)
        pil_font.getbbox("Ag")
    except Exception as exc:
        raise ValueError(Text("This font file could not be rendered; it may be damaged or encrypted.")) from exc

    stem = os.path.splitext(os.path.basename(str(filename or "Font")))[0]
    default_name = _clean_name(full_name or family or stem, fallback="Font")
    embeddable, subsettable = fs_type_permissions(fs_type)
    return {
        "name": default_name,
        "family": _clean_name(family or default_name, fallback=default_name),
        "subfamily": _clean_name(subfamily, fallback="Regular"),
        "format": actual_format,
        "fs_type": fs_type,
        "embeddable_pdf": embeddable,
        "subsettable": subsettable,
        "characters": len(cmap),
        "bytes": len(raw),
    }


@lru_cache(maxsize=MAX_FONTS)
def _legacy_coverage(path: str, modified: int) -> Optional[int]:
    """Old imports predate the count. Read only the Unicode character map."""
    from fontTools.ttLib import TTFont, TTLibError
    try:
        with TTFont(path, lazy=True) as font:
            return len(font.getBestCmap() or {})
    except (TTLibError, OSError, struct.error, zlib.error, KeyError, IndexError, AssertionError, ValueError):
        return None


def listing(base: Optional[str] = None) -> dict[str, Any]:
    """Every imported font on this computer and the store's limits."""
    manifest = _load_manifest(base)
    fonts = manifest["fonts"]
    for entry in fonts:
        if entry.get("characters") is None:
            path = os.path.join(_root(base), entry["filename"])
            try:
                entry["characters"] = _legacy_coverage(path, os.stat(path).st_mtime_ns)
            except OSError:
                pass  # Removed between reading the manifest and checking coverage.
    return {
        "fonts": fonts,
        "count": len(fonts),
        "max_fonts": MAX_FONTS,
        "bytes": sum(int(item["bytes"]) for item in fonts),
        "max_bytes": MAX_TOTAL_BYTES,
        "max_font_bytes": MAX_FONT_BYTES,
    }


def get(spec_or_id: Any, base: Optional[str] = None) -> Optional[dict[str, Any]]:
    """Metadata for one imported font, or None if not on this computer."""
    ident = font_id_from_spec(spec_or_id)
    if not ident:
        return None
    for item in _load_manifest(base)["fonts"]:
        if item["id"] == ident:
            return item
    return None


def font_path(spec_or_id: Any, base: Optional[str] = None) -> Optional[str]:
    """Absolute path to an imported font file on disk, or None."""
    entry = get(spec_or_id, base)
    if not entry:
        return None
    root = _root(base)
    path = os.path.join(root, entry["filename"])
    if not _inside(root, path) or not os.path.isfile(path):
        return None
    return path


def font_bytes(spec_or_id: Any, base: Optional[str] = None) -> Tuple[bytes, str]:
    """Raw font bytes and MIME type for serving to the browser."""
    ident = font_id_from_spec(spec_or_id)
    if not ident:
        raise ValueError(Text("Unknown font."))
    entry = get(ident, base)
    if not entry:
        raise FileNotFoundError(Text("That font is no longer on this computer."))
    path = font_path(ident, base)
    if not path:
        raise FileNotFoundError(Text("That font is no longer on this computer."))
    with open(path, "rb") as handle:
        return handle.read(), MIME_TYPES[entry["format"]]


def import_bytes(raw: bytes, filename: str, *, name: Optional[str] = None,
                 base: Optional[str] = None) -> dict[str, Any]:
    """Validate and save one font file into ``<data_root>/fonts``."""
    info = inspect_font_bytes(raw, filename)
    manifest = _load_manifest(base)
    fonts = manifest["fonts"]
    if len(fonts) >= MAX_FONTS:
        raise ValueError(Text("You already have {limit} fonts imported. Remove one first.", limit=MAX_FONTS))
    total = sum(int(item["bytes"]) for item in fonts) + len(raw)
    if total > MAX_TOTAL_BYTES:
        raise ValueError(Text("Your fonts library is full ({limit} MiB). Remove a font first.",
                              limit=MAX_TOTAL_BYTES // (1024 * 1024)))
    ident = f"font_{secrets.token_hex(8)}"
    fmt = info["format"]
    out_name = f"{ident}.{fmt}"
    root = _root(base)
    os.makedirs(root, exist_ok=True)
    target = os.path.join(root, out_name)
    tmp = f"{target}.tmp.{os.getpid()}"
    try:
        with open(tmp, "wb") as handle:
            handle.write(raw)
        replace_file(tmp, target)
    except Exception:
        if os.path.exists(tmp):
            try:
                os.unlink(tmp)
            except OSError:
                pass
        raise

    chosen_name = _clean_name(name, fallback=info["name"]) if name else info["name"]
    entry = {
        "id": ident,
        "spec": f"font:{ident}",
        "name": chosen_name,
        "family": info["family"],
        "subfamily": info["subfamily"],
        "css_family": _safe_css_family(chosen_name, ident),
        "format": fmt,
        "filename": out_name,
        "fs_type": info["fs_type"],
        "characters": info["characters"],
        "embeddable_pdf": info["embeddable_pdf"],
        "subsettable": info["subsettable"],
        "bytes": len(raw),
        "added_at": int(time.time()),
    }
    fonts.append(entry)
    fonts.sort(key=lambda item: (item["name"].casefold(), item["id"]))
    _save_manifest({"fonts": fonts}, base)
    return {"font": entry, **listing(base)}


def import_font(payload: Mapping[str, Any], base: Optional[str] = None) -> dict[str, Any]:
    """Decode base64 payload from ``POST /api/fonts`` and import the font."""
    if not isinstance(payload, Mapping):
        raise ValueError(Text("Font import payload must be an object."))
    encoded = payload.get("data")
    if not isinstance(encoded, str) or not encoded.strip():
        raise ValueError(Text("Choose a TrueType (.ttf) or OpenType (.otf) font file."))
    try:
        raw = base64.b64decode(encoded, validate=True)
    except (ValueError, binascii.Error) as exc:
        raise ValueError(Text("This font file could not be decoded.")) from exc
    filename = str(payload.get("filename") or "font.ttf")
    name = str(payload.get("name") or "").strip() or None
    return import_bytes(raw, filename, name=name, base=base)


def rename(font_id: Any, name: Any, base: Optional[str] = None) -> dict[str, Any]:
    """Give an imported font a new display name."""
    ident = font_id_from_spec(font_id)
    if not ident:
        raise ValueError(Text("Unknown font."))
    cleaned = _clean_name(name, fallback="")
    if not cleaned:
        raise ValueError(Text("Give the font a name."))
    manifest = _load_manifest(base)
    updated = None
    for item in manifest["fonts"]:
        if item["id"] == ident:
            item["name"] = cleaned
            item["css_family"] = _safe_css_family(cleaned, ident)
            updated = item
            break
    if updated is None:
        raise FileNotFoundError(Text("That font is no longer on this computer."))
    manifest["fonts"].sort(key=lambda item: (item["name"].casefold(), item["id"]))
    _save_manifest(manifest, base)
    return {"font": updated, **listing(base)}


def delete(font_id: Any, base: Optional[str] = None) -> dict[str, Any]:
    """Remove an imported font from this computer."""
    ident = font_id_from_spec(font_id)
    if not ident:
        raise ValueError(Text("Unknown font."))
    manifest = _load_manifest(base)
    kept = []
    removed = None
    for item in manifest["fonts"]:
        if item["id"] == ident:
            removed = item
        else:
            kept.append(item)
    if removed is None:
        raise FileNotFoundError(Text("That font is no longer on this computer."))
    root = _root(base)
    path = os.path.join(root, removed["filename"])
    if _inside(root, path) and os.path.isfile(path):
        try:
            os.unlink(path)
        except OSError:
            pass
    _save_manifest({"fonts": kept}, base)
    return {"removed": ident, **listing(base)}


def _live_fs_type(entry: Mapping[str, Any], path: Optional[str]) -> int:
    """Read OS/2 ``fsType`` directly from the font file when available."""
    if path and os.path.isfile(path):
        try:
            from fontTools.ttLib import TTFont
            with TTFont(path, lazy=True) as tt:
                if "OS/2" in tt:
                    return int(tt["OS/2"].fsType)
                return 0
        except Exception:
            pass
    return int(entry.get("fs_type", 0) or 0)


def require_pdf_embeddable(spec_or_id: Any, base: Optional[str] = None) -> Optional[dict[str, Any]]:
    """Verify an author font permits PDF embedding; raise a plain error if not.

    Returns the font entry (with ``path``) if ``spec_or_id`` is a present
    author font, or ``None`` if it is a built-in face or not on this computer.
    """
    ident = font_id_from_spec(spec_or_id)
    if not ident:
        return None
    entry = get(ident, base)
    if not entry:
        return None
    path = font_path(ident, base)
    fs_type = _live_fs_type(entry, path)
    embeddable, _subsettable = fs_type_permissions(fs_type)
    if not embeddable:
        raise PdfEmbeddingForbiddenError(Text(
            "Cannot export to PDF with “{name}”: the font’s licence flag forbids embedding it in a PDF. Choose another typeface and try again.",
            name=entry["name"],
        ))
    return {**entry, "path": path}


def css_family_name(spec_or_id: Any, base: Optional[str] = None) -> Optional[str]:
    """Safe CSS font-family name for an imported font, or None."""
    entry = get(spec_or_id, base)
    return entry["css_family"] if entry else None


def subset_font_bytes(spec_or_id: Any, text: str = "", base: Optional[str] = None) -> Optional[Tuple[bytes, str, str]]:
    """Return ``(bytes, mime_type, css_format)`` for embedding, subsetted when allowed.

    Returns ``None`` if the font is missing or its OS/2 ``fsType`` forbids embedding.
    """
    ident = font_id_from_spec(spec_or_id)
    if not ident:
        return None
    entry = get(ident, base)
    if not entry:
        return None
    path = font_path(ident, base)
    if not path:
        return None
    fs_type = _live_fs_type(entry, path)
    embeddable, subsettable = fs_type_permissions(fs_type)
    if not embeddable:
        return None
    fmt = entry["format"]
    mime = MIME_TYPES[fmt]
    css_fmt = CSS_FORMATS[fmt]
    if subsettable and text:
        try:
            from fontTools.subset import Options, Subsetter
            from fontTools.ttLib import TTFont

            options = Options()
            options.name_IDs = ["*"]
            options.layout_features = ["*"]
            options.notdef_outline = True
            with TTFont(path) as tt:
                subsetter = Subsetter(options=options)
                subsetter.populate(text=str(text) + " ")
                subsetter.subset(tt)
                buf = io.BytesIO()
                tt.save(buf)
                data = buf.getvalue()
                if data:
                    return data, mime, css_fmt
        except Exception:
            pass
    with open(path, "rb") as handle:
        return handle.read(), mime, css_fmt


def svg_font_face_css(specs_and_texts: Mapping[str, str], base: Optional[str] = None) -> str:
    """Build ``@font-face`` CSS rules with base64 subsetted fonts for SVG/HTML exports."""
    by_id: dict[str, list[str]] = {}
    for spec, text in (specs_and_texts or {}).items():
        ident = font_id_from_spec(spec)
        if not ident:
            continue
        by_id.setdefault(ident, []).append(str(text or ""))
    rules: list[str] = []
    for ident, chunks in by_id.items():
        entry = get(ident, base)
        if not entry:
            continue
        embedded = subset_font_bytes(ident, "".join(chunks), base)
        if not embedded:
            continue
        data, mime, css_fmt = embedded
        encoded = base64.b64encode(data).decode("ascii")
        family = entry["css_family"]
        rules.append(
            f'@font-face {{ font-family: "{family}"; '
            f'src: url("data:{mime};base64,{encoded}") format("{css_fmt}"); }}'
        )
    return "\n".join(rules)

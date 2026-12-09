"""Pictures an author imports for a realm's, house's or settlement's arms,
or for a realm's flag.

The generated coats of arms and flags are drawn from bounded designs
(world/heraldry.py, world/flags.py). An author may instead import a picture:
a PNG or JPEG, or an SVG. The imported file is kept under the world's
``arms/imported`` or ``flags/imported`` folder, and a small record of it
(``{"file": ..., "name": ...}``) lives beside the design in the lore
overrides. Every reader then publishes the imported picture where the drawn
one used to be (``arms/<id>.svg`` and ``.png``, ``flags/<id>.svg`` and
``.png``), so the dossier, the Compendium, the vault and the exports all
show the author's own picture.

Three bounds keep an import harmless. A picture is at most 4 MB, at most
16 million pixels and 2048 pixels on a side (larger photographs are scaled
down). Only PNG, JPEG and SVG are read. An SVG is sanitised: scripts,
event handlers, foreign markup and every reference outside the document
(apart from embedded raster data) are removed, so it can be shown as an
image without running anything.
"""
from __future__ import annotations

import base64
import binascii
import io
import os
import re
import xml.etree.ElementTree as ET
from typing import Any, Mapping, Optional, Tuple

from PIL import Image, ImageOps

from .ui_text import Text
from .windows_safe import atomic_write_bytes, open_shared

KINDS = ("arms", "flags")
ARMS_GROUPS = ("realms", "houses", "places")

#: The most a picture may weigh, and how large its pixels may be.
MAX_BYTES = 4 * 1024 * 1024
MAX_SIDE = 2048
MAX_PIXELS = 16_000_000
MAX_ELEMENTS = 20_000

SVG_NS = "http://www.w3.org/2000/svg"
XLINK_NS = "http://www.w3.org/1999/xlink"
ET.register_namespace("", SVG_NS)
ET.register_namespace("xlink", XLINK_NS)

#: Elements that could run code, load another document or carry HTML.
UNSAFE_ELEMENTS = frozenset({
    "script", "foreignobject", "iframe", "object", "embed", "audio", "video",
    "canvas", "handler", "listener",
})
#: Data references an SVG may keep: raster images only, never nested SVG.
SAFE_DATA = re.compile(r"data:image/(?:png|jpeg|jpg|gif|webp);", re.I)
FILE_NAME = re.compile(r"[A-Za-z0-9_-]{1,100}")
META_FILE = {
    "arms": re.compile(
        r"arms/imported/(?:realms|houses|places)/[A-Za-z0-9_-]{1,100}\.(?:svg|png)"),
    "flags": re.compile(r"flags/imported/[A-Za-z0-9_-]{1,100}\.(?:svg|png)"),
}


def _invalid(key: str) -> ValueError:
    return ValueError(Text(key))


def _limit_mb() -> int:
    return MAX_BYTES // (1024 * 1024)


# ---------------------------------------------------------------------------
# The saved record
# ---------------------------------------------------------------------------

def clean_meta(value: Any, kind: str) -> dict:
    """A saved import record, or ValueError naming what is wrong with it."""
    if kind not in KINDS:
        raise _invalid("Choose whether this picture is for arms or a flag")
    if not isinstance(value, Mapping):
        raise _invalid("An imported picture is a saved file and its name")
    relative = str(value.get("file") or "").strip().replace("\\", "/")
    if not META_FILE[kind].fullmatch(relative):
        raise _invalid("An imported picture must be kept in the world's imported pictures folder")
    name = str(value.get("name") or "").strip()[:120]
    return {"file": relative, "name": name}


def _relative_base(kind: str, group: Optional[str], identifier: str) -> str:
    if kind not in KINDS:
        raise _invalid("Choose whether this picture is for arms or a flag")
    if not FILE_NAME.fullmatch(str(identifier or "")):
        raise _invalid("Choose whose arms or flag this picture is for")
    if kind == "arms":
        if group not in ARMS_GROUPS:
            raise _invalid("Choose whether this picture is for a realm, a house or a place")
        return f"arms/imported/{group}/{identifier}"
    return f"flags/imported/{identifier}"


def _target(world_dir: str, relative: str) -> str:
    root = os.path.realpath(world_dir)
    target = os.path.realpath(os.path.join(root, *relative.split("/")))
    if target != root and not target.startswith(root + os.sep):
        raise _invalid("An imported picture must stay inside the world")
    return target


# ---------------------------------------------------------------------------
# Reading a picture
# ---------------------------------------------------------------------------

def _decode(data: Any) -> Tuple[bytes, str]:
    """The bytes of a data URL (or plain base64) and their kind."""
    if not isinstance(data, str) or not data.strip():
        raise _invalid("Choose a PNG, JPEG or SVG picture")
    text = data.strip()
    header, separator, encoded = text.partition(",")
    if not separator:
        encoded, header = text, ""
    elif not header.lower().startswith("data:") or ";base64" not in header.lower():
        raise _invalid("Choose a PNG, JPEG or SVG picture")
    if len(encoded) > 4 * ((MAX_BYTES + 2) // 3):
        raise ValueError(Text("Pictures for arms and flags can be at most {size} MB", size=_limit_mb()))
    try:
        raw = base64.b64decode(encoded, validate=True)
    except (binascii.Error, ValueError):
        raise _invalid("This picture could not be read.") from None
    if not raw:
        raise _invalid("This picture could not be read.")
    if len(raw) > MAX_BYTES:
        raise ValueError(Text("Pictures for arms and flags can be at most {size} MB", size=_limit_mb()))
    return raw, _sniff(raw, header)


def _sniff(raw: bytes, header: str) -> str:
    body = raw.lstrip(b"\xef\xbb\xbf \t\r\n")
    if body.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if body.startswith(b"\xff\xd8\xff"):
        return "jpeg"
    if body[:1] == b"<" or b"<svg" in body[:1024].lower():
        return "svg"
    if "image/png" in header.lower():
        raise _invalid("This picture could not be read. Use a PNG, JPEG or SVG image.")
    if "image/jpeg" in header.lower() or "image/jpg" in header.lower():
        raise _invalid("This picture could not be read. Use a PNG, JPEG or SVG image.")
    raise _invalid("Choose a PNG, JPEG or SVG picture")


def _normalise_png(raw: bytes) -> Tuple[bytes, int, int]:
    """A still PNG or JPEG as PNG, no larger than the side and pixel caps."""
    try:
        with Image.open(io.BytesIO(raw)) as opened:
            if opened.format not in ("PNG", "JPEG") or getattr(opened, "n_frames", 1) != 1:
                raise _invalid("This picture could not be read. Use a PNG, JPEG or SVG image.")
            width, height = opened.size
            if width <= 0 or height <= 0 or width * height > MAX_PIXELS:
                raise _invalid("This picture is too large.")
            picture = ImageOps.exif_transpose(opened)
            if max(picture.size) > MAX_SIDE:
                picture.thumbnail((MAX_SIDE, MAX_SIDE), Image.Resampling.LANCZOS)
            if picture.mode not in ("RGB", "RGBA"):
                picture = picture.convert("RGBA" if "A" in picture.getbands() else "RGB")
            output = io.BytesIO()
            picture.save(output, format="PNG", optimize=True)
            return output.getvalue(), picture.width, picture.height
    except (OSError, SyntaxError, Image.DecompressionBombError):
        raise _invalid("This picture could not be read. Use a PNG, JPEG or SVG image.") from None


# ---------------------------------------------------------------------------
# Sanitising an SVG
# ---------------------------------------------------------------------------

def _local(tag: str) -> str:
    return str(tag).rsplit("}", 1)[-1].lower()


def _safe_reference(value: str) -> bool:
    text = str(value or "").strip()
    if "\\" in text:
        return False
    if text.startswith("#"):
        return True
    return bool(SAFE_DATA.match(text))


def _clean_css(text: str) -> str:
    """CSS with external loads and code removed."""
    # A CSS escape can spell a keyword the checks below would not see.
    if "\\" in text:
        return ""
    out = re.sub(r"@import[^;]*(?:;|$)", "", text, flags=re.I)
    out = re.sub(r"expression\s*\([^)]*\)", "", out, flags=re.I)
    out = re.sub(r"-moz-binding\s*:[^;]*(?:;|$)", "", out, flags=re.I)
    out = out.replace("javascript:", "").replace("vbscript:", "")

    def reference(match):
        argument = match.group(1).strip().strip("'\"")
        return match.group(0) if _safe_reference(argument) else "none"

    return re.sub(r"url\(\s*([^)]*)\)", reference, out, flags=re.I)


#: SVG animation that can rewrite another attribute, such as a link's href.
ANIMATION_ELEMENTS = frozenset({"animate", "set", "animatemotion", "animatetransform", "animatecolor"})


def _squeezed(value: Any) -> str:
    """The value as a browser reads a URL: case-folded, with the whitespace and
    control characters it ignores taken out (java&#9;script: is javascript:)."""
    return re.sub(r"[\x00-\x20\x7f]+", "", str(value)).lower()


def _clean_attributes(element: ET.Element) -> None:
    for key, value in list(element.attrib.items()):
        local = _local(key)
        squeezed = _squeezed(value)
        if local.startswith("on") or "\\" in str(value) or "javascript:" in squeezed or "vbscript:" in squeezed:
            del element.attrib[key]
        elif local in ("href", "src"):
            if not _safe_reference(value):
                del element.attrib[key]
        elif "javascript:" in str(value).lower() or "vbscript:" in str(value).lower():
            del element.attrib[key]
        elif local == "style" or "url(" in str(value).lower() or "@import" in str(value).lower():
            cleaned = _clean_css(str(value))
            if cleaned.strip():
                element.set(key, cleaned)
            else:
                del element.attrib[key]


def _clean_tree(element: ET.Element, counter: list[int]) -> None:
    counter[0] += 1
    if counter[0] > MAX_ELEMENTS:
        raise _invalid("This picture is too large.")
    _clean_attributes(element)
    for child in list(element):
        if not isinstance(child.tag, str):
            element.remove(child)
            continue
        if _local(child.tag) in UNSAFE_ELEMENTS:
            element.remove(child)
            continue
        # Animation may not retarget a reference or a handler: that is how a
        # link is turned into javascript: after the checks above have run.
        if _local(child.tag) in ANIMATION_ELEMENTS and (
                _squeezed(child.get("attributeName")).rsplit(":", 1)[-1] in ("href", "src")
                or _squeezed(child.get("attributeName")).startswith("on")):
            element.remove(child)
            continue
        if _local(child.tag) == "style":
            child.text = _clean_css(child.text or "")
        _clean_tree(child, counter)
        # An image whose outside reference was removed would draw nothing.
        if _local(child.tag) == "image" and not any(
                _local(key) in ("href", "src") for key in child.attrib):
            element.remove(child)


def _ensure_viewbox(root: ET.Element) -> None:
    if root.get("viewBox"):
        return
    def number(name):
        match = re.fullmatch(r"\s*([0-9]+(?:\.[0-9]+)?)\s*(?:px|pt|mm|cm|in)?\s*", root.get(name) or "")
        return float(match.group(1)) if match else None
    width, height = number("width"), number("height")
    if width and height and width > 0 and height > 0:
        root.set("viewBox", f"0 0 {width:g} {height:g}")


def sanitize_svg(raw: bytes) -> bytes:
    """A safe SVG document: no scripts, event handlers or outside references."""
    if len(raw) > MAX_BYTES:
        raise ValueError(Text("Pictures for arms and flags can be at most {size} MB", size=_limit_mb()))
    text = raw.decode("utf-8", "strict") if _is_utf8(raw) else ""
    if not text:
        raise _invalid("The SVG could not be read.")
    if re.search(r"<!DOCTYPE|<!ENTITY|<\?xml-stylesheet", text, re.I):
        raise _invalid("An SVG picture may not contain scripts or references outside itself")
    try:
        root = ET.fromstring(raw)
    except (ET.ParseError, ValueError):
        raise _invalid("The SVG could not be read.") from None
    if _local(root.tag) != "svg":
        raise _invalid("The SVG could not be read.")
    _clean_tree(root, [0])
    _ensure_viewbox(root)
    return ET.tostring(root, encoding="utf-8", xml_declaration=False)


def _is_utf8(raw: bytes) -> bool:
    try:
        raw.decode("utf-8")
        return True
    except UnicodeDecodeError:
        return False


def _embedded_raster(root: ET.Element) -> Optional[Tuple[bytes, int, int]]:
    """A raster picture already embedded in the SVG, if there is one."""
    for element in root.iter():
        if not isinstance(element.tag, str) or _local(element.tag) != "image":
            continue
        for key, value in element.attrib.items():
            if _local(key) not in ("href", "src"):
                continue
            match = re.match(r"\s*data:image/(?:png|jpeg|jpg);base64,([A-Za-z0-9+/=\s]+)", str(value), re.I)
            if not match:
                continue
            try:
                raw = base64.b64decode(re.sub(r"\s+", "", match.group(1)), validate=True)
            except (binascii.Error, ValueError):
                continue
            try:
                return _normalise_png(raw)
            except ValueError:
                continue
    return None


def _title_svg(root: ET.Element, title: str) -> None:
    if not title:
        return
    for child in root:
        if isinstance(child.tag, str) and _local(child.tag) == "title":
            return
    element = ET.Element(f"{{{SVG_NS}}}title")
    element.text = str(title)
    root.insert(0, element)


def _escape(text: str) -> str:
    return (str(text).replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;").replace('"', "&quot;"))


def wrapper_svg(png: bytes, width: int, height: int, title: str) -> bytes:
    """A drawn picture as an SVG document that shows it, for readers of SVG."""
    body = base64.b64encode(png).decode("ascii")
    said = f"<title>{_escape(title)}</title>" if title else ""
    return (f'<svg xmlns="{SVG_NS}" viewBox="0 0 {int(width)} {int(height)}" '
            f'role="img">{said}<image x="0" y="0" width="{int(width)}" height="{int(height)}" '
            f'href="data:image/png;base64,{body}"/></svg>').encode("utf-8")


# ---------------------------------------------------------------------------
# Importing and reading back
# ---------------------------------------------------------------------------

def store(world_dir: str, kind: str, group: Optional[str], identifier: str, data: Any,
          raster: Any = None, name: Any = "") -> dict:
    """Keep an author's imported picture and return its saved record.

    ``raster`` is a PNG preview of an SVG, made by the browser that imported
    it (there is no SVG renderer among the app's dependencies); an SVG that
    already embeds a raster picture needs none.
    """
    base = _relative_base(kind, group, identifier)
    raw, picture_kind = _decode(data)
    saved_name = str(name or "").strip()[:120]
    if picture_kind == "svg":
        vector = sanitize_svg(raw)
        if raster is not None:
            raster_raw, _ = _decode(raster)
            png, width, height = _normalise_png(raster_raw)
        else:
            root = ET.fromstring(vector)
            embedded = _embedded_raster(root)
            if embedded is None:
                raise _invalid("An SVG picture needs a drawn preview; import it from the app")
            png, width, height = embedded
        svg_target, png_target = _target(world_dir, base + ".svg"), _target(world_dir, base + ".png")
        os.makedirs(os.path.dirname(svg_target), exist_ok=True)
        atomic_write_bytes(png_target, png)
        atomic_write_bytes(svg_target, vector)
        _remove_stale(base, world_dir, keep=("svg", "png"))
        return {"image": {"file": base + ".svg", "name": saved_name}}
    png, width, height = _normalise_png(raw)
    png_target = _target(world_dir, base + ".png")
    os.makedirs(os.path.dirname(png_target), exist_ok=True)
    atomic_write_bytes(png_target, png)
    _remove_stale(base, world_dir, keep=("png",))
    return {"image": {"file": base + ".png", "name": saved_name}}


def _remove_stale(base: str, world_dir: str, keep: Tuple[str, ...]) -> None:
    for extension in ("svg", "png", "jpg", "jpeg"):
        if extension in keep:
            continue
        try:
            os.remove(_target(world_dir, f"{base}.{extension}"))
        except FileNotFoundError:
            pass


def available(world_dir: str, kind: str, value: Any) -> bool:
    """Whether an import record still names the files it was saved with."""
    try:
        meta = clean_meta(value, kind)
        source = _target(world_dir, meta["file"])
        if not os.path.isfile(source):
            return False
        if meta["file"].endswith(".svg"):
            return os.path.isfile(_target(world_dir, meta["file"][:-4] + ".png"))
        return True
    except (ValueError, TypeError, AttributeError):
        return False


def artwork(world_dir: str, kind: str, value: Any,
            title: str = "") -> Optional[Tuple[bytes, bytes]]:
    """An imported picture as (SVG, PNG) bytes, or None when it is gone.

    A raster import is wrapped in an SVG so every reader that shows the
    generated drawing as SVG can show it too. An imported SVG is already
    that drawing; its PNG beside it serves the manuscript exports.
    """
    try:
        meta = clean_meta(value, kind)
    except (ValueError, TypeError, AttributeError):
        return None
    relative = meta["file"]
    try:
        source = _target(world_dir, relative)
        with open_shared(source, "rb") as handle:
            raw = handle.read()
    except (OSError, ValueError):
        return None
    if not raw:
        return None
    if relative.endswith(".svg"):
        sidecar = _target(world_dir, relative[:-4] + ".png")
        try:
            with open_shared(sidecar, "rb") as handle:
                png = handle.read()
        except OSError:
            return None
        if not png:
            return None
        try:
            clean = sanitize_svg(raw)
        except ValueError:
            return None
        if title:
            try:
                root = ET.fromstring(clean)
            except ET.ParseError:
                return None
            _title_svg(root, title)
            clean = ET.tostring(root, encoding="utf-8", xml_declaration=False)
        return clean, png
    try:
        png, width, height = _normalise_png(raw)
    except ValueError:
        return None
    return wrapper_svg(png, width, height, title), png

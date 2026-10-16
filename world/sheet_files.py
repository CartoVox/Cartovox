"""Rendered sheets kept in a world folder: lossless WebP on disk, PNG on the way out.

Atlas plates and city plans are the bulk of a world folder. They are stored
as lossless WebP, which holds exactly the same pixels as PNG in about a fifth
less space. Everything that hands a sheet to the author as a file (a "PNG"
download, the Foundry module, the Obsidian vault, an EPUB) converts it back to
PNG on the way out, pixel for pixel.

Every reader goes through :func:`find_sheet` / :func:`sheet_suffix` and so
accepts either suffix: a world whose sheets were drawn before the switch shows
its PNGs until the next rebuild draws them again as WebP.
"""

from __future__ import annotations

import io
import os

#: The suffix new sheets are written with.
SHEET_SUFFIX = ".webp"
#: Every suffix a stored sheet may carry, preferred first.
SHEET_SUFFIXES = (".webp", ".png")
#: Folders whose sheets are kept as WebP and served as PNG when a ``.png``
#: address is asked for.
SHEET_FOLDERS = ("plates", "city_plans")
# Lossless. ``method`` and ``quality`` set the encoder's effort only, never the
# pixels. Quality 0 at method 1 measured 22.6% smaller than the PNG the atlas
# wrote at half the extra encode time of quality 50 (26.5%), so a plate set's
# write costs seconds, not a minute and a half. ``exact`` keeps colour under
# transparent pixels.
WEBP_OPTIONS = {"format": "WEBP", "lossless": True, "quality": 0, "method": 1,
                "exact": True}


def sheet_suffix(name: str) -> str | None:
    """``.webp`` or ``.png`` when ``name`` is a stored sheet, else None."""
    lower = str(name).lower()
    for suffix in SHEET_SUFFIXES:
        if lower.endswith(suffix):
            return suffix
    return None


def is_sheet(name: str) -> bool:
    return sheet_suffix(name) is not None


def sheet_stem(name: str) -> str:
    """``name`` without its sheet suffix (unchanged when it has none)."""
    suffix = sheet_suffix(name)
    return str(name)[:-len(suffix)] if suffix else str(name)


def sheet_name(stem: str) -> str:
    """The file name a new sheet called ``stem`` is written under."""
    return f"{stem}{SHEET_SUFFIX}"


def png_name(name: str) -> str:
    """The name a sheet is handed out under: always ``.png``."""
    return f"{sheet_stem(name)}.png"


def find_sheet(path: str) -> str | None:
    """The stored file for ``path`` under either suffix, WebP first, or None.

    ``path`` may name the sheet with either suffix or none.
    """
    stem = sheet_stem(path)
    for suffix in SHEET_SUFFIXES:
        candidate = stem + suffix
        if os.path.isfile(candidate):
            return candidate
    return None


def save_sheet(image, path: str) -> None:
    """Write ``image`` to ``path``: lossless WebP for ``.webp``, else by suffix."""
    if str(path).lower().endswith(".webp"):
        image.save(path, **WEBP_OPTIONS)
    else:
        image.save(path)


def drop_png_twin(path: str) -> None:
    """Remove the PNG an older build kept beside the WebP just written to ``path``."""
    if str(path).lower().endswith(".webp"):
        twin = sheet_stem(path) + ".png"
        if os.path.isfile(twin):
            os.remove(twin)


def png_bytes(path: str) -> bytes:
    """The sheet at ``path`` as PNG bytes, pixel for pixel.

    A PNG is returned as stored; a WebP is decoded and encoded as PNG.
    """
    with open(path, "rb") as handle:
        data = handle.read()
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return data
    from PIL import Image

    with Image.open(io.BytesIO(data)) as image:
        out = io.BytesIO()
        image.save(out, "PNG")
    return out.getvalue()

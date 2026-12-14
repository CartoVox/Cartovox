"""Per-glyph fallback for the Pillow faces map names are set in.

A bundled display or body face need not carry every letter a world can
name: Azgaar's name bases, a tongue's letters and an author's own names use
extended Latin and IPA (ɔ ɛ ʃ Ṫ ŋ ð þ æ œ). Pillow's FreeTypeFontFamily is
not available in the Pillow shipped here, so a line is split into runs by
which face carries each glyph. The primary face stays first; DejaVu Serif
or Sans from matplotlib's data directory follows, then the bundled Noto
script faces. A run is drawn and measured with the face that will set it,
so placement, collision boxes and halos agree with the picture.

Only names should use this: figures, furniture and labels whose face is
deliberately fixed are left to their own drawing.
"""
from __future__ import annotations

import os
from functools import lru_cache
from typing import Iterable, Sequence

from PIL import ImageFont
from fontTools.ttLib import TTFont


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_VENDOR = os.path.join(ROOT, "web", "vendor", "fonts")
_SANS_HINTS = ("sans", "archivo", "atkinson", "dmmono", "opendyslexic")


def mpl_font_dir() -> str | None:
    try:
        import matplotlib
        return os.path.join(matplotlib.get_data_path(), "fonts", "ttf")
    except Exception:
        return None


def _vendor(name: str) -> str | None:
    path = os.path.join(_VENDOR, name)
    return path if os.path.isfile(path) else None


@lru_cache(maxsize=256)
def _cmap(path: str, index: int = 0) -> frozenset[int]:
    try:
        with TTFont(path, fontNumber=int(index)) as font:
            return frozenset((font.getBestCmap() or {}).keys())
    except Exception:
        return frozenset()


def _font_key(font) -> tuple[str, int]:
    return (str(getattr(font, "path", "") or ""), int(getattr(font, "index", 0) or 0))


def font_covers(font, ch: str) -> bool:
    """Whether ``font`` has a glyph for ``ch``; spaces need no glyph."""
    if not ch or ch.isspace():
        return True
    path, index = _font_key(font)
    return bool(path) and ord(ch[0]) in _cmap(path, index)


def _sans_like(font) -> bool:
    path, _index = _font_key(font)
    text = path.lower()
    try:
        family, _style = font.getname()
        text += " " + str(family).lower()
    except Exception:
        pass
    return any(hint in text for hint in _SANS_HINTS)


def _fallback_paths(font, extra: Iterable = ()) -> list[str]:
    mpl = mpl_font_dir()
    primary = os.path.abspath(str(getattr(font, "path", "") or ""))
    preferred = "DejaVuSans.ttf" if _sans_like(font) else "DejaVuSerif.ttf"
    paths = []
    if mpl:
        paths.append(os.path.join(mpl, preferred))
        # A face with a missing Latin letter still leaves its own script to
        # the bundled script faces; both DejaVu cuts cover the IPA names.
        other = "DejaVuSerif.ttf" if preferred == "DejaVuSans.ttf" else "DejaVuSans.ttf"
        paths.append(os.path.join(mpl, other))
    for name in ("NotoSansArabic-Variable.ttf", "NotoSansDevanagari-Variable.ttf",
                 "NotoSansHebrew-Regular.ttf", "NotoSansKhmer-Variable.ttf",
                 "NotoSansThai-Variable.ttf"):
        path = _vendor(name)
        if path:
            paths.append(path)
    for value in extra or ():
        paths.append(str(getattr(value, "path", value) or ""))
    out = []
    seen = {primary}
    for path in paths:
        if not path or path in seen or not os.path.isfile(path):
            continue
        seen.add(path)
        out.append(path)
    return out


@lru_cache(maxsize=512)
def _fallback_face(path: str, index: int, size: int):
    try:
        return ImageFont.truetype(path, int(size), index=int(index))
    except Exception:
        return None


def fallback_fonts(font, extra: Iterable = ()) -> tuple:
    """The fallback faces for ``font`` at its own size, primary excluded."""
    size = int(getattr(font, "size", 12) or 12)
    out = []
    for path in _fallback_paths(font, extra):
        face = _fallback_face(path, 0, size)
        if face is not None:
            out.append(face)
    return tuple(out)


def font_runs(text: str, font, extra: Iterable = ()) -> list[tuple[str, object]]:
    """Each glyph paired with the first face in the chain that has it."""
    fallbacks = fallback_fonts(font, extra)
    out = []
    for ch in str(text):
        chosen = font
        if not font_covers(font, ch):
            chosen = next((face for face in fallbacks if font_covers(face, ch)), font)
        out.append((ch, chosen))
    return out


def _groups(runs: Sequence[tuple[str, object]]) -> list[tuple[str, object]]:
    out = []
    for ch, face in runs:
        if out and out[-1][1] is face:
            out[-1] = (out[-1][0] + ch, face)
        else:
            out.append((ch, face))
    return out


def run_width(draw, runs: Sequence[tuple[str, object]]) -> float:
    return float(sum(draw.textlength(group, font=face) for group, face in _groups(runs)))


def draw_runs(draw, xy, runs: Sequence[tuple[str, object]], fill, *,
              anchor: str = "la", **kwargs) -> None:
    """Draw runs at one line. A single face draws the old whole string, so
    kerning is untouched; mixed runs are set left to right in their faces."""
    groups = _groups(runs)
    width = run_width(draw, runs)
    x, y = xy
    if anchor.startswith("m"):
        x -= width / 2.0
    elif anchor.startswith("r"):
        x -= width
    vertical = anchor[1:] or "a"
    for group, face in groups:
        if group:
            draw.text((x, y), group, font=face, fill=fill,
                      anchor="l" + vertical, **kwargs)
        x += draw.textlength(group, font=face)


def text_length(draw, text: str, font, extra: Iterable = ()) -> float:
    return run_width(draw, font_runs(text, font, extra))


def text_bbox(draw, xy, text: str, font, *, anchor: str = "la",
              stroke_width: float = 0, extra: Iterable = ()):
    runs = font_runs(text, font, extra)
    groups = _groups(runs)
    width = run_width(draw, runs)
    x, y = xy
    if anchor.startswith("m"):
        x -= width / 2.0
    elif anchor.startswith("r"):
        x -= width
    vertical = anchor[1:] or "a"
    boxes = []
    for group, face in groups:
        if group:
            boxes.append(draw.textbbox((x, y), group, font=face,
                                       anchor="l" + vertical, stroke_width=stroke_width))
        x += draw.textlength(group, font=face)
    if not boxes:
        return (x, y, x, y)
    return (min(b[0] for b in boxes), min(b[1] for b in boxes),
            max(b[2] for b in boxes), max(b[3] for b in boxes))


def draw_text(draw, xy, text: str, font, fill, *, anchor: str = "la",
              extra: Iterable = (), **kwargs) -> None:
    draw_runs(draw, xy, font_runs(text, font, extra), fill, anchor=anchor, **kwargs)


def path_covers(path: str, ch: str) -> bool:
    """Whether the font file at ``path`` has a glyph for ``ch``."""
    if not ch or ch.isspace():
        return True
    return ord(ch[0]) in _cmap(str(path), 0)


def matplotlib_face_for_text(face, text: str, *, italic: bool = False):
    """Return ``face`` when it carries every glyph of ``text``, else a DejaVu
    ``FontProperties`` from matplotlib's data directory. Used by PDF writers
    whose text objects embed one face, so an extended name gets a face that
    actually draws it without changing ASCII runs."""
    try:
        path = face.get_file() if hasattr(face, "get_file") else None
    except Exception:
        path = None
    if path and all(path_covers(path, ch) for ch in str(text)):
        return face
    from matplotlib.font_manager import FontProperties
    mpl = mpl_font_dir()
    name = ("DejaVuSerif-Italic.ttf" if italic else "DejaVuSerif.ttf") if mpl else ""
    return FontProperties(fname=os.path.join(mpl, name)) if mpl and os.path.isfile(
        os.path.join(mpl, name)) else face


def svg_fallback_css(sans: bool = False) -> str:
    """An inline ``@font-face`` rule for the committed DejaVu subset."""
    import base64
    name = "CartoVoxFallbackSans" if sans else "CartoVoxFallbackSerif"
    path = os.path.join(_VENDOR, name + ".woff2")
    if not os.path.isfile(path):
        return ""
    data = base64.b64encode(open(path, "rb").read()).decode("ascii")
    return (f"@font-face {{ font-family: 'CartoVox Fallback "
            f"{'Sans' if sans else 'Serif'}'; font-style: normal; font-weight: 100 900; "
            f"src: url('data:font/woff2;base64,{data}') format('woff2'); }}")


def needs_fallback(text: str) -> bool:
    """A cheap test for names beyond Latin-1, where a plate's face may fail."""
    return any(ord(ch) > 0xFF for ch in str(text))

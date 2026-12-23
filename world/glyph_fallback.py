"""Per-glyph fallback for the Pillow faces map names are set in.

A bundled display or body face need not carry every letter a world can
name: Azgaar's name bases, a tongue's letters and an author's own names use
extended Latin and IPA (ɔ ɛ ʃ Ṫ ŋ ð þ æ œ). Pillow's FreeTypeFontFamily is
not available in the Pillow shipped here, so a line is split into runs by
which face carries each glyph. The primary face stays first; DejaVu Serif
or Sans from matplotlib's data directory follows, then the bundled Noto
script faces, then the system's own Chinese, Japanese and Korean faces. A run
is drawn and measured with the face that will set it, so placement, collision
boxes and halos agree with the picture. Matplotlib's own text gets the same
faces from :func:`install_matplotlib`, called as Matplotlib is loaded
(``world/__init__.py``).

Only names should use this: figures, furniture and labels whose face is
deliberately fixed are left to their own drawing.
"""
from __future__ import annotations

import os
import sys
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


#: The bundled faces of whole scripts, in the order they are tried.
SCRIPT_FACES = ("NotoSansArabic-Variable.ttf", "NotoSansDevanagari-Variable.ttf",
                "NotoSansHebrew-Regular.ttf", "NotoSansKhmer-Variable.ttf",
                "NotoSansThai-Variable.ttf")
#: Chinese, Japanese and Korean faces are too large to bundle, so those names
#: are set in one the system has: these files, in this order.
_HOST_FACES = {
    "darwin": ("/System/Library/Fonts/Hiragino Sans GB.ttc",
               "/System/Library/Fonts/AppleSDGothicNeo.ttc",
               "/System/Library/Fonts/PingFang.ttc",
               "/System/Library/Fonts/Supplemental/Arial Unicode.ttf"),
    "win32": ("YuGothM.ttc", "msyh.ttc", "malgun.ttf", "msgothic.ttc", "simsun.ttc", "Nirmala.ttc", "Nirmala.ttf"),
}
_HOST_FACE_STARTS = ("NotoSansCJK-Regular", "NotoSansCJK", "SourceHanSans", "NotoSansJP", "NotoSansKR", "NotoSansSC",
                     "wqy-zenhei", "wqy-microhei", "DroidSansFallbackFull", "FreeSerif.ttf",
                     "unifont.otf", "unifont.ttf")
_HOST_FACE_LIMIT = 4


def _may_embed(path: str) -> bool:
    """Whether the face's own terms (OS/2 fsType) let a document carry it."""
    try:
        with TTFont(path, fontNumber=0, lazy=True) as font:
            return (int(font["OS/2"].fsType) & 0x000F) != 0x0002
    except Exception:
        return False


@lru_cache(maxsize=1)
def host_script_faces() -> tuple[str, ...]:
    """Files of this system's own faces for the scripts none is bundled for."""
    if sys.platform in ("darwin", "win32"):
        folder = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")
        found = [os.path.join(folder, name) for name in _HOST_FACES[sys.platform]]
    else:
        files: dict[str, str] = {}
        home = os.path.expanduser("~")
        for root in ("/usr/share/fonts", "/usr/local/share/fonts",
                     os.path.join(home, ".local", "share", "fonts"), os.path.join(home, ".fonts")):
            for folder, _folders, names in os.walk(root):
                for name in names:
                    if name.lower().endswith((".ttf", ".ttc", ".otf")):
                        files.setdefault(name, os.path.join(folder, name))
        found = [next((files[name] for name in sorted(files) if name.startswith(start)), "")
                 for start in _HOST_FACE_STARTS]
    out: list[str] = []
    for path in found:
        if len(out) < _HOST_FACE_LIMIT and path and path not in out and os.path.isfile(path) and _may_embed(path):
            out.append(path)
    return tuple(out)


def install_matplotlib(font_manager) -> None:
    """Give every Matplotlib text the same fallback faces, after its own.

    Charts, PDF sheets and books name one face, often by file, and Matplotlib
    then sets a name in any other script as empty boxes. It takes a list of
    faces for the glyphs the first lacks, so the list is made longer in the
    one place all its writers read it."""
    manager = font_manager.FontManager
    chosen = manager._find_fonts_by_props
    if getattr(chosen, "cartovox_scripts", False):
        return

    def with_scripts(self, prop, fontext="ttf", *args, **kwargs):
        paths = chosen(self, prop, fontext, *args, **kwargs)
        if fontext != "ttf":
            return paths
        held = {str(getattr(path, "path", path)) for path in paths}
        return [*paths, *(path for path in _matplotlib_faces() if path not in held)]

    with_scripts.cartovox_scripts = True
    manager._find_fonts_by_props = with_scripts


@lru_cache(maxsize=1)
def _matplotlib_faces() -> tuple[str, ...]:
    folder = mpl_font_dir()
    paths = [os.path.join(folder, name) for name in ("DejaVuSans.ttf",)] if folder else []
    paths += [path for path in map(_vendor, SCRIPT_FACES) if path]
    return tuple(path for path in (*paths, *host_script_faces()) if os.path.isfile(path))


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
    paths += [path for path in map(_vendor, SCRIPT_FACES) if path]
    for value in extra or ():
        paths.append(str(getattr(value, "path", value) or ""))
    paths += host_script_faces()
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


def _on_baseline(groups, font, y: float, vertical: str) -> tuple[float, str]:
    """Where a line of several faces stands so that they share ``font``'s
    baseline: each face hung from its own top would sit at its own height."""
    if len(groups) < 2 or font is None or vertical not in "amd":
        return y, vertical
    try:
        ascent, descent = font.getmetrics()
    except Exception:
        return y, vertical
    return y + {"a": ascent, "m": (ascent - descent) / 2.0, "d": -descent}[vertical], "s"


def draw_runs(draw, xy, runs: Sequence[tuple[str, object]], fill, *,
              anchor: str = "la", font=None, **kwargs) -> None:
    """Draw runs at one line. A single face draws the old whole string, so
    kerning is untouched; mixed runs are set left to right in their faces, on
    the baseline of ``font`` (the face that was asked for)."""
    groups = _groups(runs)
    width = run_width(draw, runs)
    x, y = xy
    if anchor.startswith("m"):
        x -= width / 2.0
    elif anchor.startswith("r"):
        x -= width
    y, vertical = _on_baseline(groups, font, y, anchor[1:] or "a")
    for group, face in groups:
        if group:
            draw.text((x, y), group, font=face, fill=fill,
                      anchor="l" + vertical, **kwargs)
        x += draw.textlength(group, font=face)


def font_length(text: str, font) -> float:
    """``font.getlength`` with every letter measured in the face that draws it."""
    return float(sum(face.getlength(group) for group, face in _groups(font_runs(text, font))))


def wrap_text(text: str, font, width: float) -> list[str]:
    """``text`` in lines no wider than ``width``: between words, and inside a
    word only where one is wider than a line (Chinese and Japanese have no
    spaces to break at)."""
    lines: list[str] = []
    current = ""
    for word in str(text).split():
        trial = f"{current} {word}" if current else word
        if font_length(trial, font) <= width:
            current = trial
            continue
        if current:
            lines.append(current)
        while len(word) > 1 and font_length(word, font) > width:
            cut = 1
            while cut < len(word) and font_length(word[:cut + 1], font) <= width:
                cut += 1
            lines.append(word[:cut])
            word = word[cut:]
        current = word
    if current:
        lines.append(current)
    return lines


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
    y, vertical = _on_baseline(groups, font, y, anchor[1:] or "a")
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
    draw_runs(draw, xy, font_runs(text, font, extra), fill, anchor=anchor, font=font, **kwargs)


def face_for(text: str, font, extra: Iterable = ()):
    """The one face that sets the whole of ``text``: ``font`` when it can, else
    the first fallback with every letter, else the one with the most."""
    letters = [ch for ch in str(text) if not ch.isspace()]
    if all(font_covers(font, ch) for ch in letters):
        return font
    faces = (font, *fallback_fonts(font, extra))
    return max(faces, key=lambda face: sum(font_covers(face, ch) for ch in letters))


class ScriptDraw:
    """A Pillow drawing whose words are set, measured and boxed in the faces
    that have their letters; everything else is the drawing's own."""

    def __init__(self, draw):
        self._draw = draw

    def __getattr__(self, name):
        return getattr(self._draw, name)

    def text(self, xy, text, fill=None, font=None, anchor=None, **kwargs) -> None:
        if font is None or "\n" in str(text):
            self._draw.text(xy, text, fill=fill, font=font, anchor=anchor, **kwargs)
        else:
            draw_text(self._draw, xy, str(text), font, fill, anchor=anchor or "la", **kwargs)

    def textlength(self, text, font=None, **kwargs) -> float:
        if font is None:
            return self._draw.textlength(text, font=font, **kwargs)
        return text_length(self._draw, str(text), font)

    def textbbox(self, xy, text, font=None, anchor=None, stroke_width=0, **kwargs):
        if font is None or "\n" in str(text):
            return self._draw.textbbox(xy, text, font=font, anchor=anchor, stroke_width=stroke_width, **kwargs)
        return text_bbox(self._draw, xy, str(text), font, anchor=anchor or "la", stroke_width=stroke_width)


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

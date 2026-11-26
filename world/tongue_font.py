"""A tongue's script as a font an author can install and type in.

The script sheet (world/tongue_script.py) draws each sign as strokes of a
pen; a font needs outlines. Every stroke here is turned into the outline a
round pen of the chosen weight would leave -- a capsule for each straight
piece, so joins and ends are round -- in TrueType's quadratic contours, and
the capsules of one sign are left overlapping, flagged as such, the way
variable fonts ship (every rasteriser fills overlaps by the non-zero rule).

Each sign answers the letters the tongue is written in. A one-letter sound
is a character in the font's ``cmap``, upper and lower case alike; a sound
spelled with two or more letters (th, kh, ng) is a ligature, so typing the
letters gives its one sign wherever ligatures are on, as they are by
default in every word processor and browser. Letters the tongue lacks get
signs in the same hand, so any Latin text can be typed; accented letters
fall back to their bare letter's sign. Digits are invented numerals in the
same hand, and spaces and common punctuation are plain marks.

The metrics are the usual ones -- 1000 units to the em, signs 700 tall on
the baseline, 800 up and 200 down -- with each sign's advance its own ink
plus an even margin, and no kerning. The name table names the family for
the tongue (``Aeloria Script``) and says the author owns it; OS/2 ``fsType``
is 0, installable, so the font may be embedded in a PDF or an e-book.
"""
from __future__ import annotations

import datetime
import hashlib
import io
import math
import re
import unicodedata
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from .tongue_script import (_STROKES, _XS, _YS, _free_lines, _hash, _sign_lines,
                            alphabet, hand)

UPM = 1000
#: Sign units (a sign is 16 tall) to font units: a sign stands 700 high.
SCALE = 700.0 / 16.0
ASCENDER = 800
DESCENDER = -200
LINE_GAP = 100
#: The pen's width in sign units, the weight class and the style name.
WEIGHTS: Dict[str, Tuple[float, int, str]] = {
    "light": (1.1, 300, "Light"),
    "regular": (1.6, 400, "Regular"),
    "bold": (2.4, 700, "Bold"),
}
#: The letters every font answers, the tongue's own or not.
LATIN = tuple("abcdefghijklmnopqrstuvwxyz")
#: How many signs a font draws at most: the tongue's sounds, then Latin.
MAX_FONT_SIGNS = 96
#: The margin each side of a sign's ink, in sign units.
_SIDE = 1.6
_SPACE = 7.0
#: The glyf flag for a simple glyph whose contours overlap.
_OVERLAP_SIMPLE = 0x40
LICENCE = ("The author who made this script in CartoVox owns this font and may use, "
           "share, change and sell it freely. CartoVox claims no rights in it.")


# ---------------------------------------------------------------------------
# Marks that are not sounds: numerals and punctuation
# ---------------------------------------------------------------------------

def _stroke(points: Sequence[Tuple[float, float]], curve: bool = False) -> Dict[str, Any]:
    return {"points": [list(p) for p in points], "curve": curve, "closed": False}


#: Punctuation as free strokes in the sign box (y down, baseline at 16).
PUNCTUATION: Dict[str, Tuple[str, List[Dict[str, Any]]]] = {
    ".": ("period", [_stroke([(1.0, 15.2)])]),
    ",": ("comma", [_stroke([(1.2, 15.0), (0.2, 17.6)])]),
    ":": ("colon", [_stroke([(1.0, 8.0)]), _stroke([(1.0, 15.2)])]),
    ";": ("semicolon", [_stroke([(1.2, 8.0)]), _stroke([(1.2, 15.0), (0.2, 17.6)])]),
    "-": ("hyphen", [_stroke([(0.0, 9.0), (6.0, 9.0)])]),
    "'": ("quotesingle", [_stroke([(1.0, 0.5), (0.4, 3.5)])]),
    '"': ("quotedbl", [_stroke([(1.0, 0.5), (0.4, 3.5)]), _stroke([(3.4, 0.5), (2.8, 3.5)])]),
    "!": ("exclam", [_stroke([(1.0, 0.0), (1.0, 11.0)]), _stroke([(1.0, 15.2)])]),
    "?": ("question", [_stroke([(0.0, 3.5), (0.4, -0.2), (6.0, 0.4), (6.0, 5.2), (3.0, 7.4), (3.0, 11.0)],
                               curve=True), _stroke([(3.0, 15.2)])]),
    "(": ("parenleft", [_stroke([(4.0, -1.0), (-0.6, 7.5), (4.0, 17.0)], curve=True)]),
    ")": ("parenright", [_stroke([(0.0, -1.0), (4.6, 7.5), (0.0, 17.0)], curve=True)]),
}
#: Characters drawn with another's mark: curly quotes, dashes.
PUNCTUATION_ALIASES = {"‘": "'", "’": "'", "“": '"', "”": '"',
                       "–": "-", "—": "-", "·": "."}
_DIGIT_NAMES = ("zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine")


def numerals(key: str) -> List[List[Dict[str, Any]]]:
    """Ten invented numerals in the tongue's hand: each a bar on top, the
    mark every numeral shares, over one or two strokes of the sign grid
    drawn three quarters tall, no two alike. Zero is the bar over a ring."""
    xs = [x * 8.0 / 12.0 for x in _XS]
    ys = [4.0 + y * 12.0 / 16.0 for y in _YS]
    pool = [s for s in _STROKES if not (s[0][1] == 0 and s[1][1] == 0)]
    out: List[List[Dict[str, Any]]] = []
    taken: set = set()
    bar = _stroke([(0.0, 4.0), (8.0, 4.0)])
    ring = {"points": [[4.0 + 2.6 * math.cos(i * math.pi / 4), 10.5 + 2.6 * math.sin(i * math.pi / 4)]
                       for i in range(8)], "curve": True, "closed": True}
    out.append([bar, ring])
    for digit in range(1, 10):
        picks: List[Tuple] = []
        for salt in range(64):
            value = _hash("numeral", key, digit, salt)
            count = 1 + (digit > 3) + ((value >> 3) & 1 if digit > 6 else 0)
            picks = []
            for step in range(count):
                pick = pool[(value >> (5 + step * 7)) % len(pool)]
                if pick not in picks:
                    picks.append(pick)
            if frozenset(picks) not in taken:
                break
        taken.add(frozenset(picks))
        strokes = [bar] + [_stroke([(xs[a[0]], ys[a[1]]), (xs[b[0]], ys[b[1]])]) for a, b in picks]
        out.append(strokes)
    return out


# ---------------------------------------------------------------------------
# Outlines
# ---------------------------------------------------------------------------

def _arc(pen: Any, cx: float, cy: float, radius: float, start: float, end: float) -> None:
    """A circular arc from the pen's point (at angle ``start``) to ``end``,
    as quadratic pieces of at most 45 degrees."""
    steps = max(1, int(math.ceil(abs(end - start) / (math.pi / 4) - 1e-9)))
    step = (end - start) / steps
    reach = radius / math.cos(step / 2)
    for index in range(steps):
        a0 = start + index * step
        mid, a1 = a0 + step / 2, a0 + step
        pen.qCurveTo((round(cx + reach * math.cos(mid)), round(cy + reach * math.sin(mid))),
                     (round(cx + radius * math.cos(a1)), round(cy + radius * math.sin(a1))))


def _dot(pen: Any, x: float, y: float, radius: float) -> None:
    pen.moveTo((round(x), round(y + radius)))
    _arc(pen, x, y, radius, math.pi / 2, math.pi / 2 - math.tau)
    pen.closePath()


def _capsule(pen: Any, a: Tuple[float, float], b: Tuple[float, float], radius: float) -> None:
    """The ink of a round pen drawn from ``a`` to ``b``: one clockwise
    contour, its two ends half circles."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    if math.hypot(dx, dy) < 1.0:
        _dot(pen, a[0], a[1], radius)
        return
    angle = math.atan2(dy, dx)
    nx, ny = radius * math.cos(angle + math.pi / 2), radius * math.sin(angle + math.pi / 2)
    pen.moveTo((round(a[0] + nx), round(a[1] + ny)))
    pen.lineTo((round(b[0] + nx), round(b[1] + ny)))
    _arc(pen, b[0], b[1], radius, angle + math.pi / 2, angle - math.pi / 2)
    pen.lineTo((round(a[0] - nx), round(a[1] - ny)))
    _arc(pen, a[0], a[1], radius, angle - math.pi / 2, angle - 3 * math.pi / 2)
    pen.closePath()


def _placed(lines: Iterable[Sequence[Tuple[float, float]]], lean: float) -> List[List[Tuple[float, float]]]:
    """Sign-box polylines (y down) in font units on the baseline, leaned."""
    return [[((x + lean * (16.0 - y)) * SCALE, (16.0 - y) * SCALE) for x, y in line] for line in lines]


def _ink_glyph(lines: Sequence[Sequence[Tuple[float, float]]], radius: float, side: float):
    """The glyph for some placed polylines, moved so its ink starts
    ``side`` units in, and its advance."""
    from fontTools.pens.ttGlyphPen import TTGlyphPen
    xs = [x for line in lines for x, _y in line]
    if not xs:
        return TTGlyphPen(None).glyph(), int(round(_SPACE * SCALE))
    shift = side + radius - min(xs)
    pen = TTGlyphPen(None)
    for line in lines:
        moved = [(x + shift, y) for x, y in line]
        if len(moved) == 1 or all(p == moved[0] for p in moved):
            _dot(pen, moved[0][0], moved[0][1], radius)
            continue
        for a, b in zip(moved, moved[1:]):
            if a != b:
                _capsule(pen, a, b, radius)
    glyph = pen.glyph()
    if glyph.numberOfContours > 1:
        glyph.flags[0] |= _OVERLAP_SIMPLE
    advance = int(round(max(xs) + shift + radius + side))
    return glyph, advance


def _notdef():
    from fontTools.pens.ttGlyphPen import TTGlyphPen
    pen = TTGlyphPen(None)
    for (x0, y0, x1, y1), clockwise in (((60, 0, 440, 700), True), ((120, 60, 380, 640), False)):
        corners = [(x0, y0), (x0, y1), (x1, y1), (x1, y0)]
        if not clockwise:
            corners.reverse()
        pen.moveTo(corners[0])
        for corner in corners[1:]:
            pen.lineTo(corner)
        pen.closePath()
    return pen.glyph(), 500


# ---------------------------------------------------------------------------
# The font
# ---------------------------------------------------------------------------

def _nfc(text: str) -> str:
    return unicodedata.normalize("NFC", str(text))


def _glyph_name(char: str) -> str:
    if len(char) == 1 and ("a" <= char <= "z"):
        return char
    return f"uni{ord(char):04X}" if ord(char) <= 0xFFFF else f"u{ord(char):05X}"


def _ascii(text: str) -> str:
    bare = unicodedata.normalize("NFKD", str(text)).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^A-Za-z0-9]+", "", bare.title())


def family_name(label: str) -> str:
    return f"{re.sub(r'\s+', ' ', str(label)).strip()[:48] or 'Tongue'} Script"


def build_font(spec: Mapping[str, Any], key: str, label: str,
               weight: str = "regular") -> bytes:
    """The tongue's script as a TrueType font (``.ttf`` bytes)."""
    from fontTools.feaLib.builder import addOpenTypeFeaturesFromString
    from fontTools.fontBuilder import FontBuilder

    if weight not in WEIGHTS:
        raise ValueError(f"A font weight is one of {', '.join(WEIGHTS)}")
    width, weight_class, style_name = WEIGHTS[weight]
    radius = width * SCALE / 2
    style = hand(key)
    lean = math.tan(math.radians(style["slant"]))
    signs = alphabet(spec, key, LATIN, limit=MAX_FONT_SIGNS)

    order = [".notdef", "space"]
    glyphs: Dict[str, Any] = {}
    metrics: Dict[str, Tuple[int, int]] = {}
    cmap: Dict[int, str] = {32: "space", 0xA0: "space"}

    def add(name: str, glyph: Any, advance: int) -> None:
        if name not in order:
            order.append(name)
        glyphs[name] = glyph
        xmin = min((x for x, _y in glyph.coordinates), default=0) if glyph.numberOfContours else 0
        metrics[name] = (advance, int(xmin))

    from fontTools.pens.ttGlyphPen import TTGlyphPen
    notdef, notdef_advance = _notdef()
    glyphs[".notdef"], metrics[".notdef"] = notdef, (notdef_advance, 60)
    glyphs["space"], metrics["space"] = TTGlyphPen(None).glyph(), (int(round(_SPACE * SCALE)), 0)

    side = _SIDE * SCALE
    ligatures: List[Tuple[List[str], str]] = []
    multi: List[Tuple[str, Mapping[str, Any]]] = []
    for row in signs:
        unit = _nfc(row["unit"]).lower()
        if len(unit) != 1:
            multi.append((unit, row))
            continue
        name = _glyph_name(unit)
        if name in glyphs:
            continue
        glyph, advance = _ink_glyph(_placed(_sign_lines(row, style), lean), radius, side)
        add(name, glyph, advance)
        cmap[ord(unit)] = name
        upper = unit.upper()
        if len(upper) == 1 and ord(upper) not in cmap:
            cmap[ord(upper)] = name

    # Accented letters the tongue does not write fall back to their bare
    # letter's sign, so French or Spanish words can still be typed.
    for code in range(0xC0, 0x250):
        char = chr(code)
        if code in cmap or not char.isalpha():
            continue
        bare = unicodedata.normalize("NFD", char)[0].lower()
        if bare != char.lower() and ord(bare) in cmap:
            cmap[code] = cmap[ord(bare)]

    for char, (name, strokes) in PUNCTUATION.items():
        glyph, advance = _ink_glyph(_placed(_free_lines(strokes), lean), radius, side * 0.6)
        add(name, glyph, advance)
        cmap[ord(char)] = name
    for char, base in PUNCTUATION_ALIASES.items():
        cmap.setdefault(ord(char), PUNCTUATION[base][0])
    for digit, strokes in enumerate(numerals(key)):
        glyph, advance = _ink_glyph(_placed(_free_lines(strokes), lean), radius, side)
        add(_DIGIT_NAMES[digit], glyph, advance)
        cmap[ord("0") + digit] = _DIGIT_NAMES[digit]

    # A sound of several letters: its sign, reached from its letters.
    for unit, row in multi:
        components = []
        for char in unit:
            name = cmap.get(ord(char))
            if name is None:
                bare = unicodedata.normalize("NFD", char)[0].lower()
                name = cmap.get(ord(bare)) if bare else None
            if name is None:
                break
            components.append(name)
        else:
            name = "_".join(components)
            if name in glyphs:
                continue
            glyph, advance = _ink_glyph(_placed(_sign_lines(row, style), lean), radius, side)
            add(name, glyph, advance)
            ligatures.append((components, name))

    family = family_name(label)
    ribbi = weight in ("regular", "bold")
    legacy_family = family if ribbi else f"{family} {style_name}"
    legacy_style = style_name if ribbi else "Regular"
    postscript = f"{_ascii(label)[:40] or 'Tongue'}Script-{style_name}"
    year = datetime.date.today().year
    fingerprint = hashlib.sha256(f"{key}|{label}|{weight}".encode("utf-8")).hexdigest()[:8]

    builder = FontBuilder(UPM, isTTF=True)
    builder.setupGlyphOrder(order)
    builder.setupCharacterMap(cmap)
    builder.setupGlyf({name: glyphs[name] for name in order})
    builder.setupHorizontalMetrics({name: metrics[name] for name in order})
    tops = [glyphs[name].yMax for name in order if glyphs[name].numberOfContours]
    bottoms = [glyphs[name].yMin for name in order if glyphs[name].numberOfContours]
    builder.setupHorizontalHeader(ascent=ASCENDER, descent=DESCENDER, lineGap=LINE_GAP)
    builder.setupNameTable({
        "copyright": f"Copyright {year} the author of this tongue. Made with CartoVox.",
        "familyName": legacy_family,
        "styleName": legacy_style,
        "uniqueFontIdentifier": f"CartoVox: {postscript} {fingerprint}",
        "fullName": f"{family} {style_name}",
        "version": "Version 1.000",
        "psName": postscript,
        "manufacturer": "CartoVox",
        "description": f"An invented script for {label}, one sign for each of its sounds.",
        "licenseDescription": LICENCE,
        "typographicFamily": family,
        "typographicSubfamily": style_name,
        "sampleText": str(label),
    })
    selection = (1 << 7) | ((1 << 5) if weight == "bold" else (1 << 6) if weight == "regular" else 0)
    if style["slant"] > 0:
        selection |= 1 << 9      # oblique
    builder.setupOS2(
        version=4, usWeightClass=weight_class, usWidthClass=5, fsType=0,
        sTypoAscender=ASCENDER, sTypoDescender=DESCENDER, sTypoLineGap=LINE_GAP,
        usWinAscent=max(ASCENDER + LINE_GAP // 2, max(tops, default=0)),
        usWinDescent=max(-DESCENDER, -min(bottoms, default=0)),
        sxHeight=int(SCALE * 16), sCapHeight=int(SCALE * 16),
        achVendID="NONE", fsSelection=selection,
        usDefaultChar=0, usBreakChar=32, usMaxContext=max([len(c) for c, _n in ligatures] or [1]),
    )
    builder.font["OS/2"].recalcUnicodeRanges(builder.font)
    builder.font["OS/2"].recalcCodePageRanges(builder.font)
    builder.setupPost(italicAngle=-float(style["slant"]))
    if weight == "bold":
        builder.font["head"].macStyle |= 1
    if ligatures:
        rules = "\n".join(f"    sub {' '.join(components)} by {name};" for components, name in
                          sorted(ligatures, key=lambda item: -len(item[0])))
        addOpenTypeFeaturesFromString(builder.font, (
            "languagesystem DFLT dflt;\nlanguagesystem latn dflt;\n"
            f"lookup sounds {{\n{rules}\n}} sounds;\n"
            "feature ccmp { lookup sounds; } ccmp;\n"
            "feature liga { lookup sounds; } liga;\n"))
    out = io.BytesIO()
    builder.save(out)
    return out.getvalue()


def check_font(raw: bytes) -> Dict[str, Any]:
    """A font read back: its family, the characters it answers and its
    ligatures as ``{"th": "t_h"}``. ValueError when fontTools or Pillow
    cannot read it, or a required table is missing."""
    from fontTools.ttLib import TTFont
    from PIL import ImageFont
    font = TTFont(io.BytesIO(raw))
    for table in ("head", "hhea", "maxp", "OS/2", "hmtx", "cmap", "name", "post", "glyf", "loca"):
        if table not in font:
            raise ValueError(f"The font has no {table} table")
    cmap = font.getBestCmap()
    reverse: Dict[str, str] = {}
    # A sign answers its lower-case letter first, then anything else.
    for code, name in sorted(cmap.items(), key=lambda item: (not chr(item[0]).islower(), item[0])):
        reverse.setdefault(name, chr(code))
    ligatures: Dict[str, str] = {}
    if "GSUB" in font:
        for lookup in font["GSUB"].table.LookupList.Lookup:
            for sub in lookup.SubTable:
                for first, rows in getattr(sub, "ligatures", {}).items():
                    for lig in rows:
                        letters = "".join(reverse.get(name, "?") for name in [first, *lig.Component])
                        ligatures[letters] = lig.LigGlyph
    ImageFont.truetype(io.BytesIO(raw), 48)
    return {"family": font["name"].getDebugName(16) or font["name"].getDebugName(1),
            "characters": "".join(chr(code) for code in sorted(cmap)),
            "ligatures": ligatures, "fs_type": font["OS/2"].fsType,
            "units_per_em": font["head"].unitsPerEm, "glyphs": len(font.getGlyphOrder())}


def sample_png(raw: bytes, text: str, size: int = 64):
    """``text`` typed in the font on paper (a PIL image), for a look at it.
    Pillow lays letters out one by one, so a ligature shows its letters."""
    from PIL import Image, ImageDraw, ImageFont
    font = ImageFont.truetype(io.BytesIO(raw), size)
    lines = str(text).splitlines() or [""]
    width = max(int(font.getlength(line)) for line in lines) + size
    height = int(len(lines) * size * 1.3) + size // 2
    image = Image.new("RGB", (max(width, 64), height), "#f6efdf")
    draw = ImageDraw.Draw(image)
    for index, line in enumerate(lines):
        draw.text((size // 2, size // 4 + index * size * 1.3), line, fill="#2b2118", font=font)
    return image


def file_name(label: str, weight: str = "regular") -> str:
    stem = re.sub(r"[^A-Za-z0-9]+", "-", unicodedata.normalize("NFKD", str(label))
                  .encode("ascii", "ignore").decode("ascii")).strip("-") or "tongue"
    return f"{stem}-script{'' if weight == 'regular' else '-' + weight}.ttf"


def world_font(world_dir: str, tongue: str, weight: str = "regular") -> Tuple[bytes, str, str]:
    """A saved world's tongue as a font: ``(bytes, file name, family)``,
    with the author's redrawn signs. KeyError for a tongue the world does
    not speak."""
    from .tongue_script import _world_tongue, script_key
    _names, specs, meta = _world_tongue(world_dir, tongue)
    spec = specs.get(tongue)
    if not spec:
        raise KeyError(f"No tongue {tongue!r} in this world")
    label = str(meta.get("label") or spec.get("label") or tongue.split(":")[-1].title())
    raw = build_font(spec, script_key(tongue, specs), label, weight)
    return raw, file_name(label, weight), family_name(label)


def add_to_your_fonts(world_dir: str, tongue: str, weight: str = "regular",
                      base: Optional[str] = None) -> Dict[str, Any]:
    """Build the tongue's font and keep it with the author's own fonts
    (world/author_fonts.py), so the Manuscript and Render Studio can set
    text in it at once. A font of the same name is replaced, not doubled."""
    from . import author_fonts
    raw, filename, family = world_font(world_dir, tongue, weight)
    check_font(raw)
    name = family if weight == "regular" else f"{family} {WEIGHTS[weight][2]}"
    for entry in author_fonts.listing(base).get("fonts") or []:
        if entry.get("name") == name:
            author_fonts.delete(entry["id"], base)
    return author_fonts.import_bytes(raw, filename, name=name, base=base)

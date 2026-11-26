"""A script for a tongue: one invented sign for each of its sounds.

Conlangers give a language a script for the same reason a map-maker gives a
realm arms: a handout written in it reads as a document of that world. This
draws one, for flavour, from the tongue's own sounds -- its inventory when
it has one, otherwise every letter its roots use. Each sound gets one sign
(an alphabet), so a name is written sign by sign and can be read back.

The signs share a hand. A tongue's key chooses it once: straight strokes or
curves, a shared upright stem or none, a slant. Consonants are full-height
signs of two or three strokes between the points of a small grid; vowels
are small marks, as many scripts make them, so a word has a rhythm of tall
and short. The same tongue always draws the same script, and two sounds
never share a sign.

The sheet is an SVG, with its own words in the reader's language
(world/ui_text.py say): the alphabet with each sign's letter, and a few
words written in it -- the tongue's name, its hearths and a phrase.

An author may redraw any sign (world/tongue_studio.py keeps the drawings
with the world): a redrawn sign is a list of free strokes in the same box,
carried on the spec as ``glyphs`` and drawn in place of the generated one
everywhere the script is written -- the sheet, a line, the map's lettering
and the font (world/tongue_font.py).
"""
from __future__ import annotations

import hashlib
import unicodedata
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple
from xml.sax.saxutils import escape

from .ui_text import Text, say

#: The sign grid: three columns and three rows of points, in sign units.
_XS = (0.0, 6.0, 12.0)
_YS = (0.0, 8.0, 16.0)
#: Every stroke a consonant may draw: a pair of grid points, as (col, row).
_POINTS = [(c, r) for r in range(3) for c in range(3)]
_STROKES = [(a, b) for i, a in enumerate(_POINTS) for b in _POINTS[i + 1:]
            if max(abs(a[0] - b[0]), abs(a[1] - b[1])) == 1 or (a[0] == b[0] and abs(a[1] - b[1]) == 2)
            or (a[1] == b[1] and abs(a[0] - b[0]) == 2)]
#: How many sounds a sheet draws, at most.
MAX_SIGNS = 40
_INK = "#2b2118"
_PAPER = "#f6efdf"
_FADED = "#7a6a55"
_VOWELS = "aeiouy"
_DIGRAPHS = ("th", "kh", "gh", "zh", "sh", "ch", "ph", "ng", "dh")


def _hash(*parts: Any) -> int:
    text = "\x1f".join(str(part) for part in parts)
    return int.from_bytes(hashlib.sha256(text.encode("utf-8")).digest()[:8], "big")


def _bare(text: str) -> str:
    return "".join(ch for ch in unicodedata.normalize("NFD", text) if not unicodedata.combining(ch))


def _is_vowel(unit: str) -> bool:
    bare = _bare(unit)
    return bool(bare) and all(ch in _VOWELS for ch in bare)


def hand(key: str) -> Dict[str, Any]:
    """The tongue's hand: curved or straight, a stem or none, its slant."""
    value = _hash("hand", key)
    return {"curved": bool(value & 1), "stem": bool(value & 2),
            "slant": (-8, 0, 0, 10)[(value >> 2) & 3]}


def sounds_of(spec: Mapping[str, Any]) -> Tuple[List[str], List[str]]:
    """The tongue's consonants and vowels, in the order its script lists
    them: the inventory's own order, or by use in its roots."""
    sounds = spec.get("sounds") or {}
    if sounds.get("consonants") or sounds.get("vowels"):
        consonants = [str(u).lower() for u in sounds.get("consonants") or []]
        vowels = [str(u).lower() for u in sounds.get("vowels") or []]
        for units in (sounds.get("groups") or {}).values():
            for unit in units:
                unit = str(unit).lower()
                if unit not in consonants and unit not in vowels:
                    (vowels if _is_vowel(unit) else consonants).append(unit)
        return consonants, vowels
    counts: Dict[str, int] = {}
    for bank in ("prefixes", "stems", "suffixes"):
        for morpheme in spec.get(bank) or []:
            for unit in _letters(str(morpheme.get("form") or "").lower()):
                counts[unit] = counts.get(unit, 0) + 1
    ordered = sorted(counts, key=lambda unit: (-counts[unit], unit))
    return ([u for u in ordered if not _is_vowel(u)], [u for u in ordered if _is_vowel(u)])


def _letters(form: str) -> List[str]:
    """A word as letters, the common two-letter sounds kept whole."""
    out, i = [], 0
    while i < len(form):
        if form[i:i + 2] in _DIGRAPHS:
            out.append(form[i:i + 2])
            i += 2
        elif form[i].isalpha():
            out.append(form[i])
            i += 1
        else:
            i += 1
    return out


def _consonant(key: str, unit: str, style: Mapping[str, Any], taken: set) -> List[Tuple]:
    """A consonant's strokes: two or three, unlike any other sign's."""
    for salt in range(64):
        value = _hash("consonant", key, unit, salt)
        count = 2 + (value & 1)
        strokes = []
        pool = [s for s in _STROKES if not (style["stem"] and s[0][0] == 1 == s[1][0])]
        for step in range(count):
            pick = pool[(value >> (4 + step * 7)) % len(pool)]
            if pick not in strokes:
                strokes.append(pick)
        signature = frozenset(strokes)
        if len(strokes) >= 2 and signature not in taken:
            taken.add(signature)
            return strokes
    return strokes


def _vowel(key: str, unit: str, taken: set) -> List[Tuple]:
    """A vowel's mark: a dot, a ring, a bar or a hook, one or two of them,
    in the upper half of the sign."""
    kinds = ("dot", "ring", "bar", "hook", "tick")
    for salt in range(64):
        value = _hash("vowel", key, unit, salt)
        first = kinds[value % len(kinds)]
        parts = [(first, (value >> 3) % 3)]
        if len(_bare(unit)) > 1 or (value >> 6) & 1:
            parts.append((kinds[(value >> 8) % len(kinds)], (value >> 11) % 3))
        signature = frozenset(parts)
        if len(set(parts)) == len(parts) and signature not in taken:
            taken.add(signature)
            return parts
    return parts


def alphabet(spec: Mapping[str, Any], key: str,
             words: Sequence[str] = (), limit: int = MAX_SIGNS) -> List[Dict[str, Any]]:
    """Every sound of the tongue with its sign: ``{"unit", "vowel", "strokes"
    or "marks"}``, consonants first. A letter of ``words`` the tongue's sounds
    lack (the c an author typed in its name) gets a sign of its own too.
    A sign the author redrew (``spec["glyphs"]``) also carries ``custom``,
    its strokes, which every drawing uses instead."""
    consonants, vowels = sounds_of(spec)
    known = set(consonants) | set(vowels)
    for word in words:
        for unit in _letters(_bare(str(word).lower())):
            if unit in known:
                continue
            # A two-letter sound the tongue lacks is written letter by letter.
            for piece in ([unit] if len(unit) == 1 else list(unit)):
                if piece not in known:
                    known.add(piece)
                    (vowels if _is_vowel(piece) else consonants).append(piece)
    style = hand(key)
    taken_c: set = set()
    taken_v: set = set()
    rows: List[Dict[str, Any]] = []
    for unit in consonants[:limit]:
        rows.append({"unit": unit, "vowel": False, "strokes": _consonant(key, unit, style, taken_c)})
    for unit in vowels[:max(0, limit - len(rows))]:
        rows.append({"unit": unit, "vowel": True, "marks": _vowel(key, unit, taken_v)})
    drawn = spec.get("glyphs") if isinstance(spec.get("glyphs"), Mapping) else {}
    for row in rows:
        strokes = clean_strokes(drawn.get(row["unit"]))
        if strokes:
            row["custom"] = strokes
    return rows


# ---------------------------------------------------------------------------
# Free strokes: a sign as the author redrew it
# ---------------------------------------------------------------------------

#: How many strokes, and points in one, a redrawn sign may hold.
MAX_STROKES = 12
MAX_STROKE_POINTS = 16
#: How far outside its 12 by 16 box a redrawn sign may reach.
_REACH = 2.0


def clean_strokes(raw: Any) -> List[Dict[str, Any]]:
    """A redrawn sign as it is kept: up to MAX_STROKES strokes, each
    ``{"points": [[x, y], ...], "curve": bool, "closed": bool}`` in the
    sign's box (y down), points rounded to a tenth. One point is a dot; a
    curve's inner points pull it the way a TrueType outline's off-curve
    points do (a closed curve's every point does). Anything unreadable is
    dropped; nothing readable is an empty list."""
    out: List[Dict[str, Any]] = []
    for item in raw if isinstance(raw, (list, tuple)) else []:
        if not isinstance(item, Mapping):
            continue
        points: List[List[float]] = []
        for point in item.get("points") or []:
            try:
                x, y = float(point[0]), float(point[1])
            except (TypeError, ValueError, IndexError, KeyError):
                continue
            if x != x or y != y:      # NaN
                continue
            points.append([round(min(_SIGN_W + _REACH, max(-_REACH, x)), 1),
                           round(min(_SIGN_H + _REACH, max(-_REACH, y)), 1)])
            if len(points) >= MAX_STROKE_POINTS:
                break
        if not points:
            continue
        curve = bool(item.get("curve")) and len(points) >= 3
        closed = bool(item.get("closed")) and len(points) >= 3
        out.append({"points": points, "curve": curve, "closed": closed})
        if len(out) >= MAX_STROKES:
            break
    return out


def editable(row: Mapping[str, Any], style: Mapping[str, Any]) -> List[Dict[str, Any]]:
    """A sign as free strokes an editor can move: the author's own drawing,
    or the generated sign turned into one (its stem, each stroke, each
    vowel mark), so redrawing starts from what the script already shows."""
    if row.get("custom"):
        return [dict(stroke) for stroke in row["custom"]]
    import math
    out: List[Dict[str, Any]] = []

    def stroke(points, curve=False, closed=False):
        out.append({"points": [[round(x, 1), round(y, 1)] for x, y in points],
                    "curve": curve, "closed": closed})

    if not row["vowel"]:
        if style["stem"]:
            stroke([(6.0, 0.0), (6.0, 16.0)])
        for a, b in row["strokes"]:
            (x1, y1), (x2, y2) = _pt(a), _pt(b)
            if style["curved"] and x1 != x2 and y1 != y2:
                cx, cy = (x1 + x2) / 2 + (y2 - y1) * 0.35, (y1 + y2) / 2 - (x2 - x1) * 0.35
                stroke([(x1, y1), (cx, cy), (x2, y2)], curve=True)
            else:
                stroke([(x1, y1), (x2, y2)])
        return out
    for kind, place in row["marks"]:
        x = (3.0, 6.0, 9.0)[place]
        if kind == "dot":
            stroke([(x, 8.0)])
        elif kind == "ring":
            # Eight pulling points at the octagon's corners trace a circle.
            reach = 2.0 / math.cos(math.pi / 8)
            stroke([(x + reach * math.cos(i * math.pi / 4 + math.pi / 8),
                     8.0 + reach * math.sin(i * math.pi / 4 + math.pi / 8)) for i in range(8)],
                   curve=True, closed=True)
        elif kind == "bar":
            stroke([(x - 3, 10.0), (x + 3, 10.0)])
        elif kind == "hook":
            stroke([(x - 2, 6.0), (x, 12.0), (x + 2, 6.0)], curve=True)
        else:
            stroke([(x - 1.5, 11.0), (x + 1.5, 5.0)])
    return out


def _mid(a: Sequence[float], b: Sequence[float]) -> Tuple[float, float]:
    return (a[0] + b[0]) / 2, (a[1] + b[1]) / 2


def stroke_segments(stroke: Mapping[str, Any]) -> List[Tuple[Tuple[float, float], ...]]:
    """A free stroke as pieces: ``(a, b)`` straight or ``(a, c, b)`` a
    quadratic bend, in order; a dot is the one piece ``(a,)``."""
    points = [(float(x), float(y)) for x, y in stroke["points"]]
    if len(points) == 1:
        return [(points[0],)]
    if not stroke.get("curve"):
        pairs = list(zip(points, points[1:]))
        if stroke.get("closed"):
            pairs.append((points[-1], points[0]))
        return pairs
    if stroke.get("closed"):
        # Every point pulls; the curve passes between each pair of them.
        count = len(points)
        return [(_mid(points[i - 1], points[i]), points[i], _mid(points[i], points[(i + 1) % count]))
                for i in range(count)]
    pieces = []
    start = points[0]
    inner = points[1:-1]
    for i, control in enumerate(inner):
        end = points[-1] if i == len(inner) - 1 else _mid(control, inner[i + 1])
        pieces.append((start, control, end))
        start = end
    return pieces


def _free_path(strokes: Sequence[Mapping[str, Any]]) -> str:
    parts: List[str] = []
    for stroke in strokes:
        pieces = stroke_segments(stroke)
        x, y = pieces[0][0]
        parts.append(f"M{x:g} {y:g}")
        for piece in pieces:
            if len(piece) == 1:
                parts.append(f"L{x:g} {y:g}")
            elif len(piece) == 2:
                parts.append(f"L{piece[1][0]:g} {piece[1][1]:g}")
            else:
                parts.append(f"Q{piece[1][0]:g} {piece[1][1]:g} {piece[2][0]:g} {piece[2][1]:g}")
        if stroke.get("closed") and not stroke.get("curve"):
            parts.append("Z")
    return "".join(parts)


def _free_lines(strokes: Sequence[Mapping[str, Any]]) -> List[List[Tuple[float, float]]]:
    lines: List[List[Tuple[float, float]]] = []
    for stroke in strokes:
        line: List[Tuple[float, float]] = []
        for piece in stroke_segments(stroke):
            if len(piece) == 1:
                import math
                x, y = piece[0]
                line += [(x + 0.4 * math.cos(t / 8 * math.tau), y + 0.4 * math.sin(t / 8 * math.tau))
                         for t in range(9)]
            elif len(piece) == 2:
                line += ([] if line else [piece[0]]) + [piece[1]]
            else:
                bend = _quad(piece[0], piece[1], piece[2], 6)
                line += bend[1:] if line else bend
        lines.append(line)
    return lines


def spell_out(word: str, signs: Sequence[Mapping[str, Any]]) -> List[Optional[Mapping[str, Any]]]:
    """A word as signs, longest sound first; ``None`` for a gap between words.
    A letter the alphabet lacks is written by its bare letter's sign, or
    left out."""
    by_unit = {row["unit"]: row for row in signs}
    longest = max((len(unit) for unit in by_unit), default=1)
    text = word.lower()
    out: List[Optional[Mapping[str, Any]]] = []
    i = 0
    while i < len(text):
        if not text[i].isalpha():
            if out and out[-1] is not None:
                out.append(None)
            i += 1
            continue
        for size in range(longest, 0, -1):
            piece = text[i:i + size]
            if piece in by_unit:
                out.append(by_unit[piece])
                i += size
                break
        else:
            bare = _bare(text[i])
            if bare in by_unit:
                out.append(by_unit[bare])
            i += 1
    while out and out[-1] is None:
        out.pop()
    return out


# ---------------------------------------------------------------------------
# Drawing
# ---------------------------------------------------------------------------

_SIGN_W = 12.0
_SIGN_H = 16.0


def _pt(point: Tuple[int, int]) -> Tuple[float, float]:
    return _XS[point[0]], _YS[point[1]]


def _sign_path(row: Mapping[str, Any], style: Mapping[str, Any]) -> str:
    """The sign as path data, in a 12 by 16 box."""
    if row.get("custom"):
        return _free_path(row["custom"])
    parts: List[str] = []
    if not row["vowel"]:
        if style["stem"]:
            parts.append("M6 0L6 16")
        for a, b in row["strokes"]:
            (x1, y1), (x2, y2) = _pt(a), _pt(b)
            if style["curved"] and x1 != x2 and y1 != y2:
                # A bowed stroke: its control point pushed off the straight line.
                cx, cy = (x1 + x2) / 2 + (y2 - y1) * 0.35, (y1 + y2) / 2 - (x2 - x1) * 0.35
                parts.append(f"M{x1:g} {y1:g}Q{cx:g} {cy:g} {x2:g} {y2:g}")
            else:
                parts.append(f"M{x1:g} {y1:g}L{x2:g} {y2:g}")
        return "".join(parts)
    for kind, place in row["marks"]:
        x = (3.0, 6.0, 9.0)[place]
        if kind == "dot":
            parts.append(f"M{x - 0.6:g} 8a0.6 0.6 0 1 0 1.2 0a0.6 0.6 0 1 0 -1.2 0")
        elif kind == "ring":
            parts.append(f"M{x - 2:g} 8a2 2 0 1 0 4 0a2 2 0 1 0 -4 0")
        elif kind == "bar":
            parts.append(f"M{x - 3:g} 10L{x + 3:g} 10")
        elif kind == "hook":
            parts.append(f"M{x - 2:g} 6Q{x:g} 12 {x + 2:g} 6")
        else:
            parts.append(f"M{x - 1.5:g} 11L{x + 1.5:g} 5")
    return "".join(parts)


def _advance(row: Mapping[str, Any]) -> float:
    return 11.0 if row["vowel"] else 16.0


def _write(signs: Sequence[Optional[Mapping[str, Any]]], style: Mapping[str, Any],
           x: float, y: float, scale: float) -> Tuple[str, float]:
    """A run of signs from (x, y) at ``scale``: the SVG and its width."""
    out: List[str] = []
    at = 0.0
    for row in signs:
        if row is None:
            at += 10.0
            continue
        out.append(f'<path transform="translate({at:g} 0)" d="{_sign_path(row, style)}"/>')
        at += _advance(row)
    width = max(0.0, at - 4.0) * scale
    skew = f" skewX({-style['slant']})" if style["slant"] else ""
    group = (f'<g transform="translate({x:g} {y:g}) scale({scale:g}){skew}" fill="none" stroke="{_INK}" '
             f'stroke-width="{1.6:g}" stroke-linecap="round" stroke-linejoin="round">{"".join(out)}</g>')
    return group, width


def map_writing(spec: Mapping[str, Any], key: str,
                words: Sequence[str]) -> Tuple[Dict[str, Any], Dict[str, List[str]]]:
    """Place names written in a tongue's script for a map's lettering: the
    hand (its signs as paths with their advance, and its slant) once, and
    each word as the units of its signs ("" for a gap between words), so a
    map of a thousand towns carries each sign's drawing only once."""
    signs = alphabet(spec, key, words)
    style = hand(key)
    table = {row["unit"]: {"d": _sign_path(row, style), "advance": _advance(row)} for row in signs}
    written = {word: [row["unit"] if row is not None else "" for row in spell_out(word, signs)]
               for word in words}
    return {"slant": style["slant"], "signs": table, "height": _SIGN_H}, written


def sheet_svg(spec: Mapping[str, Any], key: str, label: str,
              samples: Sequence[str] = (), code: str = "en") -> str:
    """The tongue's script as a sheet: its alphabet, each sign over its
    letter, then ``samples`` written in it with their letters beneath."""
    signs = alphabet(spec, key, samples)
    style = hand(key)
    columns = 10
    cell_w, cell_h = 48.0, 64.0
    margin = 28.0
    width = margin * 2 + columns * cell_w
    title = escape(say(Text("The {tongue} script", tongue=label), code))
    note = escape(say(Text("An invented script for flavour, one sign for each of the tongue's sounds."), code))
    body: List[str] = [
        f'<text x="{margin:g}" y="40" font-size="22" fill="{_INK}">{title}</text>',
        f'<text x="{margin:g}" y="62" font-size="12" fill="{_FADED}">{note}</text>',
    ]
    y = 84.0
    for index, row in enumerate(signs):
        col, line = index % columns, index // columns
        cx = margin + col * cell_w + cell_w / 2
        top = y + line * cell_h
        group, _width = _write([row], style, cx - _SIGN_W * 1.1, top + 4, 2.2)
        body.append(group)
        body.append(f'<text x="{cx:g}" y="{top + 54:g}" font-size="12" text-anchor="middle" '
                    f'fill="{_FADED}">{escape(row["unit"])}</text>')
    y += max(1, -(-len(signs) // columns)) * cell_h + 20
    lines = [text for text in samples if spell_out(text, signs)]
    if lines:
        heading = escape(say(Text("Written in it"), code))
        body.append(f'<text x="{margin:g}" y="{y:g}" font-size="14" fill="{_INK}">{heading}</text>')
        y += 14
    for text in lines:
        group, run = _write(spell_out(text, signs), style, margin, y, 1.8)
        if run > width - margin * 2:
            group, run = _write(spell_out(text, signs), style, margin, y,
                                1.8 * (width - margin * 2) / run)
        body.append(group)
        body.append(f'<text x="{margin:g}" y="{y + 46:g}" font-size="12" fill="{_FADED}">{escape(text)}</text>')
        y += 64
    height = y + 12
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{width:g}" height="{height:g}" '
            f'viewBox="0 0 {width:g} {height:g}" font-family="Georgia, \'Times New Roman\', serif" '
            f'role="img" aria-label="{title}">'
            f'<rect width="100%" height="100%" fill="{_PAPER}"/>{"".join(body)}</svg>')


# ---------------------------------------------------------------------------
# A saved world's figures
# ---------------------------------------------------------------------------

FIGURE_KINDS = ("script", "tree", "line")


def _world_tongue(world_dir: str, tongue: str) -> Tuple[Dict[str, Any], Dict[str, Any], Dict[str, Any]]:
    """The saved world's names, every tongue's spec (with the author's
    redrawn signs, world/tongue_studio.py), and ``tongue``'s own record.
    KeyError for a tongue the world does not speak."""
    import os
    from .manifest import read_json
    from .names import family_specs, installed_tongues
    from .tongues import specs_from_world_dir
    summary = read_json(os.path.join(world_dir, "world_summary.json"), {}) or {}
    names = summary.get("names") if isinstance(summary.get("names"), Mapping) else {}
    spoken = names.get("tongues") if isinstance(names.get("tongues"), Mapping) else {}
    if tongue not in spoken:
        raise KeyError(f"No tongue {tongue!r} in this world")
    from .tongue_studio import with_glyphs
    with installed_tongues(specs_from_world_dir(world_dir)):
        specs = with_glyphs(world_dir, family_specs())
    meta = spoken[tongue] if isinstance(spoken[tongue], Mapping) else {}
    return names, specs, dict(meta)


def say_line(world_dir: str, tongue: str, text: Any) -> Dict[str, Any]:
    """An English line in a saved world's tongue (world/phrasebook.py gloss),
    with the tongue's name. KeyError for a tongue the world does not speak,
    ValueError for an empty or overlong line."""
    from .phrasebook import gloss
    _names, specs, meta = _world_tongue(world_dir, tongue)
    spec = specs.get(tongue)
    if not spec:
        raise KeyError(f"No tongue {tongue!r} in this world")
    said = gloss(spec, tongue, text, specs)
    return {"tongue": tongue, "label": str(meta.get("label") or tongue.split(":")[-1].title()), **said}


def say_figure(world_dir: str, tongue: str, text: Any) -> Dict[str, Any]:
    """The line said in the tongue, written in its script and saved as a
    chapter figure (renders/manuscript/figures), named for the tongue and
    the line so saying it again reuses the picture. Answers ``path`` and
    ``caption`` as the chapter figures do."""
    import os
    import re
    from .manuscript.scene_map import FIGURES_DIR
    from .manuscript.storage import _inside
    said = say_line(world_dir, tongue, text)
    _names, specs, _meta = _world_tongue(world_dir, tongue)
    image = line_png(specs[tongue], script_key(tongue, specs), said["line"], said["english"])
    slug = re.sub(r"[^a-z0-9]+", "-", said["label"].lower()).strip("-") or "tongue"
    name = f"say-{slug}-{_hash('say', tongue, said['line']) % 16 ** 8:08x}.png"
    root = os.path.realpath(world_dir)
    folder = os.path.join(root, FIGURES_DIR)
    os.makedirs(folder, exist_ok=True)
    target = os.path.join(folder, name)
    if not _inside(root, target):
        raise ValueError("Figure path is outside the world")
    image.save(target)
    return {**said, "path": f"{FIGURES_DIR.replace(os.sep, '/')}/{name}",
            "caption": f"{said['line']} ({said['english']})"}


def figure(world_dir: str, tongue: str, kind: str, code: str = "en", text: Any = "") -> str:
    """A tongue's script sheet, the world's tree of tongues (world/tongue_tree.py)
    with ``tongue`` picked out, or ``text`` said in the tongue and written in
    its script, as SVG. KeyError for a tongue the world does not speak,
    ValueError for another kind."""
    from .phrasebook import phrasebook
    if kind not in FIGURE_KINDS:
        raise ValueError(f"A tongue figure is one of {', '.join(FIGURE_KINDS)}")
    names, specs, meta = _world_tongue(world_dir, tongue)
    if kind == "tree":
        from .tongue_tree import tree, tree_svg
        return tree_svg(tree(names, specs), focus=tongue, code=code)
    spec = specs.get(tongue)
    if not spec:
        raise KeyError(f"No tongue {tongue!r} in this world")
    if kind == "line":
        said = say_line(world_dir, tongue, text)
        return line_svg(spec, script_key(tongue, specs), said["line"], said["english"])
    label = str(meta.get("label") or tongue.split(":")[-1].title())
    hearths = [str(name) for name in meta.get("hearth_names") or [] if name][:2]
    phrases = phrasebook(spec, tongue, hearths[0] if hearths else "", specs)["phrases"]
    samples = [label, *hearths] + [row["phrase"].rstrip(".!?") for row in phrases
                                   if row["english"] == "Peace, friend."]
    return sheet_svg(spec, script_key(tongue, specs), label, samples, code)


def script_key(tongue: str, specs: Mapping[str, Mapping[str, Any]]) -> str:
    """The key a tongue's script is drawn from: its eldest ancestor's, so a
    daughter writes in its parent's hand and a sound they share has one sign."""
    key, seen = tongue, {tongue}
    while (parent := (specs.get(key) or {}).get("parent")) and parent not in seen:
        seen.add(parent)
        key = parent
    return key


# ---------------------------------------------------------------------------
# One line written in the script ("Say it in…")
# ---------------------------------------------------------------------------

def line_svg(spec: Mapping[str, Any], key: str, line: str, beneath: str = "") -> str:
    """``line`` written in the tongue's script on a strip of paper, its
    letters (or ``beneath``, the English) under it, for a handout or a
    chapter: an inscription, an oath, a chant."""
    signs = alphabet(spec, key, [line])
    style = hand(key)
    written = spell_out(line, signs)
    margin, scale, max_width = 24.0, 2.0, 900.0
    group, run = _write(written, style, margin, 24.0, scale)
    if run > max_width:
        scale *= max_width / run
        group, run = _write(written, style, margin, 24.0, scale)
    width = max(240.0, run + margin * 2)
    height = 24.0 + _SIGN_H * scale + 44.0
    caption = escape(beneath or line)
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{width:g}" height="{height:g}" '
            f'viewBox="0 0 {width:g} {height:g}" font-family="Georgia, \'Times New Roman\', serif" '
            f'role="img" aria-label="{caption}">'
            f'<rect width="100%" height="100%" fill="{_PAPER}"/>{group}'
            f'<text x="{margin:g}" y="{height - 16:g}" font-size="13" fill="{_FADED}">{caption}</text></svg>')


def _quad(a: Tuple[float, float], c: Tuple[float, float], b: Tuple[float, float],
          steps: int = 10) -> List[Tuple[float, float]]:
    return [((1 - u) ** 2 * a[0] + 2 * (1 - u) * u * c[0] + u * u * b[0],
             (1 - u) ** 2 * a[1] + 2 * (1 - u) * u * c[1] + u * u * b[1])
            for u in (step / steps for step in range(steps + 1))]


def _sign_lines(row: Mapping[str, Any], style: Mapping[str, Any]) -> List[List[Tuple[float, float]]]:
    """The sign as polylines in its 12 by 16 box: the same strokes and marks
    _sign_path draws, for a raster picture."""
    import math
    if row.get("custom"):
        return _free_lines(row["custom"])
    lines: List[List[Tuple[float, float]]] = []
    if not row["vowel"]:
        if style["stem"]:
            lines.append([(6.0, 0.0), (6.0, 16.0)])
        for a, b in row["strokes"]:
            (x1, y1), (x2, y2) = _pt(a), _pt(b)
            if style["curved"] and x1 != x2 and y1 != y2:
                cx, cy = (x1 + x2) / 2 + (y2 - y1) * 0.35, (y1 + y2) / 2 - (x2 - x1) * 0.35
                lines.append(_quad((x1, y1), (cx, cy), (x2, y2)))
            else:
                lines.append([(x1, y1), (x2, y2)])
        return lines
    for kind, place in row["marks"]:
        x = (3.0, 6.0, 9.0)[place]
        if kind in ("dot", "ring"):
            radius = 0.6 if kind == "dot" else 2.0
            lines.append([(x + radius * math.cos(t / 12 * math.tau), 8 + radius * math.sin(t / 12 * math.tau))
                          for t in range(13)])
        elif kind == "bar":
            lines.append([(x - 3, 10.0), (x + 3, 10.0)])
        elif kind == "hook":
            lines.append(_quad((x - 2, 6.0), (x, 12.0), (x + 2, 6.0)))
        else:
            lines.append([(x - 1.5, 11.0), (x + 1.5, 5.0)])
    return lines


def line_png(spec: Mapping[str, Any], key: str, line: str, beneath: str = ""):
    """The line_svg strip as a picture (a PIL image), for a chapter figure."""
    import math
    from PIL import Image, ImageDraw, ImageFont
    signs = alphabet(spec, key, [line])
    style = hand(key)
    written = spell_out(line, signs)
    margin, scale = 48.0, 4.0
    run = max(0.0, sum(10.0 if row is None else _advance(row) for row in written) - 4.0) * scale
    if run > 1800.0:
        scale *= 1800.0 / run
        run = 1800.0
    width, height = int(max(480.0, run + margin * 2)), int(48 + _SIGN_H * scale + 88)
    image = Image.new("RGB", (width, height), _PAPER)
    draw = ImageDraw.Draw(image)
    lean = math.tan(math.radians(-style["slant"]))
    at = 0.0
    for row in written:
        if row is None:
            at += 10.0
            continue
        for points in _sign_lines(row, style):
            placed = [(margin + (at + x + lean * y) * scale, 48 + y * scale) for x, y in points]
            draw.line(placed, fill=_INK, width=max(2, round(1.6 * scale)), joint="curve")
        at += _advance(row)
    try:
        font = ImageFont.load_default(size=26)
    except TypeError:  # Pillow 10.0
        font = ImageFont.load_default()
    draw.text((margin, height - 56), beneath or line, fill=_FADED, font=font)
    return image

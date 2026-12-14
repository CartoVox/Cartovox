"""A map's key, drawn under a downloaded picture when the author asks for one.

A tester wanted a separate map for each species "and a key toggle to just
turn on for the downloaded image". The key on screen lives in the map panel,
so a saved PNG carried no idea what its colours meant. With ``key=1`` a
dynamic map's download gains its key: the map's title, the choices it was
drawn with (the species, the season, the property), then either its colour
scale with the ends labelled or a swatch for each class shown, and one line
saying what it is -- in a band beneath a wide sheet, or a panel beside a tall
one. The map itself is untouched.
"""

from __future__ import annotations

import io
import math
import os
from typing import Any, Iterable, List, Mapping, Optional, Sequence, Tuple

from PIL import Image, ImageDraw, ImageFont

from .glyph_fallback import draw_text as draw_fallback_text
from .glyph_fallback import text_length as fallback_text_length

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FONT_PATH = os.path.join(ROOT, "web", "vendor", "fonts", "Archivo-Variable.ttf")
PAPER = (244, 239, 228)
INK = (34, 32, 28)
QUIET = (104, 98, 88)
RULE = (190, 182, 166)


def _font(size: int, bold: bool = False):
    try:
        font = ImageFont.truetype(FONT_PATH, size)
        try:
            font.set_variation_by_axes([650 if bold else 420, 100])  # weight, width
        except (OSError, ValueError, AttributeError):
            pass
        return font
    except OSError:
        try:
            return ImageFont.load_default(size=size)
        except TypeError:
            return ImageFont.load_default()


def _hex(value: str) -> Tuple[int, int, int]:
    text = str(value or "").split()
    text = text[0].lstrip("#") if text else ""
    if len(text) != 6:
        return (128, 128, 128)
    try:
        return tuple(int(text[i:i + 2], 16) for i in (0, 2, 4))  # type: ignore[return-value]
    except ValueError:
        return (128, 128, 128)


def _number(value: Any) -> str:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return str(value)
    if abs(number) >= 100 or number == int(number):
        return f"{number:,.0f}"
    return f"{number:z.2f}".rstrip("0").rstrip(".")


def draw_width(draw: ImageDraw.ImageDraw, text: str, font) -> float:
    return fallback_text_length(draw, str(text or ""), font)


def _wrap(draw: ImageDraw.ImageDraw, text: str, font, width: int) -> List[str]:
    # Split overlong words as well: scientific names and Unicode labels
    # cannot depend on having spaces at convenient places.
    words = str(text or "").split()
    lines, line = [], ""
    for word in words:
        trial = (line + " " + word).strip()
        if fallback_text_length(draw, trial, font) <= width:
            line = trial
            continue
        if line:
            lines.append(line)
            line = ""
        for char in word:
            if line and fallback_text_length(draw, line + char, font) > width:
                lines.append(line)
                line = ""
            line += char
    if line:
        lines.append(line)
    return lines


def describe(spec: Mapping[str, Any], title: str, *, variant: Optional[str] = None,
             parameters: Optional[Mapping[str, str]] = None,
             selected: Optional[Iterable[str]] = None) -> dict:
    """What the key says, from a dynamic map's own control spec."""
    mode = spec.get("mode")
    choices: List[str] = []
    note = ""
    option_notes = []
    scale = None
    swatches: List[Tuple[str, str]] = []
    for parameter in spec.get("parameters") or []:
        key = str(parameter.get("key"))
        chosen = str((parameters or {}).get(key) or parameter.get("default") or "")
        if key=='palette' and chosen=='default':continue
        option = next((row for row in parameter.get("options") or []
                       if str(row.get("key")) == chosen), None)
        if option and not (key == "compare_species" and (chosen == "none" or variant in (None, "suitability"))):
            choices.append(f"{parameter.get('label')}: {option.get('label')}")
            note = str(option.get("note") or "") or note
            if option.get("note"):
                option_notes.append(str(option["note"]))
    if mode == "natural":
        swatches = [(str(row["label"]), str(row["colour"]))
                    for row in spec.get("colour_key") or []]
    elif mode == "variants":
        rows = spec.get("variants") or []
        active = next((row for row in rows if row.get("key") == variant), rows[0] if rows else None)
        if active:
            if len(rows) > 1 and not (active.get("key") == "suitability" and any(p.get("key") == "compare_species" for p in spec.get("parameters") or [])):
                choices.append(str(active.get("label")))
            if active.get("classes"):
                # A property drawn as classes keys them by name, as on screen.
                swatches = [(str(row["label"]), str(row["color"])) for row in active["classes"]]
            else:
                scale = {"label": str(active.get("label")), "unit": str(active.get("unit") or ""),
                         "log": bool(active.get("log")),
                         "minimum": active.get("minimum"), "maximum": active.get("maximum"),
                         "gradient": list(active.get("gradient") or [])}
    elif spec.get("value_scale"):
        value = spec["value_scale"]
        scale = {"label": str(value.get("label") or ""), "unit": str(value.get("unit") or ""),
                 "log": bool(value.get("log")),
                 "minimum": value.get("minimum"), "maximum": value.get("maximum"),
                 "gradient": list(value.get("gradient") or [])}
    else:
        chosen = None if selected is None else {str(key) for key in selected}
        for row in spec.get("categories") or []:
            if chosen is None and not row.get("default", True):
                continue
            if chosen is not None and str(row.get("key")) not in chosen:
                continue
            swatches.append((str(row.get("label")), str(row.get("color"))))
    if variant in {"difference", "overlap"} and any(p.get("key") == "compare_species" for p in spec.get("parameters") or []):
        note = "Habitat envelopes, not observed distribution, history or counts. Difference is first minus second; shared suitability is their minimum. Only the common land or sea domain is compared; mixed domains have no comparable cells."
        if option_notes:
            note += " " + " ".join(option_notes)
        contract = spec.get("comparison_contract") or {}
        selected_options = [next((o for o in p.get("options") or [] if o.get("key") == (parameters or {}).get(p.get("key"))), {})
                            for p in spec.get("parameters") or []]
        if contract.get("marine_data_available") is False and any(o.get("domain") == "sea" for o in selected_options):
            note += " Marine habitat inputs are unavailable; uncoloured cells are not zero suitability."
        note += " Lake surfaces are excluded from marine envelopes; wetland species are land-cell envelopes."
    if scale:
        palette=next((row for row in spec.get('parameters',[]) if row.get('key')=='palette'),{})
        option=next((row for row in palette.get('options',[]) if row.get('key')==(parameters or {}).get('palette')),{})
        if option.get('gradient'):scale['gradient']=list(option['gradient'])
    return {"title": str(title or ""), "choices": choices, "note": note or str(spec.get("reading_note") or ""),
            "scale": scale, "swatches": swatches}


def type_size(width: int, height: int) -> int:
    """The key's body type in pixels: about 17 px on a 2048 px sheet, which
    reads at 100%, never under 12 px, and in step with larger prints."""
    return max(12, round(max(width, height) * 0.0085))


def _caption(title: Any, scale: Mapping[str, Any]) -> str:
    """What the colour scale measures, unless the title already says it
    ("Annual temperature" over "Annual mean temperature")."""
    label = str(scale.get("label") or "")
    said = set(str(title or "").lower().replace(",", " ").split())
    words = set(label.lower().replace(",", " ").split())
    caption = "" if not label or (said and (said <= words or words <= said)) else label
    if scale.get("log"):
        caption = (caption + " · " if caption else "") + "logarithmic"
    return caption


def _gradient(draw: ImageDraw.ImageDraw, box: Tuple[int, int, int, int], raw_stops: Sequence[str]) -> None:
    left, top, width, height = box
    stops = [_hex(value) for value in raw_stops] or [(255, 255, 255), (0, 0, 0)]
    positions = []
    for index, value in enumerate(raw_stops):
        parts = str(value).split()
        positions.append(float(parts[-1].rstrip("%")) / 100.0
                         if len(parts) > 1 and parts[-1].endswith("%")
                         else index / max(1, len(raw_stops) - 1))
    if not positions:
        positions = [0.0, 1.0]
    for x in range(width):
        t = x / max(1, width - 1)
        i = next((index for index in range(len(stops) - 1)
                  if t <= positions[index + 1]), max(0, len(stops) - 2))
        j = min(i + 1, len(stops) - 1)
        f = max(0.0, min(1.0, (t - positions[i]) /
                        max(1e-12, positions[j] - positions[i])))
        a, b = stops[i], stops[j]
        colour = tuple(int(a[c] + (b[c] - a[c]) * f) for c in range(3))
        draw.line([(left + x, top), (left + x, top + height)], fill=colour)
    draw.rectangle([left, top, left + width, top + height], outline=RULE)


def _plan(draw: ImageDraw.ImageDraw, key: Mapping[str, Any], size: int, available: int,
          max_height: Optional[int] = None) -> Tuple[list, int, int]:
    """Lay the key out in a box ``available`` wide: the drawing operations,
    relative to the box's corner, and the width and height they use.

    One heading line carries the title with the choices and the scale's
    caption after it. A colour scale is one row -- low end, ramp, high end --
    with the note beside it when there is room. Classes are packed into
    columns, reading down, in the fewest rows the width allows (or, beside
    a tall picture, as many rows as its height allows). The note closes it.
    """
    ops: list = []
    line = round(size * 1.4)
    gap = max(4, round(size * 0.45))
    swatch = max(9, round(size * 0.8))
    spacing = round(size * 1.6)
    body, small = _font(size), _font(max(12, round(size * 0.9)))
    bold = _font(round(size * 1.15), bold=True)
    title_line = round(size * 1.15 * 1.4)
    used = 0
    y = 0

    def text(x, middle, words, font, fill=INK):
        nonlocal used
        ops.append(("text", x, middle, words, font, fill))
        used = max(used, int(x + draw_width(draw, words, font) + 1))

    title = str(key.get("title") or "Map")
    scale = key.get("scale")
    extras = [str(part) for part in key.get("choices") or []]
    if scale and _caption(title, scale):
        extras.append(_caption(title, scale))
    rest = " · ".join(extras)
    title_w = draw_width(draw, title, bold)
    lead = draw_width(draw, "   ", body)
    if rest and title_w + lead + draw_width(draw, rest, body) <= available:
        text(0, y + title_line / 2, title, bold)
        text(title_w + lead, y + title_line / 2, rest, body, QUIET)
        y += title_line
    else:
        for words in _wrap(draw, title, bold, available):
            text(0, y + title_line / 2, words, bold)
            y += title_line
        for words in _wrap(draw, rest, body, available):
            text(0, y + line / 2, words, body, QUIET)
            y += line
    note = str(key.get("note") or "")
    if scale:
        unit = str(scale.get("unit") or "")
        ends = [_number(scale.get(end)) + (f" {unit}" if unit else "") for end in ("minimum", "maximum")]
        low_w, high_w = (draw_width(draw, end, small) for end in ends)
        bar_w = int(max(size * 6, min(size * 36, available - low_w - high_w - 2 * gap)))
        middle = y + line / 2
        text(0, middle, ends[0], small, QUIET)
        ops.append(("ramp", int(low_w + gap), int(middle - swatch / 2), bar_w, swatch,
                    list(scale.get("gradient") or [])))
        text(low_w + gap + bar_w + gap, middle, ends[1], small, QUIET)
        row_w = int(low_w + bar_w + high_w + 2 * gap)
        room = available - row_w - spacing
        if note and room >= size * 16:
            lines = _wrap(draw, note, small, int(room))
            for index, words in enumerate(lines):
                text(row_w + spacing, middle + index * line, words, small, QUIET)
            y += max(1, len(lines)) * line
            note = ""
        else:
            y += line
    note_lines = _wrap(draw, note, small, available) if note else []
    swatches = list(key.get("swatches") or [])
    if swatches:
        count = len(swatches)
        widths = [draw_width(draw, label, body) for label, _ in swatches]
        limit = max(size * 4, available - swatch - gap)

        def columns(rows):
            return [math.ceil(swatch + gap + min(limit, max(widths[start:start + rows])))
                    for start in range(0, count, rows)]
        if max_height is not None:
            rows = max(1, min(count, (max_height - y - len(note_lines) * line) // line))
        else:
            rows = next((rows for rows in range(1, count + 1)
                         if sum(columns(rows)) + spacing * (-(-count // rows) - 1) <= available), count)
        cells = columns(rows)
        between = spacing
        if len(cells) > 1 and max_height is None:
            # A band nearly full spreads its columns to both edges; a short
            # list keeps its own spacing rather than scattering.
            between = min(spacing * 2.5, (available - sum(cells)) / (len(cells) - 1))
            between = max(spacing, between)
        wrapped = [_wrap(draw, label, body, cells[index // rows] - swatch - gap) or [""]
                   for index, (label, _) in enumerate(swatches)]
        heights = [max(len(wrapped[column * rows + row]) for column in range(len(cells))
                       if column * rows + row < count) * line for row in range(rows)]
        x = 0.0
        for column, cell in enumerate(cells):
            top = y
            for row in range(rows):
                index = column * rows + row
                if index >= count:
                    break
                middle = top + line / 2
                ops.append(("swatch", int(x), int(middle - swatch / 2), swatch, swatches[index][1]))
                for offset, words in enumerate(wrapped[index]):
                    text(x + swatch + gap, middle + offset * line, words, body)
                top += heights[row]
            x += cell + between
        y += sum(heights)
    for words in note_lines:
        text(0, y + line / 2, words, small, QUIET)
        y += line
    return ops, used, y


def _render(draw: ImageDraw.ImageDraw, ops: list, left: int, top: int) -> None:
    for op in ops:
        if op[0] == "text":
            _, x, middle, words, font, fill = op
            draw_fallback_text(draw, (left + x, top + middle), words, font, fill, anchor="lm")
        elif op[0] == "swatch":
            _, x, y, side, colour = op
            draw.rectangle([left + x, top + y, left + x + side, top + y + side],
                           fill=_hex(colour), outline=RULE)
        else:
            _, x, y, width, height, stops = op
            _gradient(draw, (left + x, top + y, width, height), stops)


def append_key(png: bytes, key: Mapping[str, Any]) -> bytes:
    """The picture with its key beside it: a band beneath a wide sheet, a
    narrow panel to the right of a tall or square one.

    The key once took about a third of a downloaded world map (the owner,
    16 October 2026). Its type is sized to the sheet, not to a fixed
    1440 px frame, its classes run in as many columns as fit, and a sheet
    that is not wide keeps its key at its side, so the key is roughly an
    eighth of a 2048 px world map instead.
    """
    with Image.open(io.BytesIO(png)) as source:
        # A projected sheet is transparent outside the globe's outline; it
        # stays so beside the key rather than turning black. An opaque one
        # is keyed as it always was.
        picture = source.convert("RGBA" if source.has_transparency_data else "RGB")
    if picture.mode == "RGBA" and picture.getchannel("A").getextrema()[0] == 255:
        picture = picture.convert("RGB")
    size = type_size(picture.width, picture.height)
    pad = round(size * 1.1)
    scratch = ImageDraw.Draw(picture)
    if picture.width >= picture.height * 1.25:
        # Tiny scientific rasters keep every source pixel at its original
        # position; only the surrounding paper widens to make the key readable.
        width = max(360, picture.width)
        ops, _used, height = _plan(scratch, key, size, width - 2 * pad)
        sheet = Image.new(picture.mode, (width, picture.height + height + 2 * pad), PAPER)
        sheet.paste(picture, (0, 0))
        draw = ImageDraw.Draw(sheet)
        draw.line([(0, picture.height), (width, picture.height)], fill=RULE, width=max(1, size // 12))
        _render(draw, ops, pad, picture.height + pad)
    else:
        room = max(round(picture.width * 0.16), size * 14) - 2 * pad
        tall = max(picture.height, size * 20) - 2 * pad
        ops, used, height = _plan(scratch, key, size, room, max_height=tall)
        if used > room:
            # More classes than one column holds: the panel widens to them.
            ops, used, height = _plan(scratch, key, size, used, max_height=tall)
        panel = max(room, used) + 2 * pad
        sheet = Image.new(picture.mode, (picture.width + panel, max(picture.height, height + 2 * pad)), PAPER)
        sheet.paste(picture, (0, 0))
        draw = ImageDraw.Draw(sheet)
        draw.line([(picture.width, 0), (picture.width, sheet.height)], fill=RULE, width=max(1, size // 12))
        _render(draw, ops, picture.width + pad, pad)
    out = io.BytesIO()
    sheet.save(out, format="PNG", optimize=False)
    return out.getvalue()


def _key_view(world_dir: str, identity: str) -> dict | None:
    """Resolve just the requested source; avoid unrelated derived reads."""
    from .map_catalog import STATIC_MAP_VIEWS, STYLE_TITLES, STYLE_DESCRIPTIONS, _view_row
    # A saved style path takes precedence over static rows whose legacy
    # source candidate happens to be that style (not the dynamic endpoint).
    style = identity.removeprefix("styles/style_").removeprefix("style_").removesuffix(".png")
    if (identity.startswith("style_") or identity.startswith("styles/style_")) and style in STYLE_TITLES:
        return {"id": "style_" + style, "title": STYLE_TITLES[style],
                "description": STYLE_DESCRIPTIONS[style]}
    definition = next((row for row in STATIC_MAP_VIEWS if row["id"] == identity), None)
    if definition is None:
        definition = next((row for row in STATIC_MAP_VIEWS
            if identity in (row.get("filenames") or (row.get("filename"),))), None)
    if definition is not None:
        return _view_row("key", world_dir, definition)
    if identity == "vector_sheet":
        return {"id": identity, "title": "Vector sheet",
                "description": "Traced coastlines, lakes, rivers, roads, settlements and places of power."}
    return None


def catalog_key(world_dir: str, identity: str, options: Mapping[str, Any] | None = None) -> dict | None:
    """Describe a served map from the same catalogue used by the viewer.

    Sheets already carrying a key pass through unchanged. Drawings without a
    numerical/class legend retain their honest description, without a made-up
    scale. File identities resolve through catalogue URLs as well as view IDs.
    """
    row = _key_view(world_dir, identity)
    if row is None:
        return {"title": os.path.basename(identity).replace("_", " "),
                "note": "This drawing has no saved colour classification or quantitative scale.",
                "swatches": [], "scale": None, "choices": []}
    legend = (row.get("contract") or {}).get("visual_encoding", {}).get("legend") or {}
    # Embedded products must not receive a second key even when dynamic
    # metadata is also available for their saved-field counterpart.
    embedded = {"sailing_chart", "tectonics", "glacial", "currents", "tides",
                "wind_midwinter", "wind_spring", "wind_midsummer", "wind_autumn",
                "biome_key", "civilization", "seasonal_temperature", "seasonal_precipitation", "style_modern"}
    if row.get("id") in embedded or legend.get("mode") == "embedded" or row.get("layout") == "legend-sheet":
        return None
    spec = dict(row.get("dynamic") or {})
    if not spec.get("categories") and row.get("legend") in {"soils", "resources"}:
        if row["legend"] == "soils":
            from .surface import SOILS
            categories = SOILS
        else:
            from .resources import RESOURCES
            categories = RESOURCES
        spec = {"mode": "categories", "categories": [
            {"key": entry[0], "label": entry[1],
             "color": "#%02x%02x%02x" % tuple(entry[2]), "default": True}
            for entry in categories if entry[0] != "water"]}
    if row.get("id") == "style_realms":
        from .dynamic_map_controls import _base_dynamic_map_spec
        spec = _base_dynamic_map_spec(world_dir, "realms") or spec
        from .nations import author_colours
        from .styles import realm_colour
        author = author_colours(world_dir)
        paper = (241, 238, 226)
        for category in spec.get("categories") or []:
            value = int(category.get("value", -1))
            color = paper
            if value >= 0:
                pigment = tuple(realm_colour(value, author))
                # Pillow alpha_composite, the same operation _Sheet.tint
                # performs over the realm style's opaque land paper.
                base = Image.new("RGBA", (1, 1), (*paper, 255))
                overlay = Image.new("RGBA", (1, 1), (*pigment, 122))
                color = Image.alpha_composite(base, overlay).getpixel((0, 0))[:3]
            category["color"] = "#%02x%02x%02x" % tuple(color)
    if row.get("value_scale"):
        spec["value_scale"] = row["value_scale"]
    from .dynamic_map_controls import drawn_spec
    spec = drawn_spec(world_dir, row["id"], spec)
    options = options or {}
    key = describe(spec, row.get("title") or identity,
                   variant=options.get("variant"), parameters=options,
                   selected=options.get("selected_keys"))
    if not key["note"]:
        key["note"] = row.get("description") or "This drawing has no saved quantitative scale."
    return key


def _symbol_width(kind: str, size: float) -> float:
    """A vector key symbol and the space before its label."""
    return (size * 2 if kind == 'line' else size) + size * 0.6


def append_svg_key(svg: bytes, key: Mapping[str, Any]) -> bytes:
    """Keep a vector drawing vector, adding its descriptive key below it.

    The drawing's own bytes are kept: the key is spliced in before the
    closing tag and only the root's extent changes. Writing the parsed tree
    back out renamed every element ``ns0:``. A drawing with no measurable
    extent is returned as it is.
    """
    import xml.etree.ElementTree as ET
    import re
    root = ET.fromstring(svg)
    ns = '{http://www.w3.org/2000/svg}'
    start = re.search(rb'<(?:[\w.-]+:)?svg\b(?:\s+[^\s=>/]+\s*=\s*(?:"[^"]*"|\'[^\']*\'))*\s*>', svg)
    end = re.search(rb'</(?:[\w.-]+:)?svg\s*>\s*\Z', svg)

    def length(value):
        # Unitless or px lengths are user units; anything else is not.
        match = re.fullmatch(r'\s*([-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)\s*(px)?\s*', value or '')
        return float(match.group(1)) if match else None

    box = [length(part) for part in (root.get('viewBox') or '').replace(',', ' ').split()]
    if len(box) == 4 and None not in box:
        x, y, width, height = box
    else:
        # Without a viewBox, one user unit is one pixel of width x height.
        x, y, width, height = 0.0, 0.0, length(root.get('width')), length(root.get('height'))
    if not start or not end or not width or not height or width <= 0 or height <= 0:
        return svg
    # The raster key's type scale, and its symbols in a row rather than a
    # line each, so the band stays a small share of the sheet.
    size = max(8.0, max(width, height) * 0.0085)
    scratch = ImageDraw.Draw(Image.new('RGB', (1, 1)))
    # Measure with the same readable fallback font used for raster keys.
    font = _font(max(1, int(size)))
    room = int(width - 2 * size)
    lines = _wrap(scratch, str(key.get('title') or 'Map'), font, room)
    notes = _wrap(scratch, str(key.get('note') or ''), font, room)
    css = ' '.join(element.text or '' for element in root.iter(ns + 'style'))
    present = {part for element in root.iter() for part in element.get('class', '').split()}
    symbols = []
    # These classes are the actual export_svg semantics; colours/styles are
    # read from this SVG, so an older/custom palette cannot silently drift.
    for klass, label, kind in [('ocean', 'Ocean', 'area'), ('land', 'Land', 'area'),
            ('lake', 'Lake', 'area'), ('river', 'River', 'line'),
            ('road', 'Road / trade route', 'line'),
            ('city-dot', 'Settlement / capital', 'circle'),
            ('power-star', 'Place of power', 'triangle')]:
        match = re.search(r'\.' + re.escape(klass) + r'\s*\{([^}]+)\}', css)
        if klass in present and match:
            symbols.append((label, kind, match.group(1)))
    # Symbols run left to right, onto another row only when the sheet is
    # too narrow for them all.
    placed, row, left = [], 0, 0.0
    for label, kind, style in symbols:
        span = _symbol_width(kind, size) + draw_width(scratch, label, font)
        if left and left + span > room:
            row, left = row + 1, 0.0
        placed.append((label, kind, style, x + size + left, row))
        left += span + size * 2
    rows = row + 1 if symbols else 0
    band = size * ((len(lines) + rows + len(notes)) * 1.5 + 1.5)
    # Unqualified, these inherit the drawing's default SVG namespace.
    added = ET.Element('key')
    ET.SubElement(added, 'rect', {'x': str(x), 'y': str(y + height),
        'width': str(width), 'height': str(band), 'fill': '#f4efe4'})
    baseline = y + height + size * 1.75

    def text_line(line, left, at, weight=None):
        attrs = {'x': str(left), 'y': str(at), 'font-size': str(size),
                 'font-family': 'sans-serif', 'fill': '#22201c'}
        if weight:
            attrs['font-weight'] = weight
        ET.SubElement(added, 'text', attrs).text = line
    for line in lines:
        text_line(line, x + size, baseline, '600')
        baseline += size * 1.5
    for label, kind, style, left, row in placed:
        at = baseline + row * size * 1.5
        attrs = {'style': style}
        if kind == 'line':
            attrs.update({'x1': str(left), 'x2': str(left + size * 2),
                          'y1': str(at - size / 3), 'y2': str(at - size / 3)})
            ET.SubElement(added, 'line', attrs)
        elif kind == 'circle':
            attrs.update({'cx': str(left + size / 2), 'cy': str(at - size / 3), 'r': str(size / 3)})
            ET.SubElement(added, 'circle', attrs)
        elif kind == 'triangle':
            attrs['points'] = f'{left},{at} {left + size},{at} {left + size / 2},{at - size}'
            ET.SubElement(added, 'polygon', attrs)
        else:
            attrs.update({'x': str(left), 'y': str(at - size), 'width': str(size), 'height': str(size)})
            ET.SubElement(added, 'rect', attrs)
        text_line(label, left + _symbol_width(kind, size), at)
    baseline += rows * size * 1.5
    for line in notes:
        text_line(line, x + size, baseline)
        baseline += size * 1.5

    def number(value):
        return format(value, 'z.4f').rstrip('0').rstrip('.')

    def attribute(tag, name, value):
        pattern = rb'(\s' + name + rb'\s*=\s*)(?:"[^"]*"|\'[^\']*\')'
        if re.search(pattern, tag):
            return re.sub(pattern, lambda match: match.group(1) + b'"' + value.encode() + b'"', tag, count=1)
        return tag[:-1].rstrip() + b' ' + name + b'="' + value.encode() + b'">'

    tag = attribute(start.group(0), b'viewBox', ' '.join(map(number, (x, y, width, height + band))))
    shown = length(root.get('height'))
    if shown is not None:
        # The drawing keeps its scale on the page; the sheet grows by the band.
        unit = 'px' if root.get('height').strip().endswith('px') else ''
        tag = attribute(tag, b'height', number(shown * (height + band) / height) + unit)
    # Character references keep the key's text valid in any declared encoding.
    key_markup = b''.join(b'\n' + ET.tostring(element, encoding='us-ascii', xml_declaration=False)
                          for element in added)
    return svg[:start.start()] + tag + svg[start.end():end.start()] + key_markup + b'\n' + svg[end.start():]


def refreshed_biome_key(world_dir: str) -> bytes | None:
    """Redraw only a requested legend sheet from saved classifications.

    The original PNG is never overwritten. Historical worlds without readable
    saved land/biome fields retain their existing embedded legend instead.
    """
    import zipfile
    from .sheet_density import _saved_world
    from .render import render_biome_legend
    try:
        grid, fields = _saved_world(world_dir, ("land", "biome_id"))
        if fields["land"].ndim != 2 or fields["land"].shape != fields["biome_id"].shape:
            return None
        output = io.BytesIO()
        render_biome_legend(grid, fields["land"], fields["biome_id"], output)
        return output.getvalue()
    except (FileNotFoundError, OSError, ValueError, KeyError, EOFError, zipfile.BadZipFile):
        return None

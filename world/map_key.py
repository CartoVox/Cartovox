"""A map's key, drawn under a downloaded picture when the author asks for one.

A tester wanted a separate map for each species "and a key toggle to just
turn on for the downloaded image". The key on screen lives in the map panel,
so a saved PNG carried no idea what its colours meant. With ``key=1`` a
dynamic map's download gains a band beneath it: the map's title, the choices
it was drawn with (the species, the season, the property), then either its
colour scale with the ends labelled or a swatch for each class shown, and one
line saying what it is. The map itself is untouched above the band.
"""

from __future__ import annotations

import io
import os
from typing import Any, Iterable, List, Mapping, Optional, Sequence, Tuple

from PIL import Image, ImageDraw, ImageFont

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
    return f"{number:.2f}".rstrip("0").rstrip(".")


def draw_width(draw: ImageDraw.ImageDraw, text: str, font) -> float:
    return float(draw.textlength(str(text or ""), font=font))


def _wrap(draw: ImageDraw.ImageDraw, text: str, font, width: int) -> List[str]:
    # Split overlong words as well: scientific names and Unicode labels
    # cannot depend on having spaces at convenient places.
    words = str(text or "").split()
    lines, line = [], ""
    for word in words:
        trial = (line + " " + word).strip()
        if draw.textlength(trial, font=font) <= width:
            line = trial
            continue
        if line:
            lines.append(line)
            line = ""
        for char in word:
            if line and draw.textlength(line + char, font=font) > width:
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
        option = next((row for row in parameter.get("options") or []
                       if str(row.get("key")) == chosen), None)
        if option and not (key == "compare_species" and (chosen == "none" or variant in (None, "suitability"))):
            choices.append(f"{parameter.get('label')}: {option.get('label')}")
            note = str(option.get("note") or "") or note
            if option.get("note"):
                option_notes.append(str(option["note"]))
    if mode == "variants":
        rows = spec.get("variants") or []
        active = next((row for row in rows if row.get("key") == variant), rows[0] if rows else None)
        if active:
            if len(rows) > 1 and not (active.get("key") == "suitability" and any(p.get("key") == "compare_species" for p in spec.get("parameters") or [])):
                choices.append(str(active.get("label")))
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
    return {"title": str(title or ""), "choices": choices, "note": note or str(spec.get("reading_note") or ""),
            "scale": scale, "swatches": swatches}


def append_key(png: bytes, key: Mapping[str, Any]) -> bytes:
    """The picture with its key drawn in a band beneath it."""
    with Image.open(io.BytesIO(png)) as source:
        # A projected sheet is transparent outside the globe's outline; it
        # stays so above the band rather than turning black. An opaque one
        # is keyed as it always was.
        picture = source.convert("RGBA" if source.has_transparency_data else "RGB")
    if picture.mode == "RGBA" and picture.getchannel("A").getextrema()[0] == 255:
        picture = picture.convert("RGB")
    # Tiny scientific rasters keep every source pixel at its original
    # position; only the surrounding paper widens to make the key readable.
    width = max(360, picture.width)
    unit = max(1.0, width / 1440.0)
    pad = int(22 * unit)
    available = width - 2 * pad
    title_font = _font(int(24 * unit), bold=True)
    body_font = _font(int(16 * unit))
    small_font = _font(int(14 * unit))
    scratch = ImageDraw.Draw(picture)
    heading = str(key.get("title") or "Map")
    if key.get("choices"):
        heading += " · " + " · ".join(key["choices"])
    heading_lines = _wrap(scratch, heading, title_font, available)
    note_lines = _wrap(scratch, key.get("note") or "", body_font, available)
    swatches = key.get("swatches") or []
    swatch = int(18 * unit)
    gap = int(8 * unit)
    longest = max([draw_width(scratch, label, body_font) for label, _ in swatches] or [0])
    desired = int(longest + swatch + 30 * unit)
    columns = max(1, available // max(1, desired))
    column_w = available // columns
    rows = []
    for start in range(0, len(swatches), columns):
        entries = [(colour, _wrap(scratch, label, body_font, column_w - swatch - gap))
                   for label, colour in swatches[start:start + columns]]
        rows.append((entries, max([len(lines) for _, lines in entries] or [1]) * int(22 * unit) + gap))
    scale = key.get("scale")
    caption_lines = []
    if scale:
        caption = " · ".join(str(part) for part in (scale.get("label"), scale.get("unit")) if part)
        if scale.get("log"):
            caption += " · logarithmic"
        caption_lines = _wrap(scratch, caption, body_font, available)
    title_height = len(heading_lines) * int(34 * unit)
    scale_height = len(caption_lines) * int(22 * unit) + int(58 * unit) if scale else 0
    height = pad + title_height + scale_height + sum(row_height for _, row_height in rows) + len(note_lines) * int(22 * unit) + pad
    sheet = Image.new(picture.mode, (width, picture.height + height), PAPER)
    sheet.paste(picture, (0, 0))
    draw = ImageDraw.Draw(sheet)
    top = picture.height
    draw.line([(0, top), (width, top)], fill=RULE, width=max(1, int(unit)))
    y = top + pad
    for line in heading_lines:
        draw.text((pad, y), line, font=title_font, fill=INK)
        y += int(34 * unit)
    if scale:
        for line in caption_lines:
            draw.text((pad, y), line, font=body_font, fill=INK)
            y += int(22 * unit)
        bar_w = min(available, int(620 * unit))
        bar_h = int(16 * unit)
        raw_stops = scale.get("gradient") or []
        stops = [_hex(value) for value in raw_stops] or [(255, 255, 255), (0, 0, 0)]
        positions = []
        for index, value in enumerate(raw_stops):
            parts = str(value).split()
            positions.append(float(parts[-1].rstrip("%")) / 100.0
                             if len(parts) > 1 and parts[-1].endswith("%")
                             else index / max(1, len(raw_stops) - 1))
        if not positions:
            positions = [0.0, 1.0]
        for x in range(bar_w):
            t = x / max(1, bar_w - 1)
            i = next((index for index in range(len(stops) - 1)
                      if t <= positions[index + 1]), max(0, len(stops) - 2))
            j = min(i + 1, len(stops) - 1)
            f = max(0.0, min(1.0, (t - positions[i]) /
                            max(1e-12, positions[j] - positions[i])))
            a, b = stops[i], stops[j]
            colour = tuple(int(a[c] + (b[c] - a[c]) * f) for c in range(3))
            draw.line([(pad + x, y), (pad + x, y + bar_h)], fill=colour)
        draw.rectangle([pad, y, pad + bar_w, y + bar_h], outline=RULE)
        low = _number(scale.get("minimum"))
        high = _number(scale.get("maximum"))
        draw.text((pad, y + bar_h + int(6 * unit)), low, font=small_font, fill=QUIET)
        draw.text((pad + bar_w - draw.textlength(high, font=small_font), y + bar_h + int(6 * unit)),
                  high, font=small_font, fill=QUIET)
        y += int(58 * unit)
    for entries, row_height in rows:
        for column, (colour, label_lines) in enumerate(entries):
            x = pad + column * column_w
            draw.rectangle([x, y, x + swatch, y + swatch], fill=_hex(colour), outline=RULE)
            for line_index, line in enumerate(label_lines):
                draw.text((x + swatch + gap, y + line_index * int(22 * unit)),
                          line, font=body_font, fill=INK)
        y += row_height
    for line in note_lines:
        draw.text((pad, y), line, font=body_font, fill=QUIET)
        y += int(22 * unit)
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
    size = max(8.0, width / 90.0)
    scratch = ImageDraw.Draw(Image.new('RGB', (1, 1)))
    # Measure with the same readable fallback font used for raster keys.
    font = _font(max(1, int(size)))
    lines = _wrap(scratch, str(key.get('title') or 'Map'), font, int(width - 2 * size))
    lines += _wrap(scratch, str(key.get('note') or ''), font, int(width - 2 * size))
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
    band = size * ((len(lines) + len(symbols)) * 1.5 + 2)
    # Unqualified, these inherit the drawing's default SVG namespace.
    added = ET.Element('key')
    ET.SubElement(added, 'rect', {'x': str(x), 'y': str(y + height),
        'width': str(width), 'height': str(band), 'fill': '#f4efe4'})
    baseline = y + height + size * 2
    def text_line(line, left):
        element = ET.SubElement(added, 'text', {'x': str(left),
            'y': str(baseline), 'font-size': str(size),
            'font-family': 'sans-serif', 'fill': '#22201c'})
        element.text = line
    for line in lines:
        text_line(line, x + size)
        baseline += size * 1.5
    for label, kind, style in symbols:
        left = x + size
        attrs = {'style': style}
        if kind == 'line':
            attrs.update({'x1': str(left), 'x2': str(left + size * 2),
                          'y1': str(baseline - size / 3), 'y2': str(baseline - size / 3)})
            ET.SubElement(added, 'line', attrs)
        elif kind == 'circle':
            attrs.update({'cx': str(left + size / 2), 'cy': str(baseline - size / 3), 'r': str(size / 3)})
            ET.SubElement(added, 'circle', attrs)
        elif kind == 'triangle':
            attrs['points'] = f'{left},{baseline} {left + size},{baseline} {left + size / 2},{baseline - size}'
            ET.SubElement(added, 'polygon', attrs)
        else:
            attrs.update({'x': str(left), 'y': str(baseline - size), 'width': str(size), 'height': str(size)})
            ET.SubElement(added, 'rect', attrs)
        text_line(label, left + size * 3)
        baseline += size * 1.5

    def number(value):
        return ('%.4f' % value).rstrip('0').rstrip('.')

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

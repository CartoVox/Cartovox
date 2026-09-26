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
    text = str(value or "").lstrip("#")
    if len(text) != 6:
        return (128, 128, 128)
    return tuple(int(text[i:i + 2], 16) for i in (0, 2, 4))  # type: ignore[return-value]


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
    words, lines, line = str(text or "").split(), [], ""
    for word in words:
        trial = f"{line} {word}".strip()
        if draw.textlength(trial, font=font) <= width or not line:
            line = trial
        else:
            lines.append(line)
            line = word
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
    scale = None
    swatches: List[Tuple[str, str]] = []
    for parameter in spec.get("parameters") or []:
        key = str(parameter.get("key"))
        chosen = str((parameters or {}).get(key) or parameter.get("default") or "")
        option = next((row for row in parameter.get("options") or []
                       if str(row.get("key")) == chosen), None)
        if option:
            choices.append(f"{parameter.get('label')}: {option.get('label')}")
            note = str(option.get("note") or "") or note
    if mode == "variants":
        rows = spec.get("variants") or []
        active = next((row for row in rows if row.get("key") == variant), rows[0] if rows else None)
        if active:
            if len(rows) > 1:
                choices.append(str(active.get("label")))
            scale = {"label": str(active.get("label")), "unit": str(active.get("unit") or ""),
                     "minimum": active.get("minimum"), "maximum": active.get("maximum"),
                     "gradient": list(active.get("gradient") or [])}
    elif spec.get("value_scale"):
        value = spec["value_scale"]
        scale = {"label": str(value.get("label") or ""), "unit": str(value.get("unit") or ""),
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
    return {"title": str(title or ""), "choices": choices, "note": note or str(spec.get("reading_note") or ""),
            "scale": scale, "swatches": swatches}


def append_key(png: bytes, key: Mapping[str, Any]) -> bytes:
    """The picture with its key drawn in a band beneath it."""
    with Image.open(io.BytesIO(png)) as source:
        picture = source.convert("RGB")
    width = picture.width
    unit = max(1.0, width / 1440.0)
    pad = int(22 * unit)
    title_font = _font(int(24 * unit), bold=True)
    body_font = _font(int(16 * unit))
    small_font = _font(int(14 * unit))
    scratch = ImageDraw.Draw(picture)
    heading = key.get("title") or "Map"
    if key.get("choices"):
        heading += " · " + " · ".join(key["choices"])
    note_lines = _wrap(scratch, key.get("note") or "", body_font, width - 2 * pad)[:3]
    swatches = key.get("swatches") or []
    swatch = int(18 * unit)
    # Columns as wide as the longest class name, so none runs into the next.
    column_w = int(max([draw_width(scratch, label, body_font) for label, _c in swatches] or [0])
                   + swatch + 30 * unit)
    columns = max(1, (width - 2 * pad) // max(1, column_w))
    swatch_rows = (len(swatches) + columns - 1) // columns
    height = pad + int(30 * unit)
    if key.get("scale"):
        height += int(58 * unit)
    height += swatch_rows * int(28 * unit)
    height += len(note_lines) * int(22 * unit) + pad
    sheet = Image.new("RGB", (width, picture.height + height), PAPER)
    sheet.paste(picture, (0, 0))
    draw = ImageDraw.Draw(sheet)
    top = picture.height
    draw.line([(0, top), (width, top)], fill=RULE, width=max(1, int(unit)))
    y = top + pad
    draw.text((pad, y), heading, font=title_font, fill=INK)
    y += int(34 * unit)
    scale = key.get("scale")
    if scale:
        bar_w = min(width - 2 * pad, int(620 * unit))
        bar_h = int(16 * unit)
        stops = [_hex(value) for value in scale.get("gradient") or []] or [(255, 255, 255), (0, 0, 0)]
        for x in range(bar_w):
            t = x / max(1, bar_w - 1) * (len(stops) - 1)
            i = min(int(t), len(stops) - 2) if len(stops) > 1 else 0
            f = t - i
            a, b = stops[i], stops[min(i + 1, len(stops) - 1)]
            colour = tuple(int(a[c] + (b[c] - a[c]) * f) for c in range(3))
            draw.line([(pad + x, y), (pad + x, y + bar_h)], fill=colour)
        draw.rectangle([pad, y, pad + bar_w, y + bar_h], outline=RULE)
        low = _number(scale.get("minimum"))
        high = _number(scale.get("maximum"))
        draw.text((pad, y + bar_h + int(6 * unit)), low, font=small_font, fill=QUIET)
        draw.text((pad + bar_w - draw.textlength(high, font=small_font), y + bar_h + int(6 * unit)),
                  high, font=small_font, fill=QUIET)
        # What the colours measure, beside the bar rather than under an end.
        caption = " · ".join(part for part in (scale.get("label"), scale.get("unit")) if part)
        draw.text((pad + bar_w + int(16 * unit), y - int(1 * unit)), caption, font=body_font, fill=INK)
        y += int(58 * unit)
    for index, (label, colour) in enumerate(swatches):
        column, row = index % columns, index // columns
        x = pad + column * column_w
        sy = y + row * int(28 * unit)
        draw.rectangle([x, sy, x + swatch, sy + swatch], fill=_hex(colour), outline=RULE)
        draw.text((x + swatch + int(8 * unit), sy), label, font=body_font, fill=INK)
    y += swatch_rows * int(28 * unit)
    for line in note_lines:
        draw.text((pad, y), line, font=body_font, fill=QUIET)
        y += int(22 * unit)
    out = io.BytesIO()
    sheet.save(out, format="PNG", optimize=False)
    return out.getvalue()

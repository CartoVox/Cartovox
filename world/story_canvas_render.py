"""A story canvas (world/story_canvas.py) as a file to keep or hand out.

PNG, SVG and PDF draw the board as it stands: its frames, cards and
red strings, the cards that name the world under their current names, and
each map crop cut again from the map's saved picture. The JSON export is the
board itself with what its cards now say beside it, and the Obsidian export
is a ``.canvas`` file (JSON Canvas 1.0) a vault opens as a board.

Every export can be made player-safe: the hidden cards and strings are left
out (world/story_canvas.py ``player_view``). The game master's copy marks
them instead, with a dashed edge and "GM only".
"""
from __future__ import annotations

import base64
import io
import json
import math
import os
import re
from functools import lru_cache
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple
from xml.sax.saxutils import escape

from . import story_canvas
from .ui_text import Text

FORMATS = {"png": "image/png", "svg": "image/svg+xml", "pdf": "application/pdf",
           "json": "application/json", "canvas": "application/json"}
#: The paint behind each colour name a card may take: content colours, the
#: same as the page's (web/story-canvas.js COLOURS).
FILLS = {"yellow": "#f6e48a", "rose": "#f3c0b8", "sage": "#cfe0bf", "sky": "#c2dbef",
         "lilac": "#dccdee", "paper": "#f4ecdc", "slate": "#46505e"}
#: Where an Obsidian canvas's six preset colours come closest.
OBSIDIAN_COLOURS = {"yellow": "3", "rose": "1", "sage": "4", "sky": "5", "lilac": "6", "paper": "", "slate": ""}
GROUP_EDGES = {"peoples": "#8a5a44", "places": "#46698a", "lands": "#5f7a4a", "waters": "#3c7d96",
               "world": "#6f6194"}
INK, INK_SOFT, INK_LIGHT = "#2a2622", "#5d554c", "#f5f1ea"
STRING = "#b8322a"
DESK = "#ece3d2"
CARD = "#fbf8f1"
MARGIN = 60
PNG_MAX_SIDE = 4096
PDF_DPI = 150


def _font_path(bold: bool) -> str:
    from .print_text import _font_path as path
    return path(bold)


@lru_cache(maxsize=32)
def _font(size: int, bold: bool = False, italic: bool = False):
    from PIL import ImageFont
    path = _font_path(bold)
    if italic:
        path = os.path.join(os.path.dirname(path), "DejaVuSans-BoldOblique.ttf" if bold else "DejaVuSans-Oblique.ttf")
    return ImageFont.truetype(path, max(6, int(size)))


def _plain(text: str) -> List[str]:
    """A note's Markdown as the lines it reads as: marks dropped, bullets kept."""
    out = []
    for raw in str(text or "").splitlines():
        line = raw.strip()
        line = re.sub(r"^#{1,6}\s+", "", line)
        line = re.sub(r"^[-*+]\s+", "• ", line)
        line = re.sub(r"(\*\*|__|\*|_|`)(.+?)\1", r"\2", line)
        line = re.sub(r"\[\[([^\]|]+)\|([^\]]+)\]\]", r"\2", line)
        line = re.sub(r"\[\[([^\]]+)\]\]", r"\1", line)
        line = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", line)
        out.append(line)
    return out


def _styled_lines(text):
    """Yield heading levels and runs of inline Markdown with the same marks as the canvas."""
    for raw in text.splitlines():
        line = raw.strip()
        heading = re.match(r"^(#{1,6})\s+", line)
        level = len(heading[1]) if heading else 0
        line = line[heading.end():] if heading else re.sub(r"^[-*+]\s+", "• ", line)
        line = re.sub(r"\[\[(?:[^]|]+\|)?([^]]+)\]\]", r"\1", line)
        line = re.sub(r"\[([^]]+)\]\([^)]*\)", r"\1", line)
        spans = []
        for chunk in re.split(r"(\*\*[^*]+\*\*|\*[^*]+\*|`[^`]+`)", line):
            if not chunk:
                continue
            bold = chunk.startswith("**") and chunk.endswith("**") and len(chunk) > 4
            italic = not bold and chunk.startswith("*") and chunk.endswith("*") and len(chunk) > 2
            trim = 2 if bold else 1 if italic or (chunk.startswith("`") and chunk.endswith("`")) else 0
            spans.append((chunk[trim:-trim] if trim else chunk, bool(level) or bold, italic))
        yield level, spans


def _paint_body(draw, layout, card, x, y, width, bottom, scale, ink):
    lines = [(0, [(fact, False, False)]) for fact in layout.facts(card)]
    if lines and card.get("text"):
        lines.append((0, []))
    lines.extend(_styled_lines(card.get("text") or ""))
    for level, spans in lines:
        size = BODY_PT + (max(2, 8 - level) if level else 0)
        step = (size + 4) * scale
        cursor = x
        pending_space = False
        for span, bold, italic in spans:
            face = _font(round(size * scale), bold, italic)
            for word in re.findall(r"\s+|\S+", span):
                if word.isspace():
                    pending_space = True
                    continue
                space = face.getlength(" ") if pending_space and cursor > x else 0
                if cursor > x and cursor + space + face.getlength(word) > x + width:
                    y += step
                    cursor, space = x, 0
                if y + step > bottom:
                    return
                shown = _ellipsis(word, face, width)
                draw.text((cursor + space, y), shown, font=face, fill=ink)
                cursor += space + face.getlength(shown)
                pending_space = False
        y += step


def _wrap(lines: Sequence[str], font, width: float, limit: int) -> List[str]:
    """Lines wrapped to ``width`` by the font's own measure, at most ``limit``;
    the last one ends in an ellipsis when there was more."""
    out: List[str] = []
    for line in lines:
        current = ""
        for word in line.split(" "):
            trial = f"{current} {word}" if current else word
            if not current or font.getlength(trial) <= width:
                current = trial
                continue
            out.append(current)
            current = word
        out.append(_ellipsis(current, font, width))
        if len(out) > limit:
            break
    if len(out) > limit:
        out = out[:limit]
        if out:
            last = out[-1]
            while last and font.getlength(last + "…") > width:
                last = last[:-1]
            out[-1] = last + "…"
    return out


def _ellipsis(text: str, font, width: float) -> str:
    if font.getlength(text) <= width:
        return text
    while text and font.getlength(text + "…") > width:
        text = text[:-1]
    return text + "…"


def _world_name(world_dir: str) -> str:
    from .manifest import read_json
    world = read_json(os.path.join(world_dir, "world.json"), {}) or {}
    return str(world.get("name") or os.path.basename(os.path.normpath(world_dir)))


class _Layout:
    """What each card draws, in board units, whatever the output."""

    def __init__(self, world_dir: str, board: Mapping[str, Any], resolved: Mapping[str, Any], gm: bool,
                 lang: str = "en"):
        self.world_dir = world_dir
        self.lang = lang
        self.board = board
        self.refs = resolved.get("refs") or {}
        self.files = resolved.get("files") or {}
        self.gm = gm
        cards = board.get("cards") or []
        if cards:
            left = min(card["x"] for card in cards) - MARGIN
            top = min(card["y"] for card in cards) - MARGIN
            right = max(card["x"] + card["w"] for card in cards) + MARGIN
            bottom = max(card["y"] + card["h"] for card in cards) + MARGIN
        else:
            left, top, right, bottom = 0.0, 0.0, 640.0, 400.0
        self.origin = (left, top)
        self.size = (max(1.0, right - left), max(1.0, bottom - top))
        self.by_id = {card["id"]: card for card in cards}

    def say(self, value: Any) -> str:
        """Interface words, and the world's own, in the reader's language."""
        from .ui_text import say
        return say(value, self.lang)

    def frames(self):
        return [card for card in self.board.get("cards") or [] if card["type"] == "frame"]

    def cards(self):
        return [card for card in self.board.get("cards") or [] if card["type"] != "frame"]

    def heading(self, card: Mapping[str, Any]) -> Tuple[str, str]:
        """A card's title and the small line above it."""
        kind = card["type"]
        if kind in ("entity", "faction") and card.get("ref"):
            ref = self.refs.get(card["ref"]) or {}
            if ref.get("missing"):
                name = card.get("label") or card["ref"]
                title = (card.get("title") or name) if kind == "faction" else name
                return title, self.say(Text("Not in the world any more"))
            name = ref.get("name") or card.get("label") or card["ref"]
            if kind == "faction":
                return (card.get("title") or name), (name if card.get("title") else self.say(ref.get("kind_label") or ""))
            return name, self.say(ref.get("kind_label") or "")
        if kind == "faction":
            return card.get("title") or self.say(Text("Faction")), self.say(Text("Faction"))
        return card.get("title") or "", ""

    def facts(self, card: Mapping[str, Any]) -> List[str]:
        """What the world says of a pinned thing: its line and first facts."""
        if card["type"] != "entity" or not card.get("ref"):
            return []
        ref = self.refs.get(card["ref"]) or {}
        subtitle = self.say(ref.get("subtitle") or "")
        lines = [subtitle] if subtitle and subtitle != self.say(ref.get("kind_label") or "") else []
        for fact in ref.get("facts") or []:
            lines.append(f"{self.say(fact['label'])}: {self.say(fact['value'])}")
        return lines

    def body(self, card: Mapping[str, Any]) -> List[str]:
        lines = self.facts(card)
        if card.get("text"):
            if lines:
                lines.append("")
            lines.extend(_plain(card["text"]))
        return lines

    def fill(self, card: Mapping[str, Any]) -> Tuple[str, str]:
        """A card's paint and the ink written on it."""
        if card["type"] in ("note", "faction"):
            fill = FILLS.get(card.get("color") or "", FILLS["yellow"])
            return fill, INK_LIGHT if card.get("color") == "slate" else INK
        return CARD, INK

    def edge(self, card: Mapping[str, Any]) -> str:
        if card["type"] == "entity":
            ref = self.refs.get(card.get("ref") or "") or {}
            from .gazetteer import KIND_GROUPS
            return GROUP_EDGES.get(KIND_GROUPS.get(ref.get("kind") or "", "places"), INK_SOFT)
        return INK_SOFT

    def picture(self, card: Mapping[str, Any], width: int, height: int):
        """A map crop or a picture at ``width`` x ``height`` pixels, or None."""
        from PIL import Image, ImageOps
        name = card.get("map") or card.get("image")
        if not name or self.files.get(name) is None:
            return None
        path = os.path.realpath(os.path.join(self.world_dir, name))
        if not path.startswith(os.path.realpath(self.world_dir) + os.sep):
            return None
        try:
            if card["type"] == "map" and name.startswith("closer-maps/"):
                from .closer_sheets import relief
                picture = relief(self.world_dir, name.removeprefix("closer-maps/"))
            else:
                with Image.open(path) as opened:
                    picture = opened.convert("RGB")
        except (OSError, KeyError, ValueError):
            return None
        if card["type"] == "map":
            x0, y0, x1, y1 = card.get("crop") or (0, 0, 1, 1)
            box = (int(x0 * picture.width), int(y0 * picture.height),
                   max(int(x0 * picture.width) + 1, int(x1 * picture.width)),
                   max(int(y0 * picture.height) + 1, int(y1 * picture.height)))
            return picture.crop(box).resize((max(1, width), max(1, height)), Image.LANCZOS)
        return ImageOps.fit(picture, (max(1, width), max(1, height)), Image.LANCZOS)

    def ends(self, link: Mapping[str, Any]):
        """A string's two ends on the edges of its cards, and its bend."""
        start, end = self.by_id[link["from"]], self.by_id[link["to"]]
        ax, ay = start["x"] + start["w"] / 2, start["y"] + start["h"] / 2
        bx, by = end["x"] + end["w"] / 2, end["y"] + end["h"] / 2
        p0 = _edge_point(start, bx, by)
        p1 = _edge_point(end, ax, ay)
        if link.get("style") == "straight":
            return p0, None, p1
        dx, dy = p1[0] - p0[0], p1[1] - p0[1]
        length = math.hypot(dx, dy) or 1.0
        bend = min(160.0, length * 0.18)
        control = ((p0[0] + p1[0]) / 2 - dy / length * bend, (p0[1] + p1[1]) / 2 + dx / length * bend)
        return p0, control, p1


def _edge_point(card: Mapping[str, Any], tx: float, ty: float) -> Tuple[float, float]:
    """Where the line from a card's middle towards (tx, ty) leaves the card."""
    cx, cy = card["x"] + card["w"] / 2, card["y"] + card["h"] / 2
    dx, dy = tx - cx, ty - cy
    if dx == 0 and dy == 0:
        return cx, cy
    scale = min((card["w"] / 2) / abs(dx) if dx else math.inf, (card["h"] / 2) / abs(dy) if dy else math.inf)
    return cx + dx * scale, cy + dy * scale


def _bezier(p0, control, p1, steps: int = 32) -> List[Tuple[float, float]]:
    if control is None:
        return [p0, p1]
    out = []
    for index in range(steps + 1):
        t = index / steps
        out.append(((1 - t) ** 2 * p0[0] + 2 * (1 - t) * t * control[0] + t * t * p1[0],
                    (1 - t) ** 2 * p0[1] + 2 * (1 - t) * t * control[1] + t * t * p1[1]))
    return out


def _middle(p0, control, p1) -> Tuple[float, float]:
    if control is None:
        return (p0[0] + p1[0]) / 2, (p0[1] + p1[1]) / 2
    return (0.25 * p0[0] + 0.5 * control[0] + 0.25 * p1[0], 0.25 * p0[1] + 0.5 * control[1] + 0.25 * p1[1])


def _arrow(points, size: float) -> List[Tuple[float, float]]:
    (x0, y0), (x1, y1) = points[-2], points[-1]
    angle = math.atan2(y1 - y0, x1 - x0)
    return [(x1, y1),
            (x1 - size * math.cos(angle - 0.42), y1 - size * math.sin(angle - 0.42)),
            (x1 - size * math.cos(angle + 0.42), y1 - size * math.sin(angle + 0.42))]


# ---------------------------------------------------------------------------
# Pictures: PNG and PDF
# ---------------------------------------------------------------------------

TITLE_PT, KIND_PT, BODY_PT = 15, 10, 12
PAD = 12


def raster(layout: _Layout, scale: Optional[float] = None):
    """The board drawn as a picture; the scale is chosen to keep it under
    4,096 pixels on its longer side, and never above two pixels a unit."""
    from PIL import Image, ImageDraw
    width, height = layout.size
    if scale is None:
        scale = min(2.0, PNG_MAX_SIDE / max(width, height))
    ox, oy = layout.origin
    canvas = Image.new("RGB", (max(1, int(width * scale)), max(1, int(height * scale))), DESK)
    draw = ImageDraw.Draw(canvas, "RGBA")

    def at(x, y):
        return (x - ox) * scale, (y - oy) * scale

    def box(card):
        x, y = at(card["x"], card["y"])
        return x, y, x + card["w"] * scale, y + card["h"] * scale

    def dashed(rect, colour, width_px):
        x0, y0, x1, y1 = rect
        step = 10 * scale
        for a, b in (((x0, y0), (x1, y0)), ((x1, y0), (x1, y1)), ((x1, y1), (x0, y1)), ((x0, y1), (x0, y0))):
            length = math.hypot(b[0] - a[0], b[1] - a[1])
            count = max(1, int(length / step))
            for index in range(0, count, 2):
                t0, t1 = index / count, min(1.0, (index + 1) / count)
                draw.line([(a[0] + (b[0] - a[0]) * t0, a[1] + (b[1] - a[1]) * t0),
                           (a[0] + (b[0] - a[0]) * t1, a[1] + (b[1] - a[1]) * t1)], fill=colour, width=width_px)

    def gm_tag(rect):
        if layout.gm:
            font = _font(round(9 * scale), True)
            label = layout.say(Text("GM only"))
            x1, y0 = rect[2], rect[1]
            w = font.getlength(label) + 8 * scale
            draw.rectangle((x1 - w - 4 * scale, y0 + 4 * scale, x1 - 4 * scale, y0 + 18 * scale), fill=STRING)
            draw.text((x1 - w, y0 + 5 * scale), label, font=font, fill=INK_LIGHT)

    for frame in layout.frames():
        rect = box(frame)
        fill = FILLS.get(frame.get("color") or "", FILLS["paper"])
        r, g, b = (int(fill[i:i + 2], 16) for i in (1, 3, 5))
        draw.rectangle(rect, fill=(r, g, b, 120), outline=INK_SOFT, width=max(1, int(2 * scale)))
        title, _ = layout.heading(frame)
        if title:
            font = _font(round(TITLE_PT * 1.2 * scale), True)
            draw.text((rect[0] + PAD * scale, rect[1] + PAD * scale),
                      _ellipsis(title, font, (frame["w"] - 2 * PAD) * scale), font=font, fill=INK)
        if frame.get("hidden"):
            dashed(rect, STRING, max(1, int(2 * scale)))
            gm_tag(rect)

    for card in layout.cards():
        rect = box(card)
        fill, ink = layout.fill(card)
        radius = 14 * scale if card["type"] == "faction" else 3 * scale
        draw.rounded_rectangle((rect[0] + 3 * scale, rect[1] + 4 * scale, rect[2] + 3 * scale, rect[3] + 4 * scale),
                               radius=radius, fill=(0, 0, 0, 40))
        draw.rounded_rectangle(rect, radius=radius, fill=fill, outline=layout.edge(card), width=max(1, int(1.5 * scale)))
        inner = card["w"] * scale - 2 * PAD * scale
        y = rect[1] + PAD * scale
        title, kind_line = layout.heading(card)
        if card["type"] in ("map", "image"):
            caption = title or (card.get("text") or "").split("\n")[0]
            caption_h = (BODY_PT + 10) * scale if caption else 0
            area = (int(rect[0] + 4 * scale), int(rect[1] + 4 * scale),
                    int(rect[2] - 4 * scale), int(rect[3] - 4 * scale - caption_h))
            picture = layout.picture(card, area[2] - area[0], area[3] - area[1])
            if picture is not None:
                canvas.paste(picture, (area[0], area[1]))
            else:
                font = _font(round(BODY_PT * scale))
                draw.text((rect[0] + PAD * scale, y), _ellipsis(layout.say(Text("This picture is no longer in the world")),
                                                                font, inner), font=font, fill=INK_SOFT)
            if caption:
                font = _font(round(BODY_PT * scale), True)
                draw.text((rect[0] + PAD * scale, rect[3] - caption_h + 2 * scale),
                          _ellipsis(caption, font, inner), font=font, fill=INK)
        else:
            if card["type"] == "entity" and card.get("ref") and (layout.refs.get(card["ref"]) or {}).get("arms"):
                y = _paste_arms(canvas, layout, card, rect, scale, y)
            if kind_line:
                font = _font(round(KIND_PT * scale), True)
                draw.text((rect[0] + PAD * scale, y), _ellipsis(kind_line.upper(), font, inner), font=font,
                          fill=INK_SOFT if ink == INK else ink)
                y += (KIND_PT + 6) * scale
            if title:
                font = _font(round(TITLE_PT * scale), True)
                draw.text((rect[0] + PAD * scale, y), _ellipsis(title, font, inner), font=font, fill=ink)
                y += (TITLE_PT + 8) * scale
            _paint_body(draw, layout, card, rect[0] + PAD * scale, y, inner, rect[3] - PAD * scale, scale, ink)
        if card.get("hidden"):
            dashed(rect, STRING, max(1, int(2 * scale)))
            gm_tag(rect)

    for link in layout.board.get("links") or []:
        p0, control, p1 = layout.ends(link)
        points = [at(*point) for point in _bezier(p0, control, p1)]
        width_px = max(1, int(3 * scale))
        colour = (184, 50, 42, 150) if link.get("hidden") else STRING
        draw.line(points, fill=colour, width=width_px, joint="curve")
        draw.polygon(_arrow(points, 14 * scale), fill=colour)
        draw.ellipse((points[0][0] - 5 * scale, points[0][1] - 5 * scale,
                      points[0][0] + 5 * scale, points[0][1] + 5 * scale), fill=colour)
        label = link.get("label") or ""
        if link.get("hidden") and layout.gm:
            label = f"{label} · {layout.say(Text('GM only'))}" if label else layout.say(Text("GM only"))
        if label:
            font = _font(round(11 * scale), True)
            mx, my = at(*_middle(p0, control, p1))
            text = _ellipsis(label, font, 260 * scale)
            w = font.getlength(text)
            draw.rounded_rectangle((mx - w / 2 - 6 * scale, my - 9 * scale, mx + w / 2 + 6 * scale, my + 9 * scale),
                                   radius=4 * scale, fill=CARD, outline=STRING, width=max(1, int(scale)))
            draw.text((mx - w / 2, my - 7 * scale), text, font=font, fill=STRING)
    return canvas


def _paste_arms(canvas, layout, card, rect, scale, y):
    from PIL import Image
    path = os.path.realpath(os.path.join(layout.world_dir, layout.refs[card["ref"]]["arms"]))
    if not path.startswith(os.path.realpath(layout.world_dir) + os.sep) or not os.path.isfile(path):
        return y
    try:
        with Image.open(path) as opened:
            arms = opened.convert("RGBA")
    except OSError:
        return y
    side = int(36 * scale)
    arms.thumbnail((side, side))
    canvas.paste(arms, (int(rect[2] - PAD * scale - arms.width), int(rect[1] + PAD * scale)), arms)
    return y


def png(layout: _Layout) -> bytes:
    out = io.BytesIO()
    raster(layout).save(out, format="PNG", optimize=True)
    return out.getvalue()


def pdf(layout: _Layout) -> bytes:
    picture = raster(layout)
    out = io.BytesIO()
    picture.save(out, format="PDF", resolution=float(PDF_DPI))
    return out.getvalue()


# ---------------------------------------------------------------------------
# SVG
# ---------------------------------------------------------------------------

def _data_uri(picture) -> str:
    out = io.BytesIO()
    picture.save(out, format="JPEG", quality=85)
    return "data:image/jpeg;base64," + base64.b64encode(out.getvalue()).decode("ascii")


def svg(layout: _Layout) -> bytes:
    """The board as one SVG: text stays text, crops are embedded pictures."""
    width, height = layout.size
    ox, oy = layout.origin
    title_font, body_font, kind_font = _font(TITLE_PT, True), _font(BODY_PT), _font(KIND_PT, True)
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{ox:.1f} {oy:.1f} {width:.1f} {height:.1f}" '
             f'width="{width:.0f}" height="{height:.0f}" font-family="DejaVu Sans, Helvetica, Arial, sans-serif">',
             f'<title>{escape(layout.board.get("title") or "")}</title>',
             f'<rect x="{ox:.1f}" y="{oy:.1f}" width="{width:.1f}" height="{height:.1f}" fill="{DESK}"/>',
             '<defs><marker id="arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="5" markerHeight="5" '
             f'orient="auto-start-reverse"><path d="M0 0 L10 5 L0 10 z" fill="{STRING}"/></marker></defs>']

    def text(x, y, value, font, size, colour, bold=False):
        weight = ' font-weight="bold"' if bold else ""
        return (f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}"{weight} fill="{colour}">'
                f'{escape(value)}</text>')

    def hidden(card):
        if not card.get("hidden"):
            return ""
        x1 = card["x"] + card["w"]
        mark = (f'<rect x="{card["x"]:.1f}" y="{card["y"]:.1f}" width="{card["w"]:.1f}" height="{card["h"]:.1f}" '
                f'fill="none" stroke="{STRING}" stroke-width="2" stroke-dasharray="10 8"/>')
        if layout.gm:
            label = layout.say(Text("GM only"))
            w = kind_font.getlength(label) * 0.9 + 8
            mark += (f'<rect x="{x1 - w - 4:.1f}" y="{card["y"] + 4:.1f}" width="{w:.1f}" height="14" fill="{STRING}"/>'
                     + text(x1 - w, card["y"] + 15, label, kind_font, 9, INK_LIGHT, True))
        return mark

    for frame in layout.frames():
        fill = FILLS.get(frame.get("color") or "", FILLS["paper"])
        parts.append(f'<g><rect x="{frame["x"]:.1f}" y="{frame["y"]:.1f}" width="{frame["w"]:.1f}" '
                     f'height="{frame["h"]:.1f}" fill="{fill}" fill-opacity="0.47" stroke="{INK_SOFT}" stroke-width="2"/>')
        title, _ = layout.heading(frame)
        if title:
            parts.append(text(frame["x"] + PAD, frame["y"] + PAD + 16,
                              _ellipsis(title, _font(18, True), frame["w"] - 2 * PAD), title_font, 18, INK, True))
        parts.append(hidden(frame) + "</g>")

    for index, card in enumerate(layout.cards()):
        fill, ink = layout.fill(card)
        radius = 14 if card["type"] == "faction" else 3
        x, y0 = card["x"], card["y"]
        inner = card["w"] - 2 * PAD
        clip = f"clip{index}"
        parts.append(f'<g><clipPath id="{clip}"><rect x="{x:.1f}" y="{y0:.1f}" width="{card["w"]:.1f}" '
                     f'height="{card["h"]:.1f}" rx="{radius}"/></clipPath>'
                     f'<rect x="{x + 3:.1f}" y="{y0 + 4:.1f}" width="{card["w"]:.1f}" height="{card["h"]:.1f}" '
                     f'rx="{radius}" fill="#000" fill-opacity="0.16"/>'
                     f'<rect x="{x:.1f}" y="{y0:.1f}" width="{card["w"]:.1f}" height="{card["h"]:.1f}" rx="{radius}" '
                     f'fill="{fill}" stroke="{layout.edge(card)}" stroke-width="1.5"/>'
                     f'<g clip-path="url(#{clip})">')
        title, kind_line = layout.heading(card)
        y = y0 + PAD
        if card["type"] in ("map", "image"):
            caption = title or (card.get("text") or "").split("\n")[0]
            caption_h = BODY_PT + 10 if caption else 0
            w, h = card["w"] - 8, card["h"] - 8 - caption_h
            picture = layout.picture(card, int(min(1024, w * 2)), int(min(1024, w * 2) * h / max(1, w)))
            if picture is not None:
                parts.append(f'<image x="{x + 4:.1f}" y="{y0 + 4:.1f}" width="{w:.1f}" height="{h:.1f}" '
                             f'preserveAspectRatio="none" href="{_data_uri(picture)}"/>')
            else:
                parts.append(text(x + PAD, y + BODY_PT, _ellipsis(layout.say(Text("This picture is no longer in the world")),
                                                              body_font, inner), body_font, BODY_PT, INK_SOFT))
            if caption:
                parts.append(text(x + PAD, y0 + card["h"] - 8, _ellipsis(caption, _font(BODY_PT, True), inner),
                                  body_font, BODY_PT, INK, True))
        else:
            if kind_line:
                parts.append(text(x + PAD, y + KIND_PT, _ellipsis(kind_line.upper(), kind_font, inner), kind_font,
                                  KIND_PT, INK_SOFT if ink == INK else ink, True))
                y += KIND_PT + 6
            if title:
                parts.append(text(x + PAD, y + TITLE_PT, _ellipsis(title, title_font, inner), title_font,
                                  TITLE_PT, ink, True))
                y += TITLE_PT + 8
            room = int((y0 + card["h"] - PAD - y) / (BODY_PT + 4))
            for line in _wrap(layout.body(card), body_font, inner, max(0, room)):
                parts.append(text(x + PAD, y + BODY_PT, line, body_font, BODY_PT, ink))
                y += BODY_PT + 4
        parts.append("</g>" + hidden(card) + "</g>")

    for link in layout.board.get("links") or []:
        p0, control, p1 = layout.ends(link)
        path = (f"M{p0[0]:.1f} {p0[1]:.1f} " + (f"Q{control[0]:.1f} {control[1]:.1f} " if control else "L")
                + f"{p1[0]:.1f} {p1[1]:.1f}")
        dash = ' stroke-dasharray="8 6"' if link.get("hidden") else ""
        parts.append(f'<path d="{path}" fill="none" stroke="{STRING}" stroke-width="3"{dash} '
                     f'marker-end="url(#arrow)"/><circle cx="{p0[0]:.1f}" cy="{p0[1]:.1f}" r="5" fill="{STRING}"/>')
        label = link.get("label") or ""
        if link.get("hidden") and layout.gm:
            label = f"{label} · {layout.say(Text('GM only'))}" if label else layout.say(Text("GM only"))
        if label:
            mx, my = _middle(p0, control, p1)
            font = _font(11, True)
            value = _ellipsis(label, font, 260)
            w = font.getlength(value)
            parts.append(f'<rect x="{mx - w / 2 - 6:.1f}" y="{my - 9:.1f}" width="{w + 12:.1f}" height="18" rx="4" '
                         f'fill="{CARD}" stroke="{STRING}"/>' + text(mx - w / 2, my + 4, value, font, 11, STRING, True))
    parts.append("</svg>")
    return "\n".join(parts).encode("utf-8")


# ---------------------------------------------------------------------------
# JSON and Obsidian
# ---------------------------------------------------------------------------

def as_json(world_dir: str, board: Mapping[str, Any], resolved: Mapping[str, Any], player: bool) -> bytes:
    payload = {"format": "cartovox-story-canvas", "version": 1, "world": _world_name(world_dir),
               "player_safe": player, "board": board, "refs": resolved.get("refs") or {}}
    return json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")


def obsidian(layout: _Layout) -> bytes:
    """The board as an Obsidian canvas (JSON Canvas 1.0): text cards, groups
    for frames, and red edges with their labels."""
    nodes, edges = [], []
    for card in layout.board.get("cards") or []:
        node = {"id": card["id"], "x": int(round(card["x"])), "y": int(round(card["y"])),
                "width": int(round(card["w"])), "height": int(round(card["h"]))}
        colour = OBSIDIAN_COLOURS.get(card.get("color") or "", "")
        if colour:
            node["color"] = colour
        title, kind_line = layout.heading(card)
        if card["type"] == "frame":
            node.update(type="group", label=title or layout.say(Text("Frame")))
        else:
            lines = []
            if card["type"] == "map":
                lines.append(f"**{title or layout.say(Text('Map crop'))}**")
                lines.append(layout.say(Text("A crop of {map}", map=card["map"])))
            elif card["type"] == "image":
                lines.append(f"**{title or layout.say(Text('Picture'))}**")
            else:
                if kind_line:
                    lines.append(f"*{kind_line}*")
                if title:
                    lines.append(f"## {title}")
            lines.extend(layout.facts(card))
            if card.get("text"):
                lines.append("")
                lines.append(card["text"])
            node.update(type="text", text="\n".join(lines).strip())
        nodes.append(node)
    for link in layout.board.get("links") or []:
        edge = {"id": link["id"], "fromNode": link["from"], "toNode": link["to"], "toEnd": "arrow", "color": "1"}
        if link.get("label"):
            edge["label"] = link["label"]
        edges.append(edge)
    return json.dumps({"nodes": nodes, "edges": edges}, ensure_ascii=False, indent=2).encode("utf-8")


def export(world_dir: str, board_id: Any, fmt: str, player: bool = False,
           lang: str = "en") -> Tuple[bytes, str]:
    """One board as ``fmt`` (png, svg, pdf, json or canvas); its bytes and type."""
    if fmt not in FORMATS:
        raise ValueError(Text("Choose PNG, SVG, PDF, JSON or an Obsidian canvas"))
    board = story_canvas.board(world_dir, board_id)
    if player:
        board = story_canvas.player_view(board)
    resolved = story_canvas.resolve(world_dir, board)
    if fmt == "json":
        return as_json(world_dir, board, resolved, player), FORMATS[fmt]
    layout = _Layout(world_dir, board, resolved, gm=not player, lang=lang)
    body = {"png": png, "svg": svg, "pdf": pdf, "canvas": obsidian}[fmt](layout)
    return body, FORMATS[fmt]

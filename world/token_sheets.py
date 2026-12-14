"""Printable token sheets for the table: cut out, stand up, play.

A game master running a campaign on this world wants the pieces too: a disc
for the party and every unit moved on the campaign map, one for each
character the author has written a page for (on the game master's copy,
bearing their house's arms when they belong to one), a banner in each realm's arms,
and a marker for each settlement the party knows. This draws them onto A4 or
Letter pages at print resolution, with a thin cut line round each, as one PDF.

The sheet is laid on the table, so it keeps the campaign's player rules: a
token the campaign keeps from players is not on it, and a settlement is only
when the campaign shows it (its category, and the fog where it stands), the
rule the player handout, vault and atlas share. Realms and their arms are
public geography. A character is on it once the party has met them, by the
player vault's rule (``player_vault.known_characters``: revealed in the
campaign, or standing on the table as a token the players can see), so the
two never disagree; a game master can ask for every character, and then the
sheet is theirs, not the table's. A character is named, never described.

Pillow draws the pages (it already draws the arms, world/heraldry_png.py)
and writes the PDF, so the sheet adds no dependency.
"""

from __future__ import annotations

import io
import os
import tempfile
from typing import Any, Dict, List, Mapping, Optional, Tuple

from PIL import Image, ImageDraw

from .glyph_fallback import draw_text as draw_fallback_text
from .glyph_fallback import text_length as fallback_text_length
from .player_handout import _campaign
from .windows_safe import replace_file

DPI = 300
MM = DPI / 25.4
PAGES = {"a4": (210.0, 297.0), "letter": (215.9, 279.4)}
MARGIN_MM = 12.0
GAP_MM = 4.0
#: One inch: a square on every battle map.
DISC_MM = 25.4
MARKER_MM = 19.0
BANNER_MM = (32.0, 44.0)
PAPER = (250, 246, 236)
INK = (36, 28, 20)
CUT = (150, 140, 128)
SECTIONS = (("parties", "Parties and units"), ("characters", "Characters"),
            ("realms", "Realm banners"), ("settlements", "Settlements"))
TIER_COLOURS = {"capitals": "#7a1f12", "ports": "#2b5f75", "settlements": "#6d5a45"}


def _font(size: float, style: str = "body"):
    from .atlas import _font as atlas_font
    return atlas_font(max(6, int(size)), style)


def _rgb(value: str, default=(216, 161, 58)) -> Tuple[int, int, int]:
    text = str(value or "").lstrip("#")
    if len(text) == 6:
        try:
            return tuple(int(text[i:i + 2], 16) for i in (0, 2, 4))
        except ValueError:
            pass
    return default


def initials(name: str) -> str:
    words = [word for word in str(name).replace("-", " ").split() if word[:1].isalnum()]
    small = {"of", "the", "and", "a", "an", "de", "du"}
    kept = [word for word in words if word.lower() not in small] or words
    return "".join(word[0].upper() for word in kept[:2]) or "?"


def _fit(draw: ImageDraw.ImageDraw, text: str, width: float, size: float, style: str = "body"):
    """The largest face up to ``size`` that sets ``text`` within ``width``."""
    while size > 7:
        font = _font(size, style)
        if fallback_text_length(draw, text, font) <= width:
            return font
        size *= 0.9
    return _font(7, style)


def pieces(world_dir: str, campaign: Mapping[str, Any],
           every_character: bool = False) -> Dict[str, List[Dict[str, Any]]]:
    """What goes on the sheet, by section, by the campaign's player rules."""
    out: Dict[str, List[Dict[str, Any]]] = {key: [] for key, _title in SECTIONS}
    for token in campaign.get("tokens") or []:
        if token.get("player_visible", True):
            out["parties"].append({"name": str(token.get("name") or "The party"),
                                   "kind": str(token.get("kind") or "party"),
                                   "colour": str(token.get("colour") or "#d8a13a")})
    from .player_vault import known_characters
    met, strangers = known_characters(world_dir, campaign)
    people = sorted(met + strangers, key=lambda row: str(row["name"]).casefold()) if every_character else met
    # On the game master's every-character sheet a character of a house the
    # pages name bears its arms on the disc. The players' sheet names the
    # people they have met and never describes them, so it keeps the initials.
    houses: Dict[str, Any] = {}
    if every_character:
        try:
            from .heraldry import house_arms
            for house in house_arms(world_dir):
                entry = {"spec": house["spec"],
                         **({"image": house["image"]} if house.get("image") else {})}
                for member in house.get("members") or []:
                    houses.setdefault(str(member).casefold(), entry)
        except (OSError, ValueError, KeyError, TypeError):
            pass
    out["characters"] = [{"name": str(row["name"]),
                          **({"arms": houses[str(row["name"]).casefold()]["spec"],
                              "arms_image": houses[str(row["name"]).casefold()].get("image")}
                             if str(row["name"]).casefold() in houses else {})}
                         for row in people]
    try:
        from .heraldry import realm_arms
        out["realms"] = [{"name": str(row["name"]), "spec": row["spec"],
                          **({"image": row["image"]} if row.get("image") else {})}
                         for row in realm_arms(world_dir)]
    except (OSError, ValueError, KeyError, FileNotFoundError):
        pass
    try:
        from .player_atlas import SETTLEMENT_CATEGORIES, shown_features
        shown, _radius = shown_features(world_dir, campaign)
    except FileNotFoundError:
        shown = []
    order = {key: index for index, key in enumerate(("capitals", "ports", "settlements"))}
    towns = sorted((row for row in shown if row.get("category") in SETTLEMENT_CATEGORIES),
                   key=lambda row: (order[row["category"]], str(row.get("name")).casefold()))
    out["settlements"] = [{"name": str(row.get("name") or ""), "category": row["category"]} for row in towns]
    return out


class _Sheet:
    """Pages filled left to right, top to bottom, a section heading at a time."""

    def __init__(self, page: str, title: str):
        width, height = PAGES[page]
        self.size = (round(width * MM), round(height * MM))
        self.title = title
        self.pages: List[Image.Image] = []
        self.labels: List[str] = []
        self._new_page()

    def _new_page(self):
        self.image = Image.new("RGB", self.size, PAPER)
        self.draw = ImageDraw.Draw(self.image)
        self.pages.append(self.image)
        margin = MARGIN_MM * MM
        draw_fallback_text(self.draw, (margin, margin * 0.55), self.text(self.title),
                           _font(9 * MM / 2.2, "italic"), (109, 90, 69))
        self.x, self.y, self.row = margin, margin * 1.4, 0.0

    def text(self, value: str) -> str:
        # Every word printed on a sheet passes here, so a test can read them all.
        self.labels.append(value)
        return value

    def heading(self, words: str):
        margin = MARGIN_MM * MM
        self.newline()
        if self.y + 30 * MM > self.size[1] - margin:
            self._new_page()
        draw_fallback_text(self.draw, (margin, self.y), self.text(words),
                           _font(6 * MM, "display"), INK)
        self.y += 9 * MM
        self.x, self.row = margin, 0.0

    def newline(self):
        margin = MARGIN_MM * MM
        if self.row:
            self.y += self.row + GAP_MM * MM
        self.x, self.row = margin, 0.0

    def slot(self, width: float, height: float) -> Tuple[float, float]:
        margin = MARGIN_MM * MM
        if self.x + width > self.size[0] - margin:
            self.newline()
        if self.y + height > self.size[1] - margin:
            self._new_page()
        at = (self.x, self.y)
        self.x += width + GAP_MM * MM
        self.row = max(self.row, height)
        return at


def _arms_picture(world_dir: str, row: Mapping[str, Any], width: int):
    """An imported picture where there is one, else the drawn design."""
    from .heraldry_png import png
    if row.get("image"):
        from . import arms_images
        art = arms_images.artwork(world_dir, "arms", row["image"], title=str(row.get("name") or ""))
        if art is not None:
            return Image.open(io.BytesIO(art[1])).convert("RGBA")
    spec = row.get("spec") if isinstance(row.get("spec"), Mapping) else row
    return Image.open(io.BytesIO(png(spec, width))).convert("RGBA")


def _disc(sheet: _Sheet, name: str, colour, diameter_mm: float, big: str,
          arms: Optional[Mapping[str, Any]] = None, world_dir: str = "",
          arms_image: Optional[Mapping[str, Any]] = None):
    size = diameter_mm * MM
    x, y = sheet.slot(size, size)
    draw = sheet.draw
    ring = max(3.0, size * 0.09)
    draw.ellipse([x, y, x + size, y + size], outline=CUT, width=2)
    draw.ellipse([x + 4, y + 4, x + size - 4, y + size - 4], fill=colour)
    draw.ellipse([x + ring, y + ring, x + size - ring, y + size - ring], fill=PAPER)
    centre = (x + size / 2, y + size * 0.44)
    if arms:
        # A house's arms where the initials would stand.
        row = {"spec": arms, "name": name}
        if arms_image:
            row["image"] = arms_image
        shield = _arms_picture(world_dir, row, int(size * 0.34))
        if shield.height > size * 0.4:
            shield = shield.resize((round(shield.width * size * 0.4 / shield.height), round(size * 0.4)))
        sheet.image.paste(shield, (round(centre[0] - shield.width / 2), round(centre[1] - shield.height / 2)),
                          shield)
    else:
        draw_fallback_text(draw, centre, sheet.text(big), _font(size * 0.34, "display"),
                           INK, anchor="mm")
    # The name sits below the middle, where the disc is narrower.
    font = _fit(draw, name, size * 0.62, size * 0.13)
    draw_fallback_text(draw, (x + size / 2, y + size * 0.74), sheet.text(name), font,
                       INK, anchor="mm")


def _banner(sheet: _Sheet, name: str, row: Mapping[str, Any], world_dir: str = ""):
    width, height = BANNER_MM[0] * MM, BANNER_MM[1] * MM
    x, y = sheet.slot(width, height)
    draw = sheet.draw
    draw.rectangle([x, y, x + width, y + height], outline=CUT, width=2)
    arms = _arms_picture(world_dir, {**row, "name": name}, int(width * 0.78))
    if arms.height > height * 0.72:
        arms = arms.resize((round(arms.width * height * 0.72 / arms.height), round(height * 0.72)))
    sheet.image.paste(arms, (round(x + (width - arms.width) / 2), round(y + height * 0.05)), arms)
    font = _fit(draw, name, width * 0.9, height * 0.09)
    draw_fallback_text(draw, (x + width / 2, y + height * 0.88), sheet.text(name), font,
                       INK, anchor="mm")


def build(world_dir: str, campaign_id: Optional[str] = None, *, page: str = "a4",
          every_character: bool = False) -> Dict[str, Any]:
    """The sheet as PDF bytes, and what went on it.

    ``every_character`` puts every character page on it, met or not: a game
    master's sheet, not one to leave on the table.
    """
    if page not in PAGES:
        raise ValueError(f"Choose a page size of {', '.join(PAGES)}")
    campaign = _campaign(world_dir, campaign_id)
    title = str(campaign.get("player_title") or "The known world")
    found = pieces(world_dir, campaign, every_character)
    sheet = _Sheet(page, f"{title} — tokens")
    counts = {}
    for key, heading in SECTIONS:
        rows = found[key]
        counts[key] = len(rows)
        if not rows:
            continue
        sheet.heading(heading)
        for row in rows:
            if key == "parties":
                _disc(sheet, row["name"], _rgb(row["colour"]), DISC_MM, initials(row["name"]))
            elif key == "characters":
                _disc(sheet, row["name"], (122, 104, 82), DISC_MM, initials(row["name"]), row.get("arms"),
                      world_dir=world_dir, arms_image=row.get("arms_image"))
            elif key == "realms":
                _banner(sheet, row["name"], row, world_dir=world_dir)
            else:
                colour = _rgb(TIER_COLOURS[row["category"]])
                _disc(sheet, row["name"], colour, MARKER_MM, initials(row["name"]))
    if not any(counts.values()):
        raise ValueError("There is nothing to put on a token sheet yet: no tokens, characters, "
                         "realms or settlements shown to players.")
    stream = io.BytesIO()
    sheet.pages[0].save(stream, format="PDF", save_all=True, append_images=sheet.pages[1:],
                        resolution=DPI, title=f"{title} — tokens", author="CartoVox", creator="CartoVox")
    data = stream.getvalue()
    return {"pdf": data, "bytes": len(data), "pages": len(sheet.pages), "counts": counts,
            "labels": sheet.labels, "campaign": campaign["id"], "title": title,
            "every_character": bool(every_character)}


def export(world_dir: str, campaign_id: Optional[str] = None, *, page: str = "a4",
           every_character: bool = False) -> Dict[str, Any]:
    """Write the sheet into the world's exports folder."""
    built = build(world_dir, campaign_id, page=page, every_character=every_character)
    directory = os.path.join(world_dir, "exports")
    os.makedirs(directory, exist_ok=True)
    # The game master's copy is its own file, never mistaken for the players'.
    suffix = "-every-character" if every_character else ""
    target = os.path.join(directory, f"token-sheet-{built['campaign']}-{page}{suffix}.pdf")
    handle, temporary = tempfile.mkstemp(dir=directory, suffix=".tmp")
    try:
        with os.fdopen(handle, "wb") as stream:
            stream.write(built["pdf"])
        replace_file(temporary, target)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
    return {**{key: value for key, value in built.items() if key != "pdf"}, "path": target}

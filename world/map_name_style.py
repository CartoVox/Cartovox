"""The name styling saved alongside the world map's look."""
from __future__ import annotations

from collections.abc import Mapping
from hashlib import sha256
import json

from .ui_text import Text


DEFAULT = {"scale": 100, "font": "look", "outline": "normal",
           "background": "look", "opacity": 35}
CHOICES = {
    "font": ("look", "serif", "display", "italic", "sans"),
    "outline": ("none", "thin", "normal"),
    "background": ("look", "off", "on"),
}
BOUNDS = {"scale": (75, 200), "opacity": (0, 100)}
OUTLINE = {"none": 0.0, "thin": 0.5, "normal": 1.0}
FACES = {"serif": "body", "display": "display", "italic": "italic", "sans": "sans"}
FAMILIES = {"serif": "Newsreader, Georgia, serif", "display": "Cinzel, Georgia, serif",
            "italic": "Newsreader, Georgia, serif", "sans": "Archivo, Helvetica, sans-serif"}


def revision(presentation) -> str:
    """Revision for pictures with baked lettering."""
    value = read(presentation)
    return sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()[:12]


def background_alpha(names) -> float:
    return names["opacity"] / 100 if names["background"] == "on" else 0.0


def vector_sheet_style(svg: bytes, names) -> bytes:
    """Apply the name style to the existing traced sheet without redrawing its ground."""
    family = FAMILIES.get(names["font"])
    style = []
    for label, size in (("city", 14), ("range", 13), ("river", 8.5)):
        style.append(f".{label}-label {{ font-size: {size * names['scale'] / 100:g}px; }}")
    shared = []
    if family:
        shared.extend((f"font-family: {family}", f"font-style: {'italic' if names['font'] == 'italic' else 'normal'}"))
    if OUTLINE[names["outline"]] < 1:
        shared.append(f"stroke-width: {OUTLINE[names['outline']]:g}px")
    opacity = background_alpha(names)
    plate = ""
    if opacity:
        plate = (
            '<filter id="cvx-name-background" x="-35%" y="-50%" width="170%" height="200%">'
            '<feMorphology in="SourceAlpha" operator="dilate" radius="1.5" result="edge"/>'
            f'<feFlood flood-color="#fff" flood-opacity="{opacity:g}" result="paper"/>'
            '<feComposite in="paper" in2="edge" operator="in" result="background"/>'
            '<feMerge><feMergeNode in="background"/><feMergeNode in="SourceGraphic"/></feMerge></filter>')
        shared.append("filter: url(#cvx-name-background)")
    if shared:
        style.append(".city-label, .range-label, .river-label { " + "; ".join(shared) + "; }")
    rules = f"<style>{' '.join(style)}</style>{plate}".encode()
    # The last rules govern the generated SVG's name classes, after its own style sheet.
    return svg.replace(b"</defs>", rules + b"</defs>", 1)


def clean(value) -> dict:
    """Accept one complete style or a partial record filled from defaults."""
    if not isinstance(value, Mapping) or set(value) - DEFAULT.keys():
        raise ValueError(Text("Map name settings must use the available controls."))
    result = {**DEFAULT, **value}
    if any(result[key] not in choices for key, choices in CHOICES.items()):
        raise ValueError(Text("Choose an available map name style."))
    for key, (low, high) in BOUNDS.items():
        number = result[key]
        if isinstance(number, bool) or not isinstance(number, int) or not low <= number <= high:
            raise ValueError(Text("Map name size must be 75–200% and background opacity 0–100%."))
    return result


def read(presentation) -> dict:
    """Saved worlds with absent or damaged options keep the look's settings."""
    try:
        return clean(presentation.get("map_names", {}))
    except (TypeError, ValueError):
        return dict(DEFAULT)


def patch_label_style(style, names) -> None:
    """Apply world choices to the Render Studio lettering the plan resolved."""
    if names == DEFAULT:
        return
    style["size"] = style.get("size", 1.0) * (names["scale"] / 100)
    if names["font"] != "look":
        style["font"] = names["font"]
    style["halo_width"] = style.get("halo_width", 1.0) * OUTLINE[names["outline"]]
    if names["background"] != "look":
        style["background_opacity"] = background_alpha(names)

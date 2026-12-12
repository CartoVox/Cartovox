"""Coats of arms for a world's realms, and the blazon that describes each.

Every realm gets arms drawn from its own world: the principal tincture is the
colour the realm map paints it (a red realm bears gules, a blue one azure),
and the charges come from what the realm is -- an anchor or a fish for a
coast, a trimount or a tower for the mountains, a tree for the forest, a sun
for the desert, a wavy line for a river realm, a crown for a monarchy, keys
for merchant estates. The shield's shape is its culture's.

Heraldry's one hard rule is kept: the rule of tincture. A metal (or,
argent) is never laid on a metal, nor a colour on a colour. A divided field
is one metal and one colour, and a charge laid across it is counterchanged
(each part in the other's tincture). The blazon is written in the
conventional order and words ("Azure, a fess wavy argent between three
mullets or"), so an author can put it straight into a book.

A design is a small plain dict (``clean_spec`` checks one), so an author can
change any realm's arms field by field in the lore editor; the author's
design is kept in the lore overrides and wins over the generated one. The
drawn arms are written to ``arms/`` in the world folder, where dossiers, the
Compendium, the player vault and manuscripts pick them up.
"""
from __future__ import annotations

import json
import math
import os
import random
import tempfile
import threading
import weakref
from typing import Any, Dict, List, Mapping, Optional, Tuple
from . import arms_images, heraldry_workshop as workshop
from .blazon_languages import blazons as classic_blazons
from .windows_safe import replace_file

SCHEMA_VERSION = 1
FOLDER = "arms"

TINCTURES = {
    "or": "#d9a92e", "argent": "#f1efe8",
    "gules": "#b0271f", "azure": "#1f4f8f", "vert": "#2d7a3c",
    "purpure": "#6c2f7c", "sable": "#1e1c1b",
}
METALS = ("or", "argent")
COLOURS = ("gules", "azure", "vert", "purpure", "sable")

SHAPES = ("heater", "french", "spanish", "kite")
DIVISIONS = ("plain", "per pale", "per fess", "per bend", "per bend sinister", "per chevron",
             "per saltire", "quarterly", "paly", "barry", "bendy", "chequy")
ORDINARIES = ("fess", "pale", "bend", "bend sinister", "chevron", "cross", "saltire", "chief",
              "bordure", "pile")
LINES = ("plain", "wavy")
CHARGES = ("mullet", "estoile", "crescent", "roundel", "annulet", "lozenge", "tower", "crown",
           "key", "sword", "tree", "anchor", "sun", "trimount", "fish", "garb", "axe")
ARRANGEMENTS = ("one", "two", "three")

#: What the conventional blazon calls a roundel of each tincture.
ROUNDELS = {"or": "bezant", "argent": "plate", "gules": "torteau", "azure": "hurt",
            "vert": "pomme", "purpure": "golpe", "sable": "pellet"}
PLURALS = {"mullet": "mullets", "estoile": "estoiles", "crescent": "crescents", "roundel": "roundels",
           "annulet": "annulets", "lozenge": "lozenges", "tower": "towers", "crown": "crowns",
           "key": "keys", "sword": "swords", "tree": "trees", "anchor": "anchors", "sun": "suns",
           "trimount": "trimounts", "fish": "fishes", "garb": "garbs", "axe": "axes",
           "bezant": "bezants", "plate": "plates", "torteau": "torteaux", "hurt": "hurts",
           "pomme": "pommes", "golpe": "golpes", "pellet": "pellets"}
NUMBERS = {1: "a", 2: "two", 3: "three"}
COUNTS = {"one": 1, "two": 2, "three": 3}

W, H = 200.0, 240.0


def is_metal(tincture: str) -> bool:
    return tincture in METALS


def contrasting(tincture: str) -> Tuple[str, ...]:
    """What may lie on a field of this tincture."""
    return COLOURS if is_metal(tincture) else METALS


# ---------------------------------------------------------------------------
# A design: checking an author's, and making one from the world
# ---------------------------------------------------------------------------

def clean_spec(value: Any) -> Dict[str, Any]:
    """An arms design, or ValueError naming what is wrong with it."""
    if not isinstance(value, Mapping):
        raise ValueError("Arms are a shield, a field and what lies on it")
    if workshop.needs_workshop(value):
        return workshop.clean(value)
    shape = value.get("shape", "heater")
    field = value.get("field") or {}
    division = field.get("division", "plain")
    tinctures = list(field.get("tinctures") or [])
    if shape not in SHAPES:
        raise ValueError(f"The shield is one of: {', '.join(SHAPES)}")
    if division not in DIVISIONS:
        raise ValueError("Choose a division of the field")
    wanted = 1 if division == "plain" else 2
    if len(tinctures) != wanted or not all(t in TINCTURES for t in tinctures):
        raise ValueError("A plain field has one tincture; a divided field has two")
    if wanted == 2 and is_metal(tinctures[0]) == is_metal(tinctures[1]):
        raise ValueError("A divided field is one metal and one colour (the rule of tincture)")
    spec: Dict[str, Any] = {"shape": shape, "field": {"division": division, "tinctures": tinctures}}
    ordinary = value.get("ordinary")
    if ordinary:
        kind, line, tincture = ordinary.get("kind"), ordinary.get("line", "plain"), ordinary.get("tincture")
        if division != "plain":
            raise ValueError("Lay an ordinary on a plain field")
        if kind not in ORDINARIES or line not in LINES or tincture not in TINCTURES:
            raise ValueError("Choose the ordinary, its line and its tincture")
        if line == "wavy" and kind not in ("fess", "pale", "bend", "bend sinister", "chief", "chevron"):
            raise ValueError("Only a fess, pale, bend, chief or chevron is drawn wavy here")
        if is_metal(tincture) == is_metal(tinctures[0]):
            raise ValueError(f"A {kind} {tincture} on {tinctures[0]} breaks the rule of tincture")
        spec["ordinary"] = {"kind": kind, "line": line, "tincture": tincture}
    charge = value.get("charge")
    if charge:
        kind, arrangement, tincture = charge.get("kind"), charge.get("arrangement", "one"), charge.get("tincture")
        if kind not in CHARGES or arrangement not in ARRANGEMENTS:
            raise ValueError("Choose the charge and how many")
        if division == "plain":
            if tincture not in TINCTURES:
                raise ValueError("Choose the charge's tincture")
            # Charges lie on the field, or on a chief or pile, whichever is under them.
            under = (spec["ordinary"]["tincture"]
                     if spec.get("ordinary") and spec["ordinary"]["kind"] in ("chief", "pile", "cross", "saltire")
                     else tinctures[0])
            if is_metal(tincture) == is_metal(under):
                raise ValueError(f"{PLURALS.get(kind, kind).capitalize()} {tincture} on {under} break the rule of tincture")
        else:
            tincture = "counterchanged"
        spec["charge"] = {"kind": kind, "arrangement": arrangement, "tincture": tincture}
    return spec


def _nearest_tincture(hex_colour: str) -> str:
    """The heraldic colour nearest a realm-map colour, by hue."""
    try:
        red, green, blue = (int(hex_colour.lstrip("#")[i:i + 2], 16) / 255 for i in (0, 2, 4))
    except (ValueError, TypeError):
        return "gules"
    top, low = max(red, green, blue), min(red, green, blue)
    if top - low < 0.08:
        return "sable"
    if top == red:
        hue = ((green - blue) / (top - low)) % 6
    elif top == green:
        hue = (blue - red) / (top - low) + 2
    else:
        hue = (red - green) / (top - low) + 4
    hue *= 60
    if hue < 25 or hue >= 330:
        return "gules"
    if hue < 65:
        return "or"
    if hue < 165:
        return "vert"
    if hue < 255:
        return "azure"
    return "purpure"


def _charges_for(context: Mapping[str, Any]) -> List[Tuple[str, float]]:
    """Charges the realm's own land and rule suggest, with weights."""
    pressures = context.get("pressures") or {}
    geography = context.get("geography") or {}
    pattern = str(pressures.get("settlement_pattern") or "").lower()
    government = str(context.get("government") or "").lower()
    biomes = " ".join(str(row.get("biome", "")) for row in geography.get("biomes") or []
                      if isinstance(row, Mapping) and float(row.get("share_pct") or 0) >= 15).lower()
    options: List[Tuple[str, float]] = [("mullet", 1.0), ("roundel", 0.8), ("lozenge", 0.6), ("annulet", 0.5),
                                        ("crescent", 0.8), ("estoile", 0.6)]
    # A capital on the coast by the line every reader uses (civilization.
    # COASTAL_KM, saved with the realm's pressures).
    if pressures.get("coastal") or any(word in pattern for word in ("port", "fish", "coast", "harbour", "sea")):
        options += [("anchor", 3.0), ("fish", 2.5)]
    if geography.get("ranges") or float(pressures.get("elevation_m") or 0) > 1200:
        options += [("trimount", 2.5), ("tower", 2.0)]
    if "forest" in biomes or "taiga" in biomes or "woodland" in biomes:
        options += [("tree", 3.0)]
    if "desert" in biomes or geography.get("deserts"):
        options += [("sun", 2.5)]
    if any(word in pattern for word in ("agrarian", "farm", "rice", "grain")):
        options += [("garb", 2.5)]
    if any(word in government for word in ("king", "crown", "monarch", "emperor", "empire", "queen", "throne")):
        options += [("crown", 3.0)]
    if any(word in government for word in ("merchant", "estates", "guild", "assembly", "republic", "league")):
        options += [("key", 2.5), ("roundel", 1.5)]
    if any(word in government for word in ("temple", "theocra", "sanctuary", "priest", "oracle")):
        options += [("sun", 2.0), ("estoile", 2.0)]
    if any(word in government for word in ("war", "clan", "chief", "horde", "martial", "military")):
        options += [("sword", 2.5), ("axe", 2.0)]
    return options


def design(seed: int, context: Mapping[str, Any], *, expanded=False) -> Dict[str, Any]:
    """Generated arms for one realm: the same world always gives the same arms."""
    if expanded:
        return workshop.design(seed, context)
    rng = random.Random(f"{int(seed)}:{context.get('id')}:arms")
    principal = _nearest_tincture(str(context.get("colour") or ""))
    other = rng.choice(contrasting(principal))
    shape = SHAPES[int(context.get("culture_index") or 0) % len(SHAPES)]
    options = _charges_for(context)
    kinds, weights = zip(*options)
    charge = rng.choices(kinds, weights=weights)[0]
    river = bool((context.get("geography") or {}).get("rivers"))
    style = rng.random()
    if style < 0.5:
        # A plain field, an ordinary and charges.
        ordinary_kinds = ["fess", "chevron", "bend", "pale", "chief", "cross", "saltire", "bordure", "pile"]
        kind = rng.choice(ordinary_kinds)
        line = "wavy" if river and kind in ("fess", "bend", "pale", "chief", "chevron") and rng.random() < 0.7 else "plain"
        spec = {"shape": shape, "field": {"division": "plain", "tinctures": [principal]},
                "ordinary": {"kind": kind, "line": line, "tincture": other}}
        under = other if kind in ("chief", "pile", "cross", "saltire") else principal
        count = "three" if kind in ("fess", "chevron", "bend", "pale", "chief", "bordure") else rng.choice(["one", "three"])
        if kind in ("cross", "saltire"):
            count = "one" if rng.random() < 0.3 else None
        if count:
            spec["charge"] = {"kind": charge, "arrangement": count, "tincture": rng.choice(contrasting(under))}
    elif style < 0.8:
        # A plain field and its charges alone.
        count = rng.choice(["one", "one", "two", "three"])
        spec = {"shape": shape, "field": {"division": "plain", "tinctures": [principal]},
                "charge": {"kind": charge, "arrangement": count, "tincture": other}}
    else:
        division = rng.choice(["per pale", "per fess", "per bend", "per chevron", "quarterly", "per saltire",
                               "paly", "barry", "chequy", "bendy"])
        spec = {"shape": shape, "field": {"division": division, "tinctures": [principal, other]}}
        if division in ("per pale", "per fess", "per bend", "per chevron") and rng.random() < 0.8:
            spec["charge"] = {"kind": charge, "arrangement": "one", "tincture": "counterchanged"}
    return clean_spec(spec)


# ---------------------------------------------------------------------------
# The blazon
# ---------------------------------------------------------------------------

def _charge_words(kind: str, count: int, tincture: str) -> str:
    if kind == "roundel" and tincture in ROUNDELS:
        noun = ROUNDELS[tincture]
        return f"{NUMBERS[count]} {noun}" if count == 1 else f"{NUMBERS[count]} {PLURALS[noun]}"
    noun = kind if count == 1 else PLURALS[kind]
    article = NUMBERS[count]
    if count == 1 and noun[0] in "aeiou":
        article = "an"
    return f"{article} {noun} {tincture}"


def blazon(spec: Mapping[str, Any]) -> str:
    """The arms in heraldry's own words."""
    if spec.get("version") == 2:
        return workshop.blazon(spec)
    field = spec["field"]
    division, tinctures = field["division"], field["tinctures"]
    if division == "plain":
        words = tinctures[0].capitalize()
    elif division in ("quarterly",):
        words = f"Quarterly {tinctures[0]} and {tinctures[1]}"
    elif division in ("paly", "barry", "bendy", "chequy"):
        words = f"{division.capitalize()} {tinctures[0]} and {tinctures[1]}"
    else:
        words = f"{division.capitalize()} {tinctures[0]} and {tinctures[1]}"
    ordinary, charge = spec.get("ordinary"), spec.get("charge")
    parts = []
    if ordinary:
        name = ordinary["kind"] + (" wavy" if ordinary["line"] == "wavy" else "")
        article = "an" if name[0] in "aeiou" else "a"
        ordinary_words = f"{article} {name} {ordinary['tincture']}"
        if charge:
            count = COUNTS[charge["arrangement"]]
            charges = _charge_words(charge["kind"], count, charge["tincture"])
            if ordinary["kind"] in ("chief", "pile", "cross", "saltire"):
                parts.append(f"on {ordinary_words} {charges}")
            elif ordinary["kind"] == "bordure":
                parts.append(f"{charges} within {ordinary_words}")
            else:
                parts.append(f"{ordinary_words} between {charges}")
        else:
            parts.append(ordinary_words)
    elif charge:
        count = COUNTS[charge["arrangement"]]
        if charge["tincture"] == "counterchanged":
            noun = charge["kind"] if count == 1 else PLURALS[charge["kind"]]
            article = "an" if count == 1 and noun[0] in "aeiou" else NUMBERS[count]
            parts.append(f"{article} {noun} counterchanged")
        else:
            parts.append(_charge_words(charge["kind"], count, charge["tincture"]))
    return words + (", " + ", ".join(parts) if parts else "") + "."


# ---------------------------------------------------------------------------
# Drawing
# ---------------------------------------------------------------------------

def blazons(spec):
    if spec.get("version") == 2:
        return {lang: workshop.blazon(spec,lang) for lang in ("de","fr","es","pt","pl")}
    return classic_blazons(spec)


def _shield_path(shape: str) -> str:
    if shape in workshop.geo.SHIELDS:
        return workshop.geo.SHIELDS[shape]
    if shape == "french":
        return "M4,4 H196 V168 Q196,196 168,204 L100,236 L32,204 Q4,196 4,168 Z"
    if shape == "spanish":
        return "M4,4 H196 V150 A96,86 0 0 1 4,150 Z"
    if shape == "kite":
        return "M100,2 Q190,8 190,70 Q186,160 100,238 Q14,160 10,70 Q10,8 100,2 Z"
    return "M4,4 H196 V110 C196,178 150,218 100,236 C50,218 4,178 4,110 Z"


def _wave(x0, y0, x1, y1, amplitude=5.0, waves=6):
    """Points along a wavy line from (x0, y0) to (x1, y1)."""
    length = math.hypot(x1 - x0, y1 - y0)
    nx, ny = -(y1 - y0) / length, (x1 - x0) / length
    points = []
    for index in range(waves * 8 + 1):
        t = index / (waves * 8)
        offset = amplitude * math.sin(t * waves * 2 * math.pi)
        points.append((x0 + (x1 - x0) * t + nx * offset, y0 + (y1 - y0) * t + ny * offset))
    return points


def _band(x0, y0, x1, y1, width, wavy):
    """A band of the given width along a line, as a polygon."""
    length = math.hypot(x1 - x0, y1 - y0)
    nx, ny = -(y1 - y0) / length * width / 2, (x1 - x0) / length * width / 2
    if wavy:
        top = _wave(x0 + nx, y0 + ny, x1 + nx, y1 + ny)
        bottom = _wave(x0 - nx, y0 - ny, x1 - nx, y1 - ny)
        points = top + bottom[::-1]
    else:
        points = [(x0 + nx, y0 + ny), (x1 + nx, y1 + ny), (x1 - nx, y1 - ny), (x0 - nx, y0 - ny)]
    return "M" + " L".join(f"{x:.1f},{y:.1f}" for x, y in points) + " Z"


def _ordinary_path(kind: str, line: str) -> str:
    wavy = line == "wavy"
    if kind == "fess":
        return _band(-10, 104, 210, 104, 64, wavy)
    if kind == "pale":
        return _band(100, -10, 100, 250, 62, wavy)
    if kind == "bend":
        return _band(-20, -20, 220, 240, 58, wavy)
    if kind == "bend sinister":
        return _band(220, -20, -20, 240, 58, wavy)
    if kind == "chief":
        if wavy:
            points = [(-10, -10), (210, -10)] + _wave(210, 72, -10, 72)
            return "M" + " L".join(f"{x:.1f},{y:.1f}" for x, y in points) + " Z"
        return "M-10,-10 H210 V72 H-10 Z"
    if kind == "chevron":
        return (_band(-10, 196, 100, 70, 44, wavy) + " " + _band(100, 70, 210, 196, 44, wavy))
    if kind == "cross":
        return _band(100, -10, 100, 250, 46, False) + " " + _band(-10, 100, 210, 100, 46, False)
    if kind == "saltire":
        return _band(-20, -20, 220, 240, 40, False) + " " + _band(220, -20, -20, 240, 40, False)
    if kind == "pile":
        return "M40,-10 H160 L100,190 Z"
    if kind == "bordure":
        return "M-20,-20 H220 V260 H-20 Z"
    raise ValueError(kind)


def _division_regions(division: str) -> List[str]:
    """The field's second-tincture regions, as paths (the rest is the first)."""
    if division == "per pale":
        return ["M100,-10 H210 V250 H100 Z"]
    if division == "per fess":
        return ["M-10,110 H210 V250 H-10 Z"]
    if division == "per bend":
        return ["M-20,-20 L220,250 L-20,250 Z"]
    if division == "per bend sinister":
        return ["M220,-20 L-20,250 L220,250 Z"]
    if division == "per chevron":
        return ["M-10,250 L-10,196 L100,90 L210,196 L210,250 Z"]
    if division == "per saltire":
        return ["M-20,-20 L100,110 L-20,250 Z", "M220,-20 L100,110 L220,250 Z"]
    if division == "quarterly":
        return ["M100,-10 H210 V110 H100 Z", "M-10,110 H100 V250 H-10 Z"]
    if division == "paly":
        return [f"M{x},-10 H{x + 33.4} V250 H{x} Z" for x in (33.3, 100.0, 166.7)]
    if division == "barry":
        return [f"M-10,{y} H210 V{y + 30} H-10 Z" for y in (30, 90, 150, 210)]
    if division == "bendy":
        return [_band(-60 + k * 70, -20, 180 + k * 70, 240, 34, False) for k in (-2, -1, 0, 1)]
    if division == "chequy":
        cells = []
        for row in range(6):
            for col in range(5):
                if (row + col) % 2:
                    cells.append(f"M{col * 40},{row * 40} h40 v40 h-40 Z")
        return cells
    return []


def _star(points: int, outer: float, inner: float, turn: float = -90) -> str:
    coords = []
    for index in range(points * 2):
        radius = outer if index % 2 == 0 else inner
        angle = math.radians(turn + index * 180 / points)
        coords.append(f"{radius * math.cos(angle):.2f},{radius * math.sin(angle):.2f}")
    return "M" + " L".join(coords) + " Z"


def _charge_path(kind: str) -> str:
    """A charge drawn about the origin, about 100 units across."""
    if kind == "mullet":
        return _star(5, 50, 20)
    if kind == "estoile":
        return _star(6, 50, 16)
    if kind == "sun":
        rays = _star(16, 50, 34)
        return rays + " M26,0 A26,26 0 1 0 -26,0 A26,26 0 1 0 26,0 Z"
    if kind == "crescent":
        return "M-42,-22 A45,45 0 1 0 42,-22 A54,54 0 0 1 -42,-22 Z"
    if kind == "roundel":
        return "M44,0 A44,44 0 1 0 -44,0 A44,44 0 1 0 44,0 Z"
    if kind == "annulet":
        return "M44,0 A44,44 0 1 0 -44,0 A44,44 0 1 0 44,0 Z M28,0 A28,28 0 1 1 -28,0 A28,28 0 1 1 28,0 Z"
    if kind == "lozenge":
        return "M0,-52 L34,0 L0,52 L-34,0 Z"
    if kind == "tower":
        return ("M-30,48 V-20 H-36 V-46 H-24 V-34 H-12 V-46 H0 V-34 H12 V-46 H24 V-34 H36 V-20 H30 V48 Z "
                "M-10,48 V22 A10,10 0 0 1 10,22 V48 Z")
    if kind == "crown":
        return ("M-46,30 L-50,-24 L-26,4 L-12,-34 L0,-6 L12,-34 L26,4 L50,-24 L46,30 Z "
                "M-46,36 H46 V46 H-46 Z")
    if kind == "key":
        # Centred like the rest (its bow once reached 92 units up, so two
        # keys in pale touched the top of the shield).
        return ("M-8,-29 A22,22 0 1 0 8,-29 A22,22 0 1 0 -8,-29 Z M-7,-19 V71 H14 V59 H4 V49 H14 V39 H4 V-19 Z")
    if kind == "sword":
        return ("M-7,-50 L0,-62 L7,-50 V24 H-7 Z M-28,20 H28 V31 H-28 Z M-6,31 H6 V48 H-6 Z "
                "M-10,50 A10,10 0 1 0 10,50 A10,10 0 1 0 -10,50 Z")
    if kind == "tree":
        return ("M0,-54 C30,-54 48,-30 40,-8 C54,6 40,30 16,26 L10,26 V52 H-10 V26 L-16,26 "
                "C-40,30 -54,6 -40,-8 C-48,-30 -30,-54 0,-54 Z")
    if kind == "anchor":
        return ("M-6,-38 V38 C-22,36 -34,26 -38,10 L-48,16 L-40,-6 L-24,4 L-30,8 C-26,20 -18,26 -12,27 "
                "V-38 Z M6,-38 V38 C22,36 34,26 38,10 L48,16 L40,-6 L24,4 L30,8 C26,20 18,26 12,27 V-38 Z "
                "M-24,-34 H24 V-26 H-24 Z M-10,-48 A10,10 0 1 0 10,-48 A10,10 0 1 0 -10,-48 Z")
    if kind == "trimount":
        return ("M-56,46 Q-56,6 -34,6 Q-20,6 -17,16 Q-14,-34 0,-34 Q14,-34 17,16 Q20,6 34,6 Q56,6 56,46 Z")
    if kind == "fish":
        return ("M-50,0 C-30,-26 20,-28 36,-6 L54,-24 L50,0 L54,24 L36,6 C20,28 -30,26 -50,0 Z")
    if kind == "garb":
        ears = " ".join(
            f"M{x - 7:.0f},{y:.0f} A7,17 0 1 0 {x + 7:.0f},{y:.0f} A7,17 0 1 0 {x - 7:.0f},{y:.0f} Z"
            for x, y in ((-26, -24), (-13, -32), (0, -36), (13, -32), (26, -24)))
        return (ears + " M-22,-12 L22,-12 L9,6 L9,14 L22,52 L-22,52 L-9,14 L-9,6 Z"
                " M-17,4 H17 V14 H-17 Z")
    if kind == "axe":
        return ("M-5,-54 H5 V56 H-5 Z M5,-48 C34,-58 58,-34 52,2 C40,-12 22,-16 5,-12 Z "
                "M-5,-40 L-22,-30 L-5,-22 Z")
    raise ValueError(kind)


def _placements(spec: Mapping[str, Any]) -> List[Tuple[float, float, float]]:
    """Where the charges stand, and how large: (x, y, scale)."""
    charge = spec["charge"]
    count = COUNTS[charge["arrangement"]]
    ordinary = (spec.get("ordinary") or {}).get("kind")
    if ordinary == "chief":
        return [(100.0 + dx, 36.0, 0.34) for dx in ((0,) if count == 1 else (-40, 40) if count == 2 else (-60, 0, 60))]
    if ordinary == "pile":
        return [(100.0, y, 0.4) for y in ((70,) if count == 1 else (40, 110) if count == 2 else (30, 80, 130))]
    if ordinary in ("fess", "chevron"):
        low = 186 if ordinary == "fess" else 176
        spots = [(52.0, 40.0), (148.0, 40.0), (100.0, float(low))]
        return [(x, y, 0.42) for x, y in spots[:count]] if count > 1 else [(100.0, 40.0, 0.42)]
    if ordinary in ("bend", "bend sinister"):
        if ordinary == "bend":
            spots = [(150.0, 48.0), (52.0, 170.0), (160.0, 110.0)]
        else:
            spots = [(50.0, 48.0), (148.0, 170.0), (40.0, 110.0)]
        return [(x, y, 0.42) for x, y in spots[:count]]
    if ordinary == "pale":
        spots = [(40.0, 70.0), (160.0, 70.0), (100.0, 204.0)]
        return [(x, y, 0.36) for x, y in spots[:count]]
    if ordinary == "bordure":
        count_spots = {1: [(100.0, 106.0, 0.8)], 2: [(100.0, 64.0, 0.55), (100.0, 150.0, 0.55)],
                       3: [(64.0, 70.0, 0.5), (136.0, 70.0, 0.5), (100.0, 150.0, 0.5)]}
        return count_spots[count]
    if ordinary in ("cross", "saltire"):
        return [(100.0, 100.0, 0.34)]
    spots = {1: [(100.0, 106.0, 1.0)], 2: [(100.0, 62.0, 0.62), (100.0, 158.0, 0.62)],
             3: [(60.0, 66.0, 0.62), (140.0, 66.0, 0.62), (100.0, 154.0, 0.62)]}
    return spots[count]


def svg(spec: Mapping[str, Any], size: Optional[int] = None, title: str = "") -> str:
    """The arms as a standalone SVG."""
    spec = clean_spec(spec)
    if spec.get("version") == 2:
        from .heraldry_render import draw
        return draw(spec,size,title)
    field = spec["field"]
    first = TINCTURES[field["tinctures"][0]]
    shield = _shield_path(spec["shape"])
    # Ids are the document's: arms drawn side by side in one page (a gallery,
    # a dossier, the editor) must not borrow each other's clip paths.
    import hashlib
    uid = "arms-" + hashlib.sha1(json.dumps([spec, title], sort_keys=True).encode()).hexdigest()[:10]
    dimensions = f' width="{int(size)}" height="{int(size * H / W)}"' if size else ""
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W:.0f} {H:.0f}"{dimensions}>']
    if title:
        parts.append(f"<title>{_escape(title)}</title>")
    parts.append(f'<defs><clipPath id="{uid}-shield"><path d="{shield}"/></clipPath>'
                 f'<radialGradient id="{uid}-light" cx="35%" cy="25%" r="80%">'
                 '<stop offset="0" stop-color="#fff" stop-opacity=".28"/>'
                 '<stop offset=".55" stop-color="#fff" stop-opacity="0"/>'
                 '<stop offset="1" stop-color="#000" stop-opacity=".22"/></radialGradient>')
    regions = _division_regions(field["division"])
    if regions:
        parts.append(f'<clipPath id="{uid}-second"><path d="{" ".join(regions)}"/></clipPath>')
        parts.append(f'<clipPath id="{uid}-first"><path clip-rule="evenodd" d="M-40,-40 H240 V280 H-40 Z {" ".join(regions)}"/></clipPath>')
    parts.append("</defs>")
    parts.append(f'<g clip-path="url(#{uid}-shield)">')
    parts.append(f'<rect x="-20" y="-20" width="{W + 40:.0f}" height="{H + 40:.0f}" fill="{first}"/>')
    if regions:
        second = TINCTURES[field["tinctures"][1]]
        parts.append(f'<path d="{" ".join(regions)}" fill="{second}"/>')
    ordinary = spec.get("ordinary")
    if ordinary:
        colour = TINCTURES[ordinary["tincture"]]
        if ordinary["kind"] == "bordure":
            parts.append(f'<path d="{shield}" fill="none" stroke="{colour}" stroke-width="44"/>')
        else:
            parts.append(f'<path d="{_ordinary_path(ordinary["kind"], ordinary["line"])}" fill="{colour}"/>')
    charge = spec.get("charge")
    if charge:
        path = _charge_path(charge["kind"])
        for x, y, scale in _placements(spec):
            place = f'transform="translate({x:.1f} {y:.1f}) scale({scale:.3f})"'
            if charge["tincture"] == "counterchanged":
                a, b = (TINCTURES[t] for t in field["tinctures"])
                parts.append(f'<g clip-path="url(#{uid}-first)"><path {place} d="{path}" fill="{b}" fill-rule="evenodd"/></g>')
                parts.append(f'<g clip-path="url(#{uid}-second)"><path {place} d="{path}" fill="{a}" fill-rule="evenodd"/></g>')
            else:
                parts.append(f'<path {place} d="{path}" fill="{TINCTURES[charge["tincture"]]}" fill-rule="evenodd" '
                             'stroke="#1e1c1b" stroke-opacity=".35" stroke-width="3"/>')
    parts.append(f'<rect x="-20" y="-20" width="{W + 40:.0f}" height="{H + 40:.0f}" fill="url(#{uid}-light)"/>')
    parts.append("</g>")
    parts.append(f'<path d="{shield}" fill="none" stroke="#1e1c1b" stroke-width="5" stroke-linejoin="round"/>')
    parts.append("</svg>")
    return "".join(parts)


def _escape(text: str) -> str:
    return (str(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;"))


# ---------------------------------------------------------------------------
# A world's arms
# ---------------------------------------------------------------------------

def _read(path: str, default):
    from .manifest import load_json
    try:
        return load_json(path)
    except (OSError, ValueError):
        return default


def realm_contexts(world_dir: str, lore: Optional[Mapping[str, Any]] = None,
                   summary: Optional[Mapping[str, Any]] = None) -> List[Dict[str, Any]]:
    """What each realm's arms are drawn from: its lore record and its land.

    ``lore`` is the lore with the author's edits applied (so an ``arms``
    field an author set is on the realm); both default to the world's files.
    """
    from .nations import author_colours
    from .styles import realm_colour_hex
    from .manifest import read_shared_json
    if lore is None:
        # Only read, as the summary: the shared, frozen parse.
        lore = read_shared_json(os.path.join(world_dir, "world_lore.json"), {}) or {}
    if summary is None:
        summary = read_shared_json(os.path.join(world_dir, "world_summary.json"), {}) or {}
    # The realm's map colour, the author's where they chose one, so the
    # arms' principal tincture and the realm on the map agree.
    author = author_colours(world_dir, lore=lore, summary=summary)
    geography = summary.get("realm_geography") or {}
    cultures = [str(row.get("id")) for row in lore.get("cultures") or [] if isinstance(row, Mapping)]
    rows = []
    for index, realm in enumerate(lore.get("realms") or []):
        if not isinstance(realm, Mapping) or not realm.get("id"):
            continue
        # The realm map's own index (realm owner v is key C{v+1} and palette v),
        # read from the realm's provenance; ids alone are not always 1-based.
        owner = (realm.get("provenance") or {}).get("realm_owner_id")
        if not isinstance(owner, int):
            number = str(realm["id"]).rsplit("_", 1)[-1]
            owner = int(number) - 1 if number.isdigit() else None
        key = f"C{owner + 1}" if isinstance(owner, int) and owner >= 0 else ""
        colour = realm_colour_hex(owner if isinstance(owner, int) and owner >= 0 else index, author)
        culture = str(realm.get("culture_id") or "")
        rows.append({
            "id": str(realm["id"]), "key": key, "name": str(realm.get("name") or realm["id"]),
            "colour": colour,
            "culture_index": cultures.index(culture) if culture in cultures else 0,
            "government": realm.get("government_type") or "",
            "pressures": realm.get("pressures") or {},
            "geography": geography.get(key) or {},
            "arms": realm.get("arms"),
            "arms_image": realm.get("arms_image"),
        })
    return rows


def realm_arms(world_dir: str, lore: Optional[Mapping[str, Any]] = None,
               summary: Optional[Mapping[str, Any]] = None,
               seed: Optional[int] = None) -> List[Dict[str, Any]]:
    """Every realm's arms: the author's where drawn, the world's otherwise."""
    if seed is None:
        config = _read(os.path.join(world_dir, "world_config.json"), {}) or {}
        seed = int(config.get("seed") or 0)
    rows = []
    for context in realm_contexts(world_dir, lore, summary):
        generated = design(seed, context)
        spec = None
        if isinstance(context.get("arms"), Mapping):
            try:
                spec = clean_spec(context["arms"])
            except ValueError:
                spec = None
        image = None
        if context.get("arms_image") is not None \
                and arms_images.available(world_dir, "arms", context["arms_image"]):
            try:
                image = arms_images.clean_meta(context["arms_image"], "arms")
            except ValueError:
                image = None
        rows.append({"id": context["id"], "key": context["key"], "name": context["name"],
                     "authored": image is not None or spec is not None, "image": image,
                     "spec": spec or generated, "generated": generated})
    for row in rows:
        # An imported picture has no blazon: the author's picture describes
        # itself, and the generated words would describe another design.
        row["blazon"] = "" if row["image"] else blazon(row["spec"])
        row["blazons"] = {} if row["image"] else blazons(row["spec"])
    return rows


def options() -> Dict[str, Any]:
    """Everything the arms editor may offer, with the metals marked."""
    return workshop.options()


def path_for(realm_id: str) -> str:
    return f"{FOLDER}/{realm_id}.svg"


#: How wide the PNG beside each SVG is drawn.
PNG_WIDTH = 400
_WRITE_LOCKS: weakref.WeakValueDictionary[str, Any] = weakref.WeakValueDictionary()
_WRITE_LOCK_GUARD = threading.Lock()


def png_path_for(realm_id: str) -> str:
    return f"{FOLDER}/{realm_id}.png"


def write(world_dir: str, lore: Optional[Mapping[str, Any]] = None,
          summary: Optional[Mapping[str, Any]] = None, seed: Optional[int] = None) -> List[Dict[str, Any]]:
    """Draw every realm's arms into ``arms/``; returns what was drawn."""
    # A lazy read can draw the same arms as a simultaneous author save. Keep
    # the pictures, SVG design markers and index in one publication order.
    with _write_lock(world_dir):
        return _write_arms(world_dir, lore, summary, seed)


def _write_lock(world_dir: str) -> Any:
    key = os.path.normcase(os.path.realpath(world_dir))
    with _WRITE_LOCK_GUARD:
        lock = _WRITE_LOCKS.get(key)
        if lock is None:
            lock = threading.RLock()
            _WRITE_LOCKS[key] = lock
        return lock


def _publish_drawing(target: str, contents: bytes) -> None:
    """Publish through a temporary file owned by this writer."""
    fd, temporary = tempfile.mkstemp(
        prefix=f".{os.path.basename(target)}-", suffix=".tmp",
        dir=os.path.dirname(target))
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(contents)
        replace_file(temporary, target)
    finally:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass


def _write_arms(world_dir: str, lore: Optional[Mapping[str, Any]],
                summary: Optional[Mapping[str, Any]], seed: Optional[int]) -> List[Dict[str, Any]]:
    from .manifest import atomic_write_json
    rows = realm_arms(world_dir, lore, summary, seed)
    folder = os.path.join(world_dir, FOLDER)
    os.makedirs(folder, exist_ok=True)
    keep = set()
    drawings = []
    for row in rows:
        name = f"{row['id']}.svg"
        picture = f"{row['id']}.png"
        keep.update((name, picture))
        title = f"Arms of {row['name']}" if row["image"] else f"Arms of {row['name']}: {row['blazon']}"
        imported = None
        text = None
        if row["image"]:
            art = arms_images.artwork(world_dir, "arms", row["image"], title=title)
            if art is not None:
                text, imported = art[0].decode("utf-8"), art[1]
        if text is None:
            text = svg(row["spec"], title=title)
        target = os.path.join(folder, name)
        changed = _read_text(target) != text
        drawings.append((row, picture, target, text, changed,
                         changed or not os.path.isfile(os.path.join(folder, picture)),
                         imported))
    from .generation_performance import artwork_workers
    from contextlib import closing
    workers = artwork_workers(sum(item[5] for item in drawings))
    ahead = _drawn_ahead(world_dir)
    with closing(_arm_pictures(drawings, workers, ahead)) as pictures:
        for item, body in zip(drawings, pictures):
            row, picture, target, text, changed, redraw, imported = item
            # The same arms as a picture, for manuscripts (world/heraldry_png.py);
            # an imported picture is already a picture. Drawn again only when
            # the design changed. Publish it before the SVG design marker, so a
            # failed picture is still redrawn on the next call.
            if redraw:
                _publish_drawing(os.path.join(folder, picture), body)
            if changed:
                _publish_drawing(target, text.encode("utf-8"))
    for stale in os.listdir(folder):
        if stale.endswith((".svg", ".png")) and stale not in keep:
            try:
                os.remove(os.path.join(folder, stale))
            except FileNotFoundError:
                pass
    saved = []
    for row in rows:
        record = {key: row[key] for key in ("id", "key", "name", "authored", "blazon", "spec")}
        if row["image"]:
            # An imported row is marked, so a later read can tell the files
            # were published from the author's picture (ensure below), and
            # readers that draw from this record can show the picture.
            record["imported"] = True
            record["image"] = row["image"]
        saved.append(record)
    atomic_write_json(os.path.join(folder, "arms.json"), {
        "schema_version": SCHEMA_VERSION, "realms": saved})
    return rows


#: Pictures drawn ahead of :func:`write` (:func:`draw_ahead`), by world
#: folder, then by design: the PNG is a function of the design alone.
#: Two at most: each picture's supersampled canvas holds 45-85 MiB while it
#: is drawn, and four at once, beside the city plans and the first data
#: maps, set the peak of a Quick build (2,080 MiB against 1,817 with two);
#: two still finish seconds before ``write`` asks for them.
AHEAD_WORKERS = 2
_AHEAD: Dict[str, Dict[str, Any]] = {}
_AHEAD_GUARD = threading.Lock()


def _design_key(spec: Mapping[str, Any]) -> str:
    return json.dumps(spec, sort_keys=True, separators=(",", ":"))


def draw_ahead(world_dir: str, lore: Optional[Mapping[str, Any]] = None,
               summary: Optional[Mapping[str, Any]] = None, seed: Optional[int] = None) -> int:
    """Start drawing the arms' pictures on worker threads, for :func:`write`.

    A build knows every realm's arms once its lore is final, some seconds
    before it writes them, and spends those seconds on city plans and data
    maps. The pictures (two thirds of their time is the PNG encoder, which
    lets go of the interpreter) are drawn meanwhile. ``write`` takes a
    picture drawn ahead only for the very same design, and draws any other
    itself, so what it publishes is unchanged. Returns how many it started.
    """
    from concurrent.futures import ThreadPoolExecutor
    from .generation_performance import artwork_workers
    from .heraldry_png import png
    rows = realm_arms(world_dir, lore, summary, seed)
    folder = os.path.join(world_dir, FOLDER)
    designs = {}
    for row in rows:
        # An imported picture is not drawn from a design.
        if row["image"]:
            continue
        # Only the pictures ``write`` will draw: a rebuild keeps the arms of
        # every realm whose design marker and picture are already on disk
        # (3 s of drawing on the workers beside a local rebuild, for nothing).
        text = svg(row["spec"], title=f"Arms of {row['name']}: {row['blazon']}")
        if (_read_text(os.path.join(folder, f"{row['id']}.svg")) == text
                and os.path.isfile(os.path.join(folder, f"{row['id']}.png"))):
            continue
        designs.setdefault(_design_key(row["spec"]), row["spec"])
    workers = artwork_workers(min(AHEAD_WORKERS, len(designs)))
    if workers <= 1 or not designs:
        return 0
    pool = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="arms-ahead")
    futures = {key: pool.submit(png, spec, PNG_WIDTH) for key, spec in designs.items()}
    pool.shutdown(wait=False)
    with _AHEAD_GUARD:
        _AHEAD[_ahead_key(world_dir)] = futures
    return len(futures)


def _ahead_key(world_dir: str) -> str:
    return os.path.normcase(os.path.realpath(world_dir))


def _drawn_ahead(world_dir: str) -> Dict[str, Any]:
    with _AHEAD_GUARD:
        return _AHEAD.pop(_ahead_key(world_dir), None) or {}


def _arm_pictures(drawings, workers, ahead=None):
    """Draw privately; only the parent publishes PNGs and their SVG markers.

    At most one drawing per worker is in flight. A failed publication never
    leaves a later worker writing files after this writer releases its lock.
    ``ahead`` holds pictures already being drawn, by design.
    """
    from .heraldry_png import png
    ahead = ahead or {}

    def draw(item):
        if not item[5]:
            return None
        if item[6] is not None:
            return item[6]
        future = ahead.get(_design_key(item[0]['spec']))
        if future is not None:
            try:
                return future.result()
            except Exception:  # noqa: BLE001 - drawn again here, as it always was
                pass
        return png(item[0]['spec'], PNG_WIDTH)
    if ahead and all(not item[5] or _design_key(item[0]['spec']) in ahead for item in drawings):
        # Every picture is already on its way: wait in order, no new threads.
        yield from map(draw, drawings)
        return
    if workers <= 1:
        yield from map(draw, drawings)
        return
    from collections import deque
    from concurrent.futures import ThreadPoolExecutor
    from itertools import islice
    iterator = iter(drawings)
    with ThreadPoolExecutor(max_workers=workers, thread_name_prefix='arms-picture') as pool:
        pending = deque(pool.submit(draw, item) for item in islice(iterator, workers))
        while pending:
            yield pending.popleft().result()
            item = next(iterator, None)
            if item is not None:
                pending.append(pool.submit(draw, item))


def _read_text(path: str) -> Optional[str]:
    try:
        with open(path, encoding="utf-8") as handle:
            return handle.read()
    except OSError:
        return None


def summary_rows(rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """What the world summary keeps of each realm's arms, for every reader."""
    return [{"id": row["id"], "key": row["key"], "name": row["name"], "blazon": row["blazon"],
             "blazons": row["blazons"], "authored": row["authored"], "path": path_for(row["id"]), "png": png_path_for(row["id"])} for row in rows]


def ensure(world_dir: str) -> None:
    """Draw the arms once for a world that has none yet (built before them),
    or again when an imported picture is newer than the published files."""
    if not os.path.isfile(os.path.join(world_dir, "world_lore.json")):
        return
    index = os.path.join(world_dir, FOLDER, "arms.json")
    if not os.path.isfile(index):
        write(world_dir)
        return
    try:
        saved = {str(row.get("id")): row for row in (_read(index, {}) or {}).get("realms") or []
                 if isinstance(row, Mapping)}
    except (OSError, ValueError):
        write(world_dir)
        return
    pending = False
    for row in realm_arms(world_dir):
        record = saved.get(str(row["id"])) or {}
        if bool(record.get("imported")) != bool(row["image"]):
            pending = True
            break
        if row["image"] and not (os.path.isfile(os.path.join(world_dir, path_for(row["id"])))
                                 and os.path.isfile(os.path.join(world_dir, png_path_for(row["id"])))):
            pending = True
            break
    if pending:
        write(world_dir)


# ---------------------------------------------------------------------------
# Arms for noble houses, towns and provinces
# ---------------------------------------------------------------------------
#
# A house's arms are drawn from its realm and its name: the field is its
# realm's principal tincture (the realm its members' character pages name),
# and the charge is read from what the house's name means -- an English word
# in it, or a root of one of the world's tongues it is built from ("varg",
# wolf; "jarn", iron). A house whose name holds another house's name ("Lesser
# Vane", "Vane of Eastmere") is a cadet of it and bears its arms differenced.
# A town or a province bears its realm's colour in chief: a field divided
# per fess (a town) or per pale (a province), the realm's principal tincture
# first, with a charge of its own counterchanged across it -- a crown for a
# realm's seat, an anchor for a port, a trimount in the mountains.

HOUSES_FOLDER = "houses"
PLACES_FOLDER = "places"
#: Words in a name or its meaning, and the charge each suggests.
MEANING_CHARGES = (
    (("crown", "king", "queen", "throne", "chief", "chieftain", "lord", "rule", "power"), "crown"),
    (("tower", "hold", "fort", "wall", "keep", "castle", "bulwark", "hall", "yard", "enclosure"), "tower"),
    (("star", "sky", "heaven", "night"), "mullet"),
    (("sun", "dawn", "day", "fire", "flame", "gold", "bright"), "sun"),
    (("moon", "silver", "tide"), "crescent"),
    (("sea", "ship", "harbour", "bay", "wave", "anchor", "inlet", "fjord", "shore"), "anchor"),
    (("fish", "salmon", "pike", "whale", "seal"), "fish"),
    (("stone", "rock", "mountain", "peak", "crag", "hill", "fell"), "trimount"),
    (("tree", "oak", "ash", "wood", "forest", "grove", "elm", "yew", "thorn"), "tree"),
    (("grain", "field", "wheat", "barley", "harvest", "farm"), "garb"),
    (("key", "gate", "door", "trade", "market", "merchant"), "key"),
    (("sword", "blade", "war", "battle", "victory", "spear", "blood"), "sword"),
    (("axe", "iron", "smith", "hammer", "forge", "craft"), "axe"),
    (("ring", "oath", "bond", "pact", "peace"), "annulet"),
    (("wolf", "bear", "boar", "raven", "hawk", "eagle", "horse", "wyrm", "dragon", "lion", "stag"), "estoile"),
)


def _slug(name: str) -> str:
    import re
    return re.sub(r"[^a-z0-9]+", "-", str(name).casefold()).strip("-") or "house"


def _meaning_words(name: str) -> List[str]:
    """What a name says: its own English words, then the meanings of any
    roots of the world's tongues it is built from (the installed tongues)."""
    import re
    from .names import family_specs
    text = str(name).casefold()
    words = re.findall(r"[a-z]+", text)
    folded = re.sub(r"[^a-z]", "", text)
    for spec in family_specs().values():
        for bank in ("prefixes", "stems", "suffixes"):
            for root in spec.get(bank) or []:
                form = str(root.get("form") or "").casefold()
                if len(form) >= 3 and form in folded:
                    words += re.findall(r"[a-z]+", str(root.get("meaning") or "").casefold())
    return words


def charge_for_name(name: str, seed: int = 0) -> str:
    """The charge a name's meaning suggests, or a steady choice of its own."""
    # The name's own English first ("Ironwood" holds iron), then its roots.
    folded = "".join(ch for ch in str(name).casefold() if ch.isalpha())
    for keys, charge in MEANING_CHARGES:
        if any(len(key) >= 4 and key in folded for key in keys):
            return charge
    words = set(_meaning_words(name))
    for keys, charge in MEANING_CHARGES:
        if words & set(keys):
            return charge
    return random.Random(f"{seed}:{name}:charge").choice(["mullet", "roundel", "lozenge", "annulet", "crescent",
                                                         "estoile"])


def _realm_lookup(world_dir: str, lore=None, summary=None, seed=None) -> Dict[str, Dict[str, Any]]:
    found: Dict[str, Dict[str, Any]] = {}
    for row in realm_arms(world_dir, lore, summary, seed):
        found[str(row["id"])] = row
        found[str(row["name"]).casefold()] = row
    return found


def _seed(world_dir: str, seed: Optional[int]) -> int:
    if seed is not None:
        return int(seed)
    return int((_read(os.path.join(world_dir, "world_config.json"), {}) or {}).get("seed") or 0)


def authored_arms(world_dir: str) -> Dict[str, Dict[str, Any]]:
    """The author's own arms for houses and places (lore_overrides.json
    ``arms``): ``{"houses": {id: spec}, "places": {id: spec}}``. A saved
    design that no longer draws is left out, and the world's is drawn."""
    saved = (_read(os.path.join(world_dir, "lore_overrides.json"), {}) or {}).get("arms") or {}
    out: Dict[str, Dict[str, Any]] = {"houses": {}, "places": {}}
    for group in out:
        for key, spec in (saved.get(group) or {}).items() if isinstance(saved, Mapping) else ():
            try:
                out[group][str(key)] = clean_spec(spec)
            except (ValueError, TypeError, KeyError, AttributeError):
                continue
    return out


def authored_arms_images(world_dir: str) -> Dict[str, Dict[str, Any]]:
    """The author's imported pictures for houses and places
    (lore_overrides.json ``arms_images``), as saved records."""
    saved = (_read(os.path.join(world_dir, "lore_overrides.json"), {}) or {}).get("arms_images") or {}
    out: Dict[str, Dict[str, Any]] = {"houses": {}, "places": {}}
    for group in out:
        for key, value in (saved.get(group) or {}).items() if isinstance(saved, Mapping) else ():
            try:
                meta = arms_images.clean_meta(value, "arms")
            except (ValueError, TypeError, KeyError, AttributeError):
                continue
            if arms_images.available(world_dir, "arms", meta):
                out[group][str(key)] = meta
    return out


def _bear_authored(row: Dict[str, Any], authored: Mapping[str, Any],
                   images: Optional[Mapping[str, Any]] = None) -> None:
    """The author's arms on a row, the world's kept beside them."""
    spec = authored.get(row["id"])
    image = (images or {}).get(row["id"])
    row["generated"] = row["spec"]
    row["image"] = image
    row["authored"] = image is not None or spec is not None
    if spec is not None:
        row["spec"] = spec


def _house_spec(seed: int, house: str, realm: Optional[Mapping[str, Any]]) -> Dict[str, Any]:
    rng = random.Random(f"{int(seed)}:house:{house}")
    principal = realm["spec"]["field"]["tinctures"][0] if realm else rng.choice(list(TINCTURES))
    shape = realm["spec"]["shape"] if realm else "heater"
    other = rng.choice(contrasting(principal))
    kind = rng.choice(["fess", "chevron", "bend", "pale", "chief", "cross", "saltire", "pile"])
    under = other if kind in ("chief", "pile", "cross", "saltire") else principal
    count = "one" if kind in ("cross", "saltire", "pile") else "three"
    spec = {"shape": shape, "field": {"division": "plain", "tinctures": [principal]},
            "ordinary": {"kind": kind, "line": "plain", "tincture": other},
            "charge": {"kind": charge_for_name(house, seed), "arrangement": count,
                       "tincture": rng.choice(contrasting(under))}}
    return clean_spec(spec)


def _difference(spec: Mapping[str, Any]) -> Dict[str, Any]:
    """A cadet's arms: the parent's within a bordure, or with its ordinary
    drawn wavy, or its charges' number changed, whichever the arms allow."""
    out = json.loads(json.dumps(spec))
    principal = out["field"]["tinctures"][0]
    ordinary = out.get("ordinary")
    if out["field"]["division"] == "plain" and not ordinary:
        out["ordinary"] = {"kind": "bordure", "line": "plain", "tincture": contrasting(principal)[0]}
        if out.get("charge") and is_metal(out["charge"]["tincture"]) == is_metal(principal):
            out["charge"]["tincture"] = contrasting(principal)[0]
    elif ordinary and ordinary["kind"] in ("fess", "pale", "bend", "chief", "chevron") and ordinary["line"] == "plain":
        ordinary["line"] = "wavy"
    elif out.get("charge") and out["charge"]["tincture"] != "counterchanged":
        out["charge"]["arrangement"] = "one" if out["charge"]["arrangement"] != "one" else "three"
    return clean_spec(out)


def house_arms(world_dir: str, lore=None, summary=None, seed: Optional[int] = None) -> List[Dict[str, Any]]:
    """Arms for every house named on the character pages."""
    from .family import graph
    from .manuscript.characters import list_characters
    from .names import installed_tongues
    from .tongues import specs_from_world_dir
    seed = _seed(world_dir, seed)
    characters = list_characters(world_dir)
    fields = {row["id"]: row.get("fields") or {} for row in characters}
    people = graph(characters)["people"]
    houses: Dict[str, Dict[str, Any]] = {}
    for key, person in people.items():
        house = str(person.get("house") or "").strip()
        if not house:
            continue
        entry = houses.setdefault(house, {"members": [], "realm": ""})
        entry["members"].append(person["name"])
        entry["realm"] = entry["realm"] or str(fields.get(key, {}).get("realm") or "").strip()
    if not houses:
        return []
    realms = _realm_lookup(world_dir, lore, summary, seed)
    rows = []
    with installed_tongues(specs_from_world_dir(world_dir)):
        for house in sorted(houses, key=str.casefold):
            realm = realms.get(houses[house]["realm"].casefold()) if houses[house]["realm"] else None
            rows.append({"id": _slug(house), "kind": "house", "name": house,
                         "realm": realm["name"] if realm else "",
                         "members": sorted(houses[house]["members"], key=str.casefold),
                         "spec": _house_spec(seed, house, realm)})
    authored = authored_arms(world_dir)["houses"]
    images = authored_arms_images(world_dir)["houses"]
    by_name = {row["name"].casefold(): row for row in rows}
    # A cadet bears its parent's arms differenced, the author's where the
    # author drew the parent's: parents (the shorter names) come first.
    for row in sorted(rows, key=lambda item: len(item["name"])):
        own = row["name"].casefold()
        parent = max((other for name, other in by_name.items() if name != own and len(name) >= 3
                      and f" {name} " in f" {own} "), key=lambda other: len(other["name"]), default=None)
        if parent:
            row["cadet_of"] = parent["name"]
            row["spec"] = _difference(parent["spec"])
        _bear_authored(row, authored, images)
        row["blazon"] = "" if row["image"] else blazon(row["spec"])
        row["blazons"] = {} if row["image"] else blazons(row["spec"])
    return rows


def _place_charge(place: Mapping[str, Any], seat: bool, seed: int) -> str:
    """The charge a place's own character suggests, first match wins."""
    if seat:
        return "crown"
    if place.get("port"):
        return "anchor"
    biome = str(place.get("biome") or "").lower()
    if float(place.get("elevation_m") or 0) > 1200:
        return "trimount"
    if "forest" in biome or "woodland" in biome or "taiga" in biome:
        return "tree"
    if "desert" in biome:
        return "sun"
    if "agrarian" in str(place.get("kind") or ""):
        return "garb"
    return charge_for_name(str(place.get("name") or ""), seed)


def place_arms(world_dir: str, lore=None, summary=None, seed: Optional[int] = None,
               towns: bool = False) -> List[Dict[str, Any]]:
    """Arms for every realm seat and regional centre (``towns``: every town
    too) and every province, each with its realm's colour in chief."""
    from .provinces import capitals
    from .settlement_context import settlement_records
    seed = _seed(world_dir, seed)
    if lore is None:
        lore = _read(os.path.join(world_dir, "world_lore.json"), {}) or {}
    saved_summary, rows = settlement_records(world_dir)
    summary = summary if summary is not None else saved_summary
    realms = _realm_lookup(world_dir, lore, summary, seed)
    try:
        seats = capitals(lore, summary)
    except (KeyError, TypeError, ValueError):
        seats = {}
    member_realm = {str(member.get("id")): str(realm_id)
                    for realm_id, members in (lore.get("realm_settlements") or {}).items()
                    for member in members or [] if isinstance(member, Mapping)}
    out: List[Dict[str, Any]] = []

    def bear(kind: str, place_id: str, name: str, realm: Mapping[str, Any], charge: str, division: str) -> None:
        rng = random.Random(f"{int(seed)}:place:{place_id}")
        principal = realm["spec"]["field"]["tinctures"][0]
        spec = clean_spec({"shape": realm["spec"]["shape"],
                           "field": {"division": division,
                                     "tinctures": [principal, rng.choice(contrasting(principal))]},
                           "charge": {"kind": charge, "arrangement": "one", "tincture": "counterchanged"}})
        out.append({"id": place_id, "kind": kind, "name": name, "realm": realm["name"], "spec": spec,
                    "blazon": blazon(spec)})

    for place in rows:
        place_id = str(place.get("id") or "")
        seat = place_id in seats
        if not place_id or (not towns and not seat and place.get("tier") not in ("Capital", "Regional centre")):
            continue
        realm = realms.get(str(seats.get(place_id) or member_realm.get(place_id) or ""))
        if realm:
            bear("town", place_id, str(place.get("name") or place_id), realm,
                 _place_charge(place, seat, seed), "per fess")
    places = {str(row.get("id")): row for row in rows}
    for province in lore.get("provinces") or []:
        if not isinstance(province, Mapping) or not province.get("id"):
            continue
        realm = realms.get(str(province.get("realm_id") or ""))
        seat = places.get(str(province.get("seat_id") or ""))
        if realm:
            charge = _place_charge(seat, False, seed) if seat else charge_for_name(str(province.get("name")), seed)
            bear("province", str(province["id"]), str(province.get("name") or province["id"]), realm,
                 charge, "per pale")
    authored = authored_arms(world_dir)["places"]
    images = authored_arms_images(world_dir)["places"]
    for row in out:
        _bear_authored(row, authored, images)
        row["blazon"] = "" if row["image"] else blazon(row["spec"])
        row["blazons"] = {} if row["image"] else blazons(row["spec"])
    return out


def more_arms(world_dir: str, write_files: bool = True) -> Dict[str, Any]:
    """Every house's and place's arms; with ``write_files``, drawn into
    ``arms/houses/`` and ``arms/places/`` as SVG and PNG beside the realms'."""
    from .names import installed_tongues
    from .tongues import specs_from_world_dir
    lore = _read(os.path.join(world_dir, "world_lore.json"), {}) or {}
    summary = _read(os.path.join(world_dir, "world_summary.json"), {}) or {}
    houses = house_arms(world_dir, lore, summary)
    with installed_tongues(specs_from_world_dir(world_dir)):
        places = place_arms(world_dir, lore, summary)
    for folder, rows in ((HOUSES_FOLDER, houses), (PLACES_FOLDER, places)):
        for row in rows:
            row["path"] = f"{FOLDER}/{folder}/{row['id']}.svg"
            if row.get("kind") != "province":
                row["png"] = f"{FOLDER}/{folder}/{row['id']}.png"
        if write_files:
            _write_more(world_dir, folder, rows)
    return {"schema_version": SCHEMA_VERSION, "houses": houses, "places": places}


def _arms_text(world_dir: str, row: Mapping[str, Any], title: str) -> Tuple[str, Optional[bytes]]:
    """A row's drawing as SVG text, and its imported picture when it has one."""
    if row.get("image"):
        art = arms_images.artwork(world_dir, "arms", row["image"], title=title)
        if art is not None:
            return art[0].decode("utf-8"), art[1]
    return svg(row["spec"], title=title), None


def drawn_arms(world_dir: str, folder: str, row: Mapping[str, Any]) -> Dict[str, Optional[str]]:
    """Where one house's or place's arms are drawn in ``arms/<folder>/``, as
    they are now: ``svg`` and ``png`` paths, each None until the arms are
    drawn there (:func:`more_arms`) or while the drawing is of older arms.
    Reads only."""
    title = f"Arms of {row['name']}" if row.get("image") else f"Arms of {row['name']}: {row['blazon']}"
    text, _ = _arms_text(world_dir, row, title)
    relative = f"{FOLDER}/{folder}/{row['id']}"
    current = _read_text(os.path.join(world_dir, f"{relative}.svg")) == text
    return {"svg": f"{relative}.svg" if current else None,
            "png": f"{relative}.png" if current and os.path.isfile(os.path.join(world_dir, f"{relative}.png"))
            else None}


def _write_more(world_dir: str, folder: str, rows: List[Dict[str, Any]]) -> None:
    from .heraldry_png import png
    target_dir = os.path.join(world_dir, FOLDER, folder)
    os.makedirs(target_dir, exist_ok=True)
    keep = set()
    with _write_lock(world_dir):
        for row in rows:
            name, picture = f"{row['id']}.svg", f"{row['id']}.png"
            keep.update((name, picture))
            title = f"Arms of {row['name']}" if row.get("image") else f"Arms of {row['name']}: {row['blazon']}"
            text, imported = _arms_text(world_dir, row, title)
            target = os.path.join(target_dir, name)
            changed = _read_text(target) != text
            # A province's picture is drawn when it is asked for (there may
            # be hundreds); a house's and a town's always. An imported
            # picture is already a picture and is published for any kind.
            if row.get("kind") == "province" and imported is None:
                keep.discard(picture)
            elif changed or not os.path.isfile(os.path.join(target_dir, picture)):
                _publish_drawing(os.path.join(target_dir, picture),
                                 imported if imported is not None else png(row["spec"], PNG_WIDTH))
            if changed:
                _publish_drawing(target, text.encode("utf-8"))
        for stale in os.listdir(target_dir):
            if stale.endswith((".svg", ".png")) and stale not in keep:
                try:
                    os.remove(os.path.join(target_dir, stale))
                except FileNotFoundError:
                    pass

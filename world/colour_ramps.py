"""An author's own colour ramps, kept with the world (``colour_ramps.json``).

The Colour ramp studio (web/colour-ramp-studio.js) edits them stop by stop
and saves the whole list here; it also writes them out as a JSON preset file
and reads one back, so a ramp made for one world can be shared to another.

A ramp is one of five kinds, each with its stops in its own units:

* ``height``: colours by height above the sea and depth below it, in metres,
  as Render Studio's colours by height (``map_appearance.clean_custom_ramp``
  holds the rules; a height ramp is exactly that value, so a composition can
  take one as its own); its sea half also paints the sea-depth map;
* ``temperature``: degrees Celsius, for the temperature maps;
* ``precipitation``: millimetres a year, for the maps measured in mm;
* ``relative``: 0 to 100 per cent of whatever range a map shows, for any
  scalar map;
* ``realms``: a list of colours handed to the realms in order, for a
  political palette to keep and share (it carries no positions).

The ramps a scalar map can be painted with join its Colour gradient choices
(``map_palettes.options``) as ``ramp:<id>``, painted on the server
(``map_palettes.colormap``), so a picture, a tile and an export are the
same colours. Nothing here touches the simulation or a saved field.
"""
from __future__ import annotations

import json
import math
import os
import re
from typing import Any

SAVED_FILE = "colour_ramps.json"
SCHEMA_VERSION = 1
#: The preset file's own marker, so a stray JSON file is refused plainly.
PRESET_FORMAT = "cartovox-colour-ramps"
MAX_RAMPS = 48
MAX_STOPS = 16
MAX_REALM_COLOURS = 32
KINDS = ("height", "temperature", "precipitation", "relative", "realms")
#: Each value kind's units and the range its stops may lie in.
LIMITS = {
    "temperature": ("°C", -90.0, 70.0),
    "precipitation": ("mm", 0.0, 15000.0),
    "relative": ("%", 0.0, 100.0),
}
_COLOUR = re.compile(r"#[0-9a-fA-F]{6}")
_ID = re.compile(r"[a-z0-9][a-z0-9-]{0,39}")


def _name(value: Any) -> str:
    name = " ".join(str(value or "").split())[:60]
    if not name:
        raise ValueError("a colour ramp needs a name")
    return name


def _colour(value: Any) -> str:
    if not isinstance(value, str) or not _COLOUR.fullmatch(value):
        raise ValueError("each colour is six hexadecimal digits, like #3a7bd5")
    return value.lower()


def _stops(value: Any, low: float, high: float) -> list[list]:
    if not isinstance(value, list) or not 2 <= len(value) <= MAX_STOPS:
        raise ValueError(f"a ramp needs 2 to {MAX_STOPS} stops")
    clean: list[list] = []
    for stop in value:
        if (not isinstance(stop, (list, tuple)) or len(stop) != 2 or isinstance(stop[0], bool)
                or not isinstance(stop[0], (int, float)) or not math.isfinite(stop[0])):
            raise ValueError("each stop is a value and a six-digit colour")
        at = float(stop[0])
        if not low <= at <= high:
            raise ValueError(f"stops lie between {low:g} and {high:g}")
        if clean and at <= clean[-1][0]:
            raise ValueError("stops must rise, each above the one before")
        clean.append([at, _colour(stop[1])])
    return clean


def slug(name: str, taken=()) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:32] or "ramp"
    candidate, number = base, 2
    while candidate in taken:
        candidate = f"{base}-{number}"
        number += 1
    return candidate


def clean_ramp(value: Any, taken=()) -> dict:
    """One ramp as it is kept, or ValueError saying what is wrong with it."""
    if not isinstance(value, dict):
        raise ValueError("a colour ramp is an object with a name, a kind and its stops")
    kind = value.get("kind")
    if kind not in KINDS:
        raise ValueError("a ramp's kind is one of " + ", ".join(KINDS))
    name = _name(value.get("name"))
    ramp_id = str(value.get("id") or "")
    if not _ID.fullmatch(ramp_id) or ramp_id in taken:
        ramp_id = slug(name, taken)
    row: dict = {"id": ramp_id, "name": name, "kind": kind}
    if kind == "height":
        from .map_appearance import clean_custom_ramp
        stops = value.get("stops")
        row["stops"] = clean_custom_ramp(stops if isinstance(stops, dict) else None) if stops else None
        if row["stops"] is None:
            raise ValueError("a height ramp needs a land ramp and a sea ramp")
    elif kind == "realms":
        colours = value.get("colours")
        if not isinstance(colours, list) or not 2 <= len(colours) <= MAX_REALM_COLOURS:
            raise ValueError(f"a realm palette needs 2 to {MAX_REALM_COLOURS} colours")
        row["colours"] = [_colour(colour) for colour in colours]
    else:
        _unit, low, high = LIMITS[kind]
        row["stops"] = _stops(value.get("stops"), low, high)
    return row


def clean_ramps(rows: Any) -> list[dict]:
    if not isinstance(rows, list):
        raise ValueError("colour ramps are a list")
    if len(rows) > MAX_RAMPS:
        raise ValueError(f"a world keeps at most {MAX_RAMPS} colour ramps")
    clean: list[dict] = []
    for row in rows:
        clean.append(clean_ramp(row, taken={kept["id"] for kept in clean}))
    return clean


def path(world_dir: str) -> str:
    return os.path.join(world_dir, SAVED_FILE)


def load(world_dir: str | None) -> list[dict]:
    """The world's ramps; none when it has none. A damaged file reads as
    none rather than breaking every map that lists them."""
    if not world_dir:
        return []
    try:
        with open(path(world_dir), encoding="utf-8") as handle:
            body = json.load(handle)
        return clean_ramps(body.get("ramps") if isinstance(body, dict) else None)
    except (OSError, ValueError, TypeError):
        return []


def read(world_dir: str) -> dict:
    return {"schema_version": SCHEMA_VERSION, "ramps": load(world_dir),
            "kinds": list(KINDS), "limits": {kind: list(limit) for kind, limit in LIMITS.items()},
            "max_ramps": MAX_RAMPS, "max_stops": MAX_STOPS}


def save(world_dir: str, rows: Any) -> dict:
    from .manifest import atomic_write_json
    ramps = clean_ramps(rows)
    if ramps:
        atomic_write_json(path(world_dir), {"schema_version": SCHEMA_VERSION, "ramps": ramps})
    elif os.path.exists(path(world_dir)):
        os.remove(path(world_dir))
    return read(world_dir)


def preset(ramps: list[dict]) -> dict:
    """The file a set of ramps is shared as."""
    return {"format": PRESET_FORMAT, "schema_version": SCHEMA_VERSION, "ramps": clean_ramps(ramps)}


def from_preset(body: Any) -> list[dict]:
    """The ramps a shared file holds, checked."""
    if not isinstance(body, dict) or body.get("format") != PRESET_FORMAT:
        raise ValueError("this file is not a CartoVox colour ramp preset")
    return clean_ramps(body.get("ramps"))


def find(world_dir: str | None, ramp_id: str) -> dict | None:
    return next((row for row in load(world_dir) if row["id"] == ramp_id), None)


def clean_realm_palette_id(value: Any) -> str:
    """Validate a realm-palette selector: ``""`` (inherit/default), ``"default"``
    (built-in palette), or a saved ramp id."""
    if value in (None, ""):
        return ""
    text = str(value).strip()
    if text == "default":
        return "default"
    if not _ID.fullmatch(text):
        raise ValueError("Unknown realm palette")
    return text


def realm_palettes(world_dir: str | None) -> list[dict]:
    """Saved realm palettes for this world, in shelf order."""
    return [{"id": row["id"], "name": row["name"], "colours": list(row["colours"])}
            for row in load(world_dir) if row["kind"] == "realms"]


def realm_palette_colours(world_dir: str | None,
                          palette_id: str | None = None) -> list[tuple[int, int, int]] | None:
    """RGB tuples for the selected realm palette, or None for the built-in palette.

    When ``palette_id`` is None, reads the world's active ``realm_palette``
    from ``presentation.json`` (so choosing one for the world flows to
    every map unless overridden). Passing ``"default"`` or ``""`` explicitly
    returns None.
    """
    if not world_dir:
        return None
    if palette_id is None:
        from .presentation import load_presentation
        palette_id = str(load_presentation(world_dir).get("realm_palette") or "")
    else:
        palette_id = str(palette_id or "").strip()
    if not palette_id or palette_id == "default":
        return None
    ramp = find(world_dir, palette_id)
    if not ramp or ramp.get("kind") != "realms":
        return None
    from .styles import parse_colour
    colours = [rgb for colour in ramp.get("colours") or ()
               if (rgb := parse_colour(colour)) is not None]
    return colours or None


#: The map unit each value kind is measured in (``unit_kind``): a height
#: ramp's sea half paints the sea-depth maps.
MEASURES = {"temperature": "temperature", "precipitation": "precipitation", "height": "depth"}


def unit_kind(unit: str) -> str | None:
    """Which value kind a map's unit is measured in, if any."""
    text = str(unit or "").strip().lower()
    if text in ("°c", "°c", "c"):
        return "temperature"
    if text.startswith("mm"):
        return "precipitation"
    if text == "m below sea level":
        return "depth"
    return None


def fits(ramp: dict, units) -> bool:
    """Whether a scalar map whose ranges are in ``units`` can be painted
    with ``ramp``: a relative ramp fits any; a temperature or rain ramp the
    maps measured in its units; a height ramp the sea-depth maps."""
    if ramp["kind"] == "relative":
        return True
    if ramp["kind"] in MEASURES:
        return any(unit_kind(unit) == MEASURES[ramp["kind"]] for unit in units)
    return False


def value_stops(ramp: dict) -> list[list]:
    """The ramp's stops as (value, colour) rising in the map's units: a
    height ramp's sea half turned into depths below the sea."""
    if ramp["kind"] == "height":
        return [[-float(value), colour] for value, colour in reversed(ramp["stops"]["sea"])]
    return ramp["stops"]


def positions(ramp: dict, minimum: float | None, maximum: float | None,
              unit: str = "") -> list[tuple[float, str]]:
    """The ramp's stops as (0..1 along the map's range, colour). A value
    ramp lays its stops at their values within the map's range when the
    map is in its units, held at the range's ends past them; otherwise, and
    for a relative ramp, it spans the range from its first stop to its
    last."""
    stops = value_stops(ramp)
    anchored = (ramp["kind"] in MEASURES and unit_kind(unit) == MEASURES[ramp["kind"]]
                and minimum is not None and maximum is not None and float(maximum) > float(minimum))
    if anchored:
        low, high = float(minimum), float(maximum)
    else:
        low, high = float(stops[0][0]), float(stops[-1][0])
    span = (high - low) or 1.0
    placed = [(min(1.0, max(0.0, (value - low) / span)), colour) for value, colour in stops]
    # The colours either side of the range carry to its ends, as a style's
    # ramp holds its end colour.
    if placed[0][0] > 0.0:
        placed.insert(0, (0.0, placed[0][1]))
    if placed[-1][0] < 1.0:
        placed.append((1.0, placed[-1][1]))
    # Stops clipped onto one end: the innermost of them is the end's colour.
    out: list[tuple[float, str]] = []
    for at, colour in placed:
        if out and at <= out[-1][0]:
            if at == 0.0:
                out[-1] = (0.0, colour)
                continue
            at = min(1.0, out[-1][0] + 1e-6)
            if at <= out[-1][0]:
                continue
        out.append((at, colour))
    return out


def gradient(ramp: dict, minimum=None, maximum=None, unit: str = "", count: int = 9) -> list[str]:
    """CSS hex colours sampled evenly along the map's range, for its key."""
    import numpy as np
    from PIL import ImageColor
    placed = positions(ramp, minimum, maximum, unit)
    at = [p for p, _ in placed]
    rgb = np.array([ImageColor.getrgb(colour) for _, colour in placed], dtype=float)
    out = []
    for position in np.linspace(0.0, 1.0, count):
        values = [float(np.interp(position, at, rgb[:, channel])) for channel in range(3)]
        out.append("#%02x%02x%02x" % tuple(int(round(value)) for value in values))
    return out


def colormap(ramp: dict, minimum=None, maximum=None, unit: str = ""):
    """A matplotlib colormap over 0..1 of the map's range."""
    from matplotlib.colors import LinearSegmentedColormap
    return LinearSegmentedColormap.from_list(f"ramp-{ramp['id']}", positions(ramp, minimum, maximum, unit))

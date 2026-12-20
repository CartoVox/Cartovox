"""How a world's maps are shown: projection and coordinated map colors.

The simulation grid is equirectangular and always will be: every cell is
kept, the seam wraps cleanly, and every scientific export reads it straight.
But a rectangle that stretches the poles across its full width is not how
anyone wants to *look* at a world. This module carries presentation
choices per world -- projection, map style, shallows, whether the rivers
are drawn and the grid's marked lines -- and the maths and warps that let the
data maps, the styles, the dynamic sheets and the illustrated world plate be
served in it, while the interactive viewer projects its overlays the same
way. Nothing here changes a saved field; a presentation is a lens.
"""
from __future__ import annotations

import io
import math
import os
import re
import tempfile
from typing import Any, Dict, Mapping, Optional, Tuple

import numpy as np
from PIL import Image, ImageDraw

from . import atlas_projections
from .glyph_fallback import draw_text as draw_fallback_text
from .glyph_fallback import text_length as fallback_text_length
from .manifest import atomic_write_json, read_json
from .projection import (PROJECTION_SPECS, SHEET_MERCATOR_MAX_LAT, SHEET_MERCATOR_Y,
                         inverse_mercator_latitude,
                         _ROBINSON_X, _ROBINSON_Y)
from .windows_safe import replace_file

PRESENTATION_FILE = "presentation.json"
#: Bump when the warp or caption handling changes, so kept copies are rebuilt.
PRESENTATION_CACHE_VERSION = 9
DEFAULT_PROJECTION = "equal-earth"

#: The projections a world's sheets can be shown in, in the order the studio
#: offers them. Each has a forward and an inverse here and in the browser.
PROJECTIONS: Dict[str, Dict[str, str]] = {
    "equirectangular": {
        "label": "Stretched grid (equirectangular)",
        "short": "Equirectangular",
        "note": "The simulation's own sheet: longitude across, latitude down. "
                "Land near the poles is stretched wide.",
    },
    "equal-earth": {
        "label": "Equal Earth (natural, areas true)",
        "short": "Equal Earth",
        "note": "Continents keep their relative size and a natural shape; "
                "the sheet is a gentle ellipse.",
    },
    "robinson": {
        "label": "Robinson (classic atlas look)",
        "short": "Robinson",
        "note": "The compromise most printed atlases use: nothing is true, "
                "nothing is badly wrong.",
    },
    "mollweide": {
        "label": "Mollweide (ellipse, areas true)",
        "short": "Mollweide",
        "note": "A full ellipse with true areas; shapes stretch toward the rim.",
    },
    **{
        key: {"label": name, "short": name, "note": distortion}
        for key, (name, _, _, distortion) in atlas_projections.ATLAS_PROJECTIONS.items()
    },
    "mercator": {
        "label": "Mercator (bearings true, poles cut at 76°)",
        "short": "Mercator",
        "note": "A compass bearing is a straight line and local shapes are "
                "true, so it is the sea chart's projection; land swells toward "
                f"the top and bottom and everything past {SHEET_MERCATOR_MAX_LAT:.0f}° "
                "of latitude is off the 3:2 sheet. Read areas from Equal Earth.",
    },
    "gott": {
        "label": "Gott double disk (two hemispheres)",
        "short": "Two hemispheres",
        "note": "The two faces of one flat disk: north on the left, south on the "
                "right, poles at the centres and the equator round the rim. "
                "Print, fold and cut for a globe you can hold.",
    },
    "cahill": {
        "label": "Cahill butterfly (octahedral, for sea charts)",
        "short": "Cahill butterfly",
        "note": "The globe on the eight faces of an octahedron, unfolded round "
                "the North Pole into four wings. Great circles, a ship's shortest "
                "courses, are straight within a face and the oceans stay whole.",
    },
    "waterman": {
        "label": "Waterman butterfly (cut corners, for sea charts)",
        "short": "Waterman butterfly",
        "note": "Cahill's octahedron with its corners cut, so the cuts fall at sea "
                "and the continents and oceans keep their shapes better still.",
    },
    "dymaxion": {"label": "Dymaxion (Fuller)", "short": "Dymaxion (Fuller)",
                 "note": "Twenty equal-area faces with editable seams."},
    "icosahedron": {
        "label": "Polyhedral (icosahedron, for hex maps)",
        "short": "Polyhedral",
        "note": "The role-playing games' hex-grid world map: twenty triangles, five "
                "round each pole and ten round the equator, every one true to area. "
                "Print it, cut round the outline and fold it into an icosahedron.",
    },
}
BUTTERFLY_IDS = ("cahill", "waterman")
#: Projections cut into flat faces: the butterflies and the icosahedron.
POLYHEDRAL_IDS = BUTTERFLY_IDS + ("icosahedron", "dymaxion")
PROJECTION_IDS = tuple(PROJECTIONS)

_EQUAL_EARTH = (1.340264, -0.081106, 0.000893, 0.003796)
_ROBINSON_LATITUDES = np.arange(0.0, 95.0, 5.0)


#: The flat sheets whose central meridian an author can move: a cylinder or
#: a pseudo-cylinder cut open at the meridian opposite its middle. The double
#: disk and the polyhedral sheets are cut elsewhere (the icosahedron has its
#: own turn), so they keep the prime meridian.
MERIDIAN_PROJECTIONS = ("equirectangular", "equal-earth", "robinson", "mollweide", "mercator",
                        *atlas_projections.ATLAS_PROJECTIONS)
#: A sheet drawn about another meridian carries it in its id, in hundredths
#: of a degree, as a turned icosahedron carries its turn: every address,
#: kept picture and overlay that names the projection names the meridian too.
_MERIDIAN_ID = re.compile(r"(" + "|".join(MERIDIAN_PROJECTIONS) + r")-meridian-([pm])(\d{5})\Z")


def wrap_longitude(value: Any) -> np.ndarray:
    """Longitudes folded into [-180, 180), as the browser folds them."""
    return ((np.asarray(value, dtype=np.float64) + 180.0) % 360.0 + 360.0) % 360.0 - 180.0


def normalise_meridian(value: Any) -> float:
    """A central meridian in degrees, folded into [-180, 180) and kept to a
    hundredth of a degree; 0 for anything that is not a finite number."""
    if isinstance(value, bool):
        return 0.0
    try:
        degrees = float(value)
    except (TypeError, ValueError):
        return 0.0
    if not math.isfinite(degrees):
        return 0.0
    hundredths = int(round(float(wrap_longitude(degrees)) * 100.0))
    if hundredths >= 18000:
        hundredths -= 36000
    return hundredths / 100.0


def meridian_id(projection: Any, meridian: Any) -> str:
    """The id of ``projection`` drawn about ``meridian``: the plain id at the
    prime meridian or on a sheet whose meridian does not move."""
    base = projection_base(projection)
    degrees = normalise_meridian(meridian)
    if base not in MERIDIAN_PROJECTIONS or not degrees:
        return base
    hundredths = int(round(degrees * 100.0))
    return f"{base}-meridian-{'m' if hundredths < 0 else 'p'}{abs(hundredths):05d}"


def split_meridian(projection: Any) -> Tuple[str, float]:
    """A projection id as its sheet and the meridian at the sheet's middle."""
    key = str(projection or "").strip().lower().replace("_", "-")
    match = _MERIDIAN_ID.match(key)
    if not match:
        return normalise_projection(projection), 0.0
    degrees = normalise_meridian(int(match.group(3)) * (-1 if match.group(2) == "m" else 1) / 100.0)
    return match.group(1), degrees


def normalise_projection(value: Any) -> str:
    key = str(value or DEFAULT_PROJECTION).strip().lower().replace("_", "-")
    from .icosahedral import is_turn_id
    if key.startswith("dymaxion-"):
        from .dymaxion import valid
        if valid(key):
            return key
    if is_turn_id(key):
        # A turned icosahedron: the id carries its turn (world/icosahedral.py).
        return key
    match = _MERIDIAN_ID.match(key)
    if match:
        base, degrees = split_meridian(key)
        return meridian_id(base, degrees)
    aliases = {"plate-carree": "equirectangular", "stretched": "equirectangular",
               "grid": "equirectangular", "equalearth": "equal-earth"}
    key = aliases.get(key, key)
    return key if key in PROJECTIONS else DEFAULT_PROJECTION


def projection_base(value: Any) -> str:
    """The projection a (possibly turned) projection id is: a turned
    icosahedron is the icosahedron."""
    projection = normalise_projection(value)
    if projection.startswith("dymaxion-"):
        return "dymaxion"
    if projection.startswith("icosahedron-turn-"):
        return "icosahedron"
    match = _MERIDIAN_ID.match(projection)
    return match.group(1) if match else projection


def projection_options() -> list:
    return [{"id": key, **spec} for key, spec in PROJECTIONS.items()]


def polyhedral_shape(projection: str):
    """The butterfly or the icosahedron, pole up or turned: forward,
    inverse and aspect."""
    if projection == "dymaxion" or projection.startswith("dymaxion-"):
        from .dymaxion import solid
        return solid(projection)
    if projection == "icosahedron":
        from .icosahedral import pole_up
        return pole_up()
    if str(projection).startswith("icosahedron-turn-"):
        from .icosahedral import turned
        return turned(projection)
    from .polyhedral import butterfly
    return butterfly(projection)


def sheet_aspect(projection: str) -> float:
    """Width over height of a whole-world sheet in this projection."""
    # A sheet's meridian moves its middle, not its shape.
    projection = split_meridian(projection)[0]
    if projection == "equirectangular":
        return 2.0
    if projection == "mercator":
        # The world sheet, not the Web Mercator export's square.
        return math.pi / SHEET_MERCATOR_Y
    if projection_base(projection) in POLYHEDRAL_IDS:
        return polyhedral_shape(projection).aspect
    return float(PROJECTION_SPECS[projection]["aspect"])


# ---------------------------------------------------------------------------
# The file
# ---------------------------------------------------------------------------

#: Maps a world may open on instead of its relief: the author's own imported
#: picture, when they chose to keep it as the map.
HOME_VIEWS = ("imported_map",)
#: How the polyhedral (icosahedron) World map is turned: a corner on each
#: pole (the Traveller sheet), or Fuller's turn, whose cut edges cross the
#: least of this world's land.
POLYHEDRAL_TURNS = ("pole", "fewest-cuts")
#: The world's own fewest-cuts turn, kept beside its fields and keyed on its
#: land: rebuildable, and found again whenever the land changes.
TURN_FILE = "icosahedron_turn.json"
TURN_SCHEMA = 1


def load_presentation(world_dir: str) -> Dict[str, Any]:
    data = read_json(os.path.join(world_dir, PRESENTATION_FILE), {}) or {}
    if not isinstance(data, Mapping):
        data = {}
    from .map_appearance import normalise_map_style, normalise_shallows
    out = {"projection": normalise_projection(data.get("projection")),
           "map_style": normalise_map_style(data.get("map_style")),
           "shallows": normalise_shallows(data.get("shallows")),
           "rivers": normalise_rivers(data.get("rivers"))}
    from .map_name_style import DEFAULT as DEFAULT_NAMES, read as read_names
    names = read_names(data)
    if names != DEFAULT_NAMES:
        out["map_names"] = names
    # Present only when chosen, so a world that never chose one writes the
    # file it always wrote.
    if data.get("home_view") in HOME_VIEWS:
        out["home_view"] = data["home_view"]
    if "dymaxion_net" in data:
        from .dymaxion import valid
        if valid(data["dymaxion_net"]):
            out["dymaxion_net"] = data["dymaxion_net"]
    if data.get("polyhedral_turn") in POLYHEDRAL_TURNS[1:]:
        out["polyhedral_turn"] = data["polyhedral_turn"]
    meridian = normalise_meridian(data.get("central_meridian"))
    if meridian:
        out["central_meridian"] = meridian
    graticule = normalise_graticule(data.get("graticule"))
    if graticule:
        out["graticule"] = graticule
    from .colour_ramps import clean_realm_palette_id
    try:
        realm_palette = clean_realm_palette_id(data.get("realm_palette"))
    except ValueError:
        realm_palette = ""
    if realm_palette and realm_palette != "default":
        out["realm_palette"] = realm_palette
    from .planet_palette import EARTH, normalise as normalise_planet_palette
    palette = normalise_planet_palette(data.get("planet_palette"))
    if palette != EARTH:
        out["planet_palette"] = palette
    return out


def normalise_rivers(value: Any) -> bool:
    """Whether the maps draw the world's rivers. On unless switched off.

    Only the drawing changes: the rivers stay in the saved world, in every
    reading, route and export of data, and a rebuild never hears of it.
    """
    if isinstance(value, str):
        return value.strip().lower() not in ("off", "0", "false", "no", "hidden")
    return value is not False and value != 0


# ---------------------------------------------------------------------------
# The grid's marked lines
#
# The World map's grid can mark the world's own parallels (the equator, and
# the tropics and polar circles its axial tilt puts where they are) and the
# author's own lines of latitude or longitude, each with a name and a colour.
# They are a way of reading the map, like the projection: kept with the world
# so they come back when it is reopened, restored from a backup or upgraded,
# and never read by a rebuild.
# ---------------------------------------------------------------------------

#: The colours an author's own line can be drawn in.
GRATICULE_COLOURS = ("red", "gold", "blue", "green", "violet", "white")
MAX_GRATICULE_LINES = 40
_LINE_ID = re.compile(r"[a-z0-9-]{1,40}\Z")

#: The inks the exports draw marked lines in: the world's parallels, then the
#: author's palette. The browser's are the same (web/map-extras.js).
MARKED_LINE_INKS = {
    "equator": "#f2c86d", "tropic": "#ffa25c", "polar": "#8fd3ff",
    "red": "#ff6b6b", "gold": "#f2c86d", "blue": "#6cc4ff", "green": "#74e3a6",
    "violet": "#c9a7ff", "white": "#f4ecd8",
}


def _graticule_line(row: Any) -> Dict[str, Any]:
    """One of the author's lines, checked: a ValueError says what is wrong."""
    if not isinstance(row, Mapping):
        raise ValueError("A grid line is a mapping")
    axis = row.get("axis")
    if axis not in ("lat", "lon"):
        raise ValueError("A grid line is a latitude (lat) or a longitude (lon)")
    value = row.get("value")
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError("A grid line needs a number of degrees")
    if abs(value) > (89.99 if axis == "lat" else 180.0):
        raise ValueError("Latitudes run from -90 to 90 and longitudes from -180 to 180")
    line_id = row.get("id")
    if not isinstance(line_id, str) or not _LINE_ID.match(line_id):
        raise ValueError("A grid line needs an identity")
    name = row.get("name", "")
    if not isinstance(name, str) or len(name) > 60 or any(ord(c) < 32 for c in name):
        raise ValueError("A grid line's name is up to 60 printable characters")
    colour = row.get("colour", GRATICULE_COLOURS[0])
    if colour not in GRATICULE_COLOURS:
        raise ValueError("Unknown grid line colour")
    shown = row.get("shown", True)
    if not isinstance(shown, bool):
        raise ValueError("A grid line is shown or hidden")
    return {"id": line_id, "axis": axis, "value": round(float(value), 2),
            "name": name.strip(), "colour": colour, "shown": shown}


def clean_graticule(value: Any) -> Optional[Dict[str, Any]]:
    """The grid's marked lines as an author sent them, checked whole.

    None when there is nothing to keep (no parallels, no lines), so a world
    that never marked one writes the file it always wrote.
    """
    if value is None:
        return None
    if not isinstance(value, Mapping):
        raise ValueError("The grid's lines are a mapping")
    parallels = value.get("parallels", False)
    if not isinstance(parallels, bool):
        raise ValueError("Tropics and polar circles are shown or hidden")
    rows = value.get("lines", [])
    if not isinstance(rows, list) or len(rows) > MAX_GRATICULE_LINES:
        raise ValueError(f"A world keeps up to {MAX_GRATICULE_LINES} grid lines")
    lines = [_graticule_line(row) for row in rows]
    if len({line["id"] for line in lines}) != len(lines):
        raise ValueError("Two grid lines share an identity")
    if not parallels and not lines:
        return None
    return {"parallels": parallels, "lines": lines}


def normalise_graticule(value: Any) -> Optional[Dict[str, Any]]:
    """The saved grid lines, keeping every line that still reads."""
    if not isinstance(value, Mapping):
        return None
    rows = value.get("lines") if isinstance(value.get("lines"), list) else []
    lines, seen = [], set()
    for row in rows[:MAX_GRATICULE_LINES]:
        try:
            line = _graticule_line(row)
        except ValueError:
            continue
        if line["id"] not in seen:
            seen.add(line["id"])
            lines.append(line)
    parallels = value.get("parallels") is True
    return {"parallels": parallels, "lines": lines} if parallels or lines else None


def special_parallels(tilt_deg: float) -> list:
    """The parallels a world's tilt draws: the equator, the tropics at the
    tilt its seasons see and the polar circles at 90 degrees less.

    The tropics bound where the noon sun stands overhead once a year; the
    polar circles bound the midnight sun and the polar night. A planet
    turned over has the seasons of its folded tilt (orbit.effective_obliquity),
    and one with no tilt has neither: only its equator.
    """
    from .orbit import effective_obliquity
    tilt = effective_obliquity(max(0.0, float(tilt_deg)))
    rows = [{"kind": "equator", "lat": 0.0}]
    if tilt < 0.05:
        return rows
    tropic, polar = round(tilt, 2), round(90.0 - tilt, 2)
    if tropic < 89.95:
        rows += [{"kind": "tropic", "lat": tropic}, {"kind": "tropic", "lat": -tropic}]
    if polar >= 0.05:
        rows += [{"kind": "polar", "lat": polar}, {"kind": "polar", "lat": -polar}]
    return rows


def world_parallels(world_dir: str) -> Dict[str, Any]:
    """This world's tilt as its seasons see it, and the parallels it draws."""
    from .region_travel import world_sky
    tilt = world_sky(world_dir)[0]
    return {"tilt_deg": round(float(tilt), 2), "rows": special_parallels(tilt)}


def marked_lines(world_dir: str) -> list:
    """The lines an export draws with its graticule: the world's own
    parallels when they are switched on, then the author's shown lines,
    each as ``{"axis", "value", "name", "ink"}``."""
    graticule = load_presentation(world_dir).get("graticule") or {}
    rows = []
    if graticule.get("parallels"):
        names = {"equator": "Equator", "tropic": "Tropic", "polar": "Polar circle"}
        for row in world_parallels(world_dir)["rows"]:
            lat = row["lat"]
            name = names[row["kind"]]
            if row["kind"] != "equator":
                name = f"{name} {abs(lat):.1f}° {'N' if lat > 0 else 'S'}"
            rows.append({"axis": "lat", "value": lat, "name": name,
                         "ink": MARKED_LINE_INKS[row["kind"]]})
    for line in graticule.get("lines") or ():
        if line["shown"]:
            rows.append({"axis": line["axis"], "value": line["value"], "name": line["name"],
                         "ink": MARKED_LINE_INKS[line["colour"]]})
    return rows


def look(world_dir: str) -> Tuple[str, str, bool]:
    """The saved look a map is painted in: its style, its shallows and
    whether its rivers are drawn."""
    current = load_presentation(world_dir)
    return current["map_style"], current["shallows"], current["rivers"]


#: The last part of a look token whose rivers are not drawn. A look with its
#: rivers keeps the three-part token it always had, so its addresses -- and
#: every picture already kept under them -- stay what they were.
NO_RIVERS = "norivers"


def picture_look(world_dir: str) -> tuple:
    current = load_presentation(world_dir)
    base = (current["map_style"], current["shallows"], current["rivers"])
    return (*base, current["planet_palette"]) if "planet_palette" in current else base


def look_token(map_style: str, shallows: str, rivers: bool = True,
               planet_palette: str | None = None) -> str:
    from .map_appearance import APPEARANCE_VERSION
    token = f"{APPEARANCE_VERSION}-{map_style}-{shallows}"
    if not rivers:
        token = f"{token}-{NO_RIVERS}"
    return f"{token}-{planet_palette}" if planet_palette else token


def appearance_revision(world_dir: str) -> str:
    """The look, as it goes in a picture's address.

    It names the look itself, not the moment it was saved: a return to a
    look is a return to the same addresses, so pictures already drawn in it
    are shown again instead of drawn again. (It used to be the save time of
    ``presentation.json``, so even a change of projection made every map new
    to the browser and to the server's cache.)
    """
    return look_token(*picture_look(world_dir))


def parse_look_token(token: Optional[str]) -> tuple | None:
    """The look an address names, or None when it names none this build knows."""
    from .map_appearance import APPEARANCE_VERSION, MAP_STYLES, SHALLOWS
    from .planet_palette import COLOURS
    parts = str(token or "").split("-")
    palette = parts.pop() if len(parts) > 3 and parts[-1] in COLOURS else None
    rivers = True
    if len(parts) == 4 and parts[3] == NO_RIVERS:
        parts, rivers = parts[:3], False
    if len(parts) != 3 or parts[0] != str(APPEARANCE_VERSION):
        return None
    style, shallows = parts[1], parts[2]
    if style not in MAP_STYLES or shallows not in SHALLOWS:
        return None
    base = (style, shallows, rivers)
    return (*base, palette) if palette else base


def save_presentation(world_dir: str, updates: Mapping[str, Any]) -> Dict[str, Any]:
    current = load_presentation(world_dir)
    if "projection" in updates:
        current["projection"] = normalise_projection(updates.get("projection"))
    if "map_names" in updates:
        from .map_name_style import DEFAULT as DEFAULT_NAMES, clean as clean_names
        names = clean_names(updates["map_names"])
        current.pop("map_names", None)
        if names != DEFAULT_NAMES:
            current["map_names"] = names
    if "map_style" in updates:
        from .map_appearance import normalise_map_style
        current["map_style"] = normalise_map_style(updates["map_style"])
    if "shallows" in updates:
        from .map_appearance import normalise_shallows
        current["shallows"] = normalise_shallows(updates["shallows"])
    if "rivers" in updates:
        current["rivers"] = normalise_rivers(updates["rivers"])
    if "dymaxion_net" in updates:
        from .dymaxion import valid
        if not valid(updates["dymaxion_net"]):
            raise ValueError("Invalid Dymaxion net")
        current["dymaxion_net"] = updates["dymaxion_net"]
    if "polyhedral_turn" in updates:
        current.pop("polyhedral_turn", None)
        if updates["polyhedral_turn"] in POLYHEDRAL_TURNS[1:]:
            current["polyhedral_turn"] = updates["polyhedral_turn"]
    if "central_meridian" in updates:
        current.pop("central_meridian", None)
        meridian = normalise_meridian(updates["central_meridian"])
        if meridian:
            current["central_meridian"] = meridian
    if "graticule" in updates:
        current.pop("graticule", None)
        graticule = clean_graticule(updates["graticule"])
        if graticule:
            current["graticule"] = graticule
    if "home_view" in updates:
        current.pop("home_view", None)
        if updates["home_view"] in HOME_VIEWS:
            current["home_view"] = updates["home_view"]
    if "realm_palette" in updates:
        from .colour_ramps import clean_realm_palette_id
        current.pop("realm_palette", None)
        palette = clean_realm_palette_id(updates["realm_palette"])
        if palette and palette != "default":
            current["realm_palette"] = palette
    if "planet_palette" in updates:
        from .planet_palette import EARTH, normalise as normalise_planet_palette
        current.pop("planet_palette", None)
        palette = normalise_planet_palette(updates["planet_palette"])
        if palette != EARTH:
            current["planet_palette"] = palette
    os.makedirs(world_dir, exist_ok=True)
    atomic_write_json(os.path.join(world_dir, PRESENTATION_FILE),
                      {"schema_version": 2, **current})
    if "central_meridian" in updates or "projection" in updates:
        _drop_other_meridians(world_dir, meridian_id(current["projection"],
                                                     current.get("central_meridian") or 0.0))
    return current


def _drop_other_meridians(world_dir: str, keep: str) -> None:
    """Warped sheets kept for a meridian the World map no longer opens at:
    a cache of a view nobody shows, with as many values as the slider has."""
    import shutil
    folder = os.path.join(world_dir, "projections")
    try:
        names = os.listdir(folder)
    except OSError:
        return
    for name in names:
        if name != keep and _MERIDIAN_ID.match(name):
            shutil.rmtree(os.path.join(folder, name), ignore_errors=True)


def ocean_meridian(land: np.ndarray, *, band_deg: float = 1.0) -> Dict[str, Any]:
    """The central meridian whose seam, opposite it, crosses the least land.

    Every whole-degree seam is scored by the land under a band of columns
    either side of it, each cell counted by its area (the cosine of its
    latitude), so a seam through polar ice weighs what the ice covers on the
    globe rather than what it covers on the grid. Of the seams that tie, the
    one kept is the one that leaves the largest landmass whole and, after
    that, the one farthest from that landmass's middle, so the main
    continent sits nearest the centre of the sheet. Returns the meridian and
    the share of the seam band over land, before and after.
    """
    land = np.asarray(land, dtype=bool)
    if land.ndim != 2 or not land.size:
        return {"central_meridian": 0.0, "seam_land_share": 0.0, "prime_seam_land_share": 0.0}
    rows, columns = land.shape
    weight = np.cos(np.radians(90.0 - (np.arange(rows) + 0.5) * 180.0 / rows))
    column_land = (land * weight[:, None]).sum(axis=0)
    column_total = float(weight.sum())
    centres = -180.0 + (np.arange(columns) + 0.5) * 360.0 / columns
    half = max(float(band_deg), 180.0 / columns)
    seams = np.arange(-180.0, 180.0, 1.0)
    # The columns within the band of each seam, measured the short way round.
    distance = np.abs(wrap_longitude(centres[None, :] - seams[:, None]))
    in_band = distance <= half + 1e-9
    share = (in_band * column_land[None, :]).sum(axis=1) / np.maximum(
        in_band.sum(axis=1) * column_total, 1e-12)
    largest = _largest_landmass(land)
    crosses = np.zeros(len(seams), dtype=bool)
    away = np.zeros(len(seams))
    if largest is not None:
        held = largest.any(axis=0)
        crosses = (in_band & held[None, :]).any(axis=1)
        middle = _circular_mean(centres, (largest * weight[:, None]).sum(axis=0))
        away = np.abs(wrap_longitude(seams - middle))
    order = np.lexsort((-away, crosses, np.round(share, 9)))
    seam = float(seams[order[0]])
    prime = int(np.flatnonzero(seams == -180.0)[0])
    return {"central_meridian": normalise_meridian(seam + 180.0),
            "seam_land_share": round(float(share[order[0]]), 6),
            "prime_seam_land_share": round(float(share[prime]), 6)}


def _circular_mean(longitudes: np.ndarray, weights: np.ndarray) -> float:
    angle = np.radians(longitudes)
    return float(np.degrees(np.arctan2((np.sin(angle) * weights).sum(),
                                       (np.cos(angle) * weights).sum())))


def _largest_landmass(land: np.ndarray, cells: int = 360) -> Optional[np.ndarray]:
    """The largest piece of land, joined across the date line, as a mask on
    ``land``'s grid. Found on a grid of about a degree, which is the
    precision a seam is chosen at."""
    rows, columns = land.shape
    step = max(1, columns // cells)
    coarse = land[: rows - rows % step or rows, : columns - columns % step or columns]
    h, w = coarse.shape[0] // step, coarse.shape[1] // step
    if h < 1 or w < 1:
        return None
    coarse = coarse[: h * step, : w * step].reshape(h, step, w, step).any(axis=(1, 3))
    labels = np.full(coarse.shape, -1, dtype=np.int64)
    best, best_size = -1, 0
    for start in zip(*np.nonzero(coarse)):
        if labels[start] >= 0:
            continue
        label = int(start[0] * w + start[1])
        labels[start] = label
        stack, size = [start], 0
        while stack:
            r, c = stack.pop()
            size += 1
            for nr, nc in ((r - 1, c), (r + 1, c), (r, (c - 1) % w), (r, (c + 1) % w)):
                if 0 <= nr < h and coarse[nr, nc] and labels[nr, nc] < 0:
                    labels[nr, nc] = label
                    stack.append((nr, nc))
        if size > best_size:
            best, best_size = label, size
    if best < 0:
        return None
    mask = np.repeat(np.repeat(labels == best, step, axis=0), step, axis=1)
    out = np.zeros_like(land)
    out[: mask.shape[0], : mask.shape[1]] = mask
    return out & land


def world_ocean_meridian(world_dir: str) -> Optional[Dict[str, Any]]:
    """:func:`ocean_meridian` for a saved world's land, or None without one."""
    try:
        with np.load(os.path.join(world_dir, "world_data.npz"), allow_pickle=False) as data:
            land = np.asarray(data["land"], dtype=bool)
    except (OSError, KeyError, ValueError):
        return None
    return ocean_meridian(land)


def _land_digest(land: np.ndarray) -> str:
    import hashlib
    land = np.asarray(land, dtype=bool)
    digest = hashlib.sha256(repr(land.shape).encode())
    digest.update(np.packbits(land).tobytes())
    return digest.hexdigest()


def fewest_cuts_turn(world_dir: str) -> Optional[Dict[str, Any]]:
    """The world's fewest-cuts turn of the icosahedron: its projection id
    and the share of the cut edges over land, pole up and turned.

    Found once and kept in :data:`TURN_FILE`. A file whose stamp matches
    the saved fields is trusted; when the fields were written again (a
    rebuild, a sculpt) the land's digest decides: the same land keeps its
    turn, new land is searched again. None for a world without saved land.
    """
    from .icosahedral import (Icosahedron, fewest_cuts_rotation, is_turn_id, land_on_cuts,
                              pole_up, rotation_of, turn_id)
    data_path = os.path.join(world_dir, "world_data.npz")
    try:
        stat = os.stat(data_path)
    except OSError:
        return None
    stamp = [stat.st_mtime_ns, stat.st_size]
    path = os.path.join(world_dir, TURN_FILE)
    kept = read_json(path, {}) or {}
    if not (isinstance(kept, Mapping) and kept.get("schema") == TURN_SCHEMA
            and is_turn_id(kept.get("projection"))):
        kept = {}
    if kept and kept.get("stamp") == stamp:
        return dict(kept)
    try:
        with np.load(data_path, allow_pickle=False) as data:
            land = np.asarray(data["land"], dtype=bool)
    except (OSError, KeyError, ValueError):
        return None
    digest = _land_digest(land)
    if kept and kept.get("land") == digest:
        record = {**kept, "stamp": stamp}
    else:
        turn = turn_id(fewest_cuts_rotation(land))
        record = {"schema": TURN_SCHEMA, "projection": turn, "land": digest, "stamp": stamp,
                  "land_on_cuts": {"pole": round(land_on_cuts(pole_up(), land), 4),
                                   "fewest-cuts": round(land_on_cuts(
                                       Icosahedron(rotation_of(turn)), land), 4)}}
    if kept.get("projection") and kept["projection"] != record["projection"]:
        # The old turn's warped sheets are a cache of a turn no map uses now.
        import shutil
        shutil.rmtree(os.path.join(world_dir, "projections", kept["projection"]),
                      ignore_errors=True)
    try:
        atomic_write_json(path, record)
    except OSError:
        pass
    return record


def viewing_projection(world_dir: str, presentation: Optional[Mapping[str, Any]] = None) -> str:
    """The projection id the World map is drawn in: the presentation's
    projection, with the world's own turn when it is the icosahedron turned
    to keep its land whole."""
    presentation = presentation if presentation is not None else load_presentation(world_dir)
    projection = presentation["projection"]
    if projection == "dymaxion":
        return presentation.get("dymaxion_net", projection)
    if projection == "icosahedron" and presentation.get("polyhedral_turn") == "fewest-cuts":
        record = fewest_cuts_turn(world_dir)
        if record:
            return record["projection"]
    # A flat sheet opened at the author's meridian carries it in its id.
    return meridian_id(projection, _globe_meridian(world_dir, presentation))


def _globe_meridian(world_dir: str, presentation: Mapping[str, Any]) -> float:
    """The saved central meridian, or 0 on a flat world's sheet, which has
    no meridians to turn about."""
    meridian = normalise_meridian(presentation.get("central_meridian"))
    if meridian and world_dir:
        from .planar_grid import sheet_of
        if sheet_of(world_dir) is not None:
            return 0.0
    return meridian


def with_world_meridian(world_dir: str, projection: Any) -> str:
    """A plain flat projection asked for by name (an export's choice), drawn
    about the world's own central meridian; any other id as it is."""
    if projection == "dymaxion" and world_dir:
        return load_presentation(world_dir).get("dymaxion_net", projection)
    base, degrees = split_meridian(projection)
    if degrees or base not in MERIDIAN_PROJECTIONS or not world_dir:
        return normalise_projection(projection)
    return meridian_id(base, _globe_meridian(world_dir, load_presentation(world_dir)))


def describe(projection: str) -> Dict[str, Any]:
    projection = normalise_projection(projection)
    row = {"id": projection, **PROJECTIONS[projection_base(projection)],
           "aspect": round(sheet_aspect(projection), 5)}
    meridian = split_meridian(projection)[1]
    if meridian:
        row["central_meridian"] = meridian
    return row


# ---------------------------------------------------------------------------
# Forward and inverse, in sheet fractions
#
# Every projection maps (longitude, latitude) to a point on a whole-world
# sheet whose top-left is (0, 0) and bottom-right is (1, 1). The browser
# carries the same formulas; the tests hold the two to one another.
# ---------------------------------------------------------------------------

def _equal_earth_forward(lon: np.ndarray, lat: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    a1, a2, a3, a4 = _EQUAL_EARTH
    theta = np.arcsin(np.sqrt(3.0) / 2.0 * np.sin(lat))
    t2 = theta * theta
    t6 = t2 * t2 * t2
    x = (2.0 * np.sqrt(3.0) * lon * np.cos(theta)
         / (3.0 * (a1 + 3.0 * a2 * t2 + t6 * (7.0 * a3 + 9.0 * a4 * t2))))
    y = theta * (a1 + a2 * t2 + t6 * (a3 + a4 * t2))
    return x, y


def _equal_earth_extent() -> Tuple[float, float]:
    a1, a2, a3, a4 = _EQUAL_EARTH
    theta = math.asin(math.sqrt(3.0) / 2.0)
    y_max = a1 * theta + a2 * theta ** 3 + a3 * theta ** 7 + a4 * theta ** 9
    x_max = 2.0 * math.sqrt(3.0) * math.pi / (3.0 * a1)
    return x_max, y_max


def _mollweide_forward(lon: np.ndarray, lat: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    theta = lat.copy()
    target = math.pi * np.sin(lat)
    for _ in range(12):
        step = (2.0 * theta + np.sin(2.0 * theta) - target) / (2.0 + 2.0 * np.cos(2.0 * theta) + 1e-12)
        theta = theta - step
    x = 2.0 * math.sqrt(2.0) / math.pi * lon * np.cos(theta)
    y = math.sqrt(2.0) * np.sin(theta)
    return x, y


def _robinson_forward(lon: np.ndarray, lat: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    lat_deg = np.abs(np.degrees(lat))
    x_coefficient = np.interp(lat_deg, _ROBINSON_LATITUDES, _ROBINSON_X)
    y_coefficient = np.interp(lat_deg, _ROBINSON_LATITUDES, _ROBINSON_Y)
    x = 0.8487 * x_coefficient * lon
    y = 1.3523 * y_coefficient * np.sign(lat)
    return x, y


def _mercator_forward(lon: np.ndarray, lat: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    """Spherical Mercator on the world sheet's 3:2 frame.

    Mercator sends the poles to infinity, so the sheet stops at about 76°
    and the polar caps are simply not on it. Latitude beyond the limit is
    clamped to the sheet's edge rather than dropped: an overlay at 88
    degrees is drawn at the top of the sheet, which is the nearest true
    thing this projection can say about it.
    """
    limit = math.radians(SHEET_MERCATOR_MAX_LAT)
    return lon, np.log(np.tan(math.pi / 4.0 + np.clip(lat, -limit, limit) / 2.0))


def _gott_forward(lon: np.ndarray, lat: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    """Two unit disks side by side: north centred at x = -1, south at x = +1.

    Each face is azimuthal equidistant from its pole, so distance from the
    centre is colatitude and the equator is the rim. The southern face is
    mirrored left to right so that folding the sheet along the line where
    the disks touch brings the two halves of every coastline together.
    The prime meridian runs along the sheet's horizontal midline.
    """
    north = lat >= 0.0
    r = 1.0 - np.abs(lat) / (math.pi / 2.0)
    x = np.where(north, -1.0 + r * np.cos(lon), 1.0 - r * np.cos(lon))
    y = r * np.sin(lon)
    return x, y


def _extent(projection: str) -> Tuple[float, float]:
    if projection == "equal-earth":
        return _equal_earth_extent()
    if projection == "mollweide":
        return 2.0 * math.sqrt(2.0), math.sqrt(2.0)
    if projection == "gott":
        return 2.0, 1.0
    if projection == "mercator":
        # The cap is chosen so the whole-world sheet comes out 3:2.
        return math.pi, SHEET_MERCATOR_Y
    return 0.8487 * math.pi, 1.3523


def forward_fraction(projection: str, lon_deg: Any, lat_deg: Any) -> Tuple[np.ndarray, np.ndarray]:
    """Sheet fractions (x right, y down, both 0..1) of the given degrees."""
    projection, meridian = split_meridian(projection)
    lon_deg = np.asarray(lon_deg, dtype=np.float64)
    if meridian:
        lon_deg = lon_deg - meridian
    lon = np.radians(((lon_deg + 180.0) % 360.0) - 180.0)
    lat = np.radians(np.clip(np.asarray(lat_deg, dtype=np.float64), -90.0, 90.0))
    if projection == "equirectangular":
        return (np.degrees(lon) + 180.0) / 360.0, (90.0 - np.degrees(lat)) / 180.0
    if projection_base(projection) in POLYHEDRAL_IDS:
        shape = np.broadcast(lon, lat).shape
        fx, fy = polyhedral_shape(projection).forward(np.degrees(lon), np.degrees(lat))
        return fx.reshape(shape), fy.reshape(shape)
    if projection in atlas_projections.EXTENTS:
        x, y = atlas_projections.forward(projection, lon, lat)
        x_max, y_max = atlas_projections.EXTENTS[projection]
    else:
        x, y = {"equal-earth": _equal_earth_forward, "mollweide": _mollweide_forward,
                "robinson": _robinson_forward, "gott": _gott_forward,
                "mercator": _mercator_forward}[projection](lon, lat)
        x_max, y_max = _extent(projection)
    return (x / x_max + 1.0) / 2.0, (1.0 - y / y_max) / 2.0


def crosses_cut(projection: str, lon_a: Any, lat_a: Any, lon_b: Any, lat_b: Any) -> np.ndarray:
    """Whether a step from each point a to its point b crosses a cut of the
    sheet, so a line drawn between them would run over the sky between the
    lobes.

    The butterflies and the icosahedron are cut into faces; a step from one
    face to a face it does not meet along an edge on the sheet is parted
    there, however short the jump looks (the V between two of the
    icosahedron's top triangles is narrow near the pole). Other projections
    are one piece apart from the date line and the double disk's rim, which
    their callers already cut; they report no crossing here.
    """
    projection, meridian = split_meridian(projection)
    shape = np.broadcast(np.asarray(lon_a), np.asarray(lat_a),
                         np.asarray(lon_b), np.asarray(lat_b)).shape
    if projection in atlas_projections.EXTENTS:
        start = wrap_longitude(np.asarray(lon_a) - meridian)
        end = wrap_longitude(np.asarray(lon_b) - meridian)
        if projection == "orthographic":
            return np.broadcast_to((np.abs(start) > 90) | (np.abs(end) > 90), shape)
        seam = np.abs(end - start) > 180
        if projection == "goode-homolosine":
            lat_a, lat_b = np.asarray(lat_a), np.asarray(lat_b)
            # North and south meet along the equator. A crossing can still
            # hit a cut before reaching the equator or after leaving it.
            same_side = (lat_a >= 0) == (lat_b >= 0)
            equator = start + wrap_longitude(end - start) * np.divide(
                lat_a, lat_a - lat_b, out=np.zeros(shape, dtype=float), where=~same_side)
            cross_a = atlas_projections.lobe_index(start, lat_a) != atlas_projections.lobe_index(
                equator, np.where(lat_a >= 0, 1, -1))
            cross_b = atlas_projections.lobe_index(end, lat_b) != atlas_projections.lobe_index(
                equator, np.where(lat_b >= 0, 1, -1))
            return seam | np.where(same_side,
                                   atlas_projections.lobe_index(start, lat_a) != atlas_projections.lobe_index(end, lat_b),
                                   cross_a | cross_b)
        return np.broadcast_to(seam, shape)
    if meridian:
        # A sheet opened about another meridian is cut at the one opposite
        # it: a step that crosses it, the short way round, is parted.
        start = wrap_longitude(np.broadcast_to(np.asarray(lon_a, dtype=np.float64), shape) - meridian)
        span = wrap_longitude(np.broadcast_to(np.asarray(lon_b, dtype=np.float64), shape)
                              - np.broadcast_to(np.asarray(lon_a, dtype=np.float64), shape))
        end = start + span
        return (end < -180.0) | (end >= 180.0)
    if projection_base(projection) not in POLYHEDRAL_IDS:
        return np.zeros(shape, dtype=bool)
    solid = polyhedral_shape(projection)
    lon_a, lat_a, lon_b, lat_b = (np.broadcast_to(np.asarray(v, dtype=np.float64), shape).ravel()
                                  for v in (lon_a, lat_a, lon_b, lat_b))
    # Read as forward_fraction reads them, so a point on a face's edge (the
    # date line itself) is given the face it is drawn on.
    start = solid.face_index((lon_a + 180.0) % 360.0 - 180.0, np.clip(lat_a, -90.0, 90.0))
    end = solid.face_index((lon_b + 180.0) % 360.0 - 180.0, np.clip(lat_b, -90.0, 90.0))
    lost = (start < 0) | (end < 0)
    parted = (start != end) & ~solid.joined[np.maximum(start, 0), np.maximum(end, 0)]
    return (parted | lost).reshape(shape)


def seam_breaks(projection: str, lon_deg: Any, lat_deg: Any) -> np.ndarray:
    """:func:`crosses_cut` for each step of one line: ``n - 1`` flags for
    ``n`` points, True where the line must be broken."""
    lon = np.asarray(lon_deg, dtype=np.float64).ravel()
    lat = np.asarray(lat_deg, dtype=np.float64).ravel()
    if len(lon) < 2:
        return np.zeros(0, dtype=bool)
    return crosses_cut(projection, lon[:-1], lat[:-1], lon[1:], lat[1:])


def inverse_fraction(projection: str, fx: Any, fy: Any
                     ) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Degrees at the given sheet fractions, and whether each lies on the world."""
    projection, meridian = split_meridian(projection)
    if meridian:
        lon, lat, valid = inverse_fraction(projection, fx, fy)
        return wrap_longitude(lon + meridian), lat, valid
    fx = np.asarray(fx, dtype=np.float64)
    fy = np.asarray(fy, dtype=np.float64)
    if projection == "equirectangular":
        inside = (fx >= 0) & (fx <= 1) & (fy >= 0) & (fy <= 1)
        return fx * 360.0 - 180.0, 90.0 - fy * 180.0, inside
    if projection_base(projection) in POLYHEDRAL_IDS:
        fx, fy = np.broadcast_arrays(fx, fy)
        return polyhedral_shape(projection).inverse(fx, fy)
    if projection in atlas_projections.EXTENTS:
        xmax, ymax = atlas_projections.EXTENTS[projection]
        lon, lat, valid = atlas_projections.inverse(projection, (fx * 2 - 1) * xmax, (1 - fy * 2) * ymax)
        return np.degrees(lon), np.degrees(lat), valid
    x_max, y_max = _extent(projection)
    x = (fx * 2.0 - 1.0) * x_max
    y = (1.0 - fy * 2.0) * y_max
    if projection == "equal-earth":
        a1, a2, a3, a4 = _EQUAL_EARTH
        theta = np.clip(y / a1, -math.pi / 3.0, math.pi / 3.0)
        for _ in range(10):
            t2 = theta * theta
            value = theta * (a1 + a2 * t2 + t2 * t2 * t2 * (a3 + a4 * t2))
            derivative = a1 + 3.0 * a2 * t2 + t2 * t2 * t2 * (7.0 * a3 + 9.0 * a4 * t2)
            theta = theta - (value - y) / derivative
        sin_lat = 2.0 * np.sin(theta) / math.sqrt(3.0)
        valid = np.abs(sin_lat) <= 1.000001
        lat = np.arcsin(np.clip(sin_lat, -1.0, 1.0))
        t2 = theta * theta
        polynomial = a1 + 3.0 * a2 * t2 + t2 * t2 * t2 * (7.0 * a3 + 9.0 * a4 * t2)
        lon = x * 3.0 * polynomial / (2.0 * math.sqrt(3.0) * np.cos(theta))
    elif projection == "mollweide":
        ratio = y / math.sqrt(2.0)
        valid = np.abs(ratio) <= 1.0
        theta = np.arcsin(np.clip(ratio, -1.0, 1.0))
        lat = np.arcsin(np.clip((2.0 * theta + np.sin(2.0 * theta)) / math.pi, -1.0, 1.0))
        cos_theta = np.cos(theta)
        at_pole = cos_theta <= 1e-9
        lon = np.where(at_pole, 0.0,
                       math.pi * x / (2.0 * math.sqrt(2.0) * np.maximum(cos_theta, 1e-9)))
        # At the very pole only the meridian's own point exists.
        valid = valid & (~at_pole | (np.abs(x) < 1e-9))
    elif projection == "mercator":
        # Every point of the sheet is world: the sheet is the world minus
        # its polar caps, so there is no sky around it.
        valid = np.abs(x) <= math.pi + 1e-9
        lat = np.radians(inverse_mercator_latitude(y))
        lon = x
    elif projection == "gott":
        north = x < 0.0
        dx = np.where(north, x + 1.0, 1.0 - x)
        r = np.hypot(dx, y)
        valid = r <= 1.0 + 1e-9
        lat = (1.0 - np.minimum(r, 1.0)) * (math.pi / 2.0) * np.where(north, 1.0, -1.0)
        lon = np.arctan2(y, dx)
    else:
        ratio = np.abs(y) / 1.3523
        valid = ratio <= 1.0
        lat_deg = np.interp(np.clip(ratio, 0.0, 1.0), _ROBINSON_Y, _ROBINSON_LATITUDES)
        coefficient = np.interp(lat_deg, _ROBINSON_LATITUDES, _ROBINSON_X)
        lon = x / (0.8487 * coefficient)
        lat = np.radians(lat_deg) * np.sign(y)
    valid = valid & (np.abs(lon) <= math.pi + 1e-9)
    return np.degrees(lon), np.degrees(lat), valid


# ---------------------------------------------------------------------------
# Warping finished sheets
# ---------------------------------------------------------------------------

def project_image(image: Image.Image, projection: str, *,
                  width: Optional[int] = None,
                  background: Optional[Tuple[int, int, int]] = None,
                  caption: str = "") -> Image.Image:
    """A whole-world equirectangular sheet, redrawn in the projection.

    The result is RGBA with a transparent sky around the world unless a
    background colour is given. Equirectangular returns the sheet unchanged.
    """
    projection = normalise_projection(projection)
    if image.info.get("atlas_caption"):
        raise ValueError("A captioned map needs its clean projection source; polar pixels cannot be cropped away.")
    if projection == "equirectangular" or split_meridian(projection)[0] == "equirectangular":
        from .projection import open_at_meridian
        warped = open_at_meridian(image, split_meridian(projection)[1])
        warped = warped.copy() if warped is image else warped
        if caption:
            _draw_caption(warped, caption)
        return warped if background is None else warped.convert("RGB")
    from .projection import reproject_compromise_image
    warped = reproject_compromise_image(image, projection, width=width)
    # Mercator's warp keeps the source's own mode -- it has no sky to leave
    # transparent -- but every presented sheet is handled as RGBA from here.
    if warped.mode != "RGBA":
        warped = warped.convert("RGBA")
    if caption:
        if projection_base(projection) == "dymaxion":
            _draw_net_caption(warped, caption)
        else:
            _draw_caption(warped, caption)
    if background is None:
        return warped
    sheet = Image.new("RGB", warped.size, tuple(background))
    sheet.paste(warped, mask=warped.split()[3])
    return sheet


def sheet_caption_font():
    """The 26-pixel serif caption used on original and projected sheets."""
    from PIL import ImageFont
    from .paths import resource_path

    for face in ("/System/Library/Fonts/Supplemental/Times New Roman.ttf",
                 resource_path("web", "vendor", "fonts", "Newsreader-Variable.ttf")):
        try:
            return ImageFont.truetype(face, 26)
        except OSError:
            continue
    return ImageFont.load_default(size=26)


def _draw_caption(image: Image.Image, text: str) -> None:
    """The data sheets' caption, in their own style, on a projected sheet."""
    from PIL import ImageDraw
    draw = ImageDraw.Draw(image, "RGBA")
    font = sheet_caption_font()
    try:
        width = int(fallback_text_length(draw, text, font)) + 28
    except Exception:
        width = image.width // 3
    draw.rectangle([0, 0, min(image.width, width), 40], fill=(0, 0, 0, 110))
    draw_fallback_text(draw, (14, 8), text, font, (240, 238, 230, 255))


def _draw_net_caption(image: Image.Image, text: str) -> None:
    """Fit the caption in the transparent paper between an authored net's lobes."""
    font = sheet_caption_font()
    width = int(math.ceil(fallback_text_length(ImageDraw.Draw(Image.new("L", (1, 1))), text, font))) + 28
    caption = Image.new("RGBA", (width, 40))
    _draw_caption(caption, text)
    alpha = np.asarray(image.getchannel("A"))
    # Look for a strip of empty paper, preferring the top left at equal size.
    # Smaller images and long names use the same lettering scaled as a unit.
    best_scale, location = 0., None
    for height in (40, 28, 16, 8):
        if height > image.height:
            continue
        for y in range(0, image.height - height + 1, max(1, height // 2)):
            empty = ~alpha[y:y+height].any(axis=0)
            changes = np.flatnonzero(np.diff(np.r_[False, empty, False]))
            for left, right in changes.reshape(-1, 2):
                scale = min((right-left) / width, height / 40)
                if scale > best_scale:
                    best_scale, location = scale, (int(left), y)
            if best_scale == 1:
                break
        if best_scale >= height / 40:
            break
    if location:
        size = max(1, int(width*best_scale)), max(1, int(40*best_scale))
        image.alpha_composite(caption.resize(size, Image.Resampling.LANCZOS), location)


def turn_source(image: "Image.Image", centre_lon: float) -> "Image.Image":
    """Turn an equirectangular sheet so ``centre_lon`` sits at its middle.

    A world map is a cylinder cut open at one meridian, and the cut is where
    it is only because that is where the simulation happened to put it. This
    moves the cut. It is a whole-pixel roll of the source, so no sample is
    resampled and no colour changes: the same sheet, opened somewhere else.
    """
    centre = float(centre_lon) or 0.0
    centre = ((centre + 180.0) % 360.0 + 360.0) % 360.0 - 180.0
    if not centre:
        return image
    pixels = np.asarray(image)
    shift = int(round(centre / 360.0 * pixels.shape[1])) % pixels.shape[1]
    if not shift:
        return image
    return Image.fromarray(np.roll(pixels, -shift, axis=1), mode=image.mode)


def project_png_bytes(data: bytes, projection: str, *,
                      width: Optional[int] = None, keep_caption: bool = True,
                      centre_lon: float = 0.0) -> bytes:
    projection = normalise_projection(projection)
    # A turn of a whole circle is not a turn: wrap first so it costs nothing
    # rather than re-encoding the same sheet.
    centre_lon = ((float(centre_lon) + 180.0) % 360.0 + 360.0) % 360.0 - 180.0
    if projection == "equirectangular" and keep_caption and not centre_lon:
        return data
    with Image.open(io.BytesIO(data)) as image:
        image.load()
        warped = project_image(
            turn_source(image, centre_lon), projection, width=width)
    out = io.BytesIO()
    warped.save(out, format="PNG", optimize=True)
    return out.getvalue()


def project_png_turned(world_dir: str, source_path: str, projection: str, *,
                       keep_caption: bool = True,
                       centre_lon: float = 0.0) -> bytes:
    """A saved sheet, turned and projected, rendered rather than cached.

    The cached copies under ``projections/`` are keyed by projection alone.
    A turn is a viewing gesture with three hundred and sixty possible values,
    so it is rendered on the way out instead of filling a world's folder with
    a sheet per degree.
    """
    clean_path = source_path
    with Image.open(source_path) as source:
        caption = str(source.info.get("atlas_caption") or "")
    if caption:
        clean_path = os.path.join(os.path.dirname(source_path),
                                  "projection_sources",
                                  os.path.basename(source_path))
        if not os.path.isfile(clean_path):
            raise ValueError(
                "This map has no clean projection source. Redraw the map "
                "from saved fields.")
    with Image.open(clean_path) as image:
        image.load()
        warped = project_image(
            turn_source(image, centre_lon), normalise_projection(projection),
            caption=caption if keep_caption else "")
    out = io.BytesIO()
    warped.save(out, format="PNG", optimize=True)
    return out.getvalue()


def projected_cache_path(world_dir: str, relative_path: str, projection: str) -> str:
    """Where a served file's projected copy is kept: rebuildable cache."""
    projection = normalise_projection(projection)
    relative = relative_path.replace("\\", "/").lstrip("/")
    stem, _ext = os.path.splitext(relative)
    return os.path.join(world_dir, "projections", projection,
                        f"presentation-v{PRESENTATION_CACHE_VERSION}", stem + ".png")


def project_png_file(world_dir: str, source_path: str, projection: str, *,
                     keep_caption: bool = True) -> str:
    """The projected copy of a saved PNG, built once per source revision.

    ``keep_caption=False`` serves the sheet without its title band, which a
    surface that lays its own furniture over the map (the journey desk, the
    campaign table) wants whatever the projection.
    """
    projection = normalise_projection(projection)
    if projection == "equirectangular" and keep_caption:
        return source_path
    relative = os.path.relpath(source_path, world_dir)
    target = projected_cache_path(world_dir, relative, projection)
    if not keep_caption:
        target = target[:-4] + ".uncaptioned.png"
    with Image.open(source_path) as source:
        caption = str(source.info.get("atlas_caption") or "")
    clean_path = source_path
    if caption:
        clean_path = os.path.join(os.path.dirname(source_path), "projection_sources",
                                  os.path.basename(source_path))
        if not os.path.isfile(clean_path):
            raise ValueError("This map has no clean projection source. Redraw the map from saved fields.")
    source_time = max(os.stat(source_path).st_mtime_ns, os.stat(clean_path).st_mtime_ns)
    if os.path.isfile(target):
        target_stat = os.stat(target)
        if target_stat.st_mtime_ns >= source_time and target_stat.st_size > 0:
            return target
    os.makedirs(os.path.dirname(target), exist_ok=True)
    with Image.open(clean_path) as image:
        image.load()
        warped = project_image(image, projection, caption=caption if keep_caption else "")
    # Concurrent viewers may request the same uncached sheet.
    descriptor, temporary = tempfile.mkstemp(dir=os.path.dirname(target), suffix=".png")
    os.close(descriptor)
    try:
        # The interactive 1x ground is the quick stand-in under sharp tiles.
        # PNG's exhaustive filter search can outlast the whole GPU drawing.
        # Keep the same pixels and alpha, and leave export sheets alone.
        if relative in (os.path.join("projection_sources", "01_relief@1x.png"),
                        os.path.join("projection_sources", "02_biomes@1x.png")):
            warped.save(temporary, format="PNG", compress_level=2)
        else:
            warped.save(temporary, format="PNG", optimize=True)
        replace_file(temporary, target)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
    return target


def plate_map_box(projection: str, width: int, height: int,
                  lat_south: float, lat_north: float) -> tuple[int, int, int, int]:
    """The painted rectangle inside a plate. Leave paper beyond both complete polar lines."""
    if projection_base(projection) != "equal-earth" or lat_south > -90 or lat_north < 90:
        return 0, 0, width, height
    # Inset the complete map uniformly so its pole lines clear the neatline
    # even when a Library card reduces the plate to a small thumbnail.
    top = min((height - 1) // 2, round(height * 0.035))
    left = min((width - 1) // 2, round(width * top / height))
    return left, top, width - left, height - top


def project_band(image: Image.Image, projection: str, lat_south: float,
                 lat_north: float, *, background: Tuple[int, int, int]
                 ) -> Image.Image:
    """Warp a sheet that covers only a latitude band (all longitudes).

    The illustrated world plate is cropped to the band that holds land. The
    band is set into a whole-world canvas, the canvas is projected, and the
    rows the band projects to are cut back out, so the plate keeps its own
    size while the world inside it takes the projection's shape.
    """
    projection = normalise_projection(projection)
    if projection == "equirectangular":
        return image
    width, height = image.size
    lat_south = max(-90.0, float(lat_south))
    lat_north = min(90.0, float(lat_north))
    span = max(1e-6, lat_north - lat_south)
    full_height = max(height, int(round(height * 180.0 / span)))
    canvas = Image.new("RGB", (width, full_height), tuple(background))
    top = int(round((90.0 - lat_north) / 180.0 * full_height))
    canvas.paste(image.convert("RGB"), (0, top))
    projected = project_image(canvas, projection, background=background)
    base = projection_base(projection)
    if base in atlas_projections.EXTENTS or base in ("gott", "icosahedron", "dymaxion"):
        # A latitude band is a ring on each disk (or a zigzag across the
        # icosahedron's triangles), not a run of rows, so the whole sheet
        # is fitted into the plate instead of cropped.
        aspect = projected.width / max(1, projected.height)
        fitted_width = min(width, int(round(aspect * height)))
        fitted_height = max(1, int(round(fitted_width / aspect)))
        fitted = projected.resize((fitted_width, fitted_height), Image.Resampling.LANCZOS)
        sheet = Image.new("RGB", (width, height), tuple(background))
        sheet.paste(fitted, ((width - fitted_width) // 2, (height - fitted_height) // 2))
        return sheet
    _fx, fy_north = forward_fraction(projection, 0.0, lat_north)
    _fx, fy_south = forward_fraction(projection, 0.0, lat_south)
    row_top = int(math.floor(float(fy_north) * projected.height))
    row_bottom = int(math.ceil(float(fy_south) * projected.height))
    row_top = max(0, min(projected.height - 2, row_top))
    row_bottom = max(row_top + 2, min(projected.height, row_bottom))
    band = projected.crop((0, row_top, projected.width, row_bottom))
    left, top, right, bottom = plate_map_box(projection, width, height, lat_south, lat_north)
    fitted = band.resize((right - left, bottom - top), Image.Resampling.LANCZOS)
    if fitted.size == (width, height):
        return fitted
    sheet = Image.new("RGB", (width, height), tuple(background))
    sheet.paste(fitted, (left, top))
    return sheet

"""One line about a place, quickly enough to follow the pointer.

The cell inspector answers a click with everything it knows, which takes
half a second. A hover needs less and needs it at once: the Köppen class
under the pointer and why it is that class, the wind and which belt it
belongs to, the biome, the temperature and the rain. Everything here is
read from fields the simulation already saved -- the Köppen raster is the
same cached classification the map is painted from -- so a reading is a
lookup, not a computation, and the whole world's fields stay in memory
between readings.
"""
from __future__ import annotations

import math
import os
from typing import Any, Dict, Optional

import numpy as np

from .freshness import input_stamp
from .biomes import BIOMES
from .koppen import KOPPEN_CLASSES, classify_saved_world
from .ui_text import Joined, Text, sidecars

SCHEMA_VERSION = 1

SEASONS = ("midwinter", "spring", "midsummer", "autumn")

#: What each Köppen family means physically, by the letters that decide it.
#: A reading pairs the class name with the cause, which is what a hover is
#: for: the map shows the class, the reader asks why.
KOPPEN_WHY = {
    "Af": "Equatorial: moist air rises under the intertropical convergence and rains most of the year.",
    "Am": "Tropical monsoon: a short dry season, then rains heavy enough to keep the forest.",
    "Aw": "Tropical wet-and-dry: the convergence rains for half the year and the subtropical high dries the other half.",
    "As": "Tropical wet-and-dry with a dry summer: the rains come in the cooler months.",
    "BW": "Desert: descending dry air under the subtropical high, or a rain shadow behind mountains upwind.",
    "BS": "Semi-arid: the fringe of the deserts, enough rain for grass but not for trees.",
    "Cs": "Mediterranean: dry summers under the subtropical high, wet winters from the westerly storm track.",
    "Cw": "Dry winters and a wet summer monsoon, with mild winters.",
    "Cf": "Mild and wet in every season: the westerly storm track delivers rain the year round.",
    "Ds": "Continental with dry summers: cold winters far from the sea's moderation.",
    "Dw": "Continental with dry winters: cold, dry air sits over the interior in winter and the monsoon rains in summer.",
    "Dfa": "Humid continental: cold winters but hot summers, the deciduous-forest and prairie belt.",
    "Dfb": "Humid continental: cold winters and warm summers, far from the sea's moderation.",
    "Dfc": "Subarctic: long cold winters and short cool summers; conifers dominate.",
    "Dfd": "Severe subarctic: winters colder than -38 °C and a brief summer.",
    "ET": "Tundra: the warmest month stays under 10 °C, too cold for trees.",
    "EF": "Ice cap: no month rises above freezing.",
}

#: Prevailing surface wind belts by latitude, the reason the rain shadows,
#: climate zones and sailing routes sit where they do. Named for a prograde
#: spin; a retrograde world bends every belt the other way, so its names
#: are the mirror row.
WIND_BELTS = (
    (8.0, "doldrums", "Under the intertropical convergence: surface winds converge and rise, light and fitful."),
    (30.0, "trade easterlies", "Air flowing toward the intertropical convergence, bent west by the planet's rotation."),
    (60.0, "westerlies", "Air moving poleward from the subtropical high, bent east; the storm track lives here."),
    (90.1, "polar easterlies", "Cold, dense air sliding off the pole, bent west; dry and carrying little moisture."),
)
WIND_BELTS_RETROGRADE = (
    WIND_BELTS[0],
    (30.0, "trade westerlies", "Air flowing toward the intertropical convergence, bent east by the planet's retrograde rotation."),
    (60.0, "easterlies", "Air moving poleward from the subtropical high, bent west by the retrograde spin; the storm track lives here."),
    (90.1, "polar westerlies", "Cold, dense air sliding off the pole, bent east by the retrograde spin; dry and carrying little moisture."),
)

COMPASS = ("N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE",
           "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW")

_FIELDS: Dict[str, Any] = {}
_FIELDS_LIMIT = 3


def _load_fields(world_dir: str) -> Dict[str, Any]:
    real = os.path.realpath(world_dir)
    key = (real, input_stamp(real, ("world_data.npz", "world_config.json")))
    cached = _FIELDS.get(key)
    if cached is not None:
        return cached
    data_path = os.path.join(real, "world_data.npz")
    if not os.path.isfile(data_path):
        raise FileNotFoundError("This world has no saved data grid")
    wanted = ["elevation", "land", "biome_id", "temp_annual", "precip_annual",
              "wind_u", "wind_v", "drainage_km2", "aridity", "plate_id", "plate_velocity_east", "plate_velocity_north"]
    wanted += [f"season_{season}_wind_{axis}" for season in SEASONS for axis in "uv"]
    fields: Dict[str, Any] = {}
    # The saved winds already blow the way the planet's spin sent them; the
    # belt names have to be told, because "westerlies" is a name, not a
    # measurement. The config stamp is part of the cache key above.
    fields["spin"] = _saved_spin(real)
    with np.load(data_path, allow_pickle=False) as data:
        if "elevation" not in data.files:
            raise ValueError("world_data.npz has no elevation grid")
        for name in wanted:
            if name in data.files:
                fields[name] = np.asarray(data[name])
    try:
        fields["koppen"] = np.asarray(classify_saved_world(real))
    except (OSError, ValueError, KeyError):
        fields["koppen"] = None
    for stale in [k for k in _FIELDS if k[0] == real]:
        _FIELDS.pop(stale, None)
    if len(_FIELDS) >= _FIELDS_LIMIT:
        _FIELDS.pop(next(iter(_FIELDS)))
    _FIELDS[key] = fields
    return fields


def _saved_spin(world_dir: str) -> float:
    from .config import rotation_sign
    from .manifest import read_json
    saved = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
    return rotation_sign(saved if isinstance(saved, dict) else None)


def koppen_why(code: str, spin: float = 1.0) -> str:
    why = ""
    if code in KOPPEN_WHY:
        why = KOPPEN_WHY[code]
    else:
        for length in (2, 1):
            if code[:length] in KOPPEN_WHY:
                why = KOPPEN_WHY[code[:length]]
                break
    if spin < 0:
        # The mid-latitude storm track comes from the east on a retrograde world.
        why = why.replace("westerly storm track", "easterly storm track")
    return why


def wind_belt(latitude: float, spin: float = 1.0) -> tuple[str, str]:
    belts = WIND_BELTS_RETROGRADE if spin < 0 else WIND_BELTS
    for limit, name, why in belts:
        if abs(float(latitude)) < limit:
            return name, why
    return belts[-1][1], belts[-1][2]


def world_shape(world_dir: str) -> str:
    """``disc``, ``flat`` or ``globe``: how this world's hover words read."""
    from .disc_worlds import disc_of
    from .flat_closer import sheet_for
    if disc_of(world_dir) is not None:
        return "disc"
    if sheet_for(world_dir) is not None:
        return "flat"
    return "globe"


#: Globe belt names and causes, said as a disc or a flat sheet reads them.
_SHAPE_WIND = {
    "disc": {
        "polar easterlies": Text("easterlies near the hub"),
        "polar westerlies": Text("westerlies near the hub"),
        "Cold, dense air sliding off the pole, bent west; dry and carrying little moisture.":
            Text("Cold, dense air sliding out from the hub, bent west; dry and carrying little moisture."),
        "Cold, dense air sliding off the pole, bent east by the retrograde spin; dry and carrying little moisture.":
            Text("Cold, dense air sliding out from the hub, bent east by the retrograde spin; dry and carrying little moisture."),
        "Air moving poleward from the subtropical high, bent east; the storm track lives here.":
            Text("Air moving toward the hub from the subtropical high, bent east; the storm track lives here."),
        "Air moving poleward from the subtropical high, bent west by the retrograde spin; the storm track lives here.":
            Text("Air moving toward the hub from the subtropical high, bent west by the retrograde spin; the storm track lives here."),
    },
    "flat": {
        "polar easterlies": Text("easterlies near the edge"),
        "polar westerlies": Text("westerlies near the edge"),
        "Cold, dense air sliding off the pole, bent west; dry and carrying little moisture.":
            Text("Cold, dense air coming in from the edge, bent west; dry and carrying little moisture."),
        "Cold, dense air sliding off the pole, bent east by the retrograde spin; dry and carrying little moisture.":
            Text("Cold, dense air coming in from the edge, bent east by the retrograde spin; dry and carrying little moisture."),
        "Air moving poleward from the subtropical high, bent east; the storm track lives here.":
            Text("Air moving toward the edge from the subtropical high, bent east; the storm track lives here."),
        "Air moving poleward from the subtropical high, bent west by the retrograde spin; the storm track lives here.":
            Text("Air moving toward the edge from the subtropical high, bent west by the retrograde spin; the storm track lives here."),
    },
}

_SHAPE_KOPPEN = {
    "disc": {
        "Equatorial: moist air rises under the intertropical convergence and rains most of the year.":
            Text("Warm and wet: moist air rises under the intertropical convergence and rains most of the year."),
        "Standing this high, the lapse rate makes it colder than its latitude alone would.":
            Text("Standing this high, the lapse rate makes it colder than its distance from the hub alone would."),
    },
    "flat": {
        "Equatorial: moist air rises under the intertropical convergence and rains most of the year.":
            Text("Warm and wet: moist air rises under the intertropical convergence and rains most of the year."),
        "Standing this high, the lapse rate makes it colder than its latitude alone would.":
            Text("Standing this high, the lapse rate makes it colder than this band of the sheet alone would."),
    },
}


def shaped_wind_belt(latitude: float, spin: float = 1.0, shape: str = "globe") -> tuple[str, str]:
    name, why = wind_belt(latitude, spin)
    words = _SHAPE_WIND.get(shape) or {}
    return words.get(name, name), words.get(why, why)


def shaped_koppen_why(why: str, shape: str = "globe") -> str:
    return (_SHAPE_KOPPEN.get(shape) or {}).get(why, why)


def shaped_lapse_note(shape: str = "globe") -> str:
    globe = "Standing this high, the lapse rate makes it colder than its latitude alone would."
    return shaped_koppen_why(globe, shape)


def compass_from(u: float, v: float) -> Optional[str]:
    """The point the wind blows *from*, as sailors name it."""
    if not (math.isfinite(u) and math.isfinite(v)) or math.hypot(u, v) < 1e-9:
        return None
    toward = (math.degrees(math.atan2(u, v)) + 360.0) % 360.0
    origin = (toward + 180.0) % 360.0
    return COMPASS[int((origin + 11.25) // 22.5) % 16]


def _value(field, row: int, col: int, shape) -> Optional[float]:
    if field is None:
        return None
    array = np.asarray(field)
    if array.ndim != 2:
        return None
    if array.shape != tuple(shape):
        r = min(array.shape[0] - 1, int(row * array.shape[0] / shape[0]))
        c = min(array.shape[1] - 1, int(col * array.shape[1] / shape[1]))
    else:
        r, c = row, col
    value = array[r, c]
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def read_point(world_dir: str, latitude: float, longitude: float,
               season: Optional[str] = None,
               layer: Optional[str] = None, parameters=None) -> Dict[str, Any]:
    """Everything a hover line needs about one place."""
    fields = _load_fields(world_dir)
    elevation = fields["elevation"]
    height, width = elevation.shape
    shape = (height, width)
    lat = max(-90.0, min(90.0, float(latitude)))
    lon = ((float(longitude) + 180.0) % 360.0) - 180.0
    row = min(height - 1, max(0, int((90.0 - lat) / 180.0 * height)))
    col = min(width - 1, max(0, int((lon + 180.0) / 360.0 * width)))

    land_value = _value(fields.get("land"), row, col, shape)
    elevation_m = _value(elevation, row, col, shape)
    land = bool(land_value) if land_value is not None else bool((elevation_m or 0.0) > 0.0)

    reading: Dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "cell": {"row": row, "col": col,
                 "latitude": round(90.0 - (row + 0.5) * 180.0 / height, 3),
                 "longitude": round(-180.0 + (col + 0.5) * 360.0 / width, 3)},
        "land": land,
        "elevation_m": None if elevation_m is None else round(elevation_m, 0),
    }

    biome_id = _value(fields.get("biome_id"), row, col, shape)
    if biome_id is not None and 0 <= int(biome_id) < len(BIOMES):
        reading["biome"] = {"id": int(biome_id), "name": Text(BIOMES[int(biome_id)][1])}

    for name, key, digits in (("temp_annual", "temperature_c", 1),
                              ("precip_annual", "precipitation_mm", 0),
                              ("aridity", "aridity", 2),
                              ("drainage_km2", "drainage_km2", 0)):
        value = _value(fields.get(name), row, col, shape)
        if value is not None:
            reading[key] = round(value, digits)

    koppen = fields.get("koppen")
    said_as = world_shape(world_dir)
    if koppen is not None and land:
        index = _value(koppen, row, col, shape)
        if index is not None and 0 <= int(index) < len(KOPPEN_CLASSES):
            code, name, _colour = KOPPEN_CLASSES[int(index)]
            # The class name and its cause are said in the reader's language
            # (world/ui_text.py); the code stays a code.
            causes = [Text(shaped_koppen_why(why, said_as))
                      for why in (koppen_why(code, fields.get("spin", 1.0)),) if why]
            if elevation_m is not None and elevation_m > 1500.0 and code[0] in "CDE":
                causes.append(Text(shaped_lapse_note(said_as)))
            reading["koppen"] = {"code": code, "name": Text(name), "why": Joined(causes)}

    season_key = season if season in SEASONS else None
    u_name = f"season_{season_key}_wind_u" if season_key else "wind_u"
    v_name = f"season_{season_key}_wind_v" if season_key else "wind_v"
    u = _value(fields.get(u_name), row, col, shape)
    v = _value(fields.get(v_name), row, col, shape)
    if (u is None or v is None) and season_key:
        # A world saved without seasonal winds still has its annual wind.
        season_key = None
        u = _value(fields.get("wind_u"), row, col, shape)
        v = _value(fields.get("wind_v"), row, col, shape)
    if u is not None and v is not None:
        belt, why = shaped_wind_belt(lat, fields.get("spin", 1.0), said_as)
        reading["wind"] = {
            "season": season_key or "annual",
            "from": compass_from(u, v),
            "speed": round(math.hypot(u, v), 2),
            "belt": Text(belt),
            "why": Text(why),
        }
    from .hazard_maps import HAZARD_VIEW_IDS, reading as hazard_reading
    if layer in HAZARD_VIEW_IDS:
        # The hazard maps are read only when one is on screen: their first
        # reading solves the whole map, which no other layer should pay for.
        try:
            reading["hazard"] = hazard_reading(world_dir, str(layer), row, col)
        except (KeyError, LookupError, ValueError):
            pass
    if layer:
        from .layer_reading import reading as layer_reading,plate_reading
        try:
            reading['layer_reading']=(plate_reading(world_dir,fields,row,col,shape) if layer=='tectonics'
                                      else layer_reading(world_dir,layer,row,col,parameters))
        except (OSError,KeyError,ValueError):reading['layer_reading']=None
    return sidecars(reading)

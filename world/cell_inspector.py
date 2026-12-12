"""Read one map cell from a saved world without re-running the simulation.

The Studio uses this module as a deliberately small query boundary: browser
clicks are converted to a grid cell here, and only JSON-safe scalar values are
returned.  Keeping it separate from the HTTP server also makes the query API
useful to scripts and straightforward to test.

The names, details and sentences it writes for the reader are interface
text (world/ui_text.py ``Text``): their English is what every script, the
gazetteer and the tests read, and the cell route attaches the sidecars the
inspector and the Sculptor say them from. Codes (a regime, a water body, a
tier) stay plain strings, since the client compares them.
"""

from __future__ import annotations

import copy
import json
import math
import os
from contextlib import nullcontext
from typing import Any, Mapping, Optional

import numpy as np

from .analysis import CONTINENT_MIN_AREA_KM2
from .lithology import cell_reading as rock_cell_reading

from .cell_data import open_cell_data
from .biomes import BIOME_INDEX, BIOME_NAMES
from .held_passes import crossing, crossing_text
from .surface import BEDROCK_NAMES, SOIL_NAMES
from .resources import RESOURCE_NAMES
from .tectonics import BOUNDARY_NAMES
from .hydrology import (
    CHANNEL_BED_IDS, CHANNEL_MORPHOLOGY_IDS, CHANNEL_REGIME_NAMES, LAKE_REGIME_NAMES,
)
from .ui_text import Figure, Joined, Text


def _named(name: Any) -> Any:
    """A name from one of the saved vocabularies (a biome, a rock, a Köppen
    class) as its catalogue message, or None when there is none."""
    return Text(str(name)) if name else name


def _away(km: float) -> Text:
    """"12 km away", the last piece of a nearby feature's detail."""
    return Text("{distance} km away", distance=Figure(km, ",.0f"))


def _detail(*parts: Any) -> Joined:
    """A feature's detail: its pieces said in turn, ' · ' between them."""
    return Joined([part for part in parts if part], " · ")


def _drawn_route(noun: str, origin: Optional[str]) -> Text:
    """"A road you drew", "A sea lane from your imported GeoJSON": a drawn
    route's noun (world/route_kinds.py, a catalogue word) in one message
    for each place it can come from (world/recipe_roads.py ORIGINS)."""
    word, an = Text(noun), noun[:1] in "aeiou"
    if not origin:
        return Text("An {noun} you drew", noun=word) if an else Text("A {noun} you drew", noun=word)
    if origin == "your drawing":
        return (Text("An {noun} from your drawing", noun=word) if an
                else Text("A {noun} from your drawing", noun=word))
    if origin == "your imported GeoJSON":
        return (Text("An {noun} from your imported GeoJSON", noun=word) if an
                else Text("A {noun} from your imported GeoJSON", noun=word))
    if origin == "your imported Azgaar map":
        return (Text("An {noun} from your imported Azgaar map", noun=word) if an
                else Text("A {noun} from your imported Azgaar map", noun=word))
    if origin == "your imported Merak map":
        return (Text("An {noun} from your imported Merak map", noun=word) if an
                else Text("A {noun} from your imported Merak map", noun=word))
    return (Text("An {noun} from {origin}", noun=word, origin=origin) if an
            else Text("A {noun} from {origin}", noun=word, origin=origin))


# 17: editable features include places of power, story pins and held passes.
# 18: a realm can be removed (its capital stops raising a flag).
# 19: optional verified-model sampled ground slope, separate from water head.
CELL_RESPONSE_SCHEMA_VERSION = 19

# One source of truth for the editor's generated-feature affordances.  The
# inspector uses this matrix directly and tests assert the complete public
# surface, so adding a rendered class cannot quietly create another selectable
# but uneditable dead end.
FEATURE_EDIT_ACTIONS = {
    "settlement": ("select", "rename", "remove", "reshape", "keep"),
    "route": ("select", "remove", "reshape", "keep"),
    # A road the author drew (the Road tool): removed as the applied edit it
    # is, reshaped by drawing it again. It is author canon, so never "kept".
    "drawn_road": ("select", "remove", "reshape"),
    "realm": ("select", "rename", "remove", "reshape"),
    "river": ("select", "remove", "reshape", "keep"),
    "lake": ("select", "remove", "reshape", "keep"),
    "natural_region": ("select", "reshape"),
    "relief_region": ("select", "reshape", "remove"),
    "land_biome": ("select", "remove", "reshape"),
    "classification": ("select",),
    "island": ("select", "remove", "reshape"),
    "surface": ("select",),
    "magical_region": ("select", "remove", "reshape"),
    # A place of power is its magical region, under the name it goes by.
    "place_of_power": ("select", "rename", "remove", "reshape"),
    # An author's story pin: withdrawn as the applied edit it is.
    "story_pin": ("select", "remove"),
    # A built island (world/built_islands.py): named in the naming studio,
    # withdrawn as the applied edit it is; moved and resized in Edits.
    "built_island": ("select", "rename", "remove"),
    # A held pass follows its range and road; it is shown, not edited.
    "pass": ("select",),
}


def _surface_detail(elevation, land) -> str:
    """A cell's height as its surface card reads it: land below the datum
    is below sea level, not a negative elevation."""
    if land and elevation is not None and elevation < 0:
        return Text("{depth} m below sea level", depth=Figure(-elevation, ",.0f"))
    return Text("{height} m elevation", height=Figure(elevation, "z,.0f"))


def _feature_actions(capability: str) -> list[str]:
    return list(FEATURE_EDIT_ACTIONS[capability])

CHANNEL_MORPHOLOGY_NAMES = {
    value: key for key, value in CHANNEL_MORPHOLOGY_IDS.items()
}
CHANNEL_BED_NAMES = {value: key for key, value in CHANNEL_BED_IDS.items()}


def channel_form_note(morphology: str, snowmelt_fraction: Any = None,
                      seasonal_discharge: Mapping[str, Any] | None = None,
                      bed: str | None = None) -> str | None:
    """One sentence on a river's form, for the inspector and the gazetteer,
    or None. A braided reach's bars move in its flood season: the spring
    melt where snow feeds it, else the rains; they are sand where its bed is
    (world/hydrology.py)."""
    if morphology != "braided":
        return None
    flows = {key: float(value) for key, value in (seasonal_discharge or {}).items()
             if isinstance(value, (int, float)) and math.isfinite(float(value))}
    peak = max(flows, key=flows.get) if flows else None
    melt = isinstance(snowmelt_fraction, (int, float)) and float(snowmelt_fraction) >= 0.1
    # One message for each bar and season, so each language words its own.
    if melt or peak == "spring":
        return (Text("A braided river: its channels shift between sand bars each spring melt.")
                if bed == "sand" else
                Text("A braided river: its channels shift between gravel bars each spring melt."))
    return (Text("A braided river: its channels shift between sand bars each flood season.")
            if bed == "sand" else
            Text("A braided river: its channels shift between gravel bars each flood season."))


def _saved_water_facts(world_dir: str) -> Mapping[str, Any]:
    try:
        from .lake_facts import saved_facts
        return saved_facts(world_dir)
    except (OSError, ValueError, TypeError):
        return {"lakes": {}, "hollows": {}, "river_cells": {}}


def _read_json(path: str) -> dict[str, Any]:
    try:
        with open(path, "r", encoding="utf-8") as handle:
            value = json.load(handle)
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError, TypeError):
        return {}


def _read_shared_json(path: str) -> dict[str, Any]:
    """:func:`_read_json` for one click: the world summary (10 MB at Quick)
    is parsed once while it is unchanged and shared, read-only, between
    clicks (``manifest.shared_document``); the smaller reports are read
    afresh."""
    from .manifest import read_shared_json
    value = read_shared_json(path, {})
    return value if isinstance(value, dict) else {}


def _json_scalar(value: Any) -> Any:
    """Convert numpy values to JSON scalars and reject NaN/Infinity."""
    if isinstance(value, np.generic):
        value = value.item()
    if isinstance(value, (bool, np.bool_)):
        return bool(value)
    if isinstance(value, (int, np.integer)):
        return int(value)
    if isinstance(value, (float, np.floating)):
        value = float(value)
        return value if math.isfinite(value) else None
    return value


def _cell(data: np.lib.npyio.NpzFile, name: str, row: int, col: int,
          shape: tuple[int, int], default: Any = None, *, months: bool = False, subcell=None) -> Any:
    if name not in data.files:
        return default
    array = data[name]
    if subcell is not None and array.shape == (4,*shape):
        y,x=subcell
        bit=16*y+x
        return bool((int(array[bit//64,row,col])>>(bit%64))&1)
    if months and array.shape == (12, *shape):
        series = array[:, row, col]
        return [float(value) for value in series] if np.all(series != -9999.) else None
    if array.shape != shape:
        return default
    return _json_scalar(array[row, col])


def _round(value: Any, digits: int = 2) -> Any:
    return round(float(value), digits) if value is not None else None


def _terrain_slope(data, row, col, shape):
    if 'terrain_slope_schema' not in data.files:
        return None
    marker = np.asarray(data['terrain_slope_schema'])
    if marker.shape != () or marker.dtype.kind not in 'iu' or int(marker) != 1:
        return None
    value = _cell(data,'terrain_slope_m_m',row,col,shape)
    return (_round(value,8) if isinstance(value,(int,float)) and not isinstance(value,bool)
            and math.isfinite(value) and value >= 0 else None)


def _soil_water_reading(data: Any, row: int, col: int,
                        shape: tuple[int, int]) -> Optional[dict[str, Any]]:
    """The cell's soil-water year (world/soil_water.py), or None if unsaved.

    The year's totals are the cell's own; the seasons are read from the
    half-resolution frame cell that contains it, as the seasonal frames are.
    """
    from .soil_water import (ANNUAL_FIELDS, CAPACITY_FIELD, SEASONS, STORAGE_STEPS,
                             VERSION_FIELD)
    totals = {field[len("soil_water_"):]: _cell(data, field, row, col, shape)
              for field in ANNUAL_FIELDS}
    if any(value is None for value in totals.values()) or CAPACITY_FIELD not in data.files:
        return None
    seasons = {}
    for season in SEASONS:
        reading = {}
        for quantity in ("aet_mm", "deficit_mm", "surplus_mm", "storage"):
            name = f"soil_water_{season}_{quantity}"
            if name not in data.files:
                return None
            frame = data[name]
            fh, fw = frame.shape
            value = _json_scalar(frame[min(fh - 1, row * fh // shape[0]),
                                       min(fw - 1, col * fw // shape[1])])
            reading[quantity] = (round(float(value) / STORAGE_STEPS, 3)
                                 if quantity == "storage" else value)
        seasons[season] = reading
    pet = float(totals["pet_mm"])
    return {
        "model_version": (int(np.asarray(data.saved[VERSION_FIELD]).item())
                          if VERSION_FIELD in data.files else None),
        "capacity_mm": _round(np.asarray(data.saved[CAPACITY_FIELD]).reshape(-1)[0], 0),
        **totals,
        "evaporative_fraction": round(float(totals["aet_mm"]) / pet, 3) if pet > 0 else None,
        "seasons": seasons,
    }


def _near(data: Any, name: str, row: int, col: int,
          shape: tuple[int, int]) -> bool:
    """Whether a saved boolean field is set in this cell or one beside it."""
    if name not in data.files or data[name].shape != shape:
        return False
    # Cell by cell: the saved-field reader serves single cells from its tiles.
    field = data[name]
    return any(bool(field[y, (col + dx) % shape[1]])
               for y in range(max(0, row - 1), min(shape[0], row + 2))
               for dx in (-1, 0, 1))


def _wetland_reading(data: Any, row: int, col: int, shape: tuple[int, int],
                     biome_id: int, land_field: Optional[np.ndarray],
                     hollow: bool = False) -> Optional[dict[str, Any]]:
    """Which wetland this is and why, from the saved fields; None elsewhere."""
    from .biomes import BIOMES, explain_wetland
    if not 0 <= biome_id < len(BIOMES):
        return None
    key = BIOMES[biome_id][0]
    why = explain_wetland(
        key,
        warmest_c=_cell(data, "temp_warmest", row, col, shape),
        coldest_c=_cell(data, "temp_coldest", row, col, shape),
        annual_c=_cell(data, "temp_annual", row, col, shape),
        precip_mm=_cell(data, "precip_annual", row, col, shape),
        river=_near(data, "is_river", row, col, shape),
        lake_shore=_near(data, "lake", row, col, shape),
        coast=(land_field is not None and _coastal_land(land_field, row, col)),
        hollow=hollow)
    if why is None:
        return None
    return {"kind": key, "why": why}


def _dune_reading(data: Any, row: int, col: int,
                  shape: tuple[int, int]) -> Optional[dict[str, Any]]:
    """The dune field here, its type and which way it runs (world/dune_fields)."""
    from .dune_fields import describe
    type_id = _cell(data, "dune_type_id", row, col, shape, 0)
    if not type_id:
        return None
    return describe(int(type_id), _cell(data, "dune_drift_deg", row, col, shape),
                    _cell(data, "dune_height_m", row, col, shape))


def _own_biome_reading(biome_id):
    """An author's own biome: what it is and the climate it was drawn in."""
    from .custom_biomes import reading
    return reading(biome_id)


def _grassland_reading(biome_id):
    from .biomes import BIOMES, explain_grassland
    if not 0 <= biome_id < len(BIOMES):
        return None
    key = BIOMES[biome_id][0]
    why = explain_grassland(key)
    return {"kind": key, "why": why} if why else None


def _delta_reading(summary: Mapping[str, Any], row: int, col: int,
                   width: int) -> Optional[dict[str, Any]]:
    """Whose delta plain this cell is on, from the build's record of deltas."""
    from .deltas import at_cell, describe
    record = at_cell(summary, row, col, width)
    if record is None:
        return None
    river_id = record.get("river_id")
    current = ((summary.get("names") or {}).get("rivers") or {}).get(river_id) \
        if river_id else None
    if current:
        record["river"] = current
    return {"river_id": river_id, "river": record.get("river"),
            "entity_id": f"rivers:{river_id}" if river_id else None,
            "text": describe(record) + "."}


def _named_river(world_dir: str, summary: Mapping[str, Any], row: int, col: int,
                 width: int) -> Optional[dict[str, Any]]:
    """The named river this channel cell runs in, from the build's record of
    which river each reach belongs to (world/river_courses): above a lake it
    runs through as below it. None for a stream the world did not name."""
    from .river_courses import course_number
    rank = _saved_water_facts(world_dir).get("river_cells", {}).get(int(row) * int(width) + int(col))
    if not isinstance(rank, int):
        return None
    names = summary.get("names") or {}
    number = course_number(rank - 1, (names.get("feature_order") or {}).get("rivers"))
    name = (names.get("rivers") or {}).get(f"R{number}") if number is not None else None
    if not name:
        return None
    published = any(isinstance(item, Mapping) and item.get("rank") == number
                    for item in summary.get("rivers") or [])
    return {"river_id": f"R{number}", "name": str(name),
            "entity_id": f"rivers:R{number}" if published else None}


#: The irrigation sources of the last few archives read (by content key):
#: a gazetteer reads every settlement of one world in turn.
_IRRIGATION_SOURCES: "dict[Any, tuple]" = {}


def _irrigation_sources(data: Any, shape: tuple[int, int]) -> Optional[tuple]:
    """``decision_maps.irrigation_sources`` of this archive, and the fields
    they were read from; None where it has no rivers or lakes."""
    from .decision_maps import IRRIGATION_FIELDS, irrigation_sources
    held = getattr(data, "_irrigation_sources", None)
    if held is not None:
        return held
    key = getattr(data, "key", None)
    if key is not None and key in _IRRIGATION_SOURCES:
        return _IRRIGATION_SOURCES[key]
    if not all(name in data.files for name in ("land", "is_river", "lake")):
        return None
    names = ("land", "is_river", "lake", *IRRIGATION_FIELDS)
    fields = {name: np.asarray(data.saved[name]) for name in names if name in data.files}
    if any(value.shape != shape for value in fields.values()):
        return None
    held = (fields, irrigation_sources(fields))
    # Kept on a pinned scope's archive for its every dossier, and by content
    # for the next click on the same world.
    data._irrigation_sources = held
    if key is not None:
        if len(_IRRIGATION_SOURCES) >= 4:
            _IRRIGATION_SOURCES.pop(next(iter(_IRRIGATION_SOURCES)))
        _IRRIGATION_SOURCES[key] = held
    return held


def _settlement_name_at(summary: Mapping[str, Any], city_names: Mapping[str, Any],
                        cell: tuple[int, int]) -> Optional[str]:
    """The name of the settlement standing on this cell, if one does."""
    for prefix, group in (("C", "cradles"), ("s", "secondary_centres"), ("t", "towns")):
        for index, settlement in enumerate(summary.get(group) or [], 1):
            if (isinstance(settlement, Mapping)
                    and (settlement.get("row"), settlement.get("col")) == cell):
                return str(city_names.get(f"{prefix}{index}") or settlement.get("name") or "") or None
    return None


def _oasis_site_name(world_dir: str, cell: tuple[int, int], width: int) -> Optional[str]:
    """The named oasis landmark on or beside this cell, when the world's
    sites are already measured (never measured here, so a click stays fast)."""
    from .geosites import cached_geosites
    for site in (cached_geosites(world_dir) or {}).get("sites") or []:
        if not (isinstance(site, Mapping) and site.get("kind") == "oasis" and site.get("name")):
            continue
        try:
            drow = abs(int(site["row"]) - cell[0])
            dcol = (int(site["col"]) - cell[1]) % width
        except (KeyError, TypeError, ValueError):
            continue
        if drow <= 1 and min(dcol, width - dcol) <= 1:
            return str(site["name"])
    return None


def _farmed(nearest_km: Optional[float]) -> bool:
    """Whether a settlement farms this cell: one stands on it.

    The generator gives a settlement's fields no reach of their own. The
    irrigation reaches (decision_maps.irrigation_sources: 35 km from a
    reliable river or fresh lake, 8 km from an oasis, 15 km from a flood)
    run from the water to the cell, and a town is scored, and its dossier
    says what waters its fields, at the town's own cell
    (civilization._town_score, gazetteer). The inspector reads farming the
    same way rather than inventing a field radius around towns.
    """
    return nearest_km is not None and nearest_km <= 0.0


def _irrigation_reading(world_dir: str, summary: Mapping[str, Any], data: Any,
                        row: int, col: int, shape: tuple[int, int], radius_km: float,
                        city_names: Mapping[str, Any], *,
                        farmed: bool = False) -> Optional[dict[str, Any]]:
    """What waters the fields at this land cell, as the Agricultural calendar
    reads it (decision_maps.irrigation_classes): the kind, the share of a
    canal's water it gives, the source and a sentence naming it. None where
    nothing does.

    The calendar's reading is what the water *could* do. Only where a
    settlement stands within reach of its fields (``farmed``) does the
    sentence say fields are watered; elsewhere it says they could be. A
    world with no towns read "Irrigated from the Rasiduat-Ahr: fields are
    watered...", fields nobody had sown."""
    from .decision_maps import IRRIGATION_CREDITS, irrigation_source_at
    held = _irrigation_sources(data, shape)
    if held is None:
        return None
    fields, sources = held
    found = irrigation_source_at(fields, row, col, radius_km=radius_km, sources=sources)
    if found is None:
        return None
    kind, cell = found["kind"], (found["row"], found["col"])
    # The distance is a clause after the source (", 12 km away"); the
    # source is one message per kind of water, worded for "from" (or "on",
    # for a flood) in each language, with the river's or place's name in it.
    away = ("" if found["distance_km"] < 1.0
            else Text(", {distance} km away", distance=Figure(found['distance_km'], ",.0f")))
    river = (_named_river(world_dir, summary, cell[0], cell[1], shape[1])
             if kind != "oasis" and bool(fields["is_river"][cell]) else None)
    river_name = Text("the {river}", river=_bare_river_name(river['name'])) if river else None
    if kind == "perennial":
        name = river_name
        what = name or (Text("a fresh lake") if bool(fields["lake"][cell])
                        else Text("a river that flows all year"))
        text = (Text("Irrigated from {source}{away}: fields are watered in any season short of rain.",
                     source=what, away=away)
                if farmed else
                Text("Could be irrigated from {source}{away}: fields here would be watered in any "
                     "season short of rain. No settlement farms it yet.", source=what, away=away))
        credit = IRRIGATION_CREDITS[1]
    elif kind == "oasis":
        word = ("oasis" if "aridity" in fields and float(fields["aridity"][cell]) < 0.5
                else "spring")
        place = _settlement_name_at(summary, city_names, cell)
        name = place or _oasis_site_name(world_dir, cell, shape[1])
        if place:
            source = (Text("the oasis at {place}", place=place) if word == "oasis"
                      else Text("the spring at {place}", place=place))
        elif name:
            source = (Text("{name}, an oasis", name=name) if word == "oasis"
                      else Text("{name}, a spring", name=name))
        else:
            source = Text("an oasis") if word == "oasis" else Text("a spring")
        text = (Text("Irrigated from {source}{away}: groundwater waters its fields all year.",
                     source=source, away=away)
                if farmed else
                Text("Could be irrigated from {source}{away}: groundwater would water fields here "
                     "all year. No settlement farms it yet.", source=source, away=away))
        credit = IRRIGATION_CREDITS[2]
    else:
        name = river_name
        river_words = name or Text("an unnamed river")
        text = (Text("Seasonal flood farming on {river}{away}: crops are sown on the falling flood, "
                     "about half the water of a river that flows all year.", river=river_words, away=away)
                if farmed else
                Text("Seasonal flood farming is possible on {river}{away}: crops could be sown on the "
                     "falling flood, about half the water of a river that flows all year. "
                     "No settlement farms it yet.", river=river_words, away=away))
        credit = IRRIGATION_CREDITS[3]
    return {"kind": kind, "credit": credit, "farmed": bool(farmed),
            "source": {"row": cell[0], "col": cell[1], "distance_km": found["distance_km"],
                       "name": name, "river_id": river["river_id"] if river else None},
            "text": text}


def _bare_river_name(name: str) -> str:
    return name[4:] if name[:4].lower() == "the " else name


def _coastal_land(land: np.ndarray, row: int, col: int) -> bool:
    """Match the tides model's eight-neighbour shoreline at one cell.

    Longitude wraps; polar neighbours reflect with a half-world shift, as
    in Grid.neighbors8. Avoid constructing a whole spherical grid per click.
    """
    height, width = land.shape
    for dy in (-1, 0, 1):
        y = row + dy
        polar = y < 0 or y >= height
        y = min(height - 1, max(0, y))
        for dx in (-1, 0, 1):
            if not (dy or dx):
                continue
            x = (col + dx - (width // 2 if polar else 0)) % width
            if not land[y, x]:
                return True
    return False


def _cradle_summary(centre: Any, index: int,
                    crop_names: dict[str, str]) -> dict[str, Any] | None:
    if not isinstance(centre, dict):
        return None
    founders = [
        crop_names.get(str(crop_id), str(crop_id).replace("_", " ").title())
        for crop_id in (centre.get("founder_crops") or [])
    ]
    return {
        "id": centre.get("id"),
        "number": index + 1,
        "founder_crops": founders,
        "roles": list(centre.get("roles") or []),
        "package_strength": _round(centre.get("package_strength"), 4),
        "habitat_mosaic": _round(centre.get("habitat_mosaic"), 4),
        "latitude": _round(centre.get("latitude_deg"), 3),
        "longitude": _round(centre.get("longitude_deg"), 3),
    }


#: How many settlements a Select click within reach offers.
NEARBY_SETTLEMENTS = 3


def _point_cell(item: Mapping[str, Any], shape: tuple[int, int]) -> Optional[tuple[int, int]]:
    height, width = shape
    try:
        if item.get("row") is not None and item.get("col") is not None:
            return (min(height - 1, max(0, int(item["row"]))),
                    int(item["col"]) % width)
        lat, lon = float(item["lat"]), float(item["lon"])
    except (KeyError, TypeError, ValueError):
        return None
    if not (math.isfinite(lat) and math.isfinite(lon)):
        return None
    lon = (lon + 180.0) % 360.0 - 180.0
    return (min(height - 1, max(0, int((90.0 - lat) / 180.0 * height))),
            min(width - 1, max(0, int((lon + 180.0) / 360.0 * width))))


def _cell_anchor(cell: tuple[int, int], shape: tuple[int, int]) -> dict[str, Any]:
    height, width = shape
    return {"latitude": _round(90.0 - (cell[0] + 0.5) * 180.0 / height, 4),
            "longitude": _round(-180.0 + (cell[1] + 0.5) * 360.0 / width, 4),
            "row": int(cell[0]), "column": int(cell[1])}


def _region_cell(data: Any, fantasy_id: int, near: tuple[int, int],
                 shape: tuple[int, int]) -> Optional[tuple[int, int]]:
    """A cell of this magical region, the nearest to `near`: a region edit
    is anchored inside its footprint, and a crescent's centre can fall
    outside it. None when the region has no footprint left."""
    if "fantasy_id" not in data.files:
        return None
    field = data["fantasy_id"]
    if tuple(field.shape) != tuple(shape):
        return None
    if int(field[near]) == fantasy_id:
        return near
    # The cell reader serves single cells from tiles; a search of the
    # footprint reads the whole field, once, only when the place's own cell
    # lies outside it.
    whole = np.asarray(getattr(data, "saved", data)["fantasy_id"])
    cells = np.argwhere(whole == fantasy_id)
    if not len(cells):
        return None
    width = shape[1]
    drow = cells[:, 0] - near[0]
    dcol = (cells[:, 1] - near[1] + width // 2) % width - width // 2
    best = int(np.argmin(drow * drow + dcol * dcol))
    return int(cells[best, 0]), int(cells[best, 1])


def _landmarks_near(world_dir: str, read: Any, summary: Mapping[str, Any], data: Any,
                    cell: tuple[int, int], shape: tuple[int, int], radius_km: float,
                    reach_km: float) -> list[tuple[float, dict[str, Any]]]:
    """Places of power, story pins and held passes at the clicked cell, or
    within ``reach_km`` of it, nearest first and three at most."""
    found: list[tuple[float, dict[str, Any]]] = []

    def distance(at: tuple[int, int]) -> Optional[float]:
        away = 0.0 if at == cell else _cell_distance_km(cell, at, shape, radius_km)
        return away if away <= reach_km else None

    def away_text(km: float) -> Optional[Text]:
        return None if km <= 0 else _away(km)

    power_names = ((summary.get("names") or {}).get("powers") or {})
    for index, row in enumerate(summary.get("places_of_power") or [], 1):
        if not isinstance(row, Mapping) or not row.get("fantasy_id"):
            # Story pins and described regions have no generated footprint;
            # pins are offered from the author's own edits below.
            continue
        at = _point_cell(row, shape)
        km = distance(at) if at else None
        if km is None:
            continue
        fantasy_id = int(row["fantasy_id"])
        name = (str(power_names.get(f"P{index}") or row.get("name"))
                if power_names.get(f"P{index}") or row.get("name")
                else Text("Place of power {number}", number=index))
        region = _region_cell(data, fantasy_id, at, shape)
        feature = {
            "domain": "fantasy", "type": "magical_region", "fantasy_id": fantasy_id,
            "name": name,
            "detail": _detail(Text("Place of power"), row.get("kind") or Text("magical region"),
                              away_text(km)),
            "name_entity_id": f"powers:P{index}",
        }
        if region is None:
            # Its footprint is gone (removed, or a rebuild moved it): the name
            # can still be changed, the region cannot be reshaped.
            feature.update(id=f"fantasy:place_of_power:P{index}", anchor=_cell_anchor(at, shape),
                           actions=["select", "rename"])
        else:
            feature.update(id=f"fantasy:magical_region:{fantasy_id}:{region[0]}-{region[1]}",
                           anchor=_cell_anchor(region, shape),
                           actions=_feature_actions("place_of_power"))
        found.append((km, feature))

    # The pins' ids as the edit list gives them: an old pin saved without a
    # valid id is known there by a stable derived one, and Remove has to name
    # the same record the Applied edits list shows.
    from .edit_schema import normalise_operation
    overrides = read(os.path.join(world_dir, "overrides.json")) or {}
    for index, raw_pin in enumerate(overrides.get("custom_pois") or [], 1):
        if not isinstance(raw_pin, Mapping) or raw_pin.get("enabled") is False:
            continue
        pin = normalise_operation("custom_pois", raw_pin, index - 1)
        at = _point_cell(pin, shape)
        km = distance(at) if at else None
        if km is None:
            continue
        found.append((km, {
            "id": f"story:story_pin:{pin['id']}", "domain": "story", "type": "story_pin",
            "name": (str(pin.get("name")) if pin.get("name")
                     else Text("Story pin {number}", number=index)),
            # A pin is a landmark unless the author called it a place of magic.
            "detail": _detail(Text("Author place of magic") if pin.get("magical") else Text("Author landmark"),
                              pin.get("kind") or Text("story pin"), away_text(km)),
            "anchor": _cell_anchor(at, shape),
            "actions": _feature_actions("story_pin"),
            "applied_edit_id": str(pin["id"]),
        }))

    # A built island under the pointer is the place meant, wherever on it the
    # click falls: it is found by its own outline, not its middle.
    built_rows = {str(row.get("id")): row for row in summary.get("built_islands") or []
                  if isinstance(row, Mapping)}
    if built_rows:
        from .built_islands import built_islands, island_mask
        from .sphere import Grid
        grid = Grid(shape[1], shape[0], radius_km)
        for operation in built_islands(overrides.get("elevation_nudges") or []):
            row = built_rows.get(str(operation.get("id")))
            if row is None:
                continue
            try:
                inside = bool(island_mask(grid, operation)[cell])
            except ValueError:
                continue
            at = _point_cell(row, shape)
            km = 0.0 if inside else (distance(at) if at else None)
            if km is None:
                continue
            found.append((km, {
                "id": f"terrain:built_island:{row['id']}", "domain": "terrain",
                "type": "built_island",
                "name": str(row.get("name")) if row.get("name") else Text("Built island"),
                "detail": _detail(Text("Built island"),
                                  Text("{height} m above the sea", height=f"{float(row.get('height_m') or 0):g}"),
                                  away_text(km)),
                "anchor": _cell_anchor(at, shape) if at else None,
                "actions": _feature_actions("built_island"),
                "applied_edit_id": str(row["id"]),
                "name_entity_id": f"built:{row['id']}",
                "here": inside,
            }))

    from .held_passes import pass_names
    named_passes = pass_names(summary, shape)
    for index, row in enumerate(summary.get("passes") or [], 1):
        if not isinstance(row, Mapping):
            continue
        at = _point_cell(row, shape)
        km = distance(at) if at else None
        if km is None:
            continue
        height_m = row.get("elev_m")
        found.append((km, {
            "id": f"settlement:pass:{index}", "domain": "settlement", "type": "pass",
            "name": named_passes[index - 1] or Text("Pass {number}", number=index),
            "detail": _detail(Text("Held pass"),
                              f"{float(height_m):,.0f} m" if height_m is not None else None,
                              crossing_text(row, brief=True) if crossing(row) else None,
                              away_text(km)),
            "anchor": _cell_anchor(at, shape),
            "actions": _feature_actions("pass"),
        }))
    return sorted(found, key=lambda item: item[0])[:NEARBY_SETTLEMENTS]


def _planet_radius_km(read: Any, world_dir: str) -> float:
    try:
        radius = float((read(os.path.join(world_dir, "world_config.json")) or {})
                       .get("radius_km") or 6371.0)
    except (TypeError, ValueError):
        radius = 6371.0
    return radius if math.isfinite(radius) and radius > 0 else 6371.0


def _cell_distance_km(a: tuple[int, int], b: tuple[int, int],
                      shape: tuple[int, int], radius_km: float) -> float:
    """Great-circle distance between two cell centres, across the seam."""
    height, width = shape
    lat1 = math.radians(90.0 - (a[0] + 0.5) * 180.0 / height)
    lat2 = math.radians(90.0 - (b[0] + 0.5) * 180.0 / height)
    dlon = math.radians((b[1] - a[1]) * 360.0 / width)
    cosine = (math.sin(lat1) * math.sin(lat2)
              + math.cos(lat1) * math.cos(lat2) * math.cos(dlon))
    return radius_km * math.acos(max(-1.0, min(1.0, cosine)))


def _ground_heat(data: Any, read: Any, world_dir: str, row: int, col: int,
                 shape: tuple[int, int], latitude: float, longitude: float, biome_id: int,
                 land: bool, water_body: Optional[str]) -> tuple[Optional[dict[str, Any]], dict[str, Any]]:
    """`_ground_reading`, made once per cell inside a pinned cell scope.

    A book of dossiers (the Foundry module, the gazetteer) asks again for a
    cell several places share, and each reading runs the ground's day and
    night to a repeating cycle. Each caller gets its own copy.
    """
    memo = getattr(data, "memo", None)
    if not isinstance(memo, dict):
        return _ground_reading(data, read, world_dir, row, col, shape, latitude, longitude,
                               biome_id, land, water_body)
    key = ("ground_heat", row, col, latitude, longitude, biome_id, land, water_body)
    if key not in memo:
        memo[key] = _ground_reading(data, read, world_dir, row, col, shape, latitude,
                                    longitude, biome_id, land, water_body)
    return copy.deepcopy(memo[key])


def _ground_reading(data: Any, read: Any, world_dir: str, row: int, col: int,
                    shape: tuple[int, int], latitude: float, longitude: float, biome_id: int,
                    land: bool, water_body: Optional[str]) -> tuple[Optional[dict[str, Any]], dict[str, Any]]:
    """Midday and pre-dawn ground on open, dry land (``world.desert_ground``).

    Derived here from the saved seasonal air, the world's sun and what the
    ground is made of; nothing about it is stored with the world.
    """
    done, request = _ground_request(data, read, world_dir, row, col, shape, latitude,
                                    longitude, biome_id, land, water_body)
    if done is not None:
        return done
    from .desert_ground import cell_grounds
    return _ground_answer(cell_grounds([request])[0])


def _ground_answer(found: Any) -> tuple[Optional[dict[str, Any]], dict[str, Any]]:
    """A day-and-night reading (or the error it raised) as the inspector says it."""
    from .desert_ground import GroundCycleConvergenceError
    from .ground_forcing import ground_status
    if isinstance(found, GroundCycleConvergenceError):
        return None, ground_status('nonconverged')
    if isinstance(found, (TypeError, ValueError)):
        return None, ground_status('invalid_inputs')
    if isinstance(found, Exception):
        raise found
    return found, ground_status('available')


def prefetch_ground(scope: Any, points: Any) -> None:
    """Read the ground under many points in one batch, into ``scope``'s memo.

    A book of dossiers (the Foundry module) reads the ground under each
    place it describes, one place at a time. Asked here first for all their
    points, every rotating world's day and night is stepped together
    (``desert_ground.cell_grounds``), and each dossier then finds its
    cell's reading already made, the same reading to the bit. A point no
    dossier reads costs one cell's share of the batch; one not asked here
    is read as before.
    """
    data, read, world_dir = scope.data, scope.json, scope.world_dir
    memo = getattr(data, "memo", None)
    if not isinstance(memo, dict) or "elevation" not in data.files or data["elevation"].ndim != 2:
        return
    shape = tuple(data["elevation"].shape)
    land_field = data["land"] if "land" in data.files else None
    if land_field is not None and land_field.shape != shape:
        land_field = None
    pending: dict[tuple, dict[str, Any]] = {}
    for latitude, longitude in points:
        try:
            latitude, longitude = float(latitude), float(longitude)
        except (TypeError, ValueError):
            continue
        if not (math.isfinite(latitude) and -90.0 <= latitude <= 90.0 and math.isfinite(longitude)):
            continue
        longitude = (longitude + 180.0) % 360.0 - 180.0
        row, col, center_lat, center_lon = _cell_index(shape, latitude, longitude)
        land = bool(land_field[row, col]) if land_field is not None else False
        lake = land and bool(_cell(data, "lake", row, col, shape, False))
        water_body = "lake" if lake else (None if land else "ocean")
        biome_id = int(_cell(data, "biome_id", row, col, shape, -1))
        key = ("ground_heat", row, col, center_lat, center_lon, biome_id, land, water_body)
        if key in memo or key in pending:
            continue
        done, request = _ground_request(data, read, world_dir, row, col, shape, center_lat,
                                        center_lon, biome_id, land, water_body)
        if done is not None:
            memo[key] = done
        else:
            pending[key] = request
    if pending:
        from .desert_ground import cell_grounds
        for key, found in zip(pending, cell_grounds(list(pending.values()))):
            memo[key] = _ground_answer(found)


def _cell_index(shape: tuple[int, int], latitude: float,
                longitude: float) -> tuple[int, int, float, float]:
    """The saved cell under ``latitude/longitude`` (wrapped into [-180, 180))
    and its centre."""
    height, width = shape
    row = min(height - 1, max(0, int((90.0 - latitude) / 180.0 * height)))
    col = min(width - 1, max(0, int((longitude + 180.0) / 360.0 * width)))
    return (row, col, 90.0 - (row + 0.5) * 180.0 / height,
            -180.0 + (col + 0.5) * 360.0 / width)


def _ground_request(data: Any, read: Any, world_dir: str, row: int, col: int,
                    shape: tuple[int, int], latitude: float, longitude: float, biome_id: int,
                    land: bool, water_body: Optional[str]) -> tuple[Optional[tuple], Optional[dict[str, Any]]]:
    """What `_ground_reading` needs: its answer when no day need be stepped
    (water, shade, a fixed star, unreadable inputs), else the keyword
    arguments of ``desert_ground.cell_ground``."""
    from .ground_forcing import ground_status
    if not land or water_body:
        return (None, ground_status('water_surface')), None
    from .biomes import BIOMES
    from .desert_ground import material, OPEN_DRY_BIOMES, GroundCycleConvergenceError
    from .config import load_saved_config
    from .ground_forcing import saved_ground_forcing
    biome_key = BIOMES[biome_id][0] if 0 <= biome_id < len(BIOMES) else ""
    surface_id = int(_cell(data, "ground_surface", row, col, shape, 0) or 0)
    if material(surface_id) is None and biome_key not in OPEN_DRY_BIOMES:
        return (None, ground_status('shaded_or_wet')), None
    warm = _cell(data, "temp_warmest", row, col, shape)
    cold = _cell(data, "temp_coldest", row, col, shape)
    if warm is None or cold is None:
        return (None, ground_status('missing_climate')), None
    orbit = (read(os.path.join(world_dir, "orbital_forcing.json")).get("orbital_state")
             or {})
    try:
        config, _ = load_saved_config(read(os.path.join(world_dir, "world_config.json")))
        from .orbit import saved_illumination
        light = saved_illumination(data)
        forcing = saved_ground_forcing(config, data, orbit)
        if light["illumination_mode"] == "fixed":
            # No day to cycle through: one steady ground under the fixed star.
            from .fixed_light_ground import cell_ground as fixed_cell_ground
            ground = fixed_cell_ground(
                surface_id=surface_id, biome_key=biome_key,
                latitude_deg=latitude, longitude_deg=longitude,
                substellar_lat_deg=light["substellar_lat_deg"],
                substellar_lon_deg=light["substellar_lon_deg"],
                warmest_c=warm, coldest_c=cold,
                elevation_m=float(_cell(data, "elevation", row, col, shape, 0.0) or 0.0),
                aridity=_cell(data, "aridity", row, col, shape), forcing=forcing)
            return (ground, ground_status('available')), None
        return None, dict(
            surface_id=surface_id,
            biome_key=biome_key, latitude_deg=latitude,
            warmest_c=warm, coldest_c=cold,
            elevation_m=float(_cell(data, "elevation", row, col, shape, 0.0) or 0.0),
            aridity=_cell(data, "aridity", row, col, shape),
            day_hours=config.day_length_hours, forcing=forcing)
    except GroundCycleConvergenceError:
        return (None, ground_status('nonconverged')), None
    except (TypeError, ValueError):
        return (None, ground_status('invalid_inputs')), None


def _fixed_light(data: Any, read: Any, world_dir: str, row: int, col: int,
                 shape: tuple[int, int], latitude: float, longitude: float,
                 biome_id: int, land: bool) -> Optional[dict[str, Any]]:
    """The light band, steady ground, frost and dew of a fixed-light world.

    None on a rotating world, where the daily cycle says all of this.
    """
    from .orbit import saved_illumination
    light = saved_illumination(data)
    if light["illumination_mode"] != "fixed":
        return None
    from .biomes import BIOMES
    from .fixed_light_ground import cell_reading
    forcing = None
    if land:
        try:
            from .config import load_saved_config
            from .ground_forcing import saved_ground_forcing
            config, _ = load_saved_config(read(os.path.join(world_dir, "world_config.json")))
            orbit = (read(os.path.join(world_dir, "orbital_forcing.json")).get("orbital_state")
                     or {})
            forcing = saved_ground_forcing(config, data, orbit)
        except (TypeError, ValueError):
            forcing = None
    # A disc's star stands over its climate's latitudes (world/disc_shape.py
    # climate_lat_deg): a star over the hub stands as high at a place as
    # its climate latitude says, which its warm band may have moved.
    from .disc_shape import climate_lat_deg, is_disc
    try:
        from .config import load_saved_config
        shape_cfg, _ = load_saved_config(read(os.path.join(world_dir, "world_config.json")))
    except (TypeError, ValueError):
        shape_cfg = None
    if shape_cfg is not None and is_disc(shape_cfg):
        latitude = float(climate_lat_deg(float(latitude), shape_cfg))
    return cell_reading(
        latitude_deg=latitude, longitude_deg=longitude,
        substellar_lat_deg=light["substellar_lat_deg"],
        substellar_lon_deg=light["substellar_lon_deg"],
        radius_km=_planet_radius_km(read, world_dir), land=land,
        surface_id=int(_cell(data, "ground_surface", row, col, shape, 0) or 0),
        biome_key=BIOMES[biome_id][0] if 0 <= biome_id < len(BIOMES) else "",
        warmest_c=_cell(data, "temp_warmest", row, col, shape),
        coldest_c=_cell(data, "temp_coldest", row, col, shape),
        elevation_m=float(_cell(data, "elevation", row, col, shape, 0.0) or 0.0),
        aridity=_cell(data, "aridity", row, col, shape),
        ice_fraction=_cell(data, "ice_fraction", row, col, shape),
        forcing=forcing)


def _bio_realm_reading(table: Any, value: Any) -> Optional[dict]:
    """The realm of wild life at a land cell (world/biogeography.py)."""
    try:
        index = int(value)
    except (TypeError, ValueError):
        return None
    rows = (table or {}).get("realms") if isinstance(table, dict) else None
    if index < 0 or not rows or index >= len(rows) or not isinstance(rows[index], dict):
        return None
    row = rows[index]
    return {
        "id": index, "name": row.get("name"),
        "isolation_myr": row.get("isolation_myr"),
        "endemism": row.get("endemism"),
        "sister_realms": list(row.get("sister_names") or []),
        "text": row.get("text"),
    }


def inspect_world_cell(world_dir: str, latitude: float,
                       longitude: float, *, scope: Any = None,
                       pick_km: Optional[float] = None, include_hazards: bool = True,
                       for_dossier: bool = False) -> dict[str, Any]:
    """Return the saved classification and measurements at ``lat/lon``.

    Latitude must be in [-90, 90]. Longitude accepts any finite value and is
    wrapped into [-180, 180), matching the equirectangular map seam. Pass a
    :class:`world.cell_scope.CellScope` to inspect many cells of one world
    from one reading of it. A dossier never uses the global marine habitat
    map or the editor's selectable routes. It reads the settlement target
    and looks up its transport links by endpoint instead.

    ``pick_km`` is how far from the point a click on the map reaches: the
    Sculptor's Select tool sends what its pointer covers on screen, and every
    settlement within it is offered, nearest first. Without it only the
    settlement in the exact cell is, as before.
    """
    latitude = float(latitude)
    longitude = float(longitude)
    if not math.isfinite(latitude) or not -90.0 <= latitude <= 90.0:
        raise ValueError("latitude must be between -90 and 90 degrees")
    if not math.isfinite(longitude):
        raise ValueError("longitude must be finite")
    longitude = (longitude + 180.0) % 360.0 - 180.0

    data_path = os.path.join(world_dir, "world_data.npz")
    if not os.path.isfile(data_path):
        raise FileNotFoundError("This world has no saved cell data")

    read = scope.json if scope is not None else _read_shared_json
    with (nullcontext(scope.data) if scope is not None
          else open_cell_data(data_path)) as data:
        summary = read(os.path.join(world_dir, "world_summary.json"))
        names = summary.get("names") or {}
        realm_names = names.get("realms") or {}
        city_names = names.get("cities") or {}
        physiography = read(os.path.join(world_dir, "physiography.json"))
        natural_regions = physiography.get("regions") or []
        domestication_report = read(
            os.path.join(world_dir, "domestication.json"))
        farming_centres = domestication_report.get("centres") or []
        crop_names = {
            str(crop.get("id")): str(crop.get("name") or crop.get("id"))
            for crop in (domestication_report.get("crops") or [])
            if isinstance(crop, dict) and crop.get("id")
        }
        aquifer_report = read(os.path.join(world_dir, "aquifers.json"))
        realm_table = read(os.path.join(world_dir, "biogeographic_realms.json"))
        aquifer_bodies = aquifer_report.get("aquifers") or []

        if "elevation" not in data.files or data["elevation"].ndim != 2:
            raise ValueError("world_data.npz has no two-dimensional elevation grid")
        height, width = data["elevation"].shape
        shape = (height, width)
        row, col, center_lat, center_lon = _cell_index(shape, latitude, longitude)

        land_field = data["land"] if "land" in data.files else None
        if land_field is not None and land_field.shape != shape:
            land_field = None
        land = bool(land_field[row, col]) if land_field is not None else False
        lake = land and bool(_cell(data, "lake", row, col, shape, False))
        water_body = "lake" if lake else (None if land else "ocean")
        tidal_scope = (
            "unavailable" if land_field is None else
            "lake_unresolved" if lake else
            "ocean" if not land else
            "coastal" if _coastal_land(land_field, row, col) else "inland")
        boundary_code = int(_cell(data, "boundary_type", row, col, shape, 0))
        biome_id = int(_cell(data, "biome_id", row, col, shape, -1))
        fantasy_id = int(_cell(data, "fantasy_id", row, col, shape, 0))
        realm_id = int(_cell(data, "realm", row, col, shape, -1))
        plate_id = int(_cell(data, "plate_id", row, col, shape, -1))
        wind_u = _cell(data, "wind_u", row, col, shape)
        wind_v = _cell(data, "wind_v", row, col, shape)
        from .field_schema import CURRENT_UNITS, CURRENT_BASIS
        current_u = _cell(data, "current_u", row, col, shape)
        current_v = _cell(data, "current_v", row, col, shape)

        realm_key = f"C{realm_id + 1}" if realm_id >= 0 else None
        from .biome_author import own_label
        author_name = own_label(world_dir, biome_id)
        biome_name = (author_name if author_name is not None else
                      (Text(BIOME_NAMES[biome_id])
                       if 0 <= biome_id < len(BIOME_NAMES) else Text("Unclassified")))
        boundary_name = (_named(BOUNDARY_NAMES.get(boundary_code, "plate interior"))
                         if boundary_code else Text("plate interior"))
        bedrock_id = int(_cell(data, "bedrock_id", row, col, shape, -1))
        soil_id = int(_cell(data, "soil_id", row, col, shape, -1))
        resource_id = int(_cell(
            data, "resource_primary_id", row, col, shape, -1))
        basin_id = int(_cell(data, "drainage_basin_id", row, col, shape, 0))
        depression_id = int(_cell(data, "depression_id", row, col, shape, -1))
        lake_id = int(_cell(data, "lake_id", row, col, shape, -1))
        lake_regime_id = int(_cell(
            data, "lake_regime_id", row, col, shape, 0))
        # Every standing-water cell carries the one lake biome; the saved
        # regime says whether the water is fresh or saline.
        if lake and biome_id == BIOME_INDEX["lake"]:
            regime = LAKE_REGIME_NAMES.get(lake_regime_id)
            biome_name = (Text("Salt lake") if regime == "closed_saline" else
                          Text("Freshwater lake") if regime in {
                              "open", "closed_fresh", "small_freshwater_lake"}
                          else biome_name)
        from .home_fate import cell_reading
        fate_reading = cell_reading(world_dir, row, col, data)
        shown_biome_id = biome_id
        canopy = _cell(data, "canopy", row, col, shape)
        if fate_reading is not None:
            biome_name = fate_reading["name"] or biome_name
            shown_biome_id = fate_reading["biome_id"]
            canopy = fate_reading["canopy"]
        channel_regime_id = int(_cell(
            data, "channel_regime_id", row, col, shape, 0))
        morphology_id = int(_cell(
            data, "channel_morphology_id", row, col, shape, 0))
        bed_id = int(_cell(data, "channel_bed_id", row, col, shape, 0))
        aquifer_id = int(_cell(data, "aquifer_id", row, col, shape, -1))
        aquifer = None
        if 0 <= aquifer_id < len(aquifer_bodies):
            source_aquifer = aquifer_bodies[aquifer_id]
            if isinstance(source_aquifer, dict):
                aquifer = {
                    "id": source_aquifer.get("id"),
                    "renewable": source_aquifer.get("renewable"),
                    "supports_arid_settlement": bool(
                        source_aquifer.get("supports_arid_settlement")),
                    "area_km2": _round(
                        source_aquifer.get("area_km2"), 1),
                    "stored_water_km3": _round(
                        source_aquifer.get("stored_water_km3"), 2),
                    "annual_recharge_km3": _round(
                        source_aquifer.get("annual_recharge_km3"), 3),
                    "productivity": _round(
                        source_aquifer.get("productivity"), 4),
                    "estimated_well_yield_m3_day": _round(
                        source_aquifer.get(
                            "estimated_well_yield_m3_day"), 1),
                }
        natural_region_id = int(_cell(
            data, "physiographic_region", row, col, shape, -1))
        # The author's own regions here, and the natural region as they
        # edited it (world/own_regions.py).
        own_regions_here = []
        if os.path.isfile(os.path.join(world_dir, "own_regions.json")):
            from .own_region_maps import home_here
            from .own_regions import natural_map, regions_at
            try:
                # A region world's home map, where it reaches this cell, is
                # read on its own far finer cells (world/own_region_maps.py).
                home = home_here(world_dir, tuple(shape), row, col)
                if home is not None:
                    natural_region_id = int(home["natural"])
                    own_regions_here = home["own_regions"]
                else:
                    edited = natural_map(world_dir)
                    if edited.shape == tuple(shape):
                        natural_region_id = int(edited[row, col])
                    own_regions_here = regions_at(world_dir, row, col)
            except (OSError, ValueError, KeyError):
                pass
        natural_region = None
        if 0 <= natural_region_id < len(natural_regions):
            source_region = natural_regions[natural_region_id]
            if isinstance(source_region, dict):
                natural_region = {
                    "id": source_region.get("id"),
                    "name": source_region.get("name"),
                    "label": source_region.get("label"),
                    "landform": source_region.get("landform"),
                    "character": source_region.get("character"),
                    "area_km2": _round(source_region.get("area_km2"), 1),
                    "landmass_km2": _round(
                        source_region.get("landmass_km2"), 1),
                    "relief_m": _round(source_region.get("relief_m"), 1),
                }
        farming_potential = _cell(
            data, "farming_potential", row, col, shape)
        farming_origin_id = int(_cell(
            data, "farming_origin", row, col, shape, -1))
        wild_crop_count = _cell(
            data, "wild_crop_count", row, col, shape)
        domestication = None
        if farming_potential is not None or wild_crop_count is not None:
            first_origin = (
                _cradle_summary(
                    farming_centres[farming_origin_id], farming_origin_id,
                    crop_names)
                if 0 <= farming_origin_id < len(farming_centres) else None
            )
            local_cradle = None
            for centre_index, centre in enumerate(farming_centres):
                if (isinstance(centre, dict)
                        and centre.get("row") == row
                        and centre.get("column") == col):
                    local_cradle = _cradle_summary(
                        centre, centre_index, crop_names)
                    break
            domestication = {
                "farming_potential": _round(farming_potential, 4),
                "wild_crop_count": wild_crop_count,
                "first_origin": first_origin,
                "local_cradle": local_cradle,
                "influenced_settlement": bool(
                    domestication_report.get("influenced_hearths", False)),
            }
        koppen = None
        try:
            from .koppen import class_row, classify_saved_world
            koppen_value = _cell(data, "observed_koppen", row, col, shape)
            if koppen_value is None:
                koppen_value = int(classify_saved_world(world_dir)[row, col])
            koppen_row = class_row(koppen_value)
            if koppen_row:
                koppen = {"code": koppen_row[0], "name": _named(koppen_row[1])}
        except (FileNotFoundError, OSError, KeyError, TypeError, ValueError):
            # Seasonal frames are optional in older worlds. Their absence
            # removes only this derived reading, never the rest of inspection.
            koppen = None
        igbp_class = _cell(data, "observed_land_cover", row, col, shape)
        sea_ice = None
        if not land:
            try:
                from .sea_ice import class_row, classify_saved_world
                sea_ice_value = int(
                    classify_saved_world(world_dir)[row, col])
                sea_ice_row = class_row(sea_ice_value)
                if sea_ice_row:
                    sea_ice = {
                        "key": sea_ice_row[0], "name": _named(sea_ice_row[1]),
                    }
                else:
                    sea_ice = {
                        "key": "open", "name": Text("No sea ice"),
                    }
            except (FileNotFoundError, OSError, KeyError, TypeError,
                    ValueError):
                sea_ice = None
        marine_zone = None
        if not land and not for_dossier:
            try:
                from .marine import class_row as marine_row
                from .marine import habitats_saved_world
                row_spec = marine_row(int(habitats_saved_world(world_dir)[row, col]))
                marine_zone = ({"key": row_spec[0], "name": _named(row_spec[1])}
                               if row_spec else None)
            except (FileNotFoundError, OSError, KeyError, TypeError,
                    ValueError):
                marine_zone = None

        # The feature-aware world editor needs typed targets, not just prose
        # about the clicked cell.  These references deliberately
        # keep a geographic anchor alongside a generated feature id: rivers,
        # biome patches and physiographic regions may be re-derived after an
        # edit, while the author's chosen place must remain unambiguous.
        anchor = {
            "latitude": _round(center_lat, 4),
            "longitude": _round(center_lon, 4),
            "row": row,
            "column": col,
        }
        editable_features = []
        settlement_at_cell = None
        reach_km = float(pick_km) if pick_km is not None else 0.0
        if not math.isfinite(reach_km) or reach_km < 0:
            raise ValueError("pick_km must be a non-negative number")
        radius_km = _planet_radius_km(read, world_dir)
        nearby: list[tuple[float, dict[str, Any]]] = []
        # The nearest settlement at any distance: the place summary names it,
        # and whether it is near enough to farm here decides how the water
        # reading is worded (``_farmed``).
        nearest_settlement: Optional[dict[str, Any]] = None
        from .nations import settlement_roles
        roles = settlement_roles(summary.get("names") or {})
        for prefix, group, default_tier in (
                ("C", "cradles", "Capital"),
                ("s", "secondary_centres", "Regional centre"),
                ("t", "towns", "Town")):
            for index, settlement in enumerate(summary.get(group) or [], 1):
                if not isinstance(settlement, dict):
                    continue
                try:
                    settlement_cell = (
                        int(settlement.get("row", -1)),
                        int(settlement.get("col", -1)))
                except (TypeError, ValueError):
                    continue
                tier = roles.get(f"{prefix}{index}", default_tier)
                exact = settlement_cell == (row, col)
                # A settlement's marker covers several cells on screen, and a
                # click on it lands in a neighbour as often as not: the
                # tester's "I select exactly where a town is and it is not an
                # option". Within the pointer's reach it is offered too.
                away_km = 0.0 if exact else _cell_distance_km(
                    (row, col), settlement_cell, shape, radius_km)
                if nearest_settlement is None or away_km < nearest_settlement["distance_km"]:
                    nearest_id = f"{prefix}{index}"
                    nearest_settlement = {
                        "id": nearest_id,
                        "name": str(city_names.get(nearest_id)
                                    or settlement.get("name") or nearest_id),
                        "tier": tier, "distance_km": away_km}
                if not exact and not away_km <= reach_km:
                    continue
                place_id = f"{prefix}{index}"
                srow, scol = settlement_cell
                own_anchor = anchor if exact else {
                    "latitude": _round(90.0 - (srow + 0.5) * 180.0 / height, 4),
                    "longitude": _round(-180.0 + (scol + 0.5) * 360.0 / width, 4),
                    "row": srow, "column": scol,
                }
                nearby.append((away_km, {
                    "id": f"civilization:settlement:{place_id}",
                    "domain": "civilization",
                    "type": "settlement",
                    "name": str(city_names.get(place_id)
                                or settlement.get("name") or place_id),
                    "detail": _detail(Text(tier), settlement.get("kind") or Text("settlement"),
                                      None if exact else _away(away_km)),
                    "anchor": own_anchor,
                    "actions": _feature_actions("settlement"),
                    "role": place_id,
                    "name_entity_id": f"cities:{place_id}",
                }))
                if not exact:
                    continue
                settlement_at_cell = {
                    "id": place_id,
                    "name": str(city_names.get(place_id)
                                or settlement.get("name") or place_id),
                    "tier": tier,
                    "name_entity_id": f"cities:{place_id}",
                }
        # Landmarks within the same reach: places of power, the author's story
        # pins and held passes (a tester: "when I select exactly where a
        # landmark ... is it does not bring it up as an option to edit").
        powered = set()
        landmarks = _landmarks_near(
            world_dir, read, summary, data, (row, col), shape, radius_km, reach_km)
        for _km, feature in landmarks:
            if feature["type"] == "magical_region":
                powered.add(feature["fantasy_id"])
        # Settlements and landmarks in one list, nearest first: the one under
        # the pointer is the one meant, whichever kind it is. Three of each
        # at most, so a click on a crowded, zoomed-out map stays a short list.
        towns = sorted(nearby, key=lambda item: item[0])[:NEARBY_SETTLEMENTS]
        editable_features.extend(
            feature for _km, feature in sorted(towns + landmarks, key=lambda item: item[0]))
        try:
            from .feature_routes import _line_reaches, route_ends, route_name, routes_at_cell
            from .recipe_roads import where_from
            routes = (() if for_dossier else
                      scope.routes_at(row, col, shape) if scope is not None
                      else routes_at_cell(world_dir, row, col, shape))
            for route in routes:
                # Selection reaches a few cells either side of a route; only
                # a route whose line runs through this cell explains it.
                on_line = _line_reaches(route["path"], shape, row, col)
                if route.get("drawn"):
                    # A road or sea lane the author drew or imported:
                    # withdrawn as the applied edit it is, or redrawn with the
                    # Road tool.
                    from .route_kinds import route_label, route_noun
                    noun = route_noun(route["kind"])
                    if route["kind"] == "road" and route.get("class") not in (
                            None, "trunk", "spur", "track"):
                        noun = route_label("road", route.get("class")).lower()
                    elif route["kind"] in ("railway", "wall"):
                        # A main line, a branch line; a great wall, a sea
                        # wall, an earthwork (world/walls.py).
                        noun = route_label(route["kind"], route.get("class")).lower()
                    editable_features.append({
                        "id": route["id"],
                        "domain": "settlement",
                        "type": route["kind"],
                        "name": route_name(world_dir, route, summary=summary),
                        "detail": _detail(_drawn_route(noun, where_from(route["drawn"])),
                                          Text("author canon")),
                        "anchor": anchor,
                        "actions": _feature_actions("drawn_road"),
                        "roles": route["roles"],
                        "ends": route_ends(route, shape),
                        "applied_edit_id": route["drawn"],
                        "drawn": True,
                        "on_line": on_line,
                    })
                    continue
                editable_features.append({
                    "id": route["id"],
                    "domain": "settlement",
                    "type": route["kind"],
                    "name": route_name(world_dir, route, summary=summary),
                    "detail": (Text("Generated least-cost land route")
                               if route["kind"] == "road"
                               else Text("Generated least-cost shipping lane")),
                    "anchor": anchor,
                    "actions": _feature_actions("route"),
                    "roles": route["roles"],
                    "ends": route_ends(route, shape),
                    "on_line": on_line,
                })
        except (FileNotFoundError, OSError, KeyError, TypeError, ValueError):
            # Route sources are optional in worlds saved before deferred atlas.
            pass
        if realm_id >= 0 and land:
            realm_name = (str(realm_names.get(realm_key)) if realm_names.get(realm_key)
                          else Text("Realm {number}", number=realm_id + 1))
            editable_features.append({
                "id": f"settlement:realm:{realm_id}:{row}-{col}",
                "domain": "settlement",
                "type": "realm",
                "name": realm_name,
                "detail": Text("Connected generated realm territory"),
                "anchor": anchor,
                "actions": _feature_actions("realm"),
                "name_entity_id": f"realms:{realm_key}",
            })
        if fantasy_id > 0 and fantasy_id not in powered:
            try:
                from .feature_fantasy import fantasy_reference
                fantasy = fantasy_reference(world_dir, fantasy_id)
            except (FileNotFoundError, OSError, KeyError, TypeError, ValueError):
                fantasy = {}
            fantasy_name = (str(fantasy.get("name")) if fantasy.get("name")
                            else Text("Magical region {number}", number=fantasy_id))
            class_name = (str(fantasy.get("class_name")) if fantasy.get("class_name")
                          else Text("Generated magical region"))
            editable_features.append({
                "id": (
                    f"fantasy:magical_region:{fantasy_id}:{row}-{col}"),
                "domain": "fantasy",
                "type": "magical_region",
                "name": fantasy_name,
                "detail": class_name,
                "anchor": anchor,
                "actions": _feature_actions("magical_region"),
            })
        if bool(_cell(data, "is_river", row, col, shape, False)):
            river_key = str(basin_id) if basin_id > 0 else f"{row}-{col}"
            editable_features.append({
                "id": f"hydrology:river:{river_key}",
                "domain": "hydrology",
                "type": "river",
                "name": Text("River network"),
                "detail": (Text("Drainage basin #{basin}", basin=basin_id)
                           if basin_id > 0 else Text("Saved river channel")),
                "anchor": anchor,
                "actions": _feature_actions("river"),
            })
        if lake_id >= 0:
            editable_features.append({
                "id": f"hydrology:lake:{lake_id}",
                "domain": "hydrology",
                "type": "lake",
                "name": Text("Lake") if not bool(_cell(
                    data, "salt_pan", row, col, shape, False)) else Text("Salt pan"),
                "detail": (_named(LAKE_REGIME_NAMES[lake_regime_id]) if lake_regime_id in LAKE_REGIME_NAMES
                           else Text("standing water")),
                "anchor": anchor,
                "actions": _feature_actions("lake"),
            })
        if natural_region:
            natural_landform = str(
                natural_region.get("landform") or "region")
            natural_actions = _feature_actions(
                "relief_region" if natural_landform in {"mountains", "hills"}
                else "natural_region")
            editable_features.append({
                "id": f"terrain:region:{natural_region.get('id')}",
                "domain": "terrain",
                "type": natural_landform,
                "name": (natural_region.get("name")
                         or natural_region.get("label") or Text("Natural region")),
                "detail": natural_region.get("label") or Text("Natural region"),
                "anchor": anchor,
                "actions": natural_actions,
            })
        if biome_id >= 0:
            editable_features.append({
                "id": f"ecology:biome:{biome_id}:{row}-{col}",
                "domain": "ecology",
                "type": "biome",
                "name": biome_name,
                "detail": Text("Connected biome patch at this location"),
                "anchor": anchor,
                "actions": _feature_actions(
                    "land_biome" if land and lake_id < 0
                    else "classification"),
            })
        landmass_km2 = (natural_region.get("landmass_km2")
                        if natural_region else None)
        try:
            landmass_km2 = float(landmass_km2)
        except (TypeError, ValueError):
            landmass_km2 = None
        is_island = bool(
            land and landmass_km2 is not None
            and landmass_km2 < CONTINENT_MIN_AREA_KM2)
        editable_features.append({
            "id": f"terrain:surface:{row}-{col}",
            "domain": "terrain",
            "type": "island" if is_island else ("land" if land else "water"),
            "name": Text("Island") if is_island else (
                Text("Land surface") if land else Text("Sea floor")),
            "detail": ((Text("{area} km² connected landmass", area=Figure(landmass_km2, ",.0f"))
                        if is_island else _surface_detail(
                            _round(_cell(data, 'elevation', row, col, shape), 0), land))),
            "anchor": anchor,
            "actions": _feature_actions("island" if is_island else "surface"),
        })

        ground, ground_reading_status = _ground_heat(
            data, read, world_dir, row, col, shape, center_lat, center_lon,
            biome_id, land, water_body)
        fixed_light = _fixed_light(data, read, world_dir, row, col, shape,
                                   center_lat, center_lon, biome_id,
                                   land and not water_body)
        # Under an ice sheet: the rock pressed down by its weight and the ice
        # reaching down to it; the surface, their sum, is the saved one's
        # (world/ice_sheets.py).
        from .ice_sheets import bed_depression
        ground_m = _cell(data, "elevation", row, col, shape)
        ice_m = _cell(data, "ice_thickness_m", row, col, shape)
        if land and ground_m is not None and ice_m:
            sunk = float(bed_depression(ice_m))
            ground_m, ice_m = ground_m - sunk, ice_m + sunk
        surveyed_names = None
        point_on_lake = None
        if "observed_lake_subcells" in data.files:
            subrow=min(16*shape[0]-1,int((90-latitude)*shape[0]*16/180))%16
            subcol=int((180+longitude)*shape[1]*16/360)%16
            point_on_lake=_cell(data,"observed_lake_subcells",row,col,shape,subcell=(subrow,subcol))
        if "observed_river_name_id" in data.files:
            from .observed_names import cell_names
            surveyed_names = cell_names(shape,row,col,_cell(data,"observed_river_name_id",row,col,shape),
                (_cell(data,"observed_shore_id",row,col,shape) if point_on_lake is not False else None),land)
        result = {
            **({"observed_feature_names":surveyed_names} if surveyed_names is not None else {}),
            "schema_version": CELL_RESPONSE_SCHEMA_VERSION,
            "coordinates": {
                "latitude": _round(latitude, 4),
                "longitude": _round(longitude, 4),
                "row": row,
                "column": col,
                "cell_center_latitude": _round(center_lat, 4),
                "cell_center_longitude": _round(center_lon, 4),
                "grid_width": width,
                "grid_height": height,
            },
            "surface": {
                "kind": "water" if water_body else "land",
                "water_body": water_body,
                # Under an ice sheet, elevation_m is the ground under it,
                # pressed down by its weight (world/ice_sheets.py).
                "elevation_m": _round(ground_m, 1),
                "ice_thickness_m": _round(ice_m, 0),
                'terrain_slope_m_m': _terrain_slope(data,row,col,shape),
                "continental_crust": bool(_cell(
                    data, "continental_crust", row, col, shape, False)),
                "plate_id": plate_id if plate_id >= 0 else None,
                "boundary": {
                    "code": boundary_code,
                    "name": boundary_name,
                    "intensity": _round(_cell(
                        data, "boundary_intensity", row, col, shape), 3),
                },
                "crust_age_myr": _round(_cell(
                    data, "geologic_crust_age_myr", row, col, shape), 1),
                "crust_thickness_km": _round(_cell(
                    data, "geologic_crust_thickness_km", row, col, shape), 1),
            },
            "natural_region": natural_region,
            "own_regions": own_regions_here,
            "domestication": domestication,
            "climate": {
                "koppen": koppen,
                **({"igbp_land_cover_class": igbp_class} if igbp_class is not None and 0 < igbp_class <= 16 else {}),
                **({"monthly_temperature_c": _cell(data, "observed_temp_monthly", row, col, shape, months=True),
                    "monthly_precipitation_mm": _cell(data, "observed_precip_monthly", row, col, shape, months=True)}
                   if "observed_temp_monthly" in data.files else {}),
                "sea_ice": sea_ice,
                "marine_zone": marine_zone,
                "temperature_annual_c": _round(_cell(
                    data, "temp_annual", row, col, shape), 1),
                "temperature_warmest_c": _round(_cell(
                    data, "temp_warmest", row, col, shape), 1),
                "temperature_coldest_c": _round(_cell(
                    data, "temp_coldest", row, col, shape), 1),
                "precipitation_annual_mm": _round(_cell(
                    data, "precip_annual", row, col, shape), 0),
                "precipitation_ocean_source_mm": _round(_cell(
                    data, "precip_ocean_source_mm", row, col, shape), 0),
                "precipitation_recycled_source_mm": _round(_cell(
                    data, "precip_recycled_source_mm", row, col, shape), 0),
                "precipitation_unresolved_source_mm": _round(_cell(
                    data, "precip_unresolved_source_mm", row, col, shape), 0),
                "moisture_unresolved_fraction": _round(_cell(
                    data, "moisture_unresolved_fraction", row, col, shape), 3),
                "ice_fraction": _round(_cell(
                    data, "ice_fraction", row, col, shape), 3),
                "wind_east": _round(wind_u, 2),
                "wind_north": _round(wind_v, 2),
                "wind_speed": _round(math.hypot(wind_u, wind_v), 2)
                    if wind_u is not None and wind_v is not None else None,
                "current_units": CURRENT_UNITS if current_u is not None and current_v is not None else None,
                "current_basis": CURRENT_BASIS if current_u is not None and current_v is not None else None,
                # Historical response key: magnitude in current_units, not m/s.
                "current_speed": _round(math.hypot(current_u, current_v), 2)
                    if current_u is not None and current_v is not None else None,
                "current_east": _round(current_u, 2),
                "current_north": _round(current_v, 2),
                "sst_anomaly_c": _round(_cell(
                    data, "sst_anomaly", row, col, shape), 2),
                "ground": ground,
                "ground_status": ground_reading_status,
                "fixed_light": fixed_light,
            },
            "hydrology": {
                "terrain_repair_model": (int(np.asarray(data.saved["drainage_terrain_schema"]).item())
                                         if "drainage_terrain_schema" in data.files else None),
                "terrain_repair_m": _round(_cell(
                    data, "drainage_terrain_delta_m", row, col, shape), 3),
                "terrain_repair_protected": _cell(
                    data, "drainage_terrain_protected", row, col, shape),
                "aquifer": aquifer,
                "aquifer_id": aquifer_id if aquifer_id >= 0 else None,
                "depth_to_water_m": _round(_cell(
                    data, "depth_to_water_m", row, col, shape), 1),
                "aquifer_thickness_m": _round(_cell(
                    data, "aquifer_thickness_m", row, col, shape), 1),
                "drainage_km2": _round(_cell(
                    data, "drainage_km2", row, col, shape), 1),
                "drainage_basin_id": basin_id if basin_id > 0 else None,
                "depression_id": depression_id if depression_id >= 0 else None,
                "river": bool(_cell(data, "is_river", row, col, shape, False)),
                "named_river": (_named_river(world_dir, summary, row, col, width)
                                if _cell(data, "is_river", row, col, shape, False) else None),
                "delta": _delta_reading(summary, row, col, width) if land else None,
                # What waters the fields here: a reliable river or lake, an
                # oasis or spring, or a river's yearly flood.
                "irrigation": (_irrigation_reading(
                    world_dir, summary, data, row, col, shape, radius_km, city_names,
                    farmed=_farmed(nearest_settlement and nearest_settlement["distance_km"]))
                               if land and not lake else None),
                "river_regime_id": (
                    channel_regime_id if channel_regime_id > 0 else None),
                "river_regime": CHANNEL_REGIME_NAMES.get(
                    channel_regime_id, "none"),
                "stream_order": _cell(
                    data, "stream_order", row, col, shape),
                "channel_morphology_id": (
                    morphology_id if morphology_id > 0 else None),
                "channel_morphology": CHANNEL_MORPHOLOGY_NAMES.get(
                    morphology_id, "none"),
                "channel_bed": CHANNEL_BED_NAMES.get(bed_id) if bed_id > 0 else None,
                "mean_discharge_m3s": _round(_cell(
                    data, "discharge_mean_m3s", row, col, shape), 3),
                "minimum_discharge_m3s": _round(_cell(
                    data, "discharge_min_m3s", row, col, shape), 3),
                "peak_discharge_m3s": _round(_cell(
                    data, "discharge_peak_m3s", row, col, shape), 3),
                "seasonal_discharge_m3s": {
                    season: _round(_cell(
                        data, f"discharge_{season}_m3s", row, col, shape), 3)
                    for season in ("midwinter", "spring", "midsummer", "autumn")
                },
                "permanence_index": _round(_cell(
                    data, "permanence_index", row, col, shape), 3),
                "bankfull_width_m": _round(_cell(
                    data, "channel_width_m", row, col, shape), 2),
                "bankfull_depth_m": _round(_cell(
                    data, "channel_depth_m", row, col, shape), 2),
                "floodplain_width_km": _round(_cell(
                    data, "floodplain_width_km", row, col, shape), 2),
                "lake": lake,
                **({"observed_lake_at_point":point_on_lake} if point_on_lake is not None else {}),
                **({"observed_lake_fraction": _cell(data, "observed_lake_fraction", row, col, shape),
                    "observed_shore_id": _cell(data, "observed_shore_id", row, col, shape)}
                   if "observed_lake_fraction" in data.files else {}),
                "salt_pan": bool(_cell(data, "salt_pan", row, col, shape, False)),
                "lake_id": lake_id if lake_id >= 0 else None,
                # The settled budget behind the lake or dry hollow here.
                "lake_budget": (_saved_water_facts(world_dir)["lakes"].get(lake_id)
                                if lake_id >= 0 else None),
                "closed_hollow": _saved_water_facts(world_dir)["hollows"].get(row * width + col),
                "lake_flow_model": (int(np.asarray(data.saved["lake_routing_schema"]).item())
                                    if "lake_routing_schema" in data.files else None),
                "lake_regime_id": (
                    lake_regime_id if lake_regime_id > 0 else None),
                "lake_regime": LAKE_REGIME_NAMES.get(lake_regime_id, "none"),
                "lake_depth_m": _round(_cell(
                    data, "lake_depth_m", row, col, shape), 2),
                "lake_outlet": bool(_cell(
                    data, "lake_outlet", row, col, shape, False)),
                "runoff_annual_mm": _round(_cell(
                    data, "runoff_annual_mm", row, col, shape), 1),
                "seasonal_runoff_mm": {
                    season: _round(_cell(
                        data, f"runoff_{season}_mm", row, col, shape), 1)
                    for season in ("midwinter", "spring", "midsummer", "autumn")
                },
                "snowpack_mm": _round(_cell(
                    data, "snowpack_mm", row, col, shape), 1),
                "snowpack_initial_mm": _round(_cell(
                    data, "snowpack_initial_mm", row, col, shape), 1),
                "snow_accumulation_mm_yr": _round(_cell(
                    data, "snow_accumulation_mm_yr", row, col, shape), 1),
                "snowmelt_fraction": _round(_cell(
                    data, "snowmelt_fraction", row, col, shape), 3),
                # The water the soil carries from season to season.
                "soil_water": (_soil_water_reading(data, row, col, shape)
                               if land and not lake else None),
                "groundwater_storage_mm": _round(_cell(
                    data, "groundwater_storage_mm", row, col, shape), 1),
                "substrate_permeability": _round(_cell(
                    data, "substrate_permeability", row, col, shape), 3),
                "permafrost_fraction": _round(_cell(
                    data, "permafrost_fraction", row, col, shape), 3),
                "tidal_scope": tidal_scope,
                "tidal_range_m": _round(_cell(
                    data, "tidal_range_m", row, col, shape), 2),
                "coastal_tidal_range_m": _round(_cell(
                    data, "coastal_tidal_range_m", row, col, shape), 2),
                "intertidal_fraction": _round(_cell(
                    data, "intertidal_fraction", row, col, shape), 3),
            },
            "surface_geology": {
                **rock_cell_reading(world_dir, row, col, data),
                "bedrock_id": bedrock_id if bedrock_id >= 0 else None,
                "bedrock": (_named(BEDROCK_NAMES[bedrock_id])
                            if 0 <= bedrock_id < len(BEDROCK_NAMES) else None),
                "soil_id": soil_id if soil_id >= 0 else None,
                "soil": (_named(SOIL_NAMES[soil_id])
                         if 0 <= soil_id < len(SOIL_NAMES) else None),
                "soil_depth_m": _round(_cell(
                    data, "soil_depth_m", row, col, shape), 2),
                "fertility": _round(_cell(
                    data, "soil_fertility", row, col, shape), 3),
                "rockiness": _round(_cell(
                    data, "soil_rockiness", row, col, shape), 3),
                "drainage": _round(_cell(
                    data, "soil_drainage", row, col, shape), 3),
                "organic_carbon": _round(_cell(
                    data, "soil_organic_carbon", row, col, shape), 3),
                "surface_crust_age_myr": _round(_cell(
                    data, "surface_crust_age_myr", row, col, shape), 1),
                "flood_basalt_intensity": _round(_cell(
                    data, "igneous_province_intensity", row, col, shape), 3),
            },
            "glacial_history": {
                "legacy_intensity": _round(_cell(
                    data, "glacial_intensity", row, col, shape), 3),
                "maximum_ice_thickness_m": _round(_cell(
                    data, "glacial_maximum_ice_thickness_m", row, col, shape), 1),
                "ice_flux": _round(_cell(
                    data, "glacial_ice_flux", row, col, shape), 3),
                "erosion_m": _round(_cell(
                    data, "glacial_erosion_m", row, col, shape), 1),
                "deposition_m": _round(_cell(
                    data, "glacial_deposition_m", row, col, shape), 1),
                "lake_potential": _round(_cell(
                    data, "glacial_lake_potential", row, col, shape), 3),
                "subgrid_lakes_per_10000_km2": _round(_cell(
                    data, "glacial_lake_density_per_10000_km2", row, col, shape), 1),
            },
            "geological_resources": {
                "primary_id": resource_id if resource_id >= 0 else None,
                "primary": (_named(RESOURCE_NAMES[resource_id])
                            if 0 <= resource_id < len(RESOURCE_NAMES) else None),
                "prospectivity": _round(_cell(
                    data, "resource_prospectivity", row, col, shape), 3),
                "deposit_family_count": _cell(
                    data, "resource_diversity", row, col, shape),
                "development_potential": _round(_cell(
                    data, "resource_development_potential", row, col, shape), 3),
                "potentials": {
                    "hydrocarbons": _round(_cell(
                        data, "resource_hydrocarbons", row, col, shape), 3),
                    "coal": _round(_cell(
                        data, "resource_coal", row, col, shape), 3),
                    "iron": _round(_cell(
                        data, "resource_iron", row, col, shape), 3),
                    "banded_iron": _round(_cell(
                        data, "resource_banded_iron", row, col, shape), 3),
                    "copper": _round(_cell(
                        data, "resource_copper", row, col, shape), 3),
                    "precious_metals": _round(_cell(
                        data, "resource_precious", row, col, shape), 3),
                    "evaporites": _round(_cell(
                        data, "resource_evaporites", row, col, shape), 3),
                    "strategic_minerals": _round(_cell(
                        data, "resource_strategic", row, col, shape), 3),
                    "geothermal": _round(_cell(
                        data, "resource_geothermal", row, col, shape), 3),
                    "uranium": _round(_cell(
                        data, "resource_uranium", row, col, shape), 3),
                    "lithium": _round(_cell(
                        data, "resource_lithium", row, col, shape), 3),
                    "rare_earths": _round(_cell(
                        data, "resource_rare_earths", row, col, shape), 3),
                    "bauxite": _round(_cell(
                        data, "resource_bauxite", row, col, shape), 3),
                    "phosphate": _round(_cell(
                        data, "resource_phosphate", row, col, shape), 3),
                    "diamonds": _round(_cell(
                        data, "resource_diamonds", row, col, shape), 3),
                    "offshore_oil_and_gas": _round(_cell(
                        data, "resource_offshore_hydrocarbons", row, col, shape), 3),
                },
                "interpretation": Text("prospectivity, not proven reserves"),
            },
            "ecology": {
                "biome_id": shown_biome_id if shown_biome_id >= 0 else None,
                "biome": biome_name,
                "canopy_fraction": _round(canopy, 3),
                "aridity_index": _round(_cell(data, "aridity", row, col, shape), 3),
                "grassland": _grassland_reading(biome_id),
                "own_biome": _own_biome_reading(biome_id),
                "dunes": _dune_reading(data, row, col, shape) if land and not lake else None,
                "wetland": _wetland_reading(
                    data, row, col, shape, biome_id, land_field,
                    hollow=row * width + col in _saved_water_facts(world_dir)["hollows"]),
                "biogeographic_realm": _bio_realm_reading(
                    realm_table, _cell(data, "bio_realm", row, col, shape, -1)
                    if land and not lake else -1),
            },
            "civilization": {
                "settlement_suitability": _round(_cell(
                    data, "suitability", row, col, shape), 3),
                "realm_id": realm_id if realm_id >= 0 else None,
                "realm": realm_names.get(realm_key) if realm_key else None,
                "realm_entity_id": (
                    f"realms:{realm_key}" if realm_key else None),
                "settlement": settlement_at_cell,
                "nearest_settlement": (
                    {**nearest_settlement,
                     "distance_km": _round(nearest_settlement["distance_km"], 0)}
                    if nearest_settlement else None),
            },
            "fantasy": {
                "classification_id": fantasy_id if fantasy_id > 0 else None,
                "intensity": _round(_cell(
                    data, "fantasy_intensity", row, col, shape), 3),
            },
            "editable_features": editable_features,
        }
        # The built island this cell is part of, named in the place summary.
        built_here = next((row for row in editable_features
                           if row.get("type") == "built_island" and row.get("here")), None)
        if built_here is not None:
            result["surface"]["built_island"] = {
                "id": built_here["applied_edit_id"], "name": built_here["name"]}
        # Painted or simulated, and only when the author has painted
        # somewhere: an unpainted world does not grow this field.
        painted = _cell(data, "biome_author", row, col, shape)
        if painted is not None:
            result["ecology"]["biome_source"] = (
                Text("Painted") if int(painted) else Text("Simulated"))
        # These arrays also describe the terrain under standing water. They
        # are not observations of soil or vegetation at the water surface.
        # Mask the query response only; preserve all canonical saved fields.
        if water_body:
            result["climate"]["koppen"] = None
            result["ecology"]["canopy_fraction"] = None
            for field in ("soil_id", "soil", "soil_depth_m", "fertility",
                          "rockiness", "drainage", "organic_carbon"):
                result["surface_geology"][field] = None
        if land:
            for field in ("sea_ice", "marine_zone", "current_east",
                          "current_north", "current_speed", "current_units", "current_basis", "sst_anomaly_c"):
                result["climate"][field] = None
        if tidal_scope not in ("ocean", "coastal"):
            for field in ("tidal_range_m", "coastal_tidal_range_m",
                          "intertidal_fraction"):
                result["hydrology"][field] = None
        hydrology = result["hydrology"]
        hydrology["channel_form_note"] = channel_form_note(
            hydrology.get("channel_morphology") if hydrology.get("river") else None,
            hydrology.get("snowmelt_fraction"), hydrology.get("seasonal_discharge_m3s"),
            hydrology.get("channel_bed"))
        if include_hazards:
            try:
                from .hazard_maps import cell_hazards
                result["hazards"] = cell_hazards(world_dir, row, col)
            except (OSError, KeyError, LookupError, ValueError):
                result["hazards"] = {}
        ring_gravity = _ring_gravity(world_dir, ground_m, row, shape[0])
        if ring_gravity is not None:
            result["surface"]["ring_gravity_ms2"] = ring_gravity
        from .why_here import build_why_here
        result["why_here"] = build_why_here(result)
        return result


def _ring_gravity(world_dir: str, ground_m, row: int = 0, rows: int = 1) -> Optional[float]:
    """On a ringworld, the spin gravity at this cell's ground, m/s2: it
    weakens toward the axis, so a peak is lighter than the shore
    (world/ringworld.py ``gravity_at``). On a doughnut planet, the felt
    gravity of this cell's row round the tube (world/torus_world.py
    ``gravity_at_v``). None on any other world."""
    from .manifest import read_json
    config = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
    if config.get("world_shape") != "flat" or config.get("flat_edge") not in ("ring", "torus"):
        return None
    from .config import load_saved_config
    if config.get("flat_edge") == "torus":
        from .torus_world import place
        cfg, _report = load_saved_config(config)
        v = 2.0 * np.pi * (0.5 - (int(row) + 0.5) / max(int(rows), 1))
        return _round(place(cfg, v)["gravity_ms2"], 3)
    from .ringworld import gravity_at, properties
    cfg, _report = load_saved_config(config)
    spec = properties(cfg)
    return _round(gravity_at(max(float(ground_m or 0.0), 0.0), spec["gravity_ms2"], spec["radius_km"]), 3)


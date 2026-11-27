"""What this world means: a few measured findings about one saved world.

The decision maps (water security, growing windows, border friction,
floodplain exposure, moisture provenance) are the most surprising things the
app knows about a world, and they sit inside the map library. This module
reads the same saved fields and turns each map into one sentence about *this*
world -- a count, a share, a named place -- so the World panel can open on
findings rather than on layers.

Rules it keeps:

* **Measured, never invented.** Every number is read from ``world_data.npz``
  and the saved JSON beside it, through the decision maps' own arithmetic
  (``world.decision_maps``) wherever the map computes the quantity. Nothing
  is re-simulated. A finding whose inputs are missing is not guessed at; it
  is listed under ``considered`` with the reason.
* **Fast.** The full decision maps spend seconds on distance searches
  (nearest river, nearest border, caravan days). The findings use only the
  parts that need none -- drought exposure, the seasonal growing scores, the
  hard-ground barrier, the moisture shares -- and measure distance only at
  the handful of named places that need it. One reading of a 1440 x 720
  world takes well under 200 ms, and is kept until the archive changes.
* **Ranked for this world.** Each finding carries a ``salience``: the share
  of this world's settlements (or land, or borders) the finding touches,
  divided by the share a typical world shows (``TYPICAL_SHARE``). Above 1 it
  is more than usual here. The card shows the strongest two to four.
"""

from __future__ import annotations

import math
import os
import threading
from collections import OrderedDict
from typing import Any, Mapping, Sequence

import numpy as np

from .biomes import too_cold_to_farm_cells
from .decision_maps import (
    GROWING_WINDOW_THRESHOLD, SEASONS, _resize, drought_components,
    growing_season_scores, growing_season_temperatures, growing_slope_at,
    irrigation_credit, moisture_provenance_fields, physical_barrier_fields,
    season_weights_for, seasonal_precip_rates,
)
from .manifest import read_json, read_shared_json
from .ui_text import Figure, Text


WORLD_MEANING_SCHEMA_VERSION = 1
MAX_FINDINGS = 4
MIN_FINDINGS = 2

#: Drought exposure at or above this reads as highly exposed ground. It is the
#: top two-fifths of the map's own 0-1 drought-exposure scale.
DROUGHT_EXPOSED = 0.6
#: A natural region is "mostly" exposed when at least this share of it is.
REGION_MAJORITY = 0.5
#: Natural regions smaller than this share of the world's land are not named
#: as the headline place: a two-cell island is not what an author wants first.
REGION_MIN_LAND_SHARE = 0.005
#: A settlement with this many viable seasonal samples or fewer has a short
#: growing window.
SHORT_WINDOW = 1
#: Floodplains at least this wide (km) are named.
WIDE_FLOODPLAIN_KM = 5.0
#: Rain at least this share recycled from the land counts as land-fed. On
#: the worlds measured, a tenth of land reaches it.
RECYCLED_HIGH = 0.3
#: Hard ground on a border, named by what makes it hard: mountains (the
#: saved elevation, metres), desert (aridity below half the Koppen dry
#: threshold, the BW climates) and ice (no month above freezing).
MOUNTAIN_M = 1500.0
DESERT_ARIDITY = 0.5
ICE_WARMEST_C = 0.0

#: The share each finding's measure reaches on an ordinary world; a world at
#: the typical share scores 1.0. Read off five generated worlds (2026-10-01:
#: shares water 0.05-0.58, short growing windows 0.005-0.14, hard borders
#: 0.10-0.54, wide floodplains 0.19-0.37, land-fed rain 0.02-0.25) and
#: rounded towards an Earth-like world for water, because three of those
#: five were built to be dry. They need not be precise: they stop a kind of
#: finding that is large everywhere (towns sit on floodplains on every
#: world) from outranking one that is unusual here.
TYPICAL_SHARE = {
    "water_security": 0.20,
    "growing_window": 0.10,
    "border_friction": 0.40,
    "floodplain_exposure": 0.30,
    "moisture_provenance": 0.12,
}

TIER_NAMES = (("C", "cradles", "capital"),
              ("s", "secondary_centres", "regional centre"),
              ("t", "towns", "town"))
TIER_RANK = {"capital": 0, "regional centre": 1, "town": 2}

_FIELDS = {
    "water_security": (
        "land", "aridity", "runoff_annual_mm", "groundwater_storage_mm",
        *(f"season_{season}_precip_raw" for season in SEASONS)),
    "growing_window": (
        "land", "elevation", "is_river", "lake", "groundwater_storage_mm",
        "soil_fertility", "soil_depth_m", "soil_drainage", "soil_rockiness",
        "precip_annual", "temp_annual", "temp_warmest", "biome_id",
        *(f"season_{season}_temperature" for season in SEASONS),
        *(f"season_{season}_precip_raw" for season in SEASONS)),
    "border_friction": (
        "land", "realm", "elevation", "soil_rockiness", "aridity",
        "temp_coldest", "temp_warmest"),
    "floodplain_exposure": ("land", "floodplain_width_km"),
    "moisture_provenance": (
        "land", "precip_annual", "precip_ocean_source_mm",
        "precip_recycled_source_mm", "precip_unresolved_source_mm"),
}

#: The decision map, and the layer of it, each finding opens.
MAP_TARGETS = {
    "water_security": ("water_security", "drought_exposure",
                       Text("Water security · drought exposure")),
    "growing_window": ("agricultural_calendar", "windows",
                       Text("Agricultural calendar · viable growing windows")),
    "border_friction": ("border_trade", "border_friction",
                        Text("Border friction & trade · border friction")),
    "floodplain_exposure": ("floodplain_exposure", "floodplain_width",
                            Text("Floodplain exposure · floodplain width")),
    "moisture_provenance": ("moisture_provenance", "recycled",
                            Text("Moisture provenance · recycled share")),
}

TITLES = {
    "water_security": Text("Water security"),
    "growing_window": Text("Growing window"),
    "border_friction": Text("Border friction"),
    "floodplain_exposure": Text("Floodplains"),
    "moisture_provenance": Text("Where the rain comes from"),
}

_NUMBER_WORDS = ("no", "one", "two", "three", "four")

#: The growing-window sentence for a shortest window of none or one season,
#: by how many other settlements share it (none, one, more), one message each.
_GROWING_SHORT = {
    0: ("{name} has no viable growing season.",
        "{name} has no viable growing season; {count} other settlement has one or none.",
        "{name} has no viable growing season; {count} other settlements have one or none."),
    1: ("{name} has only one viable growing season of the four.",
        "{name} has only one viable growing season of the four; {count} other settlement "
        "has one or none.",
        "{name} has only one viable growing season of the four; {count} other settlements "
        "have one or none."),
}
#: ... and for a shortest window of two seasons or more.
_GROWING_LONG = {
    2: "{count} of {total} settlements can grow in all four seasons; the shortest window, "
       "two seasons of four, is at {name}.",
    3: "{count} of {total} settlements can grow in all four seasons; the shortest window, "
       "three seasons of four, is at {name}.",
    4: "{count} of {total} settlements can grow in all four seasons; the shortest window, "
       "four seasons of four, is at {name}.",
}
#: The border sentence by the hard ground it crosses: (all of it, a share of it).
_BORDER_THROUGH = {
    ("mountains",): (
        "The border between {first} and {second} runs about {length} km, all of it through mountains.",
        "The border between {first} and {second} runs about {length} km, {percent}% of it through mountains."),
    ("desert",): (
        "The border between {first} and {second} runs about {length} km, all of it through desert.",
        "The border between {first} and {second} runs about {length} km, {percent}% of it through desert."),
    ("ice",): (
        "The border between {first} and {second} runs about {length} km, all of it through ice.",
        "The border between {first} and {second} runs about {length} km, {percent}% of it through ice."),
    ("mountains", "desert"): (
        "The border between {first} and {second} runs about {length} km, all of it through "
        "mountains or desert.",
        "The border between {first} and {second} runs about {length} km, {percent}% of it through "
        "mountains or desert."),
    ("mountains", "ice"): (
        "The border between {first} and {second} runs about {length} km, all of it through "
        "mountains or ice.",
        "The border between {first} and {second} runs about {length} km, {percent}% of it through "
        "mountains or ice."),
    ("desert", "ice"): (
        "The border between {first} and {second} runs about {length} km, all of it through "
        "desert or ice.",
        "The border between {first} and {second} runs about {length} km, {percent}% of it through "
        "desert or ice."),
    ("mountains", "desert", "ice"): (
        "The border between {first} and {second} runs about {length} km, all of it through "
        "mountains, desert or ice.",
        "The border between {first} and {second} runs about {length} km, {percent}% of it through "
        "mountains, desert or ice."),
}

_CACHE: "OrderedDict[tuple, dict]" = OrderedDict()
_CACHE_LOCK = threading.Lock()
_CACHE_SIZE = 8


# --------------------------------------------------------------------------
# Small helpers
# --------------------------------------------------------------------------

def _percent(share: float) -> int:
    return int(round(100.0 * float(share)))


def _round_km(value: float) -> int:
    """A length to the precision its estimate deserves."""
    value = float(value)
    step = 10 if value < 1000 else 50
    return int(max(step, round(value / step) * step))


def _realm_name(names: Mapping[str, Any], value: int) -> str:
    """A realm's saved name, or its number where it has none."""
    found = names.get(f"C{value + 1}")
    return str(found) if found else Text("Realm {number}", number=value + 1)


def _cell_latlon(row: int, col: int, shape: tuple[int, int]) -> tuple[float, float]:
    height, width = shape
    return (round(90.0 - (row + 0.5) * 180.0 / height, 4),
            round(-180.0 + (col + 0.5) * 360.0 / width, 4))


def _place(name: str, kind: str, row: int, col: int,
           shape: tuple[int, int], detail: str = "") -> dict[str, Any]:
    latitude, longitude = _cell_latlon(row, col, shape)
    return {"name": name, "kind": kind, "detail": detail,
            "row": int(row), "col": int(col),
            "latitude": latitude, "longitude": longitude}


def _area_weights(shape: tuple[int, int]) -> np.ndarray:
    """Relative cell areas of an equirectangular grid (cos latitude)."""
    height, width = shape
    latitudes = np.deg2rad(90.0 - (np.arange(height) + 0.5) * 180.0 / height)
    return np.repeat(np.cos(latitudes)[:, None], width, axis=1)


def _settlements(summary: Mapping[str, Any],
                 shape: tuple[int, int]) -> list[dict[str, Any]]:
    """Every saved settlement with its display name, tier and cell.

    Ids and names follow the cell inspector (C1.., s1.., t1.. in
    ``names.cities``), so a place named here is the place it shows.
    """
    names = (summary.get("names") or {}).get("cities") or {}
    height, width = shape
    rows: list[dict[str, Any]] = []
    for prefix, group, tier in TIER_NAMES:
        for index, place in enumerate(summary.get(group) or [], 1):
            if not isinstance(place, Mapping):
                continue
            try:
                row, col = int(place["row"]), int(place["col"])
            except (KeyError, TypeError, ValueError):
                continue
            if not (0 <= row < height):
                continue
            place_id = f"{prefix}{index}"
            rows.append({
                "id": place_id,
                "name": str(names.get(place_id) or place.get("name") or place_id),
                "tier": tier,
                "row": row, "col": col % width,
                "suitability": float(place.get("suitability") or 0.0),
            })
    return rows


def _by_importance(settlements: Sequence[Mapping[str, Any]], key) -> list:
    """Capitals before regional centres before towns, then by ``key``."""
    return sorted(settlements,
                  key=lambda place: (TIER_RANK.get(place["tier"], 3), key(place)))


def _named_region(regions: Sequence[Any], index: int) -> tuple[str, Mapping]:
    region = regions[index] if 0 <= index < len(regions) else {}
    region = region if isinstance(region, Mapping) else {}
    found = region.get("name") or region.get("label")
    name = str(found) if found else Text("an unnamed region")
    return name, region


def _region_focus(region_index: int, region_grid: np.ndarray,
                  mask: np.ndarray, region: Mapping[str, Any],
                  shape: tuple[int, int]) -> tuple[int, int]:
    """The cell of a region's ``mask`` nearest the region's centroid."""
    cells = np.argwhere((region_grid == region_index) & mask)
    if not len(cells):
        cells = np.argwhere(region_grid == region_index)
    centroid = region.get("centroid") or {}
    try:
        lat = float(centroid["latitude_deg"])
        lon = float(centroid["longitude_deg"])
    except (KeyError, TypeError, ValueError):
        return int(cells[0][0]), int(cells[0][1])
    height, width = shape
    target_row = (90.0 - lat) / 180.0 * height
    target_col = (lon + 180.0) / 360.0 * width
    d_col = np.abs(cells[:, 1] - target_col)
    d_col = np.minimum(d_col, width - d_col) * np.cos(np.deg2rad(lat))
    best = int(np.argmin((cells[:, 0] - target_row) ** 2 + d_col ** 2))
    return int(cells[best][0]), int(cells[best][1])


def _unit_vectors(rows: np.ndarray, cols: np.ndarray,
                  shape: tuple[int, int]) -> np.ndarray:
    height, width = shape
    lat = np.deg2rad(90.0 - (rows + 0.5) * (180.0 / height))
    lon = np.deg2rad(-180.0 + (cols + 0.5) * (360.0 / width))
    return np.stack([np.cos(lat) * np.cos(lon), np.cos(lat) * np.sin(lon),
                     np.sin(lat)], axis=-1)


def distance_to_mask_km(mask: np.ndarray, rows: np.ndarray, cols: np.ndarray,
                        radius_km: float) -> np.ndarray:
    """Great-circle km from each given cell to the nearest ``mask`` cell.

    The map measures the same distance for every cell with
    ``sphere.jump_flood_distance`` (nearest by unit-vector dot product);
    for a few hundred named places a direct search finds the same nearest
    cell and is far cheaper than transforming the whole grid.
    """
    shape = mask.shape
    targets = np.argwhere(mask)
    if not len(targets):
        return np.full(len(rows), math.pi * radius_km)
    target_xyz = _unit_vectors(targets[:, 0], targets[:, 1], shape)
    place_xyz = _unit_vectors(np.asarray(rows), np.asarray(cols), shape)
    best = np.empty(len(place_xyz))
    for start in range(0, len(place_xyz), 32):
        dots = target_xyz @ place_xyz[start:start + 32].T
        best[start:start + 32] = dots.max(axis=0)
    return np.arccos(np.clip(best, -1.0, 1.0)) * radius_km


# --------------------------------------------------------------------------
# The findings. Each returns the sentence, the share it rests on and the
# place it is about -- or {"skip": reason}.
# --------------------------------------------------------------------------

def _water_security(ctx: "_Reading") -> dict[str, Any]:
    shape, land, weights = ctx.shape, ctx.land, ctx.weights
    exposure = drought_components(ctx.fields, shape)["drought_exposure"]
    exposed = land & (exposure >= DROUGHT_EXPOSED)
    land_share = float(weights[exposed].sum() / max(weights[land].sum(), 1e-9))
    towns = ctx.settlements
    exposed_towns = [place for place in towns
                     if exposed[place["row"], place["col"]]]
    town_share = len(exposed_towns) / len(towns) if towns else 0.0
    if not exposed.any():
        return {"skip": "no ground reaches high drought exposure"}

    def driest(places):
        return _by_importance(
            places, lambda place: -float(exposure[place["row"], place["col"]]))[0]

    mostly: list[tuple[float, float, int]] = []
    if ctx.region_grid is not None:
        area, total = ctx.region_sums(exposed.astype(float))
        world_area = max(float(area.sum()), 1e-9)
        for index in np.nonzero(area > 0)[0]:
            share = float(total[index] / area[index])
            if (share >= REGION_MAJORITY
                    and area[index] / world_area >= REGION_MIN_LAND_SHARE):
                mostly.append((float(area[index]), share, int(index)))
    # The largest region that is mostly exposed is the headline: a small
    # basin at 100% says less about a world than a great plain at 70%.
    mostly.sort(reverse=True)
    evidence = {
        "exposed_land_share": round(land_share, 4),
        "exposed_settlements": len(exposed_towns),
        "settlements": len(towns),
        "regions_mostly_exposed": len(mostly),
        "threshold": DROUGHT_EXPOSED,
    }
    detail = (Text("{count} of {total} settlements stand on highly drought-exposed ground.",
                   count=len(exposed_towns), total=len(towns)) if towns else "")
    if mostly:
        _area, share, index = mostly[0]
        name, region = _named_region(ctx.regions, index)
        count = len(mostly)
        if count == 1:
            sentence = Text("{name} is mostly drought-exposed: {percent}% of its land.",
                            name=name, percent=_percent(share))
        else:
            sentence = Text("{count} natural regions are mostly drought-exposed; "
                            "the largest, {name}, is {percent}% exposed.",
                            count=count, name=name, percent=_percent(share))
        inside = [place for place in exposed_towns
                  if ctx.region_grid[place["row"], place["col"]] == index]
        if inside:
            town = driest(inside)
            focus = _place(town["name"], "settlement", town["row"], town["col"],
                           shape, Text("In {name}, on drought-exposed ground", name=name))
        else:
            cell = _region_focus(index, ctx.region_grid, exposed, region, shape)
            focus = _place(name, "natural_region", *cell, shape,
                           Text("{percent}% of its land drought-exposed", percent=_percent(share)))
        evidence["region"] = {"name": name, "exposed_share": round(share, 4)}
    elif exposed_towns:
        town = driest(exposed_towns)
        sentence = Text("{count} of {total} settlements stand on highly drought-exposed "
                        "ground, {name} among them.",
                        count=len(exposed_towns), total=len(towns), name=town["name"])
        detail = ""
        focus = _place(town["name"], "settlement", town["row"], town["col"],
                       shape, Text("On highly drought-exposed ground"))
    else:
        rows, cols = np.nonzero(exposed)
        pick = int(np.argmax(exposure[rows, cols]))
        sentence = Text("{percent}% of the land is highly drought-exposed, and no "
                        "settlement stands on it.", percent=_percent(land_share))
        detail = ""
        focus = _place(Text("The most drought-exposed ground"), "cell",
                       int(rows[pick]), int(cols[pick]), shape)
    return {
        "sentence": sentence, "detail": detail,
        "share": max(land_share, town_share),
        "share_basis": ("the larger of the land and the settlements on highly "
                        "drought-exposed ground"),
        "place": focus, "evidence": evidence,
        "why": {"kind": "climate", "label": Text("Why is it dry here?")},
    }


def _growing_window(ctx: "_Reading") -> dict[str, Any]:
    towns = ctx.settlements
    if not towns:
        return {"skip": "no settlements to measure"}
    shape, fields = ctx.shape, ctx.fields
    rows = np.array([place["row"] for place in towns])
    cols = np.array([place["col"] for place in towns])

    def at(name: str) -> np.ndarray:
        return fields[name][rows, cols]

    from .grid_sampling import linear_grid
    def rain_at(season: str) -> np.ndarray:
        # Match growing_conditions without changing other findings' recipes.
        return linear_grid(ctx.saved_fields[f"season_{season}_precip_raw"], shape)[rows, cols]

    water = (np.asarray(fields["is_river"], dtype=bool)
             | np.asarray(fields["lake"], dtype=bool))
    distance_km = distance_to_mask_km(water, rows, cols, ctx.radius_km)
    # The seasons' one shared reading, as the map and its dossier read them.
    temperatures = growing_season_temperatures(ctx.saved_fields, shape)
    scores = growing_season_scores(
        temperatures=np.stack([values[rows, cols] for values in temperatures]),
        precipitation=seasonal_precip_rates(
            np.stack([rain_at(s) for s in SEASONS]),
            at("precip_annual"), ctx.season_weights),
        fertility=at("soil_fertility"), depth_m=at("soil_depth_m"),
        drainage=at("soil_drainage"), rockiness=at("soil_rockiness"),
        slope=growing_slope_at(fields["elevation"], rows, cols, ctx.radius_km),
        groundwater_mm=at("groundwater_storage_mm"),
        surface_access=np.exp(-distance_km / 250.0),
        too_cold=too_cold_to_farm_cells(at("temp_warmest"), at("biome_id")),
        # Fields watered by a reliable river, fresh lake, oasis, spring or
        # flooding river, as the map reads them.
        irrigated=irrigation_credit(ctx.saved_fields, radius_km=ctx.radius_km)[rows, cols])["scores"]
    windows = np.sum(scores >= GROWING_WINDOW_THRESHOLD, axis=0).astype(int)
    shortest = int(windows.min())
    short = int(np.sum(windows <= SHORT_WINDOW))
    year_round = int(np.sum(windows == 4))
    candidates = [place for place, count in zip(towns, windows)
                  if count == shortest]
    pick = _by_importance(candidates, lambda place: -place["suitability"])[0]
    if shortest <= SHORT_WINDOW:
        rest = short - 1
        # One message for each way the sentence goes, so every language
        # words its own count and agreement.
        sentence = Text(_GROWING_SHORT[shortest][min(max(rest, 0), 2)],
                        name=pick["name"], count=rest)
        detail = Text("{count} of {total} settlements can grow in all four seasons.",
                      count=year_round, total=len(towns))
    else:
        sentence = Text(_GROWING_LONG[shortest], count=year_round,
                        total=len(towns), name=pick["name"])
        detail = ""
    return {
        "sentence": sentence, "detail": detail,
        "share": short / len(towns),
        "share_basis": (f"settlements with {_NUMBER_WORDS[SHORT_WINDOW]} "
                        "viable season or none"),
        "place": _place(pick["name"], "settlement", pick["row"], pick["col"],
                        shape, Text("{count} of 4 seasons viable", count=shortest)),
        "evidence": {
            "shortest_window": shortest,
            "short_window_settlements": short,
            "year_round_settlements": year_round,
            "settlements": len(towns),
            "threshold": GROWING_WINDOW_THRESHOLD,
        },
        "why": {"kind": "climate",
                "label": (Text("Why so short here?") if shortest <= SHORT_WINDOW
                          else Text("Why is this the shortest?"))},
    }


def _border_edges(realm: np.ndarray, owned: np.ndarray,
                  radius_km: float) -> dict[str, np.ndarray]:
    """Every cell side two different realms share on land.

    East neighbours (longitude wraps) share a north-south side; south
    neighbours share an east-west side on the parallel between them.
    """
    height, width = realm.shape
    dlat_km = math.pi * radius_km / height
    row_dlon_km = (2.0 * math.pi * radius_km / width) * np.cos(
        np.deg2rad(90.0 - (np.arange(height) + 0.5) * (180.0 / height)))
    east_realm = np.roll(realm, -1, axis=1)
    east = owned & np.roll(owned, -1, axis=1) & (realm != east_realm)
    er, ec = np.nonzero(east)
    south = np.zeros_like(owned)
    south[:-1] = owned[:-1] & owned[1:] & (realm[:-1] != realm[1:])
    sr, sc = np.nonzero(south)
    return {
        "rows": np.concatenate([er, sr]),
        "cols": np.concatenate([ec, sc]),
        "other_rows": np.concatenate([er, sr + 1]),
        "other_cols": np.concatenate([(ec + 1) % width, sc]),
        "side_km": np.concatenate([
            np.full(len(er), dlat_km),
            0.5 * (row_dlon_km[sr] + row_dlon_km[np.minimum(sr + 1, height - 1)]),
        ]),
    }


def _border_friction(ctx: "_Reading") -> dict[str, Any]:
    shape, land, fields = ctx.shape, ctx.land, ctx.fields
    realm = np.asarray(fields["realm"]).astype(np.int64)
    owned = land & (realm >= 0)
    realm_count = int(len(np.unique(realm[owned])))
    if realm_count < 2:
        return {"skip": "fewer than two realms"}
    edges = _border_edges(realm, owned, ctx.radius_km)
    if not len(edges["rows"]):
        return {"skip": "no two realms share a land border"}
    r0, c0 = edges["rows"], edges["cols"]
    r1, c1 = edges["other_rows"], edges["other_cols"]
    a = np.minimum(realm[r0, c0], realm[r1, c1])
    b = np.maximum(realm[r0, c0], realm[r1, c1])
    # A staircase of cell sides overstates a border's length by 4/pi on
    # average over orientations; the correction makes "about" honest.
    length = edges["side_km"] * (math.pi / 4.0)
    elevation, aridity = fields["elevation"], fields["aridity"]
    warmest = fields["temp_warmest"]
    kinds = {
        "mountains": (np.maximum(elevation[r0, c0], elevation[r1, c1])
                      >= MOUNTAIN_M),
        "desert": (np.minimum(aridity[r0, c0], aridity[r1, c1])
                   < DESERT_ARIDITY),
        "ice": (np.maximum(warmest[r0, c0], warmest[r1, c1])
                <= ICE_WARMEST_C),
    }
    hard = kinds["mountains"] | kinds["desert"] | kinds["ice"]
    pair_key = a * (int(realm.max()) + 2) + b
    keys, inverse = np.unique(pair_key, return_inverse=True)
    pair_length = np.bincount(inverse, weights=length)
    pair_hard = np.bincount(inverse, weights=length * hard)
    best = int(np.argmax(pair_hard)) if pair_hard.max() > 0 else int(
        np.argmax(pair_length))
    first, second = divmod(int(keys[best]), int(realm.max()) + 2)
    names = (ctx.summary.get("names") or {}).get("realms") or {}
    name_a = _realm_name(names, first)
    name_b = _realm_name(names, second)
    total_length = float(pair_length.sum())
    world_hard = float(pair_hard.sum() / max(total_length, 1e-9))
    pair_share = float(pair_hard[best] / max(pair_length[best], 1e-9))
    mine = inverse == best
    present = [kind for kind, mask in kinds.items()
               if float((length * (mask & mine)).sum())
               >= 0.1 * float(pair_length[best])]
    length_km = f"{_round_km(pair_length[best]):,}"
    if pair_share > 0 and present:
        whole, part = _BORDER_THROUGH[tuple(present)]
        sentence = (Text(whole, first=name_a, second=name_b, length=length_km)
                    if pair_share >= 0.995 else
                    Text(part, first=name_a, second=name_b, length=length_km,
                         percent=_percent(pair_share)))
    else:
        sentence = Text("The border between {first} and {second} runs about "
                        "{length} km over open ground.",
                        first=name_a, second=name_b, length=length_km)
    detail = Text("{percent}% of all land borders between {count} realms cross "
                  "mountains, desert or ice.", percent=_percent(world_hard), count=realm_count)
    # The most telling cell: where the border-friction map's own physical
    # barrier is highest along this border.
    barrier = physical_barrier_fields(fields, shape, ctx.radius_km)[
        "physical_barrier"]
    cells_r = np.concatenate([r0[mine], r1[mine]])
    cells_c = np.concatenate([c0[mine], c1[mine]])
    hardest = int(np.argmax(barrier[cells_r, cells_c]))
    return {
        "sentence": sentence, "detail": detail, "share": world_hard,
        "share_basis": "the share of all land-border length through mountains, desert or ice",
        "place": _place(Text("{first} – {second}", first=name_a, second=name_b), "border",
                        int(cells_r[hardest]), int(cells_c[hardest]), shape,
                        Text("The hardest ground on this border")),
        "evidence": {
            "pair": [name_a, name_b],
            "pair_length_km": round(float(pair_length[best]), 1),
            "pair_hard_share": round(pair_share, 4),
            "pair_hard_kinds": present,
            "world_hard_share": round(world_hard, 4),
            "border_length_km": round(total_length, 1),
            "realms": realm_count,
            "mountain_m": MOUNTAIN_M,
            "desert_aridity": DESERT_ARIDITY,
        },
        "why": {"kind": "cell", "section": "cell-section-ground",
                "label": Text("What is the ground here?")},
    }


def _floodplain_exposure(ctx: "_Reading") -> dict[str, Any]:
    towns = ctx.settlements
    if not towns:
        return {"skip": "no settlements to measure"}
    width_km = ctx.fields["floodplain_width_km"]
    widths = {place["id"]: float(width_km[place["row"], place["col"]])
              for place in towns}
    wide = [place for place in towns
            if widths[place["id"]] >= WIDE_FLOODPLAIN_KM]
    if not wide:
        return {"skip": "no settlement sits on a floodplain "
                        f"{WIDE_FLOODPLAIN_KM:g} km wide"}
    # The widest floodplain under the most important settlement on one.
    pick = _by_importance(wide, lambda place: -widths[place["id"]])[0]
    widest = max(wide, key=lambda place: widths[place["id"]])
    sentence = Text("{count} of {total} settlements sit on floodplains wider than "
                    "{threshold} km; {name}'s is {width} km across.",
                    count=len(wide), total=len(towns), threshold=f"{WIDE_FLOODPLAIN_KM:g}",
                    name=pick["name"], width=Figure(widths[pick['id']], ".0f"))
    detail = ("" if widest is pick else
              Text("The widest, under {name}, is {width} km.",
                   name=widest["name"], width=Figure(widths[widest['id']], ".0f")))
    return {
        "sentence": sentence, "detail": detail,
        "share": len(wide) / len(towns),
        "share_basis": ("settlements on floodplains at least "
                        f"{WIDE_FLOODPLAIN_KM:g} km wide"),
        "place": _place(pick["name"], "settlement", pick["row"], pick["col"],
                        ctx.shape,
                        Text("Floodplain {width} km wide", width=Figure(widths[pick['id']], ".0f"))),
        "evidence": {
            "wide_floodplain_settlements": len(wide),
            "settlements": len(towns),
            "place_width_km": round(widths[pick["id"]], 1),
            "widest_km": round(widths[widest["id"]], 1),
            "threshold_km": WIDE_FLOODPLAIN_KM,
        },
        "why": {"kind": "cell", "section": "cell-section-water",
                "label": Text("Where does its water come from?")},
    }


def _moisture_provenance(ctx: "_Reading") -> dict[str, Any]:
    shape, land, weights = ctx.shape, ctx.land, ctx.weights
    if ctx.region_grid is None:
        return {"skip": "no natural regions to name"}
    recycled = moisture_provenance_fields(ctx.fields)["moisture_recycled_share"]
    recycled = np.nan_to_num(np.asarray(recycled, dtype=float), nan=0.0)
    fed = land & (recycled >= RECYCLED_HIGH)
    land_share = float(weights[fed].sum() / max(weights[land].sum(), 1e-9))
    towns = ctx.settlements
    fed_towns = [place for place in towns if fed[place["row"], place["col"]]]
    area, total = ctx.region_sums(recycled)
    world_area = max(float(area.sum()), 1e-9)
    eligible = (area > 0) & (area / world_area >= REGION_MIN_LAND_SHARE)
    if not eligible.any():
        return {"skip": "no natural region large enough to name"}
    mean = np.where(eligible, total / np.maximum(area, 1e-9), -1.0)
    index = int(np.argmax(mean))
    share = float(mean[index])
    name, region = _named_region(ctx.regions, index)
    sentence = Text("Over {name}, {percent}% of the rain falls from moisture the "
                    "land itself gave back.", name=name, percent=_percent(share))
    detail = (Text("{count} of {total} settlements get at least {percent}% of their "
                   "rain that way.", count=len(fed_towns), total=len(towns),
                   percent=_percent(RECYCLED_HIGH))
              if towns else "")
    inside = [place for place in towns
              if ctx.region_grid[place["row"], place["col"]] == index]
    if inside:
        town = _by_importance(
            inside, lambda place: -float(recycled[place["row"], place["col"]]))[0]
        focus = _place(town["name"], "settlement", town["row"], town["col"],
                       shape, Text("In {name}", name=name))
    else:
        cell = _region_focus(index, ctx.region_grid, fed, region, shape)
        focus = _place(name, "natural_region", *cell, shape,
                       Text("{percent}% of its rain recycled", percent=_percent(share)))
    return {
        "sentence": sentence, "detail": detail, "share": land_share,
        "share_basis": (f"the land where at least {_percent(RECYCLED_HIGH)}% "
                        "of the rain is recycled from the land"),
        "place": focus,
        "evidence": {
            "region": name,
            "region_recycled_share": round(share, 4),
            "land_fed_share": round(land_share, 4),
            "land_fed_settlements": len(fed_towns),
            "settlements": len(towns),
            "threshold": RECYCLED_HIGH,
        },
        "why": {"kind": "climate", "label": Text("Where does this rain come from?")},
    }


FINDERS = {
    "water_security": _water_security,
    "growing_window": _growing_window,
    "border_friction": _border_friction,
    "floodplain_exposure": _floodplain_exposure,
    "moisture_provenance": _moisture_provenance,
}


# --------------------------------------------------------------------------
# Reading and ranking
# --------------------------------------------------------------------------

#: Saved fields that are classes or masks: never interpolated.
_CATEGORICAL = {"land", "realm", "physiographic_region", "is_river", "lake", "biome_id"}


class _Fields(Mapping):
    """Saved fields on the land grid, resized the way the maps resize them.

    A field saved coarser than the land grid (the seasonal samples are kept
    at half resolution) is grown with the decision maps' own ``_resize``,
    once, so every finding that reads it reads the same values the map
    draws.
    """

    def __init__(self, saved: Mapping[str, np.ndarray], shape: tuple[int, int]):
        self._saved = saved
        self._shape = shape
        self._ready: dict[str, np.ndarray] = {}

    def __getitem__(self, name: str) -> np.ndarray:
        if name not in self._ready:
            raw = np.asarray(self._saved[name])
            if name in _CATEGORICAL:
                if raw.shape != self._shape:
                    raise ValueError(f"{name} does not match the land grid")
                self._ready[name] = raw
            else:
                self._ready[name] = _resize(raw, self._shape)
        return self._ready[name]

    def prepare(self, names: Sequence[str]) -> None:
        """Grow every coarse field now, four at a time.

        Pillow's resampling and NumPy's conversions release the interpreter
        lock, so the eight half-resolution seasonal fields cost about a
        quarter of what one-after-another would.
        """
        from concurrent.futures import ThreadPoolExecutor

        wanted = [name for name in names
                  if name in self._saved and name not in self._ready]
        with ThreadPoolExecutor(max_workers=4) as pool:
            for name, value in zip(wanted, pool.map(self.__getitem__, wanted)):
                self._ready[name] = value

    def __iter__(self):
        return iter(self._saved)

    def __len__(self) -> int:
        return len(self._saved)

    def __contains__(self, name: object) -> bool:
        return name in self._saved


class _Reading:
    """One world's saved fields and JSON, read once for every finding."""

    def __init__(self, fields: Mapping[str, np.ndarray],
                 summary: Mapping[str, Any], regions: Sequence[Any],
                 radius_km: float, season_weights: np.ndarray | None = None):
        land = np.asarray(fields["land"], dtype=bool)
        if land.ndim != 2 or min(land.shape) < 1:
            raise ValueError("the land field must be two-dimensional")
        self.land = land
        self.shape = land.shape
        self.saved_fields = fields
        self.fields = _Fields(fields, self.shape)
        self.summary = summary
        self.weights = _area_weights(self.shape)
        self.radius_km = float(radius_km)
        self.season_weights = season_weights
        self.regions = list(regions or [])
        grid = fields.get("physiographic_region")
        self.region_grid = (np.asarray(grid) if grid is not None and self.regions
                            and np.asarray(grid).shape == self.shape else None)
        self.settlements = _settlements(summary, self.shape)
        self._region_ids = None
        if self.region_grid is not None:
            count = len(self.regions)
            ids = self.region_grid[self.land].astype(np.int64)
            keep = (ids >= 0) & (ids < count)
            self._region_ids = (ids[keep], keep, self.weights[self.land][keep])

    def region_sums(self, values: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """Land area per natural region and the area-weighted sum of
        ``values`` over it, indexed by region number."""
        count = len(self.regions)
        ids, keep, weights = self._region_ids
        area = np.bincount(ids, weights=weights, minlength=count)
        total = np.bincount(ids, weights=weights * np.asarray(
            values)[self.land][keep], minlength=count)
        return area, total


def rank_findings(candidates: Sequence[Mapping[str, Any]], *,
                  limit: int = MAX_FINDINGS,
                  minimum: int = MIN_FINDINGS) -> list[dict[str, Any]]:
    """Order measured findings by salience and choose the card's few.

    A finding is shown when it reaches at least half its typical share
    (salience >= 0.5), strongest first, up to ``limit``. If fewer than
    ``minimum`` clear that bar, the strongest of the rest fill the card to
    ``minimum`` so an ordinary world still says something true about itself.
    Ties go to the order of ``FINDERS``, which is fixed.
    """
    order = {kind: index for index, kind in enumerate(FINDERS)}
    measured = sorted(
        (dict(row) for row in candidates if row.get("sentence")),
        key=lambda row: (-float(row.get("salience") or 0.0),
                         order.get(row.get("id"), len(order))))
    shown = [row for row in measured
             if float(row.get("salience") or 0.0) >= 0.5][:limit]
    for row in measured:
        if len(shown) >= minimum:
            break
        if row not in shown:
            shown.append(row)
    return shown


def measure_world(fields: Mapping[str, np.ndarray],
                  summary: Mapping[str, Any], regions: Sequence[Any], *,
                  radius_km: float = 6371.0,
                  season_weights: np.ndarray | None = None) -> dict[str, Any]:
    """Every finding this world's saved data supports, measured and ranked."""
    from concurrent.futures import ThreadPoolExecutor

    reading = _Reading(fields, summary, regions, radius_km, season_weights)
    reading.fields.prepare(needed_fields())
    candidates: list[dict[str, Any]] = []
    considered: list[dict[str, Any]] = []

    def run(kind: str) -> dict[str, Any]:
        missing = [name for name in _FIELDS[kind] if name not in fields]
        if missing:
            return {"skip": "not saved in this world: " + ", ".join(missing)}
        try:
            return FINDERS[kind](reading)
        except (KeyError, ValueError, IndexError, TypeError) as exc:
            return {"skip": f"could not be measured: {exc}"}

    # The finders only read the prepared fields, and their array work
    # releases the interpreter lock, so they measure side by side.
    # Each finder reads the world's own biomes (world/custom_biomes.py).
    from .custom_biomes import carried
    with ThreadPoolExecutor(max_workers=len(FINDERS)) as pool:
        results = dict(zip(FINDERS, pool.map(carried(run), FINDERS)))
    for kind, result in results.items():
        if result.get("skip"):
            considered.append({"id": kind, "shown": False,
                               "reason": str(result["skip"])})
            continue
        share = float(result["share"])
        view, variant, map_label = MAP_TARGETS[kind]
        candidates.append({
            "id": kind,
            "title": TITLES[kind],
            "sentence": result["sentence"],
            "detail": result.get("detail") or "",
            "share": round(share, 4),
            "share_basis": result["share_basis"],
            "typical_share": TYPICAL_SHARE[kind],
            "salience": round(share / TYPICAL_SHARE[kind], 3),
            "place": result["place"],
            "map": {"view": view, "variant": variant, "label": map_label},
            "why": result.get("why") or {"kind": "cell", "label": Text("Why here?")},
            "evidence": result.get("evidence") or {},
        })
    findings = rank_findings(candidates)
    shown_ids = {row["id"] for row in findings}
    for row in candidates:
        considered.append({"id": row["id"], "shown": row["id"] in shown_ids,
                           "salience": row["salience"], "share": row["share"]})
    order = {kind: index for index, kind in enumerate(FINDERS)}
    considered.sort(key=lambda row: order[row["id"]])
    return {
        "schema_version": WORLD_MEANING_SCHEMA_VERSION,
        "findings": findings,
        "considered": considered,
        "ranking": ("salience = this world's share / a typical world's share; "
                    "shown from 0.5, strongest first, two to four"),
    }


def needed_fields() -> list[str]:
    """Every saved field any finding reads (and those read when saved)."""
    from .decision_maps import GROWING_OPTIONAL_FIELDS
    names = {"physiographic_region", *GROWING_OPTIONAL_FIELDS}
    for group in _FIELDS.values():
        names.update(group)
    return sorted(names)


def _read_fields(path: str, names: Sequence[str]) -> dict[str, np.ndarray]:
    """Decompress the wanted members of a saved archive, a few at a time.

    zlib releases the interpreter lock, so four readers -- each with its own
    handle, because one zip handle cannot be shared between threads --
    decompress in about a third of the time one would take.
    """
    from concurrent.futures import ThreadPoolExecutor

    with np.load(path, allow_pickle=False) as saved:
        present = [name for name in names if name in saved.files]
    if not present:
        return {}
    groups = [present[index::4] for index in range(4)]

    def read(group: Sequence[str]) -> dict[str, np.ndarray]:
        with np.load(path, allow_pickle=False) as saved:
            return {name: saved[name] for name in group}

    fields: dict[str, np.ndarray] = {}
    with ThreadPoolExecutor(max_workers=4) as pool:
        for part in pool.map(read, [group for group in groups if group]):
            fields.update(part)
    return fields


def _stamp(path: str) -> tuple:
    try:
        stat = os.stat(path)
    except OSError:
        return (path, None)
    return (path, stat.st_mtime_ns, stat.st_size)


def world_meaning(world_dir: str) -> dict[str, Any]:
    """The findings card for one saved world, kept until any source changes."""
    import time

    world_dir = os.path.abspath(world_dir)
    data_path = os.path.join(world_dir, "world_data.npz")
    if not os.path.isfile(data_path):
        raise FileNotFoundError(Text("This world has no saved cell data"))
    sources = ("world_data.npz", "world_summary.json", "physiography.json",
               "world_config.json")
    key = tuple(_stamp(os.path.join(world_dir, name)) for name in sources)
    with _CACHE_LOCK:
        cached = _CACHE.get(key)
        if cached is not None:
            _CACHE.move_to_end(key)
            return {**cached, "cached": True}
    started = time.perf_counter()
    fields = _read_fields(data_path, needed_fields())
    if "land" not in fields:
        raise ValueError("world_data.npz has no land grid")
    summary = read_shared_json(os.path.join(world_dir, "world_summary.json"), {}) or {}
    physiography = read_json(
        os.path.join(world_dir, "physiography.json"), {}) or {}
    config = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
    try:
        radius_km = float(config.get("radius_km") or 6371.0)
    except (TypeError, ValueError):
        radius_km = 6371.0
    if not math.isfinite(radius_km) or radius_km <= 0:
        radius_km = 6371.0
    result = measure_world(fields, summary, physiography.get("regions") or [],
                           radius_km=radius_km,
                           season_weights=season_weights_for(world_dir))
    result["elapsed_ms"] = round((time.perf_counter() - started) * 1000.0, 1)
    with _CACHE_LOCK:
        _CACHE[key] = result
        while len(_CACHE) > _CACHE_SIZE:
            _CACHE.popitem(last=False)
    return {**result, "cached": False}

"""Where each health finding is, and whose ground it is on.

A finding's ``location`` is one cell: enough to point the map at, not
enough to say what is wrong where. "Missing continental collision uplift"
is about a boundary; "a large inland sea is unusually compact" is about a
basin; "rivers branch outside the dendritic band" is about the basins that
branch that way. So every warning and error carries a ``place`` as well: the
cells it is about, bounded, saved with the finding, for the panel's Show on
map to frame and outline. A finding about the whole world -- a budget, a
ratio, a data contract -- says so (``kind: "world"``) rather than pointing
at an arbitrary cell.

A place on an imported or drawn world can lie in ground the author supplied:
heights they imported, a coastline they drew, ground they preserved. A
warning there is about their drawing, which CartoVox keeps, not about the
generator, so the finding says so in plain words (``ground``) and the panel
ranks it below the warnings about generated ground. On such a world a
warning elsewhere says just as plainly that it is about ground, or climate,
CartoVox simulated.

Nothing here reads or writes a world file except the author-ground readers,
which only read.
"""
from __future__ import annotations

import math
import os
from collections import deque
from dataclasses import dataclass
from typing import Any, Dict, Iterable, Mapping, Optional, Sequence

import numpy as np

from .ui_text import Text, messages

#: A place keeps at most this many cells. A larger set is kept on a coarser
#: grid (``step`` cells to a side), so a basin half a continent wide is still
#: outlined whole, at the cost of a blockier outline.
PLACE_MAX_CELLS = 480

#: A scattered finding (isolated biome cells, hairpin bends) is shown where
#: it is densest, within this share of the grid's height of that spot.
CLUSTER_SHARE = 1.0 / 12.0

#: What kind of place every check that can warn or err is about. "world":
#: about the whole world, so there is no one place to show; every other kind
#: is a set of cells: "cells" a scattered set shown where it is densest,
#: "region" one connected water body or landmass, "basin" one drainage basin,
#: "boundary" one stretch of plate boundary, "reach" one river reach,
#: "lakes" lake cells. tests/test_health_places.py holds every check the
#: report can warn or err on to this table.
PLACE_KINDS: Dict[str, str] = {
    "data.production_resolution": "world",
    "data.field_shapes": "world",
    "data.finite_fields": "cells",
    "terrain.land_water_balance": "world",
    "terrain.elevation_range": "cells",
    "terrain.compact_inland_seas": "region",
    "climate.nonnegative_precipitation": "cells",
    "climate.water_budget": "world",
    "climate.moisture_budget_closure": "world",
    "climate.moisture_source_closure": "cells",
    "climate.moisture_transport_drift": "world",
    "climate.unresolved_moisture": "cells",
    "climate.temperature_range": "cells",
    "climate.season_ordering": "cells",
    "climate.ice_target": "world",
    "ecology.biome_speckle": "cells",
    "hydrology.river_presence": "world",
    "hydrology.river_standing_water_overlap": "cells",
    "hydrology.dominant_basin": "basin",
    "hydrology.river_loops": "reach",
    "hydrology.hairpin_turns": "cells",
    "hydrology.orthogonal_turns": "cells",
    "hydrology.channel_graph": "reach",
    "hydrology.distributaries": "world",
    "hydrology.basin_coverage": "cells",
    "hydrology.lake_outlets": "lakes",
    "hydrology.lake_water_balance": "lakes",
    "hydrology.reach_monotonicity": "cells",
    "hydrology.dry_channel_heights": "reach",
    "hydrology.network_form": "basin",
    "hydrology.closed_basins": "cells",
    "civilization.suitability_bounds": "cells",
    "civilization.hearths_on_land": "cells",
    "tectonics.finite_motion_fields": "world",
    "tectonics.spreading_ridges_present": "world",
    "tectonics.ridge_swell_signal_positive": "boundary",
    "tectonics.trench_low_tail_deepens": "boundary",
    "tectonics.collision_uplift_signal_positive": "boundary",
    "tectonics.leading_edge_uplift_signal_positive": "boundary",
    "tectonics.triple_junction_topology_only": "world",
    "tectonics.plate_motion_correlated_with_primary_ridges": "boundary",
    "tectonics.primary_ridges_realized_as_divergent_boundaries": "boundary",
    "tectonics.coastal_elevation_transition_present": "world",
    "tectonics.finite_foundation_fields": "world",
}

#: Which of the author's ground a located finding is about: its heights
#: ("relief") or where land meets water ("coast"). A finding about climate,
#: biomes, settlements or data is about neither: on an imported world it
#: says it is about what CartoVox simulated (SIMULATED_SYSTEMS), and a data
#: finding says nothing of ground at all.
GROUND_ASPECT: Dict[str, str] = {
    "terrain.elevation_range": "relief",
    "terrain.compact_inland_seas": "coast",
    **{key: "relief" for key in (
        "hydrology.river_standing_water_overlap", "hydrology.dominant_basin",
        "hydrology.river_loops", "hydrology.hairpin_turns", "hydrology.orthogonal_turns",
        "hydrology.channel_graph", "hydrology.basin_coverage", "hydrology.lake_outlets",
        "hydrology.lake_water_balance", "hydrology.reach_monotonicity",
        "hydrology.dry_channel_heights", "hydrology.network_form", "hydrology.closed_basins",
        "tectonics.ridge_swell_signal_positive", "tectonics.trench_low_tail_deepens",
        "tectonics.collision_uplift_signal_positive",
        "tectonics.leading_edge_uplift_signal_positive",
        "tectonics.plate_motion_correlated_with_primary_ridges",
        "tectonics.primary_ridges_realized_as_divergent_boundaries")},
}

#: A place counts as the author's when at least this share of its cells is.
AUTHOR_MAJORITY = 0.5

#: Below this share of the author's cells a place is in simulated ground;
#: between it and the majority it is partly the author's.
AUTHOR_MINORITY = 0.1

#: Findings about what the simulation made of the ground -- its climate, its
#: life, its peoples -- rather than about the ground itself.
SIMULATED_SYSTEMS = ("climate.", "ecology.", "civilization.")


def _wrapped_box_sum(mask: np.ndarray, rows: int, columns: int) -> np.ndarray:
    """How many ``mask`` cells lie in the box around each cell (columns wrap)."""
    values = np.asarray(mask, dtype=np.int32)
    height, width = values.shape
    columns = min(columns, (width - 1) // 2)
    padded = np.concatenate([values[:, -columns:], values, values[:, :columns]], axis=1) \
        if columns else values
    across = np.cumsum(np.pad(padded, ((0, 0), (1, 0))), axis=1)
    wide = across[:, 2 * columns + 1:] - across[:, :-(2 * columns + 1)]
    down = np.cumsum(np.pad(wide, ((1, 0), (0, 0))), axis=0)
    top = np.clip(np.arange(height) - rows, 0, height)
    bottom = np.clip(np.arange(height) + rows + 1, 0, height)
    return down[bottom] - down[top]


def densest_cell(mask: np.ndarray) -> Optional[tuple]:
    """The cell of ``mask`` with the most ``mask`` cells around it."""
    mask = np.asarray(mask, dtype=bool)
    if not mask.any():
        return None
    radius = max(2, int(round(mask.shape[0] * CLUSTER_SHARE / 2)))
    counts = np.where(mask, _wrapped_box_sum(mask, radius, radius), -1)
    row, column = np.unravel_index(int(np.argmax(counts)), counts.shape)
    return int(row), int(column)


def component_from(mask: np.ndarray, seed: tuple) -> np.ndarray:
    """The eight-connected part of ``mask`` that holds ``seed`` (columns wrap)."""
    mask = np.asarray(mask, dtype=bool)
    height, width = mask.shape
    out = np.zeros_like(mask)
    row, column = int(seed[0]), int(seed[1]) % width
    if not mask[row, column]:
        return out
    out[row, column] = True
    queue = deque([(row, column)])
    while queue:
        y, x = queue.popleft()
        for dy in (-1, 0, 1):
            ny = y + dy
            if ny < 0 or ny >= height:
                continue
            for dx in (-1, 0, 1):
                nx = (x + dx) % width
                if mask[ny, nx] and not out[ny, nx]:
                    out[ny, nx] = True
                    queue.append((ny, nx))
    return out


def _near(mask: np.ndarray, focus: tuple) -> np.ndarray:
    """The cells of ``mask`` within the cluster window of ``focus``."""
    height, width = mask.shape
    radius = max(2, int(round(height * CLUSTER_SHARE / 2)))
    latitude = 90.0 - (focus[0] + 0.5) * 180.0 / height
    across = int(min(width // 2, math.ceil(radius / max(math.cos(math.radians(latitude)), 0.2))))
    rows = np.abs(np.arange(height) - focus[0]) <= radius
    offset = (np.arange(width) - focus[1] + width // 2) % width - width // 2
    columns = np.abs(offset) <= across
    return mask & rows[:, None] & columns[None, :]


def _coarsen(mask: np.ndarray, step: int) -> np.ndarray:
    height, width = mask.shape
    rows, columns = -(-height // step), -(-width // step)
    padded = np.zeros((rows * step, columns * step), dtype=bool)
    padded[:height, :width] = mask
    return padded.reshape(rows, step, columns, step).any(axis=(1, 3))


def _longitude_span(columns: Iterable[int], count: int) -> tuple:
    """The shortest run of columns around the globe that holds ``columns``:
    (first, last), where last < first when the run crosses the date line."""
    used = sorted(set(int(column) for column in columns))
    if len(used) == 1:
        return used[0], used[0]
    gaps = [((used[(index + 1) % len(used)] - used[index]) % count, index)
            for index in range(len(used))]
    widest, index = max(gaps)
    if widest <= 1:
        return 0, count - 1
    return used[(index + 1) % len(used)], used[index]


def mask_place(mask: np.ndarray, kind: str, *, focus: Optional[tuple] = None,
               whole: bool = False, **extra: Any) -> Optional[Dict[str, Any]]:
    """A bounded, saved description of the cells ``mask`` marks.

    ``whole`` keeps every cell (a basin, a boundary, a reach); otherwise the
    cells around ``focus`` -- or, without one, where they are densest -- are
    kept, and ``cell_count`` still says how many there are in all.
    """
    mask = np.asarray(mask, dtype=bool)
    if mask.ndim != 2 or not mask.any():
        return None
    height, width = mask.shape
    total = int(mask.sum())
    if focus is not None and not mask[int(focus[0]), int(focus[1]) % width]:
        rows, columns = np.nonzero(mask)
        offset = (columns - focus[1] + width // 2) % width - width // 2
        nearest = int(np.argmin((rows - focus[0]) ** 2 + offset ** 2))
        focus = (int(rows[nearest]), int(columns[nearest]))
    if focus is None:
        focus = densest_cell(mask)
    focus = (int(focus[0]), int(focus[1]) % width)
    shown = mask if whole else _near(mask, focus)
    step = 1
    coarse = shown
    while int(coarse.sum()) > PLACE_MAX_CELLS:
        step *= 2
        coarse = _coarsen(shown, step)
    rows, columns = np.nonzero(coarse)
    first, last = _longitude_span(columns, coarse.shape[1])
    lat_edge = 180.0 / height
    lon_edge = 360.0 / width
    place: Dict[str, Any] = {
        "kind": kind,
        "grid": [width, height],
        "step": step,
        "cells": [int(value) for value in (rows * coarse.shape[1] + columns)],
        "cell_count": total,
        "shown_count": int(shown.sum()),
        "bounds": {
            "north": round(90.0 - int(rows.min()) * step * lat_edge, 4),
            "south": round(90.0 - min((int(rows.max()) + 1) * step, height) * lat_edge, 4),
            "west": round(-180.0 + first * step * lon_edge, 4),
            "east": round(-180.0 + min((last + 1) * step, width) * lon_edge, 4),
        },
        "center": {
            "row": focus[0], "column": focus[1],
            "latitude": round(90.0 - (focus[0] + 0.5) * lat_edge, 4),
            "longitude": round(-180.0 + (focus[1] + 0.5) * lon_edge, 4),
        },
    }
    place.update({key: value for key, value in extra.items() if value is not None})
    return place


def place_cells(place: Mapping[str, Any]) -> Optional[np.ndarray]:
    """The full-grid mask a saved place outlines, or None for none."""
    try:
        width, height = (int(value) for value in place["grid"])
        step = max(1, int(place.get("step") or 1))
        cells = np.asarray(place.get("cells") or [], dtype=np.int64)
    except (KeyError, TypeError, ValueError):
        return None
    if not cells.size:
        return None
    columns = -(-width // step)
    coarse = np.zeros((-(-height // step), columns), dtype=bool)
    rows, cols = np.divmod(cells, columns)
    valid = (rows >= 0) & (rows < coarse.shape[0]) & (cols >= 0) & (cols < columns)
    coarse[rows[valid], cols[valid]] = True
    full = np.repeat(np.repeat(coarse, step, axis=0), step, axis=1)
    return full[:height, :width]


def mark_cells(mask: np.ndarray, cells: Any) -> np.ndarray:
    """Mark ``cells`` on ``mask`` in place: flat indices, or (row, column)
    pairs as the depression and lake records keep them."""
    values = np.asarray(cells if cells is not None else [], dtype=np.int64)
    height, width = mask.shape
    if values.ndim == 2 and values.shape[1] == 2:
        rows, columns = values[:, 0], values[:, 1]
        keep = (rows >= 0) & (rows < height)
        mask[rows[keep], columns[keep] % width] = True
    else:
        values = values.ravel()
        mask.ravel()[values[(values >= 0) & (values < mask.size)]] = True
    return mask


def point_place(location: Mapping[str, Any], height: int, width: int,
                kind: str = "cells") -> Optional[Dict[str, Any]]:
    """A place of one cell, for a finding that only knows where it is."""
    try:
        row, column = int(location["row"]), int(location["column"])
    except (KeyError, TypeError, ValueError):
        return None
    if not (0 <= row < height):
        return None
    mask = np.zeros((height, width), dtype=bool)
    mask[row, column % width] = True
    return mask_place(mask, kind, focus=(row, column), whole=True)


def boundary_place(boundary_type: np.ndarray, intensity: Optional[np.ndarray],
                   kinds: Sequence[int],
                   plate_id: Optional[np.ndarray] = None) -> Optional[Dict[str, Any]]:
    """The stretch of boundary of ``kinds`` around its strongest cell, and
    the two plates it lies between."""
    btype = np.asarray(boundary_type)
    mask = np.isin(btype, list(kinds))
    if not mask.any():
        return None
    strength = (np.asarray(intensity, dtype=float) if intensity is not None
                and np.asarray(intensity).shape == btype.shape else mask.astype(float))
    scored = np.where(mask, np.nan_to_num(strength, nan=0.0), -np.inf)
    seed = np.unravel_index(int(np.argmax(scored)), scored.shape)
    stretch = component_from(mask, seed)
    plates = None
    if plate_id is not None and np.asarray(plate_id).shape == btype.shape:
        ids = np.asarray(plate_id)
        # Boundary cells sit on both sides of the line, so the two plates are
        # the two most common owners along it and beside it.
        beside = stretch.copy()
        for axis, shift in ((0, 1), (0, -1), (1, 1), (1, -1)):
            beside |= np.roll(stretch, shift, axis=axis)
        values, counts = np.unique(ids[beside], return_counts=True)
        order = [int(values[index]) for index in np.argsort(-counts) if int(values[index]) >= 0]
        if len(order) >= 2:
            plates = sorted(order[:2])
    return mask_place(stretch, "boundary", focus=(int(seed[0]), int(seed[1])),
                      whole=True, plates=plates)


# -- whose ground ---------------------------------------------------------

_GROUND_WORDS = {
    ("relief", "imported", True): Text("This is in the relief you imported; CartoVox keeps it as drawn."),
    ("relief", "drew", True): Text("This is in the relief you drew; CartoVox keeps it as drawn."),
    ("relief", "imported", False): Text(
        "This is in the relief you imported; CartoVox rebuilt its heights from your picture."),
    ("relief", "drew", False): Text(
        "This is in the relief you drew; CartoVox rebuilt its heights from your drawing."),
    ("coast", "imported", True): Text("This is in the coastline you imported; CartoVox keeps it as drawn."),
    ("coast", "drew", True): Text("This is in the coastline you drew; CartoVox keeps it as drawn."),
    ("preserved", None, True): Text(
        "This is in ground you preserved or built; CartoVox keeps it as it stands."),
    # On an imported or drawn world, a finding outside the author's ground.
    ("simulated", "imported", "relief"): Text(
        "This is in ground CartoVox simulated, outside the relief you imported."),
    ("simulated", "drew", "relief"): Text(
        "This is in ground CartoVox simulated, outside the relief you drew."),
    ("simulated", "imported", "heights"): Text(
        "This is in heights CartoVox simulated; you imported the coastline, not the relief."),
    ("simulated", "drew", "heights"): Text(
        "This is in heights CartoVox simulated; you drew the coastline, not the relief."),
    ("simulated", "imported", "coast"): Text(
        "This is on a coast CartoVox simulated, outside the coastline you imported."),
    ("simulated", "drew", "coast"): Text(
        "This is on a coast CartoVox simulated, outside the coastline you drew."),
    ("partly", "imported", "relief"): Text(
        "This is partly in the relief you imported and partly in ground CartoVox simulated."),
    ("partly", "drew", "relief"): Text(
        "This is partly in the relief you drew and partly in ground CartoVox simulated."),
    ("partly", "imported", "coast"): Text(
        "This is partly on the coastline you imported and partly on coast CartoVox simulated."),
    ("partly", "drew", "coast"): Text(
        "This is partly on the coastline you drew and partly on coast CartoVox simulated."),
    ("simulated", "imported"): Text(
        "This is about what CartoVox simulated on your ground, not about the relief you imported."),
    ("simulated", "drew"): Text(
        "This is about what CartoVox simulated on your ground, not about the relief you drew."),
}


@dataclass(frozen=True)
class AuthorGround:
    """The cells whose ground is the author's.

    ``relief``: heights the author supplied (an imported or drawn picture's
    tones). ``coast``: where the author's sheet says land meets water.
    ``preserved``: ground held by a Preserve brush or a built island.
    ``kept``: whether the import is kept as supplied, or rebuilt from.
    """
    verb: str
    kept: bool
    relief: Optional[np.ndarray] = None
    coast: Optional[np.ndarray] = None
    preserved: Optional[np.ndarray] = None


#: ``author_ground``'s coverage when the caller does not know it.
UNKNOWN = object()


def _read_json(path: str) -> Any:
    from .manifest import read_json
    return read_json(path, None)


def _placed_coverage(recipe: Any, height: int, width: int) -> Optional[np.ndarray]:
    """Where a sheet placed as a region lies on the world, from its recipe."""
    completion = (recipe or {}).get("world_completion") if isinstance(recipe, Mapping) else None
    if not isinstance(completion, Mapping) or not completion.get("enabled"):
        return None
    try:
        top, left, bottom, right = (float(value) for value in completion["placed_bounds_pixels"])
        canvas_height, canvas_width = (float(value) for value in completion["canvas_shape"])
    except (KeyError, TypeError, ValueError):
        return None
    if canvas_height <= 0 or canvas_width <= 0:
        return None
    rows = (np.arange(height) + 0.5) / height * canvas_height
    columns = (np.arange(width) + 0.5) / width * canvas_width
    return ((rows >= top) & (rows < bottom))[:, None] & ((columns >= left) & (columns < right))[None, :]


def author_ground(cfg: Any, out_dir: Optional[str], land: np.ndarray, *,
                  coverage: Any = UNKNOWN,
                  preserved: Optional[np.ndarray] = None) -> Optional[AuthorGround]:
    """The author's ground on this world, or None on a generated world.

    ``coverage`` is where an import's sheet lies (None: the whole world), as
    the build holds it; left UNKNOWN it is read from the import's recipe.
    ``preserved`` is the Preserve mask the build holds; left None it is read
    from the world's ``terrain_preservation.npz``.
    """
    land = np.asarray(land, dtype=bool)
    height, width = land.shape
    if preserved is None and out_dir:
        path = os.path.join(out_dir, "terrain_preservation.npz")
        if os.path.isfile(path):
            try:
                with np.load(path, allow_pickle=False) as saved:
                    mask = np.asarray(saved["mask"], dtype=bool)
                preserved = mask if mask.shape == land.shape else None
            except (OSError, KeyError, ValueError):
                preserved = None
    if preserved is not None:
        preserved = np.asarray(preserved, dtype=bool)
        if preserved.shape != land.shape or not preserved.any():
            preserved = None
    imported = bool(str(getattr(cfg, "terrain_heightmap_path", "") or "").strip())
    if not imported:
        return AuthorGround("imported", True, preserved=preserved) if preserved is not None else None
    recipe = _read_json(os.path.join(out_dir, "terrain_import_recipe.json")) if out_dir else None
    drawn = isinstance(recipe, Mapping) and isinstance(recipe.get("drawn_canvas"), Mapping)
    report = _read_json(os.path.join(out_dir, "terrain_import.json")) if out_dir else None
    mapping = (report or {}).get("mapping") if isinstance(report, Mapping) else None
    mapping = mapping if isinstance(mapping, Mapping) else {}
    if coverage is UNKNOWN:
        coverage = _placed_coverage(recipe, height, width)
    sheet = (np.ones(land.shape, dtype=bool) if coverage is None
             else np.asarray(coverage, dtype=bool))
    if sheet.shape != land.shape:
        sheet = np.ones(land.shape, dtype=bool)
    # Whose heights each side holds: the picture's own tones, or relief
    # CartoVox generated or followed (world/terrain_import.py).
    sources = mapping.get("height_sources")
    if isinstance(sources, Mapping):
        own = {side: (sources.get(side) or {}).get("source") == "picture" for side in ("land", "sea")}
    else:
        basis = str(mapping.get("relief_basis") or "")
        both = basis.startswith("author image luminance")
        own = {"land": both, "sea": both}
    relief = sheet & ((land & own["land"]) | (~land & own["sea"]))
    from .terrain_import import ground_as_supplied
    try:
        kept = ground_as_supplied(cfg)
    except ValueError:
        kept = False
    return AuthorGround("drew" if drawn else "imported", kept,
                        relief=relief if relief.any() else None,
                        coast=sheet, preserved=preserved)


def ground_reading(check_id: str, place: Optional[Mapping[str, Any]],
                   author: Optional[AuthorGround]) -> Optional[Dict[str, Any]]:
    """Whose ground a finding's place is in, in plain words.

    On an imported or drawn world every located finding says which it is
    about: the author's ground, ground CartoVox simulated around or inside
    it, or both. A climate, biome or settlement finding is about what
    CartoVox simulated on the author's ground, wherever it is. A generated
    world says nothing: all of it is simulated.
    """
    if author is None:
        return None
    # An imported or drawn sheet; a generated world with preserved ground
    # has no import for a finding to be outside of.
    sheet = author.coast is not None
    aspect = GROUND_ASPECT.get(check_id)
    if aspect is None:
        if sheet and check_id.startswith(SIMULATED_SYSTEMS):
            return _reading("simulated", None, False, 0.0, ("simulated", author.verb))
        return None
    if not place:
        return None
    cells = place_cells(place)
    if cells is None or not cells.any():
        return None

    def share(mask: Optional[np.ndarray]) -> float:
        if mask is None or mask.shape != cells.shape:
            return 0.0
        return float(mask[cells].mean())

    own = author.relief if aspect == "relief" else author.coast
    preserved = share(author.preserved)
    supplied = share(own)
    if preserved >= AUTHOR_MAJORITY:
        return _reading("preserved", aspect, True, preserved, ("preserved", None, True))
    if supplied >= AUTHOR_MAJORITY:
        kept = author.kept or aspect == "coast"
        source = "drawn" if author.verb == "drew" else "imported"
        return _reading(source, aspect, kept, supplied, (aspect, author.verb, kept))
    if not sheet:
        return None
    either = share(own if author.preserved is None else (
        author.preserved if own is None else own | author.preserved))
    if aspect == "relief" and author.relief is None:
        # The author supplied a coastline only: every height is CartoVox's.
        return _reading("simulated", aspect, False, 0.0, ("simulated", author.verb, "heights"))
    if either >= AUTHOR_MINORITY:
        return _reading("partly", aspect, False, either, ("partly", author.verb, aspect))
    return _reading("simulated", aspect, False, either, ("simulated", author.verb, aspect))


def _reading(source: str, aspect: Optional[str], kept: bool, amount: float,
             key: tuple) -> Dict[str, Any]:
    reading: Dict[str, Any] = {
        "source": source, "aspect": aspect, "kept": kept,
        "share": round(amount, 3), "message": _GROUND_WORDS[key],
    }
    said = messages(reading, ("message",))
    if said is not None:
        reading["i18n"] = said
    return reading


# -- prepared repairs -----------------------------------------------------

def _walk(points: Sequence[tuple], start: tuple, width: int, limit: int) -> list:
    """Up to ``limit`` of ``points``, nearest ``start`` first, in walking order."""
    def distance(a, b):
        across = (a[1] - b[1] + width // 2) % width - width // 2
        return (a[0] - b[0]) ** 2 + across ** 2

    chosen = sorted(points, key=lambda point: distance(point, start))[:limit]
    if not chosen:
        return []
    route = [chosen.pop(0)]
    while chosen:
        nearest = min(range(len(chosen)), key=lambda index: distance(chosen[index], route[-1]))
        route.append(chosen.pop(nearest))
    return route


def _node(row: int, column: int, height: int, width: int) -> Dict[str, float]:
    return {"lat": round(90.0 - (row + 0.5) * 180.0 / height, 3),
            "lon": round(-180.0 + ((column % width) + 0.5) * 360.0 / width, 3)}


def smoothing_stroke(mask: np.ndarray, focus: tuple, *, radius_km: float,
                     strength: float = 0.7, nodes: int = 8) -> Optional[Dict[str, Any]]:
    """A Smooth stroke through the marked cells nearest ``focus``."""
    mask = np.asarray(mask, dtype=bool)
    height, width = mask.shape
    points = [tuple(int(v) for v in cell) for cell in np.argwhere(_near(mask, focus))]
    route = _walk(points, focus, width, nodes)
    if not route:
        return None
    return {"mode": "stroke", "tool": "smooth", "radius_km": round(float(radius_km), 1),
            "hardness": 0.35, "strength": strength, "affect": "land",
            "path": [_node(row, column, height, width) for row, column in route]}


def shore_stroke(basin: np.ndarray, land: np.ndarray, *, radius_km: float,
                 relief_m: float, nodes: int = 8,
                 elevation: Optional[np.ndarray] = None) -> Optional[Dict[str, Any]]:
    """A Roughen stroke along half of a water body's shore.

    The half is the one east of north through south, read from the basin's
    middle: any half of a round basin is as round as another, and one stroke
    is meant to be looked at before a second is added.
    """
    basin = np.asarray(basin, dtype=bool)
    land = np.asarray(land, dtype=bool)
    height, width = basin.shape
    beside = np.zeros_like(basin)
    for axis, shift in ((0, 1), (0, -1), (1, 1), (1, -1)):
        beside |= np.roll(land, shift, axis=axis)
    shore = basin & beside
    rows, columns = np.nonzero(shore if shore.any() else basin)
    if not rows.size:
        return None
    middle_row = float(np.mean(np.nonzero(basin)[0]))
    angles = np.angle(np.exp(1j * np.nonzero(basin)[1] * 2 * np.pi / width).mean())
    middle_column = (angles / (2 * np.pi) * width) % width
    across = (columns - middle_column + width / 2) % width - width / 2
    bearing = np.degrees(np.arctan2(across * np.cos(np.radians(
        90.0 - (rows + 0.5) * 180.0 / height)), -(rows - middle_row))) % 360.0
    half = (bearing >= 0.0) & (bearing <= 180.0)
    if not half.any():
        half = np.ones_like(bearing, dtype=bool)
    order = np.argsort(bearing[half])
    picked = np.stack([rows[half], columns[half]], axis=1)[order]
    if len(picked) > nodes:
        picked = picked[np.linspace(0, len(picked) - 1, nodes).round().astype(int)]
    path = [_node(int(row), int(column), height, width) for row, column in picked]
    if elevation is not None and steep_shore(elevation, shore if shore.any() else basin, relief_m):
        # Water this deep under the shore is out of a roughen stroke's
        # reach (it moves the ground well under its relief), so it would
        # change the map and not the outline. Raise shallows and headlands
        # just above the waterline instead, along the same half.
        return {"mode": "stroke", "tool": "land", "radius_km": round(float(radius_km), 1),
                "hardness": 0.35, "strength": 1.0, "affect": "all",
                "target_m": SHALLOWS_M, "path": path}
    return {"mode": "stroke", "tool": "noise", "radius_km": round(float(radius_km), 1),
            "hardness": 0.35, "strength": 1.0, "affect": "all",
            "delta_m": round(float(relief_m), 1), "path": path}


#: How high a prepared shallows stroke lifts a deep shore: headlands just
#: above the waterline, not new uplands.
SHALLOWS_M = 80.0


def steep_shore(elevation: np.ndarray, shore: np.ndarray, relief_m: float) -> bool:
    """Whether the water along ``shore`` is too deep for a roughen stroke of
    ``relief_m`` to cross the waterline: it moves the ground by well under
    half its relief, so a median depth past that leaves the outline as it was.
    """
    depths = -np.asarray(elevation, dtype=float)[np.asarray(shore, dtype=bool)]
    depths = depths[np.isfinite(depths)]
    return bool(depths.size) and float(np.median(depths)) > 0.4 * float(relief_m)

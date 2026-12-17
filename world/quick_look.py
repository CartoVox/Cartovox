"""A quick simulation of what pending sculpt edits will do.

"Just anything other than clicking circles and you don't know how it's
going to do things -- even a super quick simulation of what it's going to do
would be better." The live Sculptor shows the ground move as it is painted;
what it cannot show is what the ground does to the rest of the world: where
the rain falls once a range stands in the wind, which way the rivers run,
where the forest gives way to desert.

This runs that cascade -- climate, rivers, biomes -- on a coarse copy of the
world, once for the saved ground and once with the pending edits, and hands
back both pictures and what changed between them. It writes nothing. The full
re-simulation is still the one that counts, and the response says so; this
is the look before the leap.
"""
from __future__ import annotations

import base64
import dataclasses
import io
import os
import threading
import time
from typing import Any, Dict, Mapping, Optional, Sequence, Tuple

import numpy as np
from PIL import Image

from .ui_text import Text, messages

#: The coarse grid the cascade runs on. Wide enough to show a rain shadow
#: behind a range and a river down a valley; small enough to answer in a few
#: seconds.
QUICK_WIDTH = 360

#: The solver budgets for a look. The current solve converges most of the way
#: in its first iterations; the rest is refinement a 360-wide map cannot
#: show. The moisture solve is the exception: its rain is counted once the
#: air has settled, and from dry air that takes some 220-260 steps on a
#: large continent, the time recycled moisture needs to cross a 10,000 km
#: interior. Stopped at 70, as it was, a wide equatorial continent's middle
#: got a third of its rain and turned to desert (packet
#: docs/scientific-evidence/earth-rain-3-2026-10-16). So the moisture budget
#: is a ceiling, and the solves start from settled air instead: the saved
#: world's for the saved ground, the saved ground's look for the edits.
QUICK_SOLVER = {
    "moisture_iterations": 260,
    "current_iterations": 160,
    "sst_advect_iterations": 30,
    "erosion_passes": 0,
    "glaciation_enabled": False,
}

# The saved ground's own look, per world revision: the "before" half of every
# comparison is the same until the world is re-simulated.
_BEFORE_CACHE: Dict[Tuple[str, str, int], Dict[str, Any]] = {}
_CACHE_LOCK = threading.Lock()


def _downsample(field: np.ndarray, height: int, width: int) -> np.ndarray:
    """Area mean onto a smaller grid (exact when the sizes divide)."""
    h, w = field.shape
    if (h, w) == (height, width):
        return field.astype(np.float64)
    if h % height == 0 and w % width == 0:
        return field.reshape(height, h // height, width, w // width).mean(
            axis=(1, 3)).astype(np.float64)
    image = Image.fromarray(field.astype(np.float32), mode="F")
    return np.asarray(image.resize((width, height), Image.Resampling.BOX),
                      dtype=np.float64)


def _saved_air(world_dir: str, cfg, height: int, width: int):
    """The saved world's settled air on the look's grid, as a warm start,
    or None when the world kept none."""
    from .climate import moisture_states_from_frames
    from .manifest import read_json
    try:
        with np.load(os.path.join(world_dir, "world_data.npz"),
                     allow_pickle=False) as saved:
            fields = {name: np.asarray(saved[name]) for name in saved.files
                      if name.startswith("season_") and "_moisture_" in name}
    except (OSError, ValueError, KeyError):
        return None
    if not fields:
        return None
    provenance = read_json(os.path.join(world_dir, "moisture_provenance.json"),
                           {}) or {}
    solver = (provenance.get("solver") or {}).get("seasons") or {}
    phases = {name: (samples[0] or {}).get("end_phase", 0)
              for name, samples in solver.items()
              if isinstance(samples, list) and samples}
    per_season = max(1, int(cfg.climate_samples_per_year) // len(cfg.seasons))
    states = moisture_states_from_frames(fields, (height, width), list(cfg.seasons),
                                         phases, samples_per_season=per_season)
    return states if set(states) == set(cfg.seasons) else None


def _cascade(grid, cfg, elevation: np.ndarray, woodland=None,
             wetland_wish=None, warm_start=None, land_evaporation=None,
             first_solve=False, built=None) -> Dict[str, Any]:
    """Climate, rivers and biomes on ``elevation``.

    ``first_solve`` solves the climate twice, as a build does: the first
    solve's soil year (world/soil_water.py) is what the land evaporates in
    the second, which starts from the first's air. Otherwise the land
    evaporates ``land_evaporation``, an earlier look's soil.
    """
    from .biomes import classify
    from .climate import Climate
    from .hydrology import Hydrology

    land = elevation > float(cfg.sea_level_m)
    climate = Climate(grid, cfg, elevation, land).run(
        warm_start=warm_start, land_evaporation=land_evaporation)
    first_air = None
    if first_solve:
        from .soil_water import climate_evaporation
        first_air = climate.moisture_states()
        land_evaporation = climate_evaporation(grid, cfg, climate, land)
        climate = Climate(grid, cfg, elevation, land).run(
            warm_start=first_air, land_evaporation=land_evaporation)
    hydrology = Hydrology(grid, cfg, elevation, land, climate.precip_annual,
                          climate.temp_annual, climate=climate, sealed=built)
    hydrology.run(erosion_passes=0)
    biome_id, _canopy, aridity = classify(
        grid, cfg, hydrology.elev, land, climate, hydrology, woodland=woodland,
        wetland_wish=wetland_wish)
    # Built islands are paved stone here as in the rebuild.
    from .built_islands import apply_biome
    biome_id, _canopy = apply_biome(biome_id, _canopy, land, built)
    return {"land": land, "elevation": np.asarray(hydrology.elev),
            "precip": np.asarray(climate.precip_annual, dtype=np.float64),
            "temp": np.asarray(climate.temp_annual, dtype=np.float64),
            # The year's extremes and its Köppen codes, for the planet
            # what-if (world/planet_whatif.py); the sculpt look leaves them.
            "temp_warmest": np.asarray(climate.temp_warmest, dtype=np.float64),
            "temp_coldest": np.asarray(climate.temp_coldest, dtype=np.float64),
            "koppen": _koppen(cfg, climate, land, aridity),
            "river": np.asarray(hydrology.is_river, dtype=bool),
            "lake": np.asarray(getattr(hydrology, "lake",
                                       np.zeros_like(land)), dtype=bool),
            "biome": np.asarray(biome_id), "aridity": np.asarray(aridity),
            "moisture_states": climate.moisture_states(),
            "land_evaporation": land_evaporation, "first_air": first_air}


def _koppen(cfg, climate, land: np.ndarray, aridity) -> np.ndarray:
    """Köppen codes of a coarse climate (world/koppen.py), its four seasons
    read at their own resolution, which on this grid is the whole grid."""
    from .koppen import SEASONS, classify_arrays
    names = list(cfg.seasons)
    order = [names.index(name) for name in SEASONS] if set(SEASONS) <= set(names) \
        else list(range(len(names)))
    seasons = [climate.seasons[names[index]] for index in order]
    weights = np.asarray(climate.season_weights, dtype=np.float64)[order]
    return classify_arrays(
        land=land, temp_annual=climate.temp_annual, temp_warmest=climate.temp_warmest,
        temp_coldest=climate.temp_coldest, precip_annual=climate.precip_annual,
        aridity=aridity,
        seasonal_temperature=np.stack([season["temperature"] for season in seasons]),
        seasonal_precip_raw=np.stack([season["precip_raw"] for season in seasons]),
        season_weights=weights / max(float(weights.sum()), 1e-12))


def _picture(look: Mapping[str, Any]) -> str:
    """Biomes under a little hillshade, rivers and lakes in blue."""
    from .biomes import BIOME_COLORS
    biome = np.clip(np.asarray(look["biome"], dtype=np.int64), 0,
                    len(BIOME_COLORS) - 1)
    rgb = BIOME_COLORS[biome].astype(np.float64)
    elevation = look["elevation"]
    gy, gx = np.gradient(elevation)
    shade = np.clip(1.0 + (gx - gy) * 0.0009, 0.7, 1.25)
    land = look["land"]
    rgb = np.where(land[..., None], rgb * shade[..., None], rgb)
    rgb[look["lake"] & land] = (70, 120, 190)
    rgb[look["river"] & land] = (40, 92, 178)
    image = Image.fromarray(np.clip(rgb, 0, 255).astype(np.uint8))
    stream = io.BytesIO()
    image.save(stream, format="PNG", optimize=True)
    return "data:image/png;base64," + base64.b64encode(stream.getvalue()).decode("ascii")


def _changes(grid, before, after) -> Dict[str, Any]:
    """What an author would want said about the difference, in words."""
    from .biomes import BIOME_NAMES
    area = grid.cell_area_km2
    land = after["land"] | before["land"]
    total = float(area[land].sum()) or 1.0
    moved = land & ((after["biome"] != before["biome"])
                    | (np.abs(after["precip"] - before["precip"]) > 60.0))
    shares = []
    for index, name in enumerate(BIOME_NAMES):
        was = float(area[before["land"] & (before["biome"] == index)].sum())
        now = float(area[after["land"] & (after["biome"] == index)].sum())
        if abs(now - was) / total >= 0.002:
            shares.append({"biome": name, "change_share": round((now - was) / total, 4),
                           "change_km2": round(now - was)})
    shares.sort(key=lambda row: -abs(row["change_km2"]))
    wetter = land & (after["precip"] > before["precip"] + 60.0)
    drier = land & (after["precip"] < before["precip"] - 60.0)
    return {
        "land_km2_change": round(float(area[after["land"]].sum()
                                       - area[before["land"]].sum())),
        "changed_land_share": round(float(area[moved].sum()) / total, 4),
        "wetter_km2": round(float(area[wetter].sum())),
        "drier_km2": round(float(area[drier].sum())),
        "river_cells": {"before": int(before["river"].sum()),
                        "after": int(after["river"].sum())},
        "biomes": shares[:8],
    }


def _quick_config(world_dir: str, height: int, width: int):
    from .config import load_saved_config
    from .manifest import read_json
    cfg, _report = load_saved_config(
        read_json(os.path.join(world_dir, "world_config.json"), {}) or {})
    fields = {f.name for f in dataclasses.fields(cfg)}
    values = {key: value for key, value in QUICK_SOLVER.items() if key in fields}
    return dataclasses.replace(cfg, width=width, height=height, **values)


def cached_look(world_dir: str, revision: str, width: int = QUICK_WIDTH) -> bool:
    """Whether the saved ground's look at about ``width`` is already solved."""
    real = os.path.realpath(world_dir)
    with _CACHE_LOCK:
        return any(key[0] == real and key[1] == revision and key[2] <= width
                   for key in _BEFORE_CACHE)


def saved_look(world_dir: str, revision: str, full_grid, elevation: np.ndarray,
               width: int = QUICK_WIDTH) -> Dict[str, Any]:
    """The saved ground's own coarse look, solved once per world revision.

    The "before" half of every comparison on this world: the sculpt quick
    look's and the planet what-if's (world/planet_whatif.py). Returns the
    coarse ``grid``, its ``cfg``, the ``before`` cascade, the grid's
    ``width`` and ``height`` and the ``applied`` elevation nudges."""
    from .built_islands import built_mask
    from .override import get_world_overrides
    from .low_memory import saved_worker_policy
    from .sphere import Grid

    ratio = elevation.shape[1] / max(elevation.shape[0], 1)
    width = int(min(width, elevation.shape[1]))
    height = max(2, int(round(width / ratio)))
    cfg = _quick_config(world_dir, height, width)
    grid = Grid(width, height, full_grid.radius_km)
    # Built islands already applied, on the coarse grid.
    applied = list(get_world_overrides(world_dir).get("elevation_nudges") or [])
    saved_built = built_mask(grid, applied)
    key = (os.path.realpath(world_dir), revision, width)
    with _CACHE_LOCK:
        before = _BEFORE_CACHE.get(key)
    if before is None:
        saved_air = _saved_air(world_dir, cfg, height, width)
        ground = _downsample(elevation, height, width)
        with saved_worker_policy(world_dir):
            before = _cascade(grid, cfg, ground, warm_start=saved_air,
                              first_solve=True, built=saved_built)
        before["picture"] = _picture(before)
        before["ground"] = ground
        # Where the saved ground's final solve started: unmoved ground
        # starts there too, with the same soil.
        before["warm_start"] = before["first_air"]
        with _CACHE_LOCK:
            # One world open at a time is the normal case; keep the cache
            # from growing with every revision an author steps through.
            if len(_BEFORE_CACHE) > 4:
                _BEFORE_CACHE.clear()
            _BEFORE_CACHE[key] = before
    return {"grid": grid, "cfg": cfg, "before": before, "width": width,
            "height": height, "applied": applied, "built": saved_built}


def quick_look(world_dir: str, world_id: str, operations: Any, *,
               region_briefs: Any = None,
               expected_revision: Optional[str] = None,
               width: int = QUICK_WIDTH) -> Dict[str, Any]:
    """Run the coarse cascade before and after the pending edits."""
    from .manifest import load_manifest
    from .sculpt_preview import (_validated_operations, calculate_delta,
                                 pending_digest)
    from .low_memory import saved_worker_policy

    started = time.monotonic()
    edits = _validated_operations(operations)
    identity: Any = edits
    if region_briefs:
        from .region_briefs import terrain_operations
        identity = {"elevation_nudges": edits,
                    "region_briefs": list(region_briefs)}
        edits = edits + _validated_operations(terrain_operations(region_briefs))
    manifest = load_manifest(world_dir) or {}
    revision = str(manifest.get("active_revision") or "legacy")
    if expected_revision and str(expected_revision) != revision:
        raise RuntimeError(
            f"The active revision changed from {expected_revision} to {revision}")
    full_grid, elevation, delta = calculate_delta(world_dir, edits)
    saved = saved_look(world_dir, revision, full_grid, elevation, width)
    grid, cfg, before = saved["grid"], saved["cfg"], saved["before"]
    width, height = saved["width"], saved["height"]

    # Built islands, applied and pending, on the coarse grid.
    from .built_islands import built_mask
    edited_built = built_mask(grid, saved["applied"] + edits)
    # Forest or open country written into a drawn region, times the Forest
    # and Clearing strokes: they move no ground, so this is where the look
    # shows them.
    from .sculpt_stroke import combine_woodland, woodland_from_strokes
    region_woodland = region_wetland = None
    if region_briefs:
        from .region_briefs import wetland_field, woodland_field
        region_woodland = woodland_field(grid, region_briefs)
        region_wetland = wetland_field(grid, region_briefs)
    woodland = combine_woodland(region_woodland, woodland_from_strokes(grid, edits))
    ground = _downsample(elevation + delta, height, width)
    # Edited ground starts from the saved ground's settled air and settles
    # again in a few cycles. Unmoved ground (a forest or clearing stroke)
    # starts as the saved ground did, so its climate is the saved ground's
    # to the bit and only the trees change.
    unmoved = np.array_equal(ground, before["ground"])
    with saved_worker_policy(world_dir):
        after = _cascade(grid, cfg, ground, woodland=woodland,
                         wetland_wish=region_wetland,
                         warm_start=(before["warm_start"] if unmoved
                                     else before["moisture_states"]),
                         land_evaporation=before["land_evaporation"],
                         built=edited_built)
    # Pending biome strokes and biome regions, on the classified picture.
    # Rain and temperature stay the cascade's. Saved strokes are already in
    # the rebuilt world; this look shows what is still pending.
    from .biome_author import apply_author_biomes, author_field
    painted_field = author_field(grid, edits, world_dir=world_dir)
    if painted_field is not None:
        after["biome"], _canopy, _mask = apply_author_biomes(
            after["biome"], np.zeros(after["biome"].shape, np.float64),
            painted_field, land=after["land"], lake=after.get("lake"))
    statement = Text("A quick look at {width} x {height}: climate, rivers and biomes "
                     "solved coarsely from the edited ground, without erosion or ice. "
                     "Nothing is saved; re-simulate for the real thing.", width=width, height=height)
    return {
        "schema_version": 1,
        "world_id": str(world_id),
        "active_revision": revision,
        "pending_digest": pending_digest(identity),
        "operation_count": len(edits),
        "width": width,
        "height": height,
        "before": before["picture"],
        "after": _picture(after),
        "changes": _changes(grid, before, after),
        "seconds": round(time.monotonic() - started, 2),
        "statement": statement,
        # The Sculptor says the statement in the reader's language (world/ui_text.py).
        "i18n": messages({"statement": statement}, ("statement",)),
    }

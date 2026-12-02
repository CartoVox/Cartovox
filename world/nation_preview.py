"""The ground a nation would claim, before the peoples are rebuilt.

A tester asked for "a preview of the new nation before generating, just to
see the claimed territory depending on the parameter set". The Nations panel
sets a nation's strength, naval reach and natural borders
(world/nation_brief.REALM_POWERS), and the only way to see what they do was a
rebuild of the peoples.

This runs the realm flood alone, on the saved world: its terrain gives the
travel cost (the same `Settlements._cost_field`), its saved capitals are the
seats, and the borders grow exactly as `Settlements.build_realms` grows them
-- an unbounded flood that measures each seat's cost per kilometre, the
bounded flood at the world's reach, the wilderness cut at the world's share,
smoothed frontiers and the islands across the strait. What it leaves out is
everything a rebuild would also change: the towns are not placed again, the
seat count is not solved again, and a nation being added stands beside the
founding nations rather than taking one of their places. So it is labelled
an approximation, and on a large grid the flood runs coarser to answer while
a slider moves.
"""

from __future__ import annotations

import os
import time
from types import SimpleNamespace
from typing import Any, Dict, List, Mapping

import numpy as np

from .manifest import load_manifest, read_json

#: The coarse grid a preview floods at most: about a second of the flood on
#: this machine. A world's own flood coarser than this is previewed at a
#: larger coarsening, and says so.
PREVIEW_MAX_CELLS = 24000


def _fields(world_dir: str) -> Dict[str, np.ndarray]:
    path = os.path.join(world_dir, "world_data.npz")
    if not os.path.isfile(path):
        raise FileNotFoundError("This world has no saved realm map")
    wanted = ("elevation", "land", "terrain_slope_m_m", "biome_id", "is_river",
              "drainage_km2", "soil_rockiness", "soil_drainage", "fantasy_id", "realm")
    with np.load(path, allow_pickle=False) as saved:
        if "realm" not in saved.files or "land" not in saved.files:
            raise ValueError("This world has no saved realm map")
        return {name: np.asarray(saved[name]) for name in wanted if name in saved.files}


def _major_rivers(fields: Mapping[str, np.ndarray], summary: Mapping[str, Any]):
    """The great rivers, as many cells as the build counted
    (``river_diagnostics.major_river_cells``): the largest by drainage."""
    river = fields.get("is_river")
    drainage = fields.get("drainage_km2")
    if river is None or drainage is None:
        return None
    river = np.asarray(river, dtype=bool)
    count = int(((summary.get("river_diagnostics") or {}).get("major_river_cells")) or 0)
    if count <= 0 or not river.any():
        return np.zeros(river.shape, dtype=bool)
    flows = np.sort(np.asarray(drainage, dtype=float)[river])[::-1]
    return river & (np.asarray(drainage, dtype=float) >= flows[min(count, flows.size) - 1])


def _seats(world_dir: str, summary: Mapping[str, Any], shape) -> List[Dict[str, Any]]:
    """The saved realm seats in realm order: the founding hearths, then the
    provincial seats the names were kept by."""
    from .name_continuity import SITES_FILE
    from .nations import _cell_of
    height, width = shape
    seats: List[Dict[str, Any]] = []
    for cradle in summary.get("cradles") or []:
        seats.append({"row": int(cradle["row"]), "col": int(cradle["col"]), "cradle": True,
                      "nation_realm_id": cradle.get("nation_realm_id")})
    sites = (read_json(os.path.join(world_dir, SITES_FILE), {}) or {}).get("sites") or {}
    minors = []
    for key, point in (sites.get("realm_seats") or {}).items():
        if str(key)[:1] == "C" and str(key)[1:].isdigit():
            minors.append((int(str(key)[1:]) - 1, point))
    for value, point in sorted(minors):
        while len(seats) < value:
            seats.append(None)
        try:
            row, col = _cell_of(float(point[0]), float(point[1]), height, width)
        except (TypeError, ValueError, IndexError):
            seats.append(None)
            continue
        seats.append({"row": row, "col": col, "cradle": False, "nation_realm_id": None})
    return seats


def _powers(world_dir: str, body: Mapping[str, Any],
            roster: Mapping[str, Any]) -> Dict[str, Dict[str, float]]:
    """The saved parameters with the panel's unsaved ones over them: a roster
    nation's by its roster id, a generated nation's by its realm id (``C3``)."""
    from .nation_brief import powers_by_id, powers_by_realm, realm_powers
    out = powers_by_realm(read_json(os.path.join(world_dir, "lore_overrides.json"), {}) or {})
    out.update(powers_by_id(roster))
    asked = body.get("powers") if isinstance(body.get("powers"), Mapping) else {}
    for key, value in asked.items():
        if not isinstance(value, Mapping):
            continue
        found = realm_powers(value)
        if found is None:
            out.pop(str(key), None)
        else:
            out[str(key)] = found
    return out


def preview(world_dir: str, body: Mapping[str, Any]) -> Dict[str, Any]:
    """The realm grid the panel's parameters would grow, and what it measures.

    ``body``: ``powers`` (roster id, or a generated nation's realm id
    ``C<n>``, -> strength, naval_reach, natural_borders) over the saved
    ones, and optionally ``adding``
    (``lat``, ``lon`` and the same three) for a nation not yet founded, which
    previews as realm value ``new_value``. Returns ``realm`` (int16, the
    saved grid's shape), ``land`` and a JSON-safe ``summary``.
    """
    from .config import load_saved_config
    from .nation_brief import load_roster, realm_powers
    from .nations import _cell_of
    from .settlement import (NATURAL_BORDER_SHARE, REALM_MINOR_COST, Settlements,
                             join_islands, natural_border_mask, realm_flood,
                             smooth_frontiers, wilderness_line)
    from .grid_for import grid_for

    started = time.perf_counter()
    fields = _fields(world_dir)
    saved_realm = np.asarray(fields["realm"], dtype=np.int16)
    land = np.asarray(fields["land"], dtype=bool)
    H, W = land.shape
    cfg, _report = load_saved_config(read_json(os.path.join(world_dir, "world_config.json"), {}) or {})
    summary = read_json(os.path.join(world_dir, "world_summary.json"), {}) or {}
    grid = grid_for(cfg, W, H, float(getattr(cfg, "radius_km", 6371.0)))
    roster = load_roster(world_dir)
    powers = _powers(world_dir, body, roster)

    def powers_of(value: int, seat: Mapping[str, Any]):
        """A roster nation's by its roster id, any other's by its realm id."""
        roster_id = str(seat.get("nation_realm_id") or "")
        return powers.get(roster_id) if roster_id else powers.get(f"C{value + 1}")

    seats = _seats(world_dir, summary, land.shape)
    adding = body.get("adding") if isinstance(body.get("adding"), Mapping) else None
    new_value = None
    if adding is not None:
        try:
            row, col = _cell_of(float(adding["lat"]), float(adding["lon"]), H, W)
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError("The new nation needs its capital's latitude and longitude") from exc
        new_value = len(seats)
        found = realm_powers(adding)
        if found is not None:
            powers["__adding__"] = found
        seats.append({"row": row, "col": col, "cradle": True, "nation_realm_id": "__adding__"})
    if not any(seats):
        raise ValueError("This world has no nations to grow")

    elev = np.asarray(fields["elevation"], dtype=float)
    biome = np.asarray(fields.get("biome_id", np.zeros(land.shape, np.int16)))
    hydro = SimpleNamespace(
        max_slope=np.asarray(fields.get("terrain_slope_m_m", np.zeros(land.shape)), dtype=float),
        is_river=np.asarray(fields.get("is_river", np.zeros(land.shape, bool)), dtype=bool),
        is_major_river=_major_rivers(fields, summary))
    surface = None
    if "soil_rockiness" in fields and "soil_drainage" in fields:
        surface = SimpleNamespace(rockiness=fields["soil_rockiness"], drainage=fields["soil_drainage"])
    fantasy = (SimpleNamespace(id_map=fields["fantasy_id"]) if "fantasy_id" in fields
               and getattr(cfg, "fantasy_enabled", True) else None)
    settle = Settlements(grid, cfg, elev, land, hydro, biome, SimpleNamespace(cradles=[]),
                         fantasy=fantasy, surface=surface)

    k = max(1, int(getattr(cfg, "road_coarsen", 4) or 4))
    approximate_grid = False
    while (H // k) * (W // k) > PREVIEW_MAX_CELLS:
        k *= 2
        approximate_grid = True
    cc = settle._coarse(settle._cost_field(), k)
    h, w = cc.shape
    land_c = settle._coarse(land.astype(float), k) > 0.4
    area_c = settle._coarse(grid.cell_area_km2, k)
    barrier_c = settle._coarse(natural_border_mask(
        elev, biome, hydro.is_major_river, getattr(cfg, "biome_vocabulary", "terran")
    ).astype(float), k) >= NATURAL_BORDER_SHARE

    index_of = [value for value, seat in enumerate(seats) if seat]
    rows = [seats[value] for value in index_of]
    weight = np.array([1.0 if seat["cradle"] else REALM_MINOR_COST for seat in rows])
    flood_powers = []
    for i, seat in enumerate(rows):
        found = powers_of(index_of[i], seat)
        flood_powers.append(None if found is None else (found["naval_reach"], found["natural_borders"]))
        if found is not None and found["strength"] != 1.0:
            weight[i] = weight[i] / found["strength"]
    starts = [(min(seat["row"] // k, h - 1), min(seat["col"] // k, w - 1)) for seat in rows]
    walk_km = float(cfg.realm_reach_km)

    # The cost of a kilometre is measured with every seat grown alike, as
    # `Settlements.build_realms` measures it.
    plain = np.array([1.0 if seat["cradle"] else REALM_MINOR_COST for seat in rows])
    flat = getattr(grid, "plane", False)
    edges = {"wrap_rows": flat and getattr(grid, "wraps_y", grid.wraps), "wrap_columns": not flat or grid.wraps}
    owner, dist = realm_flood(cc, starts, plain, **edges)
    places = [{"row": seat["row"], "col": seat["col"]} for seat in rows]
    rates = settle._cost_per_km(owner, dist, [(place, True) for place in places], k, land_c, walk_km)
    reach = walk_km * rates
    # A saved seat keeps the reach the build measured for it; only a seat
    # the world has not got yet is measured here.
    saved_reach = list((summary.get("realm_reach") or {}).get("seat_reach") or [])
    if not approximate_grid:
        for i, value in enumerate(index_of):
            if value < len(saved_reach) and value != new_value:
                reach[i] = float(saved_reach[value])
    owner, dist = realm_flood(cc, starts, weight, reach, powers=flood_powers,
                              sea=~land_c, barrier=barrier_c, **edges)
    share = float(np.clip(cfg.wilderness_share, 0.0, 0.9))
    if share > 0 and land_c.any():
        cut = wilderness_line(dist, land_c, area_c, share)
        owner = np.where(dist > cut, np.int16(-1), owner)
    for i, (y, x) in enumerate(starts):
        owner[y, x] = np.int16(i)

    full = np.repeat(np.repeat(owner, k, axis=0), k, axis=1)[:H, :W]
    if full.shape != (H, W):
        full = np.pad(full, ((0, H - full.shape[0]), (0, W - full.shape[1])), mode="edge")
    flooded = np.where(land, full, -1).astype(np.int16)
    flooded = smooth_frontiers(flooded, land, k)
    # Realm values, not flood indices.
    values = np.asarray(index_of, dtype=np.int16)
    realm = np.where(flooded >= 0, values[np.clip(flooded, 0, None)], -1).astype(np.int16)

    # A border the author traced is canon: it keeps exactly the ground it
    # held, and holds nothing outside it.
    traced = _traced_values(world_dir, summary, roster)
    if traced:
        held = np.isin(saved_realm, list(traced)) & land
        realm = np.where(held, saved_realm, np.where(np.isin(realm, list(traced)), -1, realm))
    naval = {}
    for value, seat in enumerate(seats):
        found = powers_of(value, seat) if seat else None
        if found is not None:
            naval[value] = found["naval_reach"]
    realm, islands = join_islands(grid, realm, land, naval, exclude=sorted(traced))
    for value, seat in enumerate(seats):
        if seat and land[seat["row"], seat["col"]]:
            realm[seat["row"], seat["col"]] = np.int16(value)

    areas = np.asarray(grid.cell_area_km2)
    land_km2 = float(areas[land].sum()) or 1.0
    held_now = land & (realm >= 0)
    count = max(int(realm.max()) + 1, len(seats), 1)
    share_by = np.bincount(realm[held_now], weights=areas[held_now], minlength=count) / land_km2
    held_before = land & (saved_realm >= 0)
    before_by = np.bincount(saved_realm[held_before], weights=areas[held_before],
                            minlength=max(count, int(saved_realm.max()) + 1)) / land_km2
    changed = land & (realm != saved_realm)
    manifest = load_manifest(world_dir) or {}
    return {
        "realm": realm.astype(np.int16), "land": land,
        "summary": {
            "approximate": True,
            "coarsened": bool(approximate_grid),
            "coarsening": int(k),
            "new_value": new_value,
            "islands_joined": int(islands),
            "changed_share": round(float(areas[changed].sum()) / land_km2, 4),
            "shares": {str(value): round(float(share_by[value]), 4)
                       for value in range(count) if share_by[value] > 0},
            "saved_shares": {str(value): round(float(before_by[value]), 4)
                             for value in range(before_by.size) if before_by[value] > 0},
            "seconds": round(time.perf_counter() - started, 2),
            "active_revision": str(manifest.get("active_revision") or "legacy"),
        },
    }


def _traced_values(world_dir: str, summary: Mapping[str, Any],
                   roster: Mapping[str, Any]) -> set:
    """The realm values whose border the author traced and holds as drawn."""
    from .nations import _origin
    out = set()
    if float((summary.get("realm_reach") or {}).get("drawn_realms") or 0) <= 0:
        return out
    if (summary.get("realm_reach") or {}).get("drawn_border_mode") != "fixed":
        return out
    recipe = read_json(os.path.join(world_dir, "terrain_import_recipe.json"), {}) or {}
    canvas = {str(row.get("name") or "").strip().casefold()
              for row in ((recipe.get("drawn_canvas") or {}).get("realms") or [])
              if isinstance(row, Mapping)} if isinstance(recipe, Mapping) else set()
    rows = [row for row in roster.get("realms") or [] if isinstance(row, Mapping)]
    for value, cradle in enumerate(summary.get("cradles") or []):
        if _origin(cradle, rows, canvas) == "drawn":
            out.add(value)
    return out


def payload(world_dir: str, body: Mapping[str, Any]) -> bytes:
    """The preview packed as the Nations panel's realm field
    (world/nations.field_payload), with its summary in the header."""
    import json
    import struct
    from .nations import FIELD_MAGIC, SCHEMA_VERSION
    result = preview(world_dir, body)
    realm = np.ascontiguousarray(result["realm"], dtype="<i2")
    land = np.ascontiguousarray(result["land"], dtype=np.uint8)
    config = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
    header = json.dumps({
        "schema_version": SCHEMA_VERSION,
        "width": int(realm.shape[1]), "height": int(realm.shape[0]),
        "radius_km": float(config.get("radius_km") or 6371.0),
        "active_revision": result["summary"]["active_revision"],
        "dtype": "int16",
        "preview": result["summary"],
    }, separators=(",", ":")).encode("utf-8")
    return FIELD_MAGIC + struct.pack("<I", len(header)) + header + realm.tobytes() + land.tobytes()

"""Coastal landforms and grid-scale landmark candidates."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np

from world.geosite_candidates import _pick, _record, _thin
from world.sea_basins import INLAND_SEA_MIN_AREA_KM2
from world.geosite_ground import (
    _Ground,
    _component_cells,
    _components,
    _dilate,
    _rng,
    _shift,
    _window_max,
    _window_mean,
    _window_min,
)


# ---------------------------------------------------------------------------
# Coastal landforms
# ---------------------------------------------------------------------------

def coastal_landforms(g: _Ground, seed: int, atolls: Sequence[Mapping[str, Any]],
                      named_waters: Sequence[Tuple[int, int]], *, authored: bool = False,
                      forms: Optional[Mapping[str, Any]] = None,
                      river_cells: Optional[Mapping[int, str]] = None,
                      volcanoes: Sequence[Mapping[str, Any]] = ()) -> List[Dict[str, Any]]:
    """Fjords, sounds, lagoons, barrier coasts and cays, and the landforms
    the coastal steps shaped: drowned valleys, estuaries, headlands, sea
    cliffs, isthmuses and island arcs (world/geosite_shaped.py).

    Fjords are read from the troughs the ice cut (``fjord_density``) where
    the world saved them; an author's own map, or a world without them, has
    its fjords found from the shape of the shore, as sounds, lagoons,
    barrier coasts and cays still are. ``authored`` says the coast is an
    imported or drawn map's; ``forms`` is the coastal-forms report and
    ``river_cells`` the named river each channel cell runs in.

    Only the sea counts: water in a basin smaller than an inland sea (the
    90,000 km2 of world/sea_basins.py) is a lake whatever its level. A shore broken into
    a scatter of specks -- a fringe of one-cell islands -- is left alone: at
    the grid's scale that is noise, and a named lagoon in it would be too.

    Lagoons, barrier coasts, spits, cays and reefs are read from the ground
    the sea built (world/coastal_deposits.py: ``coastal_deposit_kind``, the
    barrier, spit, reef and cay densities) where the world saved it, and
    from the shape of the shore where it did not.
    """
    from world import geosite_shaped as shaped
    out: List[Dict[str, Any]] = []
    rows, cols = g.shape
    water_labels, water_n = _components(g.sea)
    ocean = np.zeros(g.shape, dtype=bool)
    for cells in _component_cells(water_labels, water_n):
        if float(g.area[cells[:, 0], cells[:, 1]].sum()) >= INLAND_SEA_MIN_AREA_KM2:
            ocean[cells[:, 0], cells[:, 1]] = True
    if not ocean.any():
        return out
    solid = ~ocean                                  # land, lakes and ponds
    land_f1 = _window_mean(solid.astype(float), 1)
    land_f2 = _window_mean(solid.astype(float), 2)
    land_f3 = _window_mean(solid.astype(float), 3)
    coast = solid & _dilate(ocean, 1)
    shore = ocean & _dilate(solid, 1)
    speckle = _window_mean((coast | shore).astype(float), 3)
    open_water = ocean & (land_f3 <= 0.3)
    # Steps along the water from open sea: how far an inlet reaches inland.
    reach = np.full(g.shape, 99, dtype=np.int16)
    reach[open_water] = 0
    frontier = open_water
    for step in range(1, 12):
        frontier = _dilate(frontier, 1) & ocean & (reach == 99)
        if not frontier.any():
            break
        reach[frontier] = step
    # Narrow: land within two cells on both sides, along any of four axes.
    narrow = np.zeros(g.shape, dtype=bool)
    for dr, dc in ((0, 1), (1, 0), (1, 1), (1, -1)):
        ahead = _shift(solid, dr, dc, False) | _shift(solid, 2 * dr, 2 * dc, False)
        behind = _shift(solid, -dr, -dc, False) | _shift(solid, -2 * dr, -2 * dc, False)
        narrow |= ahead & behind
    high_land = np.where(solid, g.elevation, -1e4)
    wall1 = _window_max(high_land, 1)
    wall2 = _window_max(high_land, 2)
    # Ground the ice cut or could have: measured glacial scour, ice today,
    # a strong glacial legacy, or a cold coast far enough from the equator
    # that its valleys held glaciers in a colder age.
    scoured = _dilate((g.glacial_erosion > 30.0) | (g.ice > 0.3) | (g.glacial >= 0.6)
                      | ((np.abs(g.lat) >= 48.0) & (g.temp < 5.0)), 2) & (np.abs(g.lat) >= 40.0)
    named = {(int(r), int(c)) for r, c in named_waters}

    # Water within two cells of two separate landmasses of some size: a
    # channel. A channel is a sound, never a fjord, however deep.
    land_labels, land_n = _components(g.land)
    sizes = np.bincount(land_labels[land_labels >= 0], minlength=max(land_n, 1))
    lab = np.where((land_labels >= 0) & (sizes[np.maximum(land_labels, 0)] >= 8), land_labels, -1)
    nearest = np.full(g.shape, -1, dtype=np.int32)
    other = np.zeros(g.shape, dtype=bool)
    for dr in range(-2, 3):
        shifted = _shift(lab, dr, 0, -1)
        for dc in range(-2, 3):
            s = np.roll(shifted, dc, axis=1)
            fresh = (nearest < 0) & (s >= 0)
            nearest = np.where(fresh, s, nearest)
            other |= (s >= 0) & (nearest >= 0) & (s != nearest)
    ctx = SimpleNamespace(ocean=ocean, solid=solid, coast=coast, reach=reach, wall1=wall1,
                          wall2=wall2, land_f1=land_f1, land_f3=land_f3, scoured=scoured,
                          speckle=speckle, named=named, taken=np.zeros(g.shape, dtype=bool))
    if shaped.reads_fjords(g, authored):
        # Fjords: the troughs the outlet glaciers cut.
        out.extend(shaped.fjord_systems(g, ctx))
        taken = ctx.taken.copy()
    else:
        # Fjords on an author's map: deep, narrow inlets reaching inland
        # between steep walls, on ground the ice scoured.
        fjord_cells = ocean & (reach >= 2) & (reach < 99) & narrow & (land_f2 >= 0.55) & scoured \
            & (speckle < 0.5) \
            & (wall1 >= 500.0) & (g.elevation <= -80.0) & ~other
        labels, n = _components(fjord_cells)
        fjords = []
        for cells in _component_cells(labels, n):
            depth_reach = reach[cells[:, 0], cells[:, 1]]
            if int(depth_reach.max()) < 3 or cells.shape[0] < 2:
                continue
            r, c = cells[int(np.argmax(depth_reach))]
            length = int(round((int(depth_reach.max()) + 1) * g.cell_km))
            depth = float(-g.elevation[cells[:, 0], cells[:, 1]].min())
            wall = float(wall1[cells[:, 0], cells[:, 1]].max())
            fjords.append((length, int(r), int(c), depth, wall))
        fjords.sort(key=lambda t: (-t[0], -t[4], t[1], t[2]))
        for length, r, c, depth, wall in fjords[:20]:
            out.append(_record(g, "fjord", r, c, length_km=length, depth_m=int(round(depth)),
                               wall_m=int(round(wall)),
                               reason=(f"An inlet reaching about {length:,} km inland between walls of "
                                       f"{int(wall):,} m, on ground the ice scoured")))
        taken = fjord_cells.copy()
    ctx.taken = taken

    # Sounds: a narrow stretch of sea between two landmasses of some size.
    channel = ocean & other & ~taken & (speckle < 0.55) & (g.ice < 0.5)
    labels, n = _components(channel)
    sounds = []
    for cells in _component_cells(labels, n):
        if cells.shape[0] < 3 or cells.shape[0] > 160:
            continue
        if any((int(a), int(b)) in named for a, b in cells):
            continue
        mid = cells[len(cells) // 2]
        depth = float(-g.elevation[cells[:, 0], cells[:, 1]].mean())
        span = max(np.ptp(cells[:, 0]), min(np.ptp(cells[:, 1]), cols - np.ptp(cells[:, 1])))
        sounds.append((cells.shape[0], int(mid[0]), int(mid[1]), depth, int(span) + 1))
    sounds.sort(key=lambda t: (-t[0], t[1], t[2]))
    for size, r, c, depth, span in sounds[:14]:
        length = int(round(span * g.cell_km))
        out.append(_record(g, "sound", r, c, length_km=length, depth_m=int(round(depth)),
                           reason=f"About {length:,} km of narrow sea between two separate landmasses"))
        taken[r, c] = True

    # Lagoons, barrier coasts, spits, cays and reefs: the ground the sea
    # built (world/coastal_deposits.py) where the world saved it.
    if shaped.reads_deposits(g, authored):
        out.extend(shaped.deposit_coasts(g, ctx, atolls))
    else:
        out.extend(_deposits_by_shape(g, ctx, atolls, land_labels, sizes))

    # What the waves, the ice and the sea's rise shaped, after the older
    # kinds so their ids and names hold; no two sites on one place.
    out.extend(shaped.drowned_mouths(g, ctx, forms, river_cells or {}))
    out.extend(shaped.worn_coast(g, ctx))
    out.extend(shaped.isthmuses(g, ctx))
    out.extend(shaped.island_arcs(g, volcanoes))
    return shaped.clear_of(g, _thin(g, out), atolls)


def _deposits_by_shape(g: _Ground, ctx, atolls: Sequence[Mapping[str, Any]],
                       land_labels: np.ndarray, sizes: np.ndarray) -> List[Dict[str, Any]]:
    """Lagoons, barrier coasts and cays read from the shape of the shore,
    for a world that saved no coastal deposits (an author's map, or a world
    built with ``coastal_deposition`` at 0)."""
    ocean, solid, coast, reach, taken = ctx.ocean, ctx.solid, ctx.coast, ctx.reach, ctx.taken
    land_f1, land_f3, wall2, scoured, speckle = (ctx.land_f1, ctx.land_f3, ctx.wall2,
                                                 ctx.scoured, ctx.speckle)
    rows, cols = g.shape
    out: List[Dict[str, Any]] = []
    # Lagoons: shallow water almost enclosed by low land, out of the ice.
    lagoon_cells = ocean & (reach >= 1) & (reach < 99) & (land_f1 >= 0.6) & (g.elevation > -40.0) \
        & (wall2 < 150.0) & ~scoured & (g.temp > 4.0) & ~taken & (speckle < 0.45)
    labels, n = _components(lagoon_cells)
    lagoons = []
    for cells in _component_cells(labels, n):
        if cells.shape[0] > 30:
            continue
        enclosure = land_f1[cells[:, 0], cells[:, 1]]
        r, c = cells[int(np.argmax(enclosure))]
        area = float(g.area[cells[:, 0], cells[:, 1]].sum())
        lagoons.append((area, int(r), int(c)))
    lagoons.sort(key=lambda t: (-t[0], t[1], t[2]))
    for area, r, c in lagoons[:8]:
        out.append(_record(g, "lagoon", r, c, area_km2=int(round(area, -2)),
                           reason="Shallow water almost closed off from the sea by low land"))

    # Barrier coasts: long, fairly straight runs of low sandy coast over a
    # shallow shelf, with small tides and no ice.
    shelf = _window_min(np.where(ocean, g.elevation, 0.0), 2)
    behind = _window_max(np.where(solid, g.elevation, -1e4), 2)
    hard = g.rock.get("ancient_shield", np.zeros(g.shape, bool)) \
        | g.rock.get("young_orogen", np.zeros(g.shape, bool)) \
        | g.rock.get("volcanic_arc", np.zeros(g.shape, bool))
    barrier_cells = coast & g.land & ~g.lake & (g.elevation < 40.0) & (behind < 120.0) \
        & (shelf > -80.0) & (g.tide < 4.0) & ~hard & (g.ice < 0.1) & (g.permafrost < 0.3) \
        & ~scoured & (land_f3 >= 0.3) & (land_f3 <= 0.72) & (speckle < 0.4)
    labels, n = _components(barrier_cells)
    barriers = []
    for cells in _component_cells(labels, n):
        if cells.shape[0] < 6:
            continue
        mid = cells[len(cells) // 2]
        barriers.append((cells.shape[0], int(mid[0]), int(mid[1])))
    barriers.sort(key=lambda t: (-t[0], t[1], t[2]))
    for size, r, c in barriers[:10]:
        length = int(round(size * g.cell_km))
        out.append(_record(g, "barrier", r, c, length_km=length,
                           reason=(f"About {length:,} km of low, sandy coast on a shallow shelf with small "
                                   "tides: barrier islands with a lagoon behind them")))

    # Cays: tiny, low islands standing in open, warm, shallow water.
    island = np.where(land_labels >= 0, sizes[np.maximum(land_labels, 0)], 0)
    bank = _window_min(np.where(ocean, g.elevation, 0.0), 2) > -300.0
    volcanic = g.rock.get("volcanic_arc", np.zeros(g.shape, bool))
    cay_cells = g.land & (island > 0) & (island <= 3) & (g.elevation < 50.0) & bank \
        & (g.temp >= 22.0) & ~volcanic & (land_f3 <= 0.3)
    for row in atolls:
        r, c = int(row["row"]), int(row["col"])
        for dr in range(-3, 4):
            if 0 <= r + dr < rows:
                cay_cells[r + dr, [(c + dc) % cols for dc in range(-3, 4)]] = False
    labels, n = _components(_dilate(cay_cells, 4))
    cays = []
    for group in _component_cells(labels, n):
        members = group[cay_cells[group[:, 0], group[:, 1]]]
        if members.shape[0] < 2:
            continue
        r, c = members[0]
        cays.append((members.shape[0], int(r), int(c)))
    cays.sort(key=lambda t: (-t[0], t[1], t[2]))
    for size, r, c in cays[:10]:
        out.append(_record(g, "cay", r, c, islands=int(size),
                           reason="Tiny, low islands of reef sand in warm, shallow, open water"))
    return out


def landmarks(g: _Ground, fields: Mapping[str, Any], seed: int) -> List[Dict[str, Any]]:
    """Prominent peaks and evidence-backed water-site candidates.

    Independent seeded streams, appended after all older site families, keep
    their placement and names stable. Missing hydrology never invents falls.
    """
    low = _window_min(g.elevation, 2)
    local_relief = np.maximum(g.elevation - low, 0)
    peak = g.ground & g.peak2 & (g.elevation > 700) & (local_relief > 200)
    rows = [_record(g, "peak", r, c, local_relief_m=round(float(local_relief[r, c]), 1),
                    reason="a local summit with over 200 m of relief within two cells; not topographic prominence")
            for r, c, _ in _pick(g, local_relief, peak, 160, 180, _rng(seed, "landmark-peaks"))]
    if {"is_river", "channel_receiver", "discharge_mean_m3s"} <= set(fields):
        # The drop is taken to the next cell of the drawn channel, the one
        # course the river's water follows (world/settled_water.py).
        receiver = np.asarray(fields["channel_receiver"], dtype=int)
        flat = g.elevation.reshape(-1)
        valid = (receiver >= 0) & (receiver < flat.size)
        target = np.clip(receiver, 0, flat.size - 1)
        drop = np.maximum(g.elevation - flat[target], 0)
        river = np.asarray(fields["is_river"], dtype=bool)
        flow = np.asarray(fields["discharge_mean_m3s"], dtype=float)
        xyz = g.grid.xyz.reshape(-1, 3)
        routed = np.flatnonzero(g.ground & river & valid & (flow > 1))
        distance_m = np.arccos(np.clip(np.sum(xyz[routed] * xyz[target.reshape(-1)[routed]], axis=1), -1, 1))
        distance_m *= g.radius_km * 1000
        gradient = np.zeros(g.shape)
        gradient.reshape(-1)[routed] = np.divide(drop.reshape(-1)[routed], distance_m,
            out=np.zeros(routed.size), where=distance_m > 0)
        falls = g.ground & river & valid & g.ground.reshape(-1)[target] & river.reshape(-1)[target] \
            & (gradient > .01) & (flow > 1)
        for r, c, _ in _pick(g, drop * np.sqrt(np.maximum(flow, 0)), falls, 80, 140, _rng(seed, "landmark-falls")):
            rows.append(_record(g, "waterfall", r, c, drop_across_cell_m=round(float(drop[r, c]), 1),
                                reach_gradient=round(float(gradient[r, c]), 5),
                                reason="a routed river reach with over 1% gradient; not a measured waterfall"))
    if {"aridity", "depth_to_water_m", "salt_pan"} <= set(fields):
        depth = np.asarray(fields["depth_to_water_m"], dtype=float)
        dry = np.asarray(fields["aridity"], dtype=float) < .5
        pan = np.asarray(fields["salt_pan"], dtype=bool)
        oasis = g.ground & dry & ~pan & np.isfinite(depth) & (depth >= 0) & (depth < 12)
        if {"land", "is_river", "lake", "aquifer_thickness_m"} <= set(fields):
            # The oases towns and fields use: where the water comes out, over
            # rock that yields a well (decision_maps.groundwater_sources), so
            # the landmark, the irrigation and the settlements agree.
            from .decision_maps import groundwater_sources
            oasis &= groundwater_sources(fields)
        for r, c, _ in _pick(g, 12 - depth, oasis, 80, 140, _rng(seed, "landmark-oases")):
            rows.append(_record(g, "oasis", r, c, depth_to_water_m=round(float(depth[r, c]), 1),
                                reason="dry ground over shallow groundwater; water salinity and potability are not modelled"))
    rows.extend(depressions(g, fields))
    return rows


#: The most dry depressions a world names, largest first.
DEPRESSION_LIMIT = 12


def depressions(g: _Ground, fields: Mapping[str, Any]) -> List[Dict[str, Any]]:
    """Dry ground below the sea's level: one site per hollow, at its floor.

    A hollow the ocean does not reach is land (world/sea_basins.py); where
    evaporation keeps it from filling, its floor stands below the datum, as
    Death Valley's and the Qattara's do. Each connected stretch of such dry
    ground is one depression, placed at its lowest cell, largest first.
    """
    from .sea_basins import water_components
    dry = g.ground & (g.elevation < 0.0)
    if not dry.any():
        return []
    labels, areas = water_components(g.grid, dry)
    pan = (np.asarray(fields["salt_pan"], dtype=bool)
           if "salt_pan" in g.has else np.zeros(g.shape, dtype=bool))
    beside = g.grid.neighbors8(g.lake.astype(np.int8)).max(axis=0) > 0
    rows = []
    for label in range(min(int(areas.size), DEPRESSION_LIMIT)):
        cells = labels == label
        floor = np.where(cells, g.elevation, np.inf)
        r, c = np.unravel_index(int(np.argmin(floor)), g.shape)
        salt = bool((cells & pan).any())
        lake = bool((cells & beside).any())
        holds = ("a salt flat and a lake" if salt and lake else "a salt flat" if salt
                 else "a lake's shore" if lake else "dry ground")
        rows.append(_record(g, "depression", r, c,
                            lowest_m=int(round(float(g.elevation[r, c]))),
                            below_sea_level_km2=int(round(float(areas[label]))),
                            holds=holds,
                            reason=f"{holds} below the sea's level in a hollow the ocean does not reach"))
    return rows

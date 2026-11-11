"""Explicit planning scenarios, not a reconstruction of population history.

Routes use spherical distances on a bounded graph. Terrestrial and marine
graphs conservatively close mixed coast cells when reducing a large world;
they never open a passage through a saved land/water barrier.
"""
from __future__ import annotations

import os
from functools import lru_cache

import numpy as np

from .graph_routes import shortest_paths
from .manifest import load_json
from .ui_text import Text, messages

HUMAN_VIEWS = {"human_migration", "stone_age", "bronze_age", "iron_age"}
ROUTE_VIEWS = {"human_migration", "bird_migration", "whale_migration"}
SCENARIO_VIEWS = HUMAN_VIEWS | {"spheres_of_influence", "bird_migration", "whale_migration"}
SEASONS = (("spring", "Northward spring / southern autumn"),
           ("autumn", "Southward autumn / southern spring"))


def summary(world_dir):
    try:
        saved = load_json(os.path.join(world_dir, "world_summary.json"))
        return saved if isinstance(saved, dict) else {}
    except (OSError, ValueError, TypeError):
        return {}


def places(world_dir):
    """Use canonical named settlements, including authored settlements."""
    saved = summary(world_dir)
    names = (saved.get("names") or {}).get("cities") or {}
    result = []
    for group, prefix in (("cradles", "C"), ("secondary_centres", "s"), ("towns", "t")):
        for index, place in enumerate(saved.get(group) or [], 1):
            if not isinstance(place, dict):
                continue
            key = f"{prefix}{index}"
            try:
                lat, lon = float(place["lat"]), float(place["lon"])
            except (KeyError, TypeError, ValueError):
                continue
            if np.isfinite(lat) and np.isfinite(lon) and -90 <= lat <= 90:
                result.append(dict(key=key, label=str(names.get(key) or place.get("name") or key),
                                   lat=lat, lon=(lon + 180) % 360 - 180))
    return result


def parameters(world_dir, view_id, fields):
    """Offer only origins the drawing can start from (see ``can_start``).

    Origins left out are named in the parameter's ``note``, in plain words,
    so the author learns which settlements or realms are missing from the
    list and why; the picker shows it beside itself.
    """
    if view_id in HUMAN_VIEWS:
        settlements = places(world_dir)
        if not settlements:
            return None
        origins = drawable_places(settlements, fields["land"])
        if not origins:
            return None
        parameter = dict(key="origin", label="Starting settlement", default=origins[0]["key"],
                         options=[{k: row[k] for k in ("key", "label")} for row in origins])
        offered = {row["key"] for row in origins}
        return [_noted(parameter, [row["label"] for row in settlements if row["key"] not in offered])]
    if view_id == "spheres_of_influence":
        names = (summary(world_dir).get("names") or {}).get("realms") or {}
        native_land = np.asarray(fields["land"], bool)
        realms = realm_cells(native_land, fields["realm"])
        ids = sorted(realms)
        passable = graph_fields({"land": native_land})[0]["all_land"]
        starts = [x for x in ids if can_start(passable, realms[x])]
        if not starts:
            return None

        def label(x):
            return str(names.get(f"C{x + 1}") or f"Realm {x + 1}")
        options = [dict(key=str(x), label=label(x)) for x in starts]
        parameter = dict(key="origin", label="Influencing realm", default=options[0]["key"], options=options)
        return [_noted(parameter, [label(x) for x in ids if x not in starts])]
    if view_id in {"bird_migration", "whale_migration"}:
        return [dict(key="season", label="Journey direction", default="spring",
                     options=[dict(key=key, label=value) for key, value in SEASONS])]
    return []


#: How many left-out origins a note names before it counts the rest.
NOTE_NAMES = 5


def _noted(parameter, left_out):
    """Name the origins ``left_out`` and say why, in the reader's language
    (world/ui_text.py; the names are the author's)."""
    if not left_out:
        return parameter
    names = ", ".join(left_out[:NOTE_NAMES])
    if len(left_out) > NOTE_NAMES:
        names = Text("{names} and {count} more", names=names, count=len(left_out) - NOTE_NAMES)
    if len(left_out) == 1:
        note = Text("Not offered as a start: {names}. It lies on an island or a strip of coast "
                    "too small to trace a journey across.", names=names)
    else:
        note = Text("Not offered as a start: {names}. They lie on islands or strips of coast "
                    "too small to trace a journey across.", names=names)
    parameter["note"] = note
    parameter["i18n"] = messages(parameter, ("note",))
    return parameter


def no_start_reason(world_dir, view_id):
    """Why a history map with origins to offer is not offered at all, or None."""
    try:
        with np.load(os.path.join(world_dir, "world_data.npz"), allow_pickle=False) as data:
            fields = {name: np.asarray(data[name]) for name in ("land", "realm") if name in data.files}
    except (OSError, ValueError):
        return None
    if "land" not in fields:
        return None
    land = np.asarray(fields["land"], bool)
    if view_id in HUMAN_VIEWS:
        candidates, noun = bool(places(world_dir)), "saved settlement"
    elif view_id == "spheres_of_influence" and "realm" in fields:
        candidates, noun = bool((fields["realm"][land] >= 0).any()), "realm"
    else:
        return None
    if not candidates or parameters(world_dir, view_id, fields) is not None:
        return None
    return (f"No {noun} can start this map: each lies on an island or a strip of coast "
            "too small to trace a journey across.")


def can_start(passable, seeds):
    """The one test for a drawable origin: a seed cell snaps onto passable ground.

    ``seeds`` are the origin's graph cells as (row, col) pairs. ``calculate``
    refuses an origin exactly when this is false, and the catalogue offers
    an origin only when it is true.
    """
    return any(snap_cell(passable, int(r), int(c)) is not None for r, c in seeds)


def drawable_places(settlements, native_land):
    """The settlements a land route can start from, in catalogue order."""
    passable = graph_fields({"land": np.asarray(native_land, bool)})[0]["all_land"]
    return [place for place in settlements
            if can_start(passable, [cells(place["lat"], place["lon"], passable.shape)])]


def realm_cells(native_land, realm):
    """Each realm's graph cells: every block holding any of its land.

    Even a realm smaller than a block has one, so it still has an origin.
    """
    native_land = np.asarray(native_land, bool)
    realm = np.asarray(realm)
    reduced, rows, cols = graph_fields({"land": native_land})
    gh, gw = reduced["land"].shape
    rr, cc = np.nonzero(native_land & (realm >= 0))
    pairs = np.unique(realm[rr, cc].astype(np.int64) * (gh * gw) + rows[rr] * gw + cols[cc])
    ids, flat = np.divmod(pairs, gh * gw)
    return {int(x): np.column_stack(np.divmod(flat[ids == x], gw)) for x in np.unique(ids)}


def cells(lat, lon, shape):
    h, w = shape
    return (int(np.clip((90 - lat) / 180 * h, 0, h - 1)),
            int((lon + 180) / 360 * w) % w)


def coords(cell, shape):
    r, c = cell
    h, w = shape
    return (90 - (r + .5) * 180 / h, -180 + (c + .5) * 360 / w)


def graph_fields(fields, limit=120):
    """Partition whole latitude/longitude spans; keep every original cell."""
    shape = fields["land"].shape
    h, w = shape
    gh, gw = min(h, limit), min(w, limit * 2)
    rr = np.linspace(0, h, gh + 1, dtype=int)
    cc = np.linspace(0, w, gw + 1, dtype=int)
    reduced = {}
    for key, value in fields.items():
        a = np.asarray(value)
        if a.shape != shape:
            continue
        sums = np.add.reduceat(np.add.reduceat(a.astype(float), rr[:-1], axis=0), cc[:-1], axis=1)
        sizes = np.diff(rr)[:, None] * np.diff(cc)[None, :]
        reduced[key] = sums / sizes
    fraction = reduced["land"]
    reduced["land_fraction"] = fraction
    reduced["all_land"] = fraction == 1
    reduced["all_ocean"] = fraction == 0
    reduced["land"] = fraction >= .5
    rows = np.minimum(np.searchsorted(rr[1:], np.arange(h), side="right"), gh - 1)
    cols = np.minimum(np.searchsorted(cc[1:], np.arange(w), side="right"), gw - 1)
    return reduced, rows, cols


@lru_cache(maxsize=8)
def geometry(shape, radius_km):
    """Eight spherical graph neighbours; clamp poles and wrap longitude."""
    h, w = shape
    rr, cc = np.indices(shape)
    lat = np.deg2rad(90 - (rr + .5) * 180 / h)
    a, b, lengths, diagonals = [], [], [], []
    for dr in (-1, 0, 1):
        for dc in (-1, 0, 1):
            if not dr and not dc:
                continue
            r2, c2 = rr + dr, (cc + dc) % w
            valid = (r2 >= 0) & (r2 < h)
            lat2 = np.deg2rad(90 - (r2 + .5) * 180 / h)
            hav = np.sin((lat2 - lat) / 2) ** 2 + np.cos(lat) * np.cos(lat2) * np.sin(np.pi * dc / w) ** 2
            distance = 2 * radius_km * np.arcsin(np.sqrt(np.clip(hav, 0, 1)))
            a.append((rr * w + cc)[valid]); b.append((r2 * w + c2)[valid])
            lengths.append(distance[valid])
            # Reject diagonal corner cutting through water/land obstacles.
            diagonals.append(((rr * w + c2)[valid], (r2 * w + cc)[valid]))
    return np.concatenate(a), np.concatenate(b), np.concatenate(lengths), tuple(diagonals)


def solve(passable, friction, seeds, radius_km):
    shape = passable.shape
    h, w = shape
    a, b, length, corners = geometry(shape, float(radius_km))
    mask = passable.ravel()
    allowed = mask[a] & mask[b]
    offset = 0
    for x, y in corners:
        n = len(x)
        allowed[offset:offset + n] &= mask[x] & mask[y]
        offset += n
    cost = friction.ravel()
    indices = np.flatnonzero(snap_seeds(passable, seeds).ravel())
    if not indices.size:
        return np.full(shape, np.inf), np.full(shape, -9999, int)
    adjacency = [[] for _ in range(h * w)]
    edge_cost = length[allowed] * (cost[a[allowed]] + cost[b[allowed]]) / 2
    for source, target, weight in zip(a[allowed], b[allowed], edge_cost):
        adjacency[int(source)].append((int(target), float(weight)))
    routes = shortest_paths(h * w, (int(index) for index in indices),
                            lambda node: adjacency[node], missing_parent=-9999)
    return routes.distance.reshape(shape), routes.previous.reshape(shape)


def snap_seeds(passable, seeds, radius=2):
    """Move blocked origins to nearby graph cells without opening barriers.

    The search is bounded to two coarse cells in each direction. Longitude
    wraps, latitude stops at the poles, and spherical distance chooses the
    nearest candidate with a stable row/column tie break.
    """
    passable = np.asarray(passable, bool)
    seeds = np.asarray(seeds, bool)
    result = seeds & passable
    for r, c in np.argwhere(seeds & ~passable):
        cell = snap_cell(passable, int(r), int(c), radius)
        if cell is not None:
            result[cell] = True
    return result


def snap_cell(passable, r, c, radius=2):
    """Where ``snap_seeds`` moves one origin cell, or None if it cannot."""
    passable = np.asarray(passable, bool)
    if passable[r, c]:
        return r, c
    h, w = passable.shape
    rr = np.arange(max(0, r - radius), min(h, r + radius + 1))
    cc = (np.arange(c - radius, c + radius + 1) % w)
    candidates = np.argwhere(passable[rr[:, None], cc[None, :]])
    if not len(candidates):
        return None
    cr, cl = rr[candidates[:, 0]], cc[candidates[:, 1]]
    lat = np.deg2rad(90 - (r + .5) * 180 / h)
    other = np.deg2rad(90 - (cr + .5) * 180 / h)
    hav = (np.sin((other - lat) / 2) ** 2
           + np.cos(lat) * np.cos(other) * np.sin(np.pi * (cl - c) / w) ** 2)
    nearest = np.lexsort((cl, cr, hav))[0]
    return int(cr[nearest]), int(cl[nearest])


def path_to(previous, target):
    shape = previous.shape
    current = np.ravel_multi_index(target, shape)
    result = []
    for _ in range(previous.size):
        result.append(np.unravel_index(current, shape))
        current = int(previous.ravel()[current])
        if current < 0:
            break
    return list(reversed(result))


def _route(path, shape):
    return [coords(cell, shape) for cell in path]


def calculate(view_id, fields, world_dir, radius_km, origin=None, season="spring"):
    native_land = np.asarray(fields["land"], bool)
    f, rows, cols = graph_fields(fields)
    shape = f["land"].shape
    land = f["all_land"]
    elev = np.maximum(f["elevation"], 0)
    # This is distance times an explicit terrain/habitat penalty, not time.
    friction = 1 + elev / 1600 + np.maximum(.7 - f.get("aridity", np.ones(shape)), 0) * 2
    routes = []
    if view_id in HUMAN_VIEWS | {"spheres_of_influence"} and origin in (None, ""):
        # With no origin named (a hover reading), start where the catalogue's
        # default does, never at an origin it leaves out.
        offered = parameters(world_dir, view_id, fields)
        origin = offered[0]["default"] if offered else None
    if view_id in HUMAN_VIEWS:
        choices = places(world_dir)
        selected = next((x for x in choices if x["key"] == origin), choices[0] if choices else None)
        start = [cells(selected["lat"], selected["lon"], shape)] if selected else []
        if not can_start(land, start):
            raise ValueError('Origin unreachable: no passable nearby land. Choose a settlement farther inland.')
        seeds = np.zeros(shape, bool)
        seeds[start[0]] = True
        distance, previous = solve(land, friction, seeds, radius_km)
        if view_id == "human_migration":
            value = np.where(np.isfinite(distance), distance, np.nan)
            if selected:
                routes.append([(selected["lat"], selected["lon"])])
            # Routes radiate towards actual named settlements on this landmass.
            seen = set()
            for place in choices:
                target = cells(place["lat"], place["lon"], shape)
                if target in seen or not np.isfinite(distance[target]) or distance[target] <= 0:
                    continue
                seen.add(target)
                routes.append(_route(path_to(previous, target), shape))
                if len(routes) >= 24:
                    break
        else:
            suitability = np.clip(f["soil_fertility"], 0, 1) * np.clip(f["aridity"] / .8, 0, 1)
            comfort = np.clip((f["temp_annual"] + 5) / 20, 0, 1) * np.clip((45 - f["temp_annual"]) / 15, 0, 1)
            value = suitability * comfort * np.exp(-distance / 3000)
            if view_id in {"bronze_age", "iron_age"}:
                # Every modelled prospect, worked or not: a scenario asks what
                # the ground could support, so it reads potential, as its
                # limitation says, where the markets read worked deposits only.
                from .deposits import world_deposits
                prospects = world_deposits(world_dir, write_cache=False).get("deposits") or []
                needed = ("copper", "tin") if view_id == "bronze_age" else ("iron",)
                access = []
                for mineral in needed:
                    source = np.zeros(shape, bool)
                    for deposit in prospects:
                        if deposit.get("mineral") == mineral:
                            source[cells(float(deposit["lat"]), float(deposit["lon"]), shape)] = True
                    reach, _ = solve(land, friction, source, radius_km)
                    access.append(np.exp(-reach / 1200))
                # Both copper AND tin must be accessible for this tin-bronze scenario.
                value *= np.minimum.reduce(access)
            value = np.where(land & np.isfinite(distance), value, np.nan)
            # Relative to the best ground this origin reaches: the product of
            # four fractions ran 0 to 0.07 on an Iron Age map keyed 0 to 1,
            # so the whole landmass was one pale colour.
            best = float(np.nanmax(value)) if np.isfinite(value).any() else 0.0
            if best > 0:
                value = value / best
    elif view_id == "spheres_of_influence":
        start = realm_cells(native_land, np.asarray(fields["realm"], int)).get(
            int(origin or 0), np.empty((0, 2), int))
        if not can_start(land, start):
            raise ValueError('Origin unreachable: this realm has no passable nearby land. Choose another realm.')
        source = np.zeros(shape, bool)
        source[start[:, 0], start[:, 1]] = True
        distance, _ = solve(land, friction, source, radius_km)
        value = np.where(land & np.isfinite(distance), np.exp(-distance / 1500), np.nan)
    else:
        value, routes = migration(view_id, f, radius_km, season)
    full = value[rows[:, None], cols[None, :]]
    full = np.where(~native_land if view_id == "whale_migration" else
                    native_land if view_id in HUMAN_VIEWS | {"spheres_of_influence"} else True,
                    full, np.nan)
    return {view_id + "_index": full, "atlas_routes": routes}


def migration(view_id, f, radius_km, season):
    shape = f["land"].shape
    h, w = shape
    latitude = np.broadcast_to(90 - (np.arange(h)[:, None] + .5) * 180 / h, shape)
    temperature = f["temp_annual"]
    if view_id == "whale_migration":
        passable = f["all_ocean"] & (f["ice_fraction"] < .5) & (f["elevation"] < -20)
        warm = passable & (np.abs(latitude) < 30) & (temperature >= 18) & (temperature <= 30)
        cool = passable & (np.abs(latitude) >= 35) & (temperature >= -2) & (temperature <= 16)
        # Explicit feeding analogue: cool ocean and shelf access, not prey biomass.
        potential = np.where(warm, .7, np.where(cool, 1., .08))
        friction = 1 + 2 * (1 - potential)
    else:
        passable = np.ones(shape, bool)
        vegetation = f["canopy"] > .15
        warm = f["all_land"] & vegetation & (np.abs(latitude) < 30) & (temperature >= 10)
        cool = f["all_land"] & vegetation & (np.abs(latitude) >= 35) & (np.abs(latitude) < 65) & (temperature > -5)
        potential = np.where(warm | cool, 1., np.where(f["all_land"], .25, .05))
        friction = 1 + 4 * (~f["all_land"]) + np.maximum(f["elevation"], 0) / 2500
    routes = []
    corridor = np.full(shape, np.nan)
    # One candidate per hemisphere; no route is invented without both habitats.
    for hemisphere in (latitude >= 0, latitude < 0):
        start_mask = warm & hemisphere
        targets = cool & hemisphere
        if not start_mask.any() or not targets.any():
            continue
        # Stable best habitat, then shortest reachable seasonal destination.
        start = np.unravel_index(np.argmax(np.where(start_mask, potential, -1)), shape)
        seeds = np.zeros(shape, bool); seeds[start] = True
        distance, previous = solve(passable, friction, seeds, radius_km)
        reachable = targets & np.isfinite(distance)
        if not reachable.any():
            continue
        target = np.unravel_index(np.argmin(np.where(reachable, distance, np.inf)), shape)
        path = path_to(previous, target)
        # Spring goes north, autumn south; southern migration reverses seasons.
        northward = season == "spring"
        if (coords(path[-1], shape)[0] > coords(path[0], shape)[0]) != northward:
            path.reverse()
        routes.append(_route(path, shape))
        corridor[passable] = potential[passable]
    return corridor, routes


def draw_routes(image, routes, scale):
    """Longitude seam-safe route lines, origins and direction arrows."""
    from PIL import ImageDraw
    draw = ImageDraw.Draw(image)
    width = max(1, scale)
    for route in routes:
        points = [((lon + 180) / 360 * image.width, (90 - lat) / 180 * image.height) for lat, lon in route]
        for a, b in zip(points, points[1:]):
            if abs(b[0] - a[0]) <= image.width / 2:
                draw.line((a, b), fill="#f3d177", width=width)
        if not points:
            continue
        x, y = points[0]
        draw.ellipse((x - 2 * scale, y - 2 * scale, x + 2 * scale, y + 2 * scale), fill="#ffffff", outline="#3f3934")
        if len(points) < 2:
            continue
        for index in sorted({len(points) // 2, len(points) - 1}):
            if index < 1:
                continue
            a, b = points[index - 1], points[index]
            if abs(b[0] - a[0]) > image.width / 2:
                continue
            angle = np.arctan2(b[1] - a[1], b[0] - a[0])
            wings = [(b[0] - 4 * scale * np.cos(angle + turn), b[1] - 4 * scale * np.sin(angle + turn)) for turn in (-.55, .55)]
            draw.polygon([b, *wings], fill="#fff3c7")

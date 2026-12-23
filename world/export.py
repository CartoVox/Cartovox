"""
Vector SVG & GeoJSON Export Suite for Fantasy Cartography.

Exports scalable vector maps for Adobe Illustrator, Inkscape, Photoshop,
and standard GeoJSON collections for GIS tools (QGIS, MapLibre, Leaflet).
"""

import json
import os
import zipfile
from typing import Dict, Any, List
import numpy as np

from .settlement_site import site_cell, site_lonlat
from .sphere import Grid
from .windows_safe import replacing
from .glyph_fallback import needs_fallback, svg_fallback_css


def _place_elevation(place):
    """A saved place's ground height in whole metres; None when it has none.

    Places carry ``elevation_m``; an unknown height is left unknown rather
    than exported as a stand-in value.
    """
    value = place.get("elevation_m", place.get("elev"))
    try:
        return round(float(value))
    except (TypeError, ValueError):
        return None


def _reach_geojson_geometry(grid: Grid, points: np.ndarray) -> dict:
    """River XY coordinates already include their sub-cell centre offset."""
    from .line_geometry import line_geometry
    points = np.asarray(points, dtype=float)
    if points.size == 0:
        return {"type": "MultiLineString", "coordinates": []}
    from .river_course import projected_parts
    lines = []
    for part in projected_parts(points, grid.w, grid.h, split_seam=False):
        part = np.asarray(part)
        geometry = line_geometry(np.column_stack((-180 + part[:, 0]*360/grid.w,
                                                  90 - part[:, 1]*180/grid.h)))
        lines.extend([geometry['coordinates']] if geometry['type'] == 'LineString'
                     else geometry['coordinates'])
    return ({'type': 'LineString', 'coordinates': lines[0]} if len(lines) == 1
            else {'type': 'MultiLineString', 'coordinates': lines})


def _uncapitalled_centres(civ: Any) -> List[Dict[str, Any]]:
    """The regional centres of a world with no capital, else nothing.

    Both exports list capitals only. A world whose realms are left to the
    author (feature_edits.apply_realm_source) has none, so its regional
    centres -- the model's own hearths among them -- stand in for them.
    """
    if getattr(civ, "cradles", None):
        return []
    return [row for row in (getattr(civ, "secondary", None) or [])
            if isinstance(row, dict) and "row" in row and "col" in row]


def _centre_name(named_cities: Any, index: int) -> str:
    """A regional centre's map name, keyed ``s<n>`` like the name registry."""
    if isinstance(named_cities, dict) and named_cities.get(f"s{index}"):
        return str(named_cities[f"s{index}"])
    return f"Centre {index}"


def export_geojson(out_dir: str, grid: Grid, land: np.ndarray, hydro: Any,
                   civ: Any, fantasy: Any, settle: Any, names: Dict[str, Any]) -> str:
    """Generate a standard GeoJSON FeatureCollection."""
    from world.terrain_interchange import land_features
    from .publication_cache import ResultMemo, input_digest
    memo = ResultMemo(out_dir, 'vector-geometry')
    coast_key = input_digest(('land', land))
    coast = memo.get(coast_key)
    if coast is None:
        coast = land_features(land)
        memo.put(coast_key, coast)
    features = [coast]
    named = names or {}

    # 1. Hearth Cities & Capitals
    cradles = getattr(civ, "cradles", [])
    named_cities = named.get("cities", {})
    named_realms = named.get("realms", {})

    # Every realm's capital: the founding hearths, then each realm seated in a
    # regional centre or a town (``settle.realm_seats``, realm C<owner>),
    # found by its cell as the lore names it. Listing the hearths alone gave
    # seven capitals to a map of thirty-eight realms.
    capitals = [(f"C{i}", c, f"C{i}", f"City {i}") for i, c in enumerate(cradles, 1)]
    places = [(f"{prefix}{index}", row) for prefix, group in (("s", "secondary"), ("t", "towns"))
              for index, row in enumerate(getattr(civ, group, None) or [], 1) if isinstance(row, dict)]
    seats = list(getattr(settle, "realm_seats", None) or []) if settle is not None else []
    for owner, seat in enumerate(seats[len(cradles):], len(cradles) + 1):
        found = next(((key, row) for key, row in places
                      if (row.get("row"), row.get("col")) == (seat.get("row"), seat.get("col"))), None)
        if found is not None:
            capitals.append((found[0], found[1], f"C{owner}", found[0]))
    from .nations import capital_moves, civilisation_places, settlement_roles
    moves = capital_moves(named)
    roles = settlement_roles(named)
    if moves:
        places_by_id = dict(civilisation_places(civ))
        capitals = [(moves[key], places_by_id[moves[key]], key, moves[key])
                    if key in moves else (cid, site, key, fallback)
                    for cid, site, key, fallback in capitals]
        for cid, role in roles.items():
            if role != "City":
                continue
            site = places_by_id[cid]
            lon, lat = site_lonlat(*site_cell(site), grid.w, grid.h)
            features.append({
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [round(lon, 4), round(lat, 4)]},
                "properties": {"id": cid, "name": named_cities.get(cid, cid), "type": "City",
                               "character": site.get("kind", "Agrarian Hearth"),
                               "elevation_m": _place_elevation(site)},
            })
    for cid, c, realm_key, fallback in capitals:
        # Where it stands in its cell: on its river's bank or its shore.
        lon, lat = site_lonlat(*site_cell(c), grid.w, grid.h)
        city_name = named_cities.get(cid, fallback) if isinstance(named_cities, dict) else fallback
        realm_name = (named_realms.get(realm_key, f"Realm {realm_key[1:]}") if isinstance(named_realms, dict)
                      else f"Realm {realm_key[1:]}")

        features.append({
            "type": "Feature",
            "geometry": {
                "type": "Point",
                "coordinates": [round(lon, 4), round(lat, 4)]
            },
            "properties": {
                "id": cid,
                "name": city_name,
                "type": "Capital City",
                "realm": realm_name,
                "character": c.get("kind", "Agrarian Hearth"),
                "elevation_m": _place_elevation(c)
            }
        })

    # A world whose realms are left to the author has no capital, but it has
    # towns: its regional centres are then the top of the settlement
    # hierarchy, and without them the export would hold no place at all.
    for i, c in enumerate(_uncapitalled_centres(civ), 1):
        if f"s{i}" in roles:
            continue
        features.append({
            "type": "Feature",
            "geometry": {
                "type": "Point",
                "coordinates": [round(value, 4) for value in
                                site_lonlat(*site_cell(c), grid.w, grid.h)]
            },
            "properties": {
                "id": f"s{i}",
                "name": _centre_name(named_cities, i),
                "type": "Regional Centre",
                "character": c.get("kind", "Agrarian Hearth"),
                "elevation_m": _place_elevation(c)
            }
        })

    # 2. Places of Power
    if fantasy and hasattr(fantasy, "regions"):
        named_powers = named.get("powers", {})
        for i, reg in enumerate(fantasy.regions, 1):
            pid = f"P{i}"
            p_name = named_powers.get(pid, reg.get("name", f"Place of Power {i}")) if isinstance(named_powers, dict) else f"Place of Power {i}"
            lat = float(reg.get("lat", 0.0))
            lon = float(reg.get("lon", 0.0))
            features.append({
                "type": "Feature",
                "geometry": {
                    "type": "Point",
                    "coordinates": [round(lon, 4), round(lat, 4)]
                },
                "properties": {
                    "id": pid,
                    "name": p_name,
                    "type": "Place of Power",
                    "kind": reg.get("kind", "Magical Anomaly"),
                    "area_km2": round(float(reg.get("area_km2", 250000)))
                }
            })

    # Roads, sea lanes and railways share native cell centres, seam cuts,
    # names, endpoint roles and kind metadata with dated map state.
    from .transport_facts import transport_features
    features.extend(transport_features(settle, named, grid=grid))
    # The author's walls: not routes, so not transport (world/walls.py).
    from .walls import wall_features
    features.extend(wall_features(settle, grid))
    # The author's canals (world/canals.py), as saved by this rebuild.
    from .canals import canal_features
    features.extend(canal_features(out_dir))
    from .dams import dam_features
    features.extend(dam_features(out_dir))

    # 5. Canonical river reaches. These are the same directed graph and
    # sub-cell geometry used by the dashboard and illustrated atlas. Each
    # names the river its water runs in, as generation traced it
    # (world/river_courses): above a lake as below it.
    from .river_courses import course_numbers
    river_names = named.get("rivers") if isinstance(named.get("rivers"), dict) else {}
    river_order = (named.get("feature_order") or {}).get("rivers") \
        if isinstance(named.get("feature_order"), dict) else None
    number_of = course_numbers(hydro, river_order)
    observed_ids = getattr(hydro, "observed_named_rivers", None)
    observed_name = None
    lake_names = {}
    if observed_ids is not None:
        from .observed_names import reach_labeler
        observed_name = reach_labeler(observed_ids)
        lake_names = {site["lake_id"]: site["name"] for site in named.get("lake_sites", ())
                      if site.get("name") and "lake_id" in site}
    from .river_course import with_lake_outflows
    # A lake that drains into a river part-way along has a short reach of
    # its own to it (``lake_outflow_into``).
    for reach in with_lake_outflows(hydro):
        geometry = _reach_geojson_geometry(
            grid, np.asarray(reach.get("geometry_xy", []), dtype=float))
        if not geometry.get("coordinates"):
            continue
        number = number_of.get(int(reach.get("course", -1)))
        river = ({"river_id": f"R{number}", "river": river_names[f"R{number}"]}
                 if number is not None and river_names.get(f"R{number}") else {})
        if observed_name:
            # The local reach may be a named tributary of its parent system.
            label = observed_name(reach.get("path", ()))
            if label:
                river["name"] = label
        features.append({
            "type": "Feature",
            "geometry": geometry,
            "properties": {
                "id": f"river_reach_{int(reach['id'])}",
                "type": "River Reach",
                "stream_order": int(reach.get("stream_order", 1)),
                "morphology": str(reach.get("morphology", "unknown")),
                "length_km": round(float(reach.get("length_km", 0.0)), 3),
                "mean_discharge_m3s": round(float(
                    reach.get("mean_discharge_m3s", 0.0)), 4),
                "end_mean_discharge_m3s": round(float(
                    reach.get("end_mean_discharge_m3s", reach.get("mean_discharge_m3s", 0.0))), 4),
                "minimum_discharge_m3s": round(float(
                    reach.get("minimum_discharge_m3s", 0.0)), 4),
                "peak_discharge_m3s": round(float(
                    reach.get("peak_discharge_m3s", 0.0)), 4),
                "bankfull_width_m": round(float(
                    reach.get("bankfull_width_m", 0.0)), 3),
                "bankfull_depth_m": round(float(
                    reach.get("bankfull_depth_m", 0.0)), 3),
                # The bed: sand or gravel, and its own grain (world/hydrology.py).
                "bed": str(reach.get("bed", "gravel")),
                "bed_d50_mm": round(float(reach.get("bed_d50_mm", 0.0)), 3),
                "floodplain_width_km": round(float(
                    reach.get("floodplain_width_km", 0.0)), 3),
                "upstream_reaches": [int(value) for value in
                                     reach.get("upstream_reaches", [])],
                "downstream_reach": int(reach.get("downstream_reach", -1)),
                **({"lake_outflow_into": int(reach["lake_outflow_into"])}
                   if "lake_outflow_into" in reach else {}),
                **river,
            },
        })

    # 6. Lake graph nodes expose regime and solved annual water balance. The
    # raster archive contains the full shoreline and depth fields.
    for lake in getattr(hydro, "lake_nodes", []):
        row, col = divmod(int(lake.pit), grid.w)
        features.append({
            "type": "Feature",
            "geometry": {
                "type": "Point",
                "coordinates": [round(float(grid.lon_deg[col]), 6),
                                round(float(grid.lat_deg[row]), 6)],
            },
            "properties": {
                "id": f"lake_{int(lake.id)}",
                "type": "Lake Node",
                **({"name": lake_names[lake.id]} if lake.id in lake_names else {}),
                "regime": str(lake.regime),
                "hydrologically_open": bool(lake.hydrologically_open),
                "area_km2": round(float(lake.area_km2), 3),
                "volume_km3": round(float(lake.volume_km3), 4),
                "maximum_depth_m": round(float(lake.maximum_depth_m), 3),
                "outflow_m3yr": round(float(lake.outflow_m3yr), 3),
                "residence_time_years": round(float(
                    lake.residence_time_years), 4),
            },
        })

    from .hydrology_export import REACH_DISCHARGE_BASIS
    geojson = {
        "type": "FeatureCollection",
        "name": named.get("world", "FantasyWorld"),
        # A foreign member: what a River Reach's discharge values measure.
        "reach_discharge_basis": REACH_DISCHARGE_BASIS,
        "features": features
    }

    out_path = os.path.join(out_dir, "world_features.geojson")
    with replacing(out_path, if_changed=True) as temp, open(temp, "w", encoding="utf-8") as f:
        # Compact: this file is read by machines and ran to twenty megabytes
        # with indentation. The features are unchanged.
        from .manifest import dump_json
        dump_json(f, geojson, separators=(",", ":"))

    memo.save()
    return out_path


def _verified_contours(memo, field, level, sx, sy):
    """Contour crossings read only the signs and the corners of crossing cells."""
    from .publication_cache import input_digest
    field = np.asarray(field, dtype=float)
    if field.ndim != 2 or min(field.shape) < 2 or not np.isfinite(field).all():
        return _contour_paths(field, level, sx, sy)
    above = field > level
    # Keep all four values for an ambiguous saddle as well as ordinary edge
    # intersections. Cells strictly to one side have no marching contour.
    first = above[:-1, :-1]
    crossing = ((first != above[1:, :-1]) | (first != above[:-1, 1:])
                | (first != above[1:, 1:]))
    corners = np.zeros(field.shape, dtype=bool)
    corners[:-1, :-1] |= crossing
    corners[1:, :-1] |= crossing
    corners[:-1, 1:] |= crossing
    corners[1:, 1:] |= crossing
    key = input_digest((level, sx, sy, above, field[corners]))
    paths = memo.get(key)
    if paths is None:
        paths = _contour_paths(field, level, sx, sy)
        memo.put(key, paths)
    return paths


def _contour_paths(field: np.ndarray, level: float, sx: float, sy: float,
                   *, min_points: int = 4) -> list[str]:
    """Trace `field` at `level` and return SVG path data, one per closed run.

    Marching squares interpolates *between* cell centres, so the line lands
    where the field genuinely crosses the level rather than on a cell edge.
    Given real elevation and level 0 that is the coastline the simulation
    solved for; given a binary mask and level 0.5 it is the midpoint between
    wet and dry cells, which is the best estimate a mask supports.

    Matplotlib is already a dependency and its contour generator is the same
    marching-squares implementation the relief renderer relies on, so this
    introduces nothing new to install.
    """
    import matplotlib
    matplotlib.use("Agg", force=False)
    import matplotlib.pyplot as plt

    figure = plt.figure()
    try:
        axes = figure.add_subplot()
        contours = axes.contour(np.asarray(field, dtype=float), levels=[level])
        segments = [np.asarray(segment) for segment in contours.allsegs[0]]
    finally:
        plt.close(figure)

    paths = []
    for segment in segments:
        if len(segment) < min_points:
            continue
        # Contour coordinates are (column, row) in cell units.
        points = np.column_stack(
            [segment[:, 0] * sx, segment[:, 1] * sy])
        # A shape smaller than a single output pixel carries no information
        # and costs as many bytes as a continent's worth of coastline. At a
        # 720-wide grid the contour tracer emits thousands of these.
        span = points.max(axis=0) - points.min(axis=0)
        if span[0] < 1.0 and span[1] < 1.0:
            continue
        closed = (abs(points[0][0] - points[-1][0]) < 1e-6
                  and abs(points[0][1] - points[-1][1]) < 1e-6)
        # One decimal place. The sheet is 1920 px wide, so a tenth of a pixel
        # is already past anything a renderer can show, and the second decimal
        # was a fifth of the file.
        body = " ".join(
            f'{"M" if index == 0 else "L"} {x:.1f} {y:.1f}'
            for index, (x, y) in enumerate(points))
        paths.append(body + (" Z" if closed else ""))
    return paths


def _svg_escape(text: str) -> str:
    return (str(text).replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;").replace('"', "&quot;"))


def _reading_direction(points):
    """Points ordered so the text runs left to right."""
    if len(points) >= 2 and points[-1][0] < points[0][0]:
        return list(reversed(points))
    return list(points)


def _extend_ends(points, by):
    """The polyline carried straight on at both ends by `by` pixels."""
    out = list(points)
    (x0, y0), (x1, y1) = out[0], out[1]
    length = ((x1 - x0) ** 2 + (y1 - y0) ** 2) ** 0.5 or 1.0
    out.insert(0, (x0 - (x1 - x0) / length * by, y0 - (y1 - y0) / length * by))
    (xa, ya), (xb, yb) = out[-2], out[-1]
    length = ((xb - xa) ** 2 + (yb - ya) ** 2) ** 0.5 or 1.0
    out.append((xb + (xb - xa) / length * by, yb + (yb - ya) / length * by))
    return out


def _midway(points):
    """The point halfway along a polyline, where a centred name sits."""
    from .labels import _arclength
    cum = _arclength(points)
    middle = min(int(np.searchsorted(cum, cum[-1] / 2.0)), len(points) - 1)
    return float(points[middle][0]), float(points[middle][1])


def _crosses_seam(points, width):
    return any(abs(a[0] - b[0]) > width * 0.5 for a, b in zip(points, points[1:]))


def _path_d(points):
    return " ".join(f'{"M" if k == 0 else "L"} {x:.1f} {y:.1f}'
                    for k, (x, y) in enumerate(points))


def _river_polylines(hydro: Any, sx: float, sy: float, limit: int = 30):
    """The trunk of each major river as a screen polyline, in its rank:
    ``(kind, trunk, above)``, where ``above`` holds the stretches above the
    lakes a river runs through, going up (world/river_courses), in the same
    form as the trunk.

    A live simulation carries whole channels, ranked as river numbers are
    drawn; a traced river that is the upper course of a river running
    through a lake has no name of its own, and the river it joins is named
    on its lowest stretch. A saved world carries the reaches of each named
    river, by rank (``saved_river_courses``, from the graph's
    ``river_courses``). Only a saved world without those has its trunks
    walked upstream from each mouth along the predecessor carrying the most
    water, a stand-in that need not rank them as the names do.
    """
    traced = list(getattr(hydro, "rivers", None) or [])
    if traced:
        from .river_courses import course_stretches, ranked, river_courses
        lowest = {course["members"][-1]: course for course in river_courses(hydro)
                  if course.get("members")}
        return [("live", traced[index],
                 [{"path": path} for path in course_stretches(hydro, lowest[index])[1:]]
                 if index in lowest else [])
                for index in ranked(traced)[:limit]]
    reaches = [r for r in getattr(hydro, "river_reaches", []) or []
               if len(r.get("geometry_xy", [])) >= 2]
    if not reaches:
        return []
    by_id = {int(r.get("id", -1)): r for r in reaches}
    saved = getattr(hydro, "saved_river_courses", None)
    if saved:
        def points_of(chain):
            points = []
            for reach_id in chain:
                for x, y in (by_id[reach_id]["geometry_xy"] if reach_id in by_id else []):
                    point = (float(x) * sx, float(y) * sy)
                    if not points or points[-1] != point:
                        points.append(point)
            return points

        out = []
        for rank in range(min(limit, max(saved) + 1)):
            chains = saved.get(rank) or [[]]
            out.append(("saved", points_of(chains[0]), [points_of(chain) for chain in chains[1:]]))
        return out
    if all("upstream_reaches" in r for r in reaches):
        # The saved graph names each reach's upstream reaches; follow the
        # one carrying the most water from every mouth to its source.
        mouths = sorted((r for r in reaches if int(r.get("downstream_reach", -1)) < 0),
                        key=lambda r: -float(r.get("mean_discharge_m3s", 0.0)))
        chains = []
        for mouth in mouths[:limit * 2]:
            chain = [mouth]
            seen = {int(mouth.get("id", -1))}
            current = mouth
            while len(chain) < 600:
                feeders = [by_id[i] for i in current.get("upstream_reaches", [])
                           if i in by_id and i not in seen]
                if not feeders:
                    break
                # The main stem is the highest-order feeder; a lake outflow
                # can carry more water than the trunk and still be a side
                # stream. Among equal orders, the most water, then the one
                # that goes on.
                current = max(feeders, key=lambda r: (
                    int(r.get("stream_order", 1)),
                    float(r.get("mean_discharge_m3s", 0.0)),
                    len(r.get("upstream_reaches", [])),
                    float(r.get("length_km", 0.0))))
                seen.add(int(current.get("id", -1)))
                chain.append(current)
            points = []
            for reach in reversed(chain):
                for x, y in reach["geometry_xy"]:
                    point = (float(x) * sx, float(y) * sy)
                    if not points or points[-1] != point:
                        points.append(point)
            length = sum(float(r.get("length_km", 0.0)) for r in chain)
            chains.append((length, float(mouth.get("mean_discharge_m3s", 0.0)), points))
        chains.sort(key=lambda row: (-row[1], -row[0]))
        return [("saved", points, []) for _length, _flow, points in chains[:limit]]
    by_end = {}
    starts = set()
    for reach in reaches:
        first = tuple(round(float(v), 2) for v in reach["geometry_xy"][0])
        last = tuple(round(float(v), 2) for v in reach["geometry_xy"][-1])
        reach["_first"], reach["_last"] = first, last
        by_end.setdefault(last, []).append(reach)
        starts.add(first)
    mouths = sorted((r for r in reaches if r["_last"] not in starts),
                    key=lambda r: -float(r.get("mean_discharge_m3s", 0.0)))
    chains = []
    for mouth in mouths[:limit * 2]:
        chain = [mouth]
        seen = {id(mouth)}
        current = mouth
        while len(chain) < 400:
            candidates = [r for r in by_end.get(current["_first"], [])
                          if id(r) not in seen]
            if not candidates:
                break
            current = max(candidates,
                          key=lambda r: float(r.get("mean_discharge_m3s", 0.0)))
            seen.add(id(current))
            chain.append(current)
        points = [chain[-1]["geometry_xy"][0]]
        for reach in reversed(chain):
            points.append(reach["geometry_xy"][-1])
        length = sum(float(r.get("length_km", 0.0)) for r in chain)
        chains.append((length, float(mouth.get("mean_discharge_m3s", 0.0)),
                       [(float(x) * sx, float(y) * sy) for x, y in points]))
    chains.sort(key=lambda row: (-row[1], -row[0]))
    return [("saved", points, []) for _length, _flow, points in chains[:limit]]


def _feature_name_paths(grid: Grid, land: np.ndarray, elevation, hydro: Any,
                        named: Dict[str, Any], sx: float, sy: float,
                        width: int):
    lines = []
    from .analysis import numbered
    # Which measured rank each feature number names (world/analysis.numbered).
    order = named.get("feature_order") if isinstance(named.get("feature_order"), dict) else {}
    range_names = named.get("ranges") if isinstance(named.get("ranges"), dict) else {}
    if range_names and elevation is not None:
        from .analysis import label_components
        from .labels import spine
        high = np.asarray(land, bool) & (np.asarray(elevation, float) > 1800.0)
        try:
            _lab, comps = label_components(grid, high, min_area_km2=25000.0)
        except Exception:
            comps = []
        for i, comp in numbered(comps, order.get("ranges"), 40):
            name = range_names.get(f"M{i}")
            if not name:
                continue
            cells = comp["cells"]
            if len(cells) < 6:
                continue
            points = [((c + 0.5) * sx, (r + 0.5) * sy) for r, c in spine(cells)]
            if len(points) < 3 or _crosses_seam(points, width):
                continue
            points = _reading_direction(points)
            ident = f"name-range-{i}"
            lines.append(f'    <path id="{ident}" class="name-path" d="{_path_d(points)}"/>')
            lines.append(f'    <text class="range-label"><textPath xlink:href="#{ident}" href="#{ident}" '
                         f'startOffset="50%" text-anchor="middle">{_svg_escape(name)}</textPath></text>')
    river_names = named.get("rivers") if isinstance(named.get("rivers"), dict) else {}
    if river_names:
        from .labels import _smooth_polyline, clear_run

        def along(points):
            return sum(((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2) ** 0.5
                       for a, b in zip(points, points[1:]))

        def screen(kind, river):
            if kind != "live":
                from .river_course import projected_parts
                parts = projected_parts(river, width, grid.h*sy, split_seam=False)
                return max(parts, key=along, default=[])
            path = np.asarray(river.get("path", []), dtype=np.int64)
            return [((int(idx) % grid.w + 0.5) * sx, (int(idx) // grid.w + 0.5) * sy) for idx in path]

        for i, (kind, river, above) in numbered(list(_river_polylines(hydro, sx, sy)), order.get("rivers")):
            name = river_names.get(f"R{i}")
            if not name:
                continue
            need = len(name) * 5.3 + 8.0
            # A river that runs through lakes is named on its lowest stretch,
            # or the stretch above its lake where that one cannot hold the
            # name, and again on each other stretch that holds the whole name
            # clear of where it is already set (world/river_courses).
            set_at = []
            for stretch in [river, *above]:
                points = screen(kind, stretch)
                if len(points) < 3 or _crosses_seam(points, width):
                    continue
                # A name needs a channel at least as long as itself. A river a
                # little short of that has its name path carried straight on
                # past source and mouth, as an atlas lets a name overhang a
                # short river; one much shorter keeps its name for the
                # gazetteer rather than a clipped fragment on the sheet.
                # Letters should not wobble on a D8 channel: the name follows
                # the river's course, not every cell of it.
                points = _reading_direction(_smooth_polyline(points, window=7))
                if set_at:
                    points = clear_run(points, set_at, 2.0 * need)
                    if len(points) < 3 or along(points) < need:
                        continue
                else:
                    run = along(points)
                    if run < need * 0.45:
                        continue
                    if run < need:
                        points = _extend_ends(points, (need - run) / 2.0 + 4.0)
                ident = f"name-river-{i}" + (f"-{len(set_at) + 1}" if set_at else "")
                lines.append(f'    <path id="{ident}" class="name-path" d="{_path_d(points)}"/>')
                lines.append(f'    <text class="river-label" dy="-3"><textPath xlink:href="#{ident}" href="#{ident}" '
                             f'startOffset="50%" text-anchor="middle">{_svg_escape(name)}</textPath></text>')
                set_at.append(_midway(points))
    return lines


def _wall_layer(settle: Any, width: int, height: int) -> List[str]:
    """The author's walls on the layered SVG: the stone line with its teeth
    (world/route_kinds.py) and the wall's name set along it."""
    from .route_kinds import WALL_INK, wall_kind, wall_symbol, wall_ticks
    from .walls import wall_segments
    unit = 1.3
    out = ['  <!-- Layer 3b: Walls you drew -->', '  <g id="layer-walls">']
    kinds = list(getattr(settle, "wall_class", None) or [])
    names = list(getattr(settle, "wall_names", None) or [])
    for index, points in enumerate(settle.wall_points):
        kind = wall_kind(kinds[index] if index < len(kinds) else None)
        line, _length, tooth, _spacing = wall_symbol(kind)
        ink = WALL_INK[kind]
        runs = [[((lon + 180.0) / 360.0 * width, (90.0 - lat) / 180.0 * height)
                 for lon, lat in run] for run in wall_segments(points)]
        for run in runs:
            d_str = _path_d(run)
            teeth = " ".join(f"M {a[0]:.2f} {a[1]:.2f} L {b[0]:.2f} {b[1]:.2f}"
                             for a, b in wall_ticks(run, kind, unit))
            out.append(f'    <path d="{d_str}" fill="none" stroke="{ink}" '
                       f'stroke-width="{line * unit:.2f}" stroke-linecap="butt"/>')
            if teeth:
                out.append(f'    <path d="{teeth}" fill="none" stroke="{ink}" '
                           f'stroke-width="{tooth * unit:.2f}" stroke-linecap="butt"/>')
        name = names[index] if index < len(names) else None
        if name and runs:
            # The name reads left to right along the longest run, on the side
            # away from the teeth: below a wall drawn eastwards, above one
            # drawn westwards.
            run = max(runs, key=len)
            westwards = run[-1][0] < run[0][0]
            path_id = f"wall-{index + 1}-name"
            out.append(f'    <path id="{path_id}" class="name-path" '
                       f'd="{_path_d(run[::-1] if westwards else run)}"/>')
            out.append(f'    <text class="river-label" fill="{ink}" dy="{-3 if westwards else 9}">'
                       f'<textPath href="#{path_id}" xlink:href="#{path_id}" startOffset="50%" '
                       f'text-anchor="middle">{_svg_escape(str(name))}</textPath></text>')
    out.append('  </g>')
    return out


def export_svg(out_dir: str, grid: Grid, land: np.ndarray, hydro: Any,
               civ: Any, fantasy: Any, settle: Any, names: Dict[str, Any],
               width: int = 1920, height: int = 960,
               elevation: np.ndarray | None = None) -> str:
    """Generate a layered SVG map with clean grouped vectors."""
    vectors_dir = os.path.join(out_dir, "vectors")
    os.makedirs(vectors_dir, exist_ok=True)

    named = names or {}
    world_name = named.get("world", "THE REALM")

    def any_extended(value):
        if isinstance(value, str):
            return needs_fallback(value)
        if isinstance(value, dict):
            return any(any_extended(item) for item in value.values())
        if isinstance(value, (list, tuple)):
            return any(any_extended(item) for item in value)
        return False
    extended = any_extended(named)
    serif_stack = "Georgia, serif, 'CartoVox Fallback Serif'" if extended else "Georgia, serif"
    title_stack = ("Cinzel, Georgia, serif, 'CartoVox Fallback Serif'" if extended
                   else "Cinzel, Georgia, serif")
    face_css = svg_fallback_css(False) + svg_fallback_css(True) if extended else ""
    # SVG Header
    svg = [
        # xlink is declared because the name paths carry xlink:href beside
        # href: SVG 2's bare href is not read by older Illustrator and
        # Affinity, which then set every range and river name in a heap.
        f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" '
        f'version="1.1" viewBox="0 0 {width} {height}" width="{width}" height="{height}">',
        f'  <defs>',
        f'    <style>',
        f'      .ocean {{ fill: #d8e5e8; }}',
        f'      .land {{ fill: #f3efe6; stroke: #3a2e22; stroke-width: 1.5; stroke-linejoin: round; fill-rule: evenodd; }}',
        f'      .lake {{ fill: #cfe0ea; stroke: #547e98; stroke-width: 1; }}',
        f'      .river {{ fill: none; stroke: #547e98; stroke-width: 1.5; stroke-linecap: round; }}',
        f'      .road {{ fill: none; stroke: #995533; stroke-width: 1.2; stroke-dasharray: 4,3; }}',
        f'      .city-dot {{ fill: #c9a658; stroke: #2b1f14; stroke-width: 2; }}',
        *([f'      {face_css}'] if face_css else []),
        f'      .city-label {{ font-family: {serif_stack}; font-size: 14px; fill: #2b1f14; font-weight: bold; }}',
        f'      .power-star {{ fill: #8b5cf6; stroke: #3b0764; stroke-width: 1.5; }}',
        f'      .title-text {{ font-family: {title_stack}; font-size: 28px; fill: #3a2e22; font-weight: bold; letter-spacing: 2px; }}',
        f'      .name-path {{ fill: none; stroke: none; }}',
        f'      .range-label {{ font-family: {title_stack}; font-size: 13px; letter-spacing: 3px; fill: #5a4632; text-transform: uppercase; }}',
        f'      .river-label {{ font-family: {serif_stack}; font-style: italic; font-size: 8.5px; fill: #3f6a86; }}',
        f'    </style>',
        f'  </defs>',
        f'  <!-- Layer 1: Ocean Background -->',
        f'  <g id="layer-ocean">',
        f'    <rect width="{width}" height="{height}" class="ocean"/>',
        f'  </g>',
        f'  <!-- Layer 2: Landmasses -->',
        f'  <g id="layer-landmasses">'
    ]

    # Convert landmask to pixel paths (simple contour scanlines)
    h, w = land.shape
    sx = width / w
    sy = height / h

    from .publication_cache import ResultMemo
    memo = ResultMemo(out_dir, 'vector-contours')

    # Build land polygons.
    #
    # This used to emit one <rect> per run of land cells, sampling every other
    # row — 4,146 rectangles for a 1440x720 world. That is the raster restated
    # in SVG, not a vector map: zooming in gave crisp *squares* and a stroke
    # drawn around every one of them, which is worse than the smooth raster it
    # was meant to improve on. A file whose entire purpose is to stay sharp at
    # any magnification has to carry the actual coastline.
    for path_data in _verified_contours(
            memo, elevation if elevation is not None else land.astype(float),
            0.0 if elevation is not None else 0.5, sx, sy):
        svg.append(f'    <path d="{path_data}" class="land"/>')

    svg.append('  </g>')

    svg.append('  <!-- Layer 2b: Inland water -->')
    svg.append('  <g id="layer-lakes">')
    lake = np.asarray(getattr(hydro, "lake", np.zeros(land.shape)), dtype=float)
    if lake.any():
        for path_data in _verified_contours(memo, lake, 0.5, sx, sy):
            svg.append(f'    <path d="{path_data}" class="lake"/>')
    svg.append('  </g>')

    # Layer 3: Roads
    svg.append('  <!-- Layer 3: Roads & Trade Routes -->')
    svg.append('  <g id="layer-roads">')
    if settle and hasattr(settle, "roads"):
        for road in settle.roads:
            pts = np.asarray(road)
            if len(pts) >= 2:
                d_str = " ".join([f'{"M" if k==0 else "L"} {pt[1]*sx:.1f} {pt[0]*sy:.1f}' for k, pt in enumerate(pts)])
                svg.append(f'    <path d="{d_str}" class="road"/>')
    svg.append('  </g>')
    if settle and getattr(settle, "railways", None):
        # The author's railways: a line with ties across it.
        svg.append('  <g id="layer-railways">')
        for rail in settle.railways:
            pts = np.asarray(rail)
            if len(pts) >= 2:
                d_str = " ".join([f'{"M" if k==0 else "L"} {pt[1]*sx:.1f} {pt[0]*sy:.1f}' for k, pt in enumerate(pts)])
                svg.append(f'    <path d="{d_str}" fill="none" stroke="#24201c" stroke-width="0.9"/>')
                svg.append(f'    <path d="{d_str}" fill="none" stroke="#24201c" stroke-width="3.4" '
                           f'stroke-dasharray="0.7,4.2"/>')
        svg.append('  </g>')
    if settle and getattr(settle, "river_services", None):
        # Recorded navigable river services: haloed teal dashed line with directional chevrons.
        from .route_kinds import RIVER_SERVICE_HALO, RIVER_SERVICE_INK, river_service_chevrons
        svg.append('  <g id="layer-river-services">')
        service_dirs = list(getattr(settle, "river_service_direction", []) or [])
        for idx, svc in enumerate(settle.river_services):
            pts = np.asarray(svc)
            if len(pts) >= 2:
                xy = [(float(pt[1]) * sx, float(pt[0]) * sy) for pt in pts]
                d_str = " ".join(f'{"M" if k == 0 else "L"} {x:.1f} {y:.1f}' for k, (x, y) in enumerate(xy))
                direction = service_dirs[idx] if idx < len(service_dirs) else "both"
                svg.append(f'    <path d="{d_str}" fill="none" stroke="{RIVER_SERVICE_HALO}" '
                           f'stroke-width="2.8" stroke-opacity="0.75" stroke-linecap="round"/>')
                svg.append(f'    <path d="{d_str}" fill="none" stroke="{RIVER_SERVICE_INK}" '
                           f'stroke-width="1.35" stroke-dasharray="5.2,2.6" stroke-linecap="round"/>')
                chevrons = river_service_chevrons(xy, 24.0, 4.5, direction)
                if chevrons:
                    cd = " ".join(f'M {a[0]:.1f} {a[1]:.1f} L {b[0]:.1f} {b[1]:.1f}' for a, b in chevrons)
                    svg.append(f'    <path d="{cd}" fill="none" stroke="{RIVER_SERVICE_INK}" '
                               f'stroke-width="1.15" stroke-linecap="round"/>')
        svg.append('  </g>')
    if settle and getattr(settle, "wall_points", None):
        svg.extend(_wall_layer(settle, width, height))

    # Layer 4: Hydrology V2 canonical river geometry
    svg.append('  <!-- Layer 4: Directed river reaches -->')
    svg.append('  <g id="layer-rivers">')
    from .river_course import with_lake_outflows
    for reach in with_lake_outflows(hydro):
        points = np.asarray(reach.get("geometry_xy", []), dtype=float)
        if len(points) < 2:
            continue
        from .river_course import projected_parts
        segments = [[(x*sx, y*sy) for x, y in part]
                    for part in projected_parts(points, grid.w, grid.h)]
        width_value = np.clip(
            0.65 + 0.20 * int(reach.get("stream_order", 1)), 0.75, 3.2)
        for segment in segments:
            if len(segment) < 2:
                continue
            path_data = " ".join(
                f'{"M" if index == 0 else "L"} {x:.2f} {y:.2f}'
                for index, (x, y) in enumerate(segment))
            svg.append(
                f'    <path d="{path_data}" class="river" '
                f'style="stroke-width:{float(width_value):.2f}"/>')
    svg.append('  </g>')

    # Layer 4b: names set along the features they name. A range reads
    # along its crest and a river along its channel, as on a printed atlas;
    # <textPath> keeps that true at every zoom.
    svg.append('  <!-- Layer 4b: Range and river names along their paths -->')
    svg.append('  <g id="layer-feature-names">')
    for line in _feature_name_paths(grid, land, elevation, hydro, named, sx, sy,
                                    width):
        svg.append(line)
    svg.append('  </g>')

    # Layer 5: Cities & Capitals
    svg.append('  <!-- Layer 5: Settlements & Capitals -->')
    svg.append('  <g id="layer-settlements">')
    cradles = getattr(civ, "cradles", [])
    named_cities = named.get("cities", {})

    from .nations import civilisation_places, settlement_roles
    roles = settlement_roles(named)
    drawn = []
    for cid, site in civilisation_places(civ):
        role = roles.get(cid, "Capital" if cid.startswith("C") else "")
        if role:
            drawn.append((cid, site, 6 if role == "Capital" else 4))
    for cid, c, radius in drawn:
        i = cid[1:]
        cy, cx = (value * scale for value, scale in zip(site_cell(c), (sy, sx)))
        city_name = named_cities.get(cid, f"City {i}") if isinstance(named_cities, dict) else f"City {i}"
        svg.append(f'    <circle cx="{cx:.1f}" cy="{cy:.1f}" r="{radius}" class="city-dot"/>')
        svg.append(f'    <text x="{cx + 10:.1f}" y="{cy + 4:.1f}" class="city-label">{_svg_escape(city_name)}</text>')
    # No capitals (realms left to the author): draw the regional centres, as
    # the GeoJSON lists them, so the sheet is not a map without a town.
    for i, c in enumerate(_uncapitalled_centres(civ), 1):
        if f"s{i}" in roles:
            continue
        cy, cx = (value * scale for value, scale in zip(site_cell(c), (sy, sx)))
        city_name = _centre_name(named_cities, i)
        svg.append(f'    <circle cx="{cx:.1f}" cy="{cy:.1f}" r="4" class="city-dot"/>')
        svg.append(f'    <text x="{cx + 8:.1f}" y="{cy + 4:.1f}" class="city-label">{_svg_escape(city_name)}</text>')
    svg.append('  </g>')

    # Layer 6: Places of Power
    svg.append('  <!-- Layer 6: Places of Power -->')
    svg.append('  <g id="layer-places-of-power">')
    if fantasy and hasattr(fantasy, "regions"):
        named_powers = named.get("powers", {})
        for i, reg in enumerate(fantasy.regions, 1):
            pid = f"P{i}"
            px = ((reg.get("lon", 0.0) + 180.0) / 360.0) * width
            py = ((90.0 - reg.get("lat", 0.0)) / 180.0) * height
            p_name = named_powers.get(pid, reg.get("name", f"Site {i}")) if isinstance(named_powers, dict) else f"Site {i}"
            svg.append(f'    <polygon points="{px:.1f},{py-7:.1f} {px+7:.1f},{py+7:.1f} {px-7:.1f},{py+7:.1f}" class="power-star"/>')
            svg.append(f'    <text x="{px + 10:.1f}" y="{py + 4:.1f}" class="city-label" fill="#6d28d9">{_svg_escape(p_name)}</text>')
    svg.append('  </g>')

    # Header Title Banner
    svg.append(f'  <text x="{width // 2}" y="45" text-anchor="middle" class="title-text">— {_svg_escape(str(world_name).upper())} —</text>')
    svg.append('</svg>')

    out_path = os.path.join(vectors_dir, "world_map.svg")
    with replacing(out_path, if_changed=True) as temp, open(temp, "w", encoding="utf-8") as f:
        f.write("\n".join(svg))

    memo.save()
    return out_path


def export_vector_bundle(out_dir: str, grid: Grid, land: np.ndarray, hydro: Any,
                         civ: Any, fantasy: Any, settle: Any, names: Dict[str, Any],
                         elevation: np.ndarray | None = None, geojson: str | None = None) -> str:
    """Generate both SVG and GeoJSON and package them into vectors_bundle.zip.

    ``geojson`` is this world's own when it is written already."""
    svg_path = export_svg(out_dir, grid, land, hydro, civ, fantasy, settle, names,
                          elevation=elevation)
    geojson_path = geojson or export_geojson(out_dir, grid, land, hydro, civ, fantasy, settle, names)

    return _package_vectors(out_dir, svg_path, geojson_path)


def _package_vectors(out_dir, svg_path, geojson_path):
    """A changed archive need not change the lines or their lettering."""
    from .publication_reuse import PublicationReuse, file_hash
    reuse = PublicationReuse(out_dir, name='vector-bundle')
    name = "vectors_bundle.zip"
    zip_path = os.path.join(out_dir, name)
    members = [(os.path.basename(path), file_hash(path)) for path in (svg_path, geojson_path)]
    key = reuse.key(members)
    if all(digest for _, digest in members) and reuse.can_keep(name, key, [name]):
        return zip_path
    with replacing(zip_path) as temp, zipfile.ZipFile(temp, "w", zipfile.ZIP_DEFLATED) as zipf:
        zipf.write(svg_path, members[0][0])
        zipf.write(geojson_path, members[1][0])
    reuse.record(name, key, [name])
    reuse.save()

    return zip_path

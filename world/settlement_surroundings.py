"""Where the saved world's rivers, shores and roads run around a town, in the town's metres.

A town drawn from a saved world is placed at its recorded centre. The world knows its
rivers to well inside a cell (each reach's course, ``geometry_xy``, the line the relief
map and the vector export draw), its coasts and lakes to the contour between cell
centres, and its roads as polylines. Everything here is measured from the recorded
centre in local metres: x east, y south, as the settlement sheet lays them out.

Two defects this replaces. A town whose cell held a river was given a river through its
middle, reported "0 km" away, though the world's river ran a median 3.9 km off (Hanahara,
189 river towns). And a road solved between two places on the world's 4x coarse route
grid ends at that grid's block centre, up to one and a half cells from the place it names
(53 km for Moroka in Hanahara): the studio looked for road vertices within a cell of the
town, found none, and sent the town's roads toward its nearest neighbours instead.
"""
from __future__ import annotations

import math
from . import route_kinds

#: The settlement planner's first radius (web/cartovox-settlement-site.js firstRadius) for
#: a recipe the world writes: engine auto, no density, countryside depth 1.
VILLAGE_PEOPLE_PER_LOT = 4
TOWN_PEOPLE_PER_LOT = 8
#: The planner calibrates its radius to carry the town's people; across 2,198 towns in six
#: saved worlds the calibrated radius was 1.19 times the first in the median (5% at or
#: under 0.99, 5% over 2.3). The sheet's half-width is that radius times 2.25 plus 20 m
#: (web/cartovox-settlement.js: radius * (1.25 + countryside depth) + padding).
CALIBRATED_RADIUS = 1.2


def sheet_reach_m(population: int) -> float:
    """How far the town's sheet reaches from its centre (its half-width), in metres: the
    water and roads the world draws within it are on the sheet."""
    village = population <= 1000
    target = max(1, math.ceil(population / (VILLAGE_PEOPLE_PER_LOT if village else TOWN_PEOPLE_PER_LOT)))
    r0 = max(70.0, math.sqrt(target) * (10 if village else 9))
    return r0 * CALIBRATED_RADIUS * (1.25 + 1) + 20


def projector(lat: float, lon: float, radius_km: float):
    """(lon, lat) -> (east, south) metres from the town, on the local tangent plane."""
    k = math.pi * radius_km * 1000 / 180
    coslat = max(.05, math.cos(math.radians(lat)))

    def project(point):
        return (((float(point[0]) - lon + 180) % 360 - 180) * k * coslat, (lat - float(point[1])) * k)
    return project


def unproject(lat: float, lon: float, radius_km: float, point) -> tuple:
    """(east, south) metres from the town -> (lat, lon), the inverse of :func:`projector`."""
    k = math.pi * radius_km * 1000 / 180
    coslat = max(.05, math.cos(math.radians(lat)))
    return lat - float(point[1]) / k, (lon + float(point[0]) / (k * coslat) + 180) % 360 - 180


def bearing(x: float, y: float) -> float:
    """Compass bearing of (x east, y south) from the town, degrees clockwise from north."""
    return round(math.degrees(math.atan2(x, -y)) % 360, 1)


WORDS = ('north', 'north-east', 'east', 'south-east', 'south', 'south-west', 'west', 'north-west')


def direction(degrees: float) -> str:
    return WORDS[int(((degrees % 360) + 22.5) // 45) % 8]


def _closest(point, a, b):
    dx, dy = b[0] - a[0], b[1] - a[1]
    t = max(0.0, min(1.0, ((point[0] - a[0]) * dx + (point[1] - a[1]) * dy) / (dx * dx + dy * dy or 1)))
    q = (a[0] + t * dx, a[1] + t * dy)
    return math.hypot(point[0] - q[0], point[1] - q[1]), q, t


def nearest_on_line(line, point=(0.0, 0.0)):
    """(distance, closest point, segment index, t) of `point` to a polyline."""
    best = None
    for i in range(1, len(line)):
        d, q, t = _closest(point, line[i - 1], line[i])
        if best is None or d < best[0]:
            best = (d, q, i - 1, t)
    if best is None and line:
        return math.hypot(point[0] - line[0][0], point[1] - line[0][1]), tuple(line[0]), 0, 0.0
    return best


def nearest_in_box(line, half_x, half_y):
    """The point of a polyline nearest the town's centre among its points inside the box
    |x| <= half_x, |y| <= half_y (the town's own cell), or None where it does not cross it."""
    best = None
    for (x0, y0), (x1, y1) in zip(line, line[1:]):
        dx, dy = x1 - x0, y1 - y0
        # The part of the segment inside the box (Liang-Barsky), as t0..t1 along it.
        t0, t1 = 0.0, 1.0
        for p, q in ((-dx, x0 + half_x), (dx, half_x - x0), (-dy, y0 + half_y), (dy, half_y - y0)):
            if p == 0:
                if q < 0:
                    t0, t1 = 1.0, 0.0
                continue
            t = q / p
            if p < 0:
                t0 = max(t0, t)
            else:
                t1 = min(t1, t)
        if t0 > t1:
            continue
        t = max(t0, min(t1, -(x0 * dx + y0 * dy) / (dx * dx + dy * dy or 1)))
        point = (x0 + t * dx, y0 + t * dy)
        if best is None or math.hypot(*point) < math.hypot(*best):
            best = point
    return best


def _clip(line, window):
    """The runs of a polyline inside a square of half-side `window`, each kept whole
    to the first vertex beyond the edge on either side so it still runs off the square."""
    runs, run = [], []
    inside = [max(abs(p[0]), abs(p[1])) <= window for p in line]
    for i, p in enumerate(line):
        near = inside[i] or (i > 0 and inside[i - 1]) or (i + 1 < len(line) and inside[i + 1])
        if not near and i > 0 and i + 1 < len(line):
            # A segment can cross the square with neither end in it.
            near = _closest((0.0, 0.0), line[i - 1], p)[0] <= window * 1.42 or _closest((0.0, 0.0), p, line[i + 1])[0] <= window * 1.42
        if near:
            run.append(p)
        elif run:
            runs.append(run)
            run = []
    if run:
        runs.append(run)
    return [r for r in runs if len(r) >= 2]


def _round(line):
    return [[round(x, 1), round(y, 1)] for x, y in line]


def _lines(geometry):
    coords = geometry.get('coordinates') or []
    if geometry.get('type') == 'LineString':
        return [coords]
    if geometry.get('type') == 'MultiLineString':
        return list(coords)
    return []


def _reach_number(props):
    try:
        return int(str(props.get('id') or '').rsplit('_', 1)[-1])
    except ValueError:
        return None


def river_course(features, project, *, search_m, clip_m, cell=None):
    """The nearest river reach to the town, as the world draws it.

    Returns None when no reach comes within `search_m`. Otherwise {reach, distance_m,
    bearing_deg, flow_bearing_deg, course}, where `course` is the river in town metres,
    downstream, clipped to a square of half-side `clip_m` round the town, and
    `flow_bearing_deg` the way it runs past the town's nearest point. A reach ends at a
    confluence, often at a town: the course runs on through it, downstream into the reach
    it feeds and upstream into the biggest reach feeding it, so it does not stop (and get
    carried on straight) at the town's market. Given `cell` (its half-sides east and
    south, metres), `in_cell` is the course's point nearest the town inside its own cell,
    or None where the drawn line does not cross it.
    """
    best, pool = None, {}
    for feature in features:
        props = feature.get('properties') or {}
        if props.get('type') != 'River Reach':
            continue
        for part in _lines(feature.get('geometry') or {}):
            if len(part) < 2:
                continue
            line = [project(p) for p in part]
            if min(max(abs(x), abs(y)) for x, y in line) > search_m * 4:
                continue
            number = _reach_number(props)
            if number is not None and len(line) > len(pool.get(number, (None, []))[1]):
                pool[number] = (props, line)
            d, q, i, _t = nearest_on_line(line)
            if d > search_m:
                continue
            discharge = float(props.get('mean_discharge_m3s') or 0)
            # Nearest first; between two threads at the same distance, the bigger river.
            key = (round(d, 1), -discharge)
            if best is None or key < best[0]:
                best = (key, props, line)
    if best is None:
        return None
    _key, props, line = best
    window = max(clip_m, nearest_on_line(line)[0] * 1.05)
    beyond = lambda p: max(abs(p[0]), abs(p[1])) > window
    joined = lambda a, b: math.hypot(a[0] - b[0], a[1] - b[1]) < 1.0
    line, seen = list(line), {_reach_number(props)}
    down = props.get('downstream_reach')
    while not beyond(line[-1]) and down in pool and down not in seen:
        seen.add(down)
        after = pool[down][1]
        line += after[1:] if joined(line[-1], after[0]) else after
        down = pool[down][0].get('downstream_reach')
    up = props
    while not beyond(line[0]):
        feeders = [(float(pool[k][0].get('mean_discharge_m3s') or 0), k) for k in up.get('upstream_reaches') or []
                   if k in pool and k not in seen]
        if not feeders:
            break
        k = max(feeders)[1]
        seen.add(k)
        before = pool[k][1]
        line = (before[:-1] if joined(before[-1], line[0]) else before) + line
        up = pool[k][0]
    d, q, i, _t = nearest_on_line(line)
    a, b = line[i], line[i + 1]
    runs = _clip(line, window)
    course = next((r for r in runs if nearest_on_line(r)[0] <= d + 1e-6), runs[0] if runs else line)
    found = {'reach': _reach_number(props), 'distance_m': round(d, 1), 'bearing_deg': bearing(*q),
             'flow_bearing_deg': bearing(b[0] - a[0], b[1] - a[1]),
             'discharge_m3s': float(props.get('mean_discharge_m3s') or 0),
             'course': _round(course[:400])}
    if cell is not None:
        found['in_cell'] = nearest_in_box(line, *cell)
    return found


def contour_segments(values, level):
    """Marching squares over a small grid of cell-centre values (rows of floats).

    Returns segments ((x0, y0), (x1, y1)) in grid units, x the column and y the row of
    the cell centres; a saddle is split by the square's mean, as the vector export's
    tracer does. Missing values (None) leave their squares out.
    """
    out = []
    rows, cols = len(values), len(values[0]) if values else 0
    for r in range(rows - 1):
        for c in range(cols - 1):
            corners = [(c, r, values[r][c]), (c + 1, r, values[r][c + 1]),
                       (c + 1, r + 1, values[r + 1][c + 1]), (c, r + 1, values[r + 1][c])]
            if any(v is None for _x, _y, v in corners):
                continue
            points = []
            for k in range(4):
                (x0, y0, v0), (x1, y1, v1) = corners[k], corners[(k + 1) % 4]
                if (v0 < level) != (v1 < level):
                    t = (level - v0) / (v1 - v0)
                    points.append((x0 + (x1 - x0) * t, y0 + (y1 - y0) * t))
            if len(points) == 2:
                out.append((points[0], points[1]))
            elif len(points) == 4:
                mean = sum(v for _x, _y, v in corners) / 4
                if (corners[0][2] < level) == (mean < level):
                    out.extend([(points[0], points[3]), (points[1], points[2])])
                else:
                    out.extend([(points[0], points[1]), (points[2], points[3])])
    return out


def shore(values, level, *, east_m, north_m, centre, water_below=True):
    """Where a shore traced at `level` between cell centres runs past the town.

    `values` is a square window of cell-centre values with the town's cell at `centre`
    (row, col); cells below `level` are water when `water_below`. Returns None when the
    window holds no shore, else {distance_m, bearing_deg} to the nearest point of it.
    The bearing points at the water: a town whose own cell is water has its shore
    behind it, and the water lies the other way.
    """
    segments = contour_segments(values, level)
    if not segments:
        return None
    cr, cc = centre
    best = None
    for (x0, y0), (x1, y1) in segments:
        a = ((x0 - cc) * east_m, (y0 - cr) * north_m)
        b = ((x1 - cc) * east_m, (y1 - cr) * north_m)
        d, q, _t = _closest((0.0, 0.0), a, b)
        if best is None or d < best[0]:
            best = (d, q)
    d, q = best
    # The centre may stand off its cell's centre (a town on its river's bank).
    here = values[round(cr)][round(cc)]
    wet =here is not None and ((here < level) == water_below)
    toward = bearing(*q)
    # A town recorded in a water cell stands on that water's shore: the town cannot be
    # built in it, and the water lies away from the nearest land.
    return {'distance_m': 0.0 if wet else round(d, 1), 'bearing_deg': round((toward + 180) % 360, 1) if wet else toward,
            'inside': bool(wet)}


def _extend(line, length):
    """A polyline carried on straight past its last point."""
    if len(line) < 2:
        return line
    a, b = line[-2], line[-1]
    d = math.hypot(b[0] - a[0], b[1] - a[1]) or 1
    return line + [(b[0] + (b[0] - a[0]) / d * length, b[1] + (b[1] - a[1]) / d * length)]


def _outward(line, reach):
    """A road record's path: the line from the town outward, simplified past the sheet."""
    kept = []
    for p in line:
        kept.append(p)
        if math.hypot(*p) > reach * 3:
            break
    return _round(kept[:64])


def _leaves(line, reach):
    """Bearing at which a line running outward from the town crosses the sheet's reach."""
    for i in range(1, len(line)):
        a, b = line[i - 1], line[i]
        if math.hypot(*b) >= reach:
            # Where the segment meets the circle of the sheet's reach.
            dx, dy = b[0] - a[0], b[1] - a[1]
            A, B, C = dx * dx + dy * dy, 2 * (a[0] * dx + a[1] * dy), a[0] ** 2 + a[1] ** 2 - reach ** 2
            disc = max(0.0, B * B - 4 * A * C)
            t = max(0.0, min(1.0, (-B + math.sqrt(disc)) / (2 * A or 1)))
            return bearing(a[0] + dx * t, a[1] + dy * t)
    return bearing(*line[-1])


def world_roads(features, project, *, settlement_id, reach_m, near_m):
    """The world's roads at a town, as the town's approaches.

    A road names the places it joins (`endpoints`); its saved line ends where the route
    solver's coarse grid left it, so the end at this town is joined to the town's centre.
    A road that passes through the town's sheet gives an approach each way; one that
    passes within `near_m` gives a spur toward its nearest point. Returns (approaches,
    report); each approach carries `path`, the road in town metres running outward,
    which the sheet follows to its edge.
    """
    approaches, report = [], []
    for feature in features:
        props, geometry = feature.get('properties') or {}, feature.get('geometry') or {}
        kind = str(props.get('type') or props.get('kind') or '').lower()
        railway = 'railway' in kind
        if not railway and (not any(word in kind for word in ('road', 'trail', 'route')) or any(word in kind for word in ('sea', 'ship'))):
            continue
        ends = [str(role) for role in props.get('endpoints') or []]
        route_id = str(props.get('id') or props.get('name') or 'regional-route')[:120]
        name = str(props.get('name') or '')[:120] or None
        road_kind = (route_kinds.rail_kind(props.get('route_class')) if railway else
                     route_kinds.road_kind(props.get('road_kind') or props.get('route_class'),
                                           default='trail' if 'trail' in kind else 'main'))
        identity = {'kind': road_kind, 'route_id': route_id,
                    'route_type': 'railway' if railway else 'road',
                    'name': name, 'endpoints': ends}
        for part in _lines(geometry):
            if len(part) < 2:
                continue
            line = [project(p) for p in part]
            if railway:
                # Do not move a recorded rail end, or invent a spur/station.
                d, q, _i, _t = nearest_on_line(line)
                if d > max(near_m, reach_m * 1.42):
                    continue
                from .regional_refinement_places import _clip_pieces
                clipped = _clip_pieces([(y + reach_m, x + reach_m) for x, y in line],
                                       2 * reach_m, 2 * reach_m)
                report.append({**identity, 'distance_km': round(d / 1000, 2),
                    'bearing_deg': bearing(*q) if d > 1 else None,
                    'arrives': 'passes through' if clipped else 'passes nearby',
                    'alignment': 'authored world line; no station inferred'})
                # Keep the geometry for the planner's actual sheet size. A
                # neighbouring line clips to nothing instead of being moved.
                for piece, _start_rim, _end_rim in clipped:
                    local = [(x - reach_m, y - reach_m) for y, x in piece]
                    approaches.append({**identity, 'bearing_deg': bearing(*q),
                        'path': _round(local), 'basis': 'world railway',
                        'distance_km': round(d / 1000, 2)})
                continue
            gap = None
            # The join. An end that names this town is the town: a generated road's end is
            # the middle of the coarse route-grid block the town stands in, a drawn road's
            # the corner of its cell. That point is moved onto the town's centre, so the road
            # leaves toward where it really goes next; every road out of a capital otherwise
            # left through the one block centre, on one bearing.
            if ends and ends[0] == settlement_id:
                gap = math.hypot(*line[0])
                line = [(0.0, 0.0)] + line[1:]
            if len(ends) > 1 and ends[-1] == settlement_id:
                gap = max(gap or 0, math.hypot(*line[-1]))
                line = line[:-1] + [(0.0, 0.0)]
            d, q, i, t = nearest_on_line(line)
            if d > near_m:
                continue
            entry = {**identity, 'distance_km': round(d / 1000, 2),
                     'bearing_deg': bearing(*q) if d > 1 else None}
            if gap is not None:
                entry['joined_gap_km'] = round(gap / 1000, 1)
            if d <= reach_m:
                # Through the sheet: one approach each way from the point nearest the town.
                at = (q[0], q[1])
                ahead = [at] + line[i + 1:]
                behind = [at] + list(reversed(line[:i + 1] if t > 0 else line[:i]))
                legs = [leg for leg in (behind, ahead) if len(leg) >= 2 and math.hypot(*leg[-1]) > reach_m * .5]
                entry['arrives'] = 'ends here' if gap is not None else 'passes through'
                for leg in legs:
                    approaches.append({**identity, 'bearing_deg': _leaves(leg, reach_m),
                                       'path': _outward(leg, reach_m), 'basis': 'world road'})
            else:
                entry['arrives'] = 'passes nearby'
                approaches.append({**identity, 'bearing_deg': bearing(*q),
                                   'path': _round([q]), 'distance_km': round(d / 1000, 1), 'basis': 'spur to world road'})
            report.append(entry)
    # Two roads leaving within a few degrees of each other run as one.
    kept = []
    for road in approaches:
        if road.get('route_type') != 'railway' and any(other.get('route_type') != 'railway'
                and other['kind'] == road['kind']
                and abs((road['bearing_deg'] - other['bearing_deg'] + 180) % 360 - 180) < 5 for other in kept):
            continue
        kept.append(road)
        if len(kept) >= 16:
            break
    return kept, report

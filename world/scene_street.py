"""A square of city fabric as editable tabletop geometry, in local metres."""
import math

from . import looks, scene_projects
from .map_objects import BATTLE_SYMBOLS, MAX_POINTS
from .ui_text import Text
from .scene_interiors import DOOR_M, FEET, WALL_FT, _door, _door_edge, _inside

SPAN = 200 * FEET
UNITS = 1000 / SPAN
TOO_MUCH = Text('Too much of the city for one sheet: zoom in, or choose a smaller area.')
BOUNDS = ((0, 0, 1), (0, SPAN, -1), (1, 0, 1), (1, SPAN, -1))


def _clip(points, closed=True):
    """Clip a polygon or one open segment. Only fills acquire new edges."""
    for axis, limit, sign in BOUNDS:
        out = []
        a = points[-1] if closed else points[0]
        for b in points:
            ia = (a[axis] - limit) * sign >= 0
            ib = (b[axis] - limit) * sign >= 0
            if ia != ib:
                t = (limit - a[axis]) / (b[axis] - a[axis])
                out.append([u + t * (v-u) for u, v in zip(a, b)])
            if ib:
                out.append(b)
            a = b
        points = out
        if len(points) < (3 if closed else 2):
            return []
    return points


def _number(value):
    if type(value) not in (int, float) or not -1e7 < value < 1e7:
        raise ValueError("Choose a spot on the preview")
    return value


def _read(geo, centre):
    if not isinstance(centre, list) or len(centre) != 2 or not isinstance(geo, dict) or geo.get("type") != "FeatureCollection":
        raise ValueError("Choose a spot on the preview")
    x0, y0 = [_number(c) - SPAN/2 for c in centre]
    features = geo.get('features')
    if not isinstance(features, list) or len(features) > 2000:
        raise ValueError(TOO_MUCH)
    budget = 20000
    for f in features:
        error = "The settlement contains a malformed GeoJSON feature"
        if not isinstance(f, dict) or not isinstance(f.get('properties'), dict) or not isinstance(f.get('geometry'), dict):
            raise ValueError(error)
        g = f['geometry']
        coords = g.get('coordinates')
        if not isinstance(coords, list) or not coords:
            raise ValueError(error)
        polygon = g.get('type') == 'Polygon'
        if polygon:
            coords = coords[0]
        elif g.get('type') != 'LineString':
            continue
        if not isinstance(coords, list):
            raise ValueError(error)
        if len(coords) > budget:
            raise ValueError(TOO_MUCH)
        budget -= len(coords)
        points = []
        for p in coords:
            if not isinstance(p, list) or len(p) < 2:
                raise ValueError(error)
            xy = [_number(p[0])-x0, _number(p[1])-y0]
            if not points or points[-1] != xy:
                points.append(xy)
        if polygon and points and points[0] == points[-1]:
            points.pop()
        if len(points) >= (3 if polygon else 2):
            yield f['properties'], points, polygon


def layout(geo, centre, look):
    source = {'geojson': {'metadata': {'look': look}}}
    scene = {'grid': 'square', 'columns': 40, 'cell_size': 5, 'unit': 'ft', 'canvas': 'square', 'space': 'local'}
    objects = []
    appearance = {'scene': scene, 'objects': objects}
    looks.apply_scene_look(appearance, source)
    paper = scene.get('background', '#ddd3bd')
    ink = looks.mix(scene.get('color', '#6f6657'), '#241f1a', .75)
    paths, footprints, trees = [], [], []

    def shape(points, name, fill, stroke, height=0):
        if not points:
            return
        if len(points) > MAX_POINTS:
            # A river can arrive with thousands of points. Thin only its
            # clipped paint, never a building wall or door.
            if name != 'Water':
                raise ValueError(TOO_MUCH)
            points = [points[i*len(points)//MAX_POINTS] for i in range(MAX_POINTS)]
        bounds = [(min(v), max(v)) for v in zip(*points)]
        radius = max(.00125*SPAN, max(b-a for a, b in bounds)/2)
        x, y = [(a+b)/2 for a, b in bounds]
        local = [[round(max(-1, min(1, (u-c)/radius)), 6) for u, c in zip(p, (x, y))] for p in points]
        if len(set(map(tuple, local))) < (2 if height else 3):
            return
        objects.append(dict(id=f'street-{len(objects)}', kind='path' if height else 'polygon',
                            name=name, points=local, x=100*x/SPAN, y=100*y/SPAN,
                            size=min(100, 200*radius/SPAN), fill=fill, stroke=stroke,
                            height=height, width=4 if height else .5))

    for props, points, polygon in _read(geo, centre):
        kind = props.get('kind')
        if not polygon:
            if kind in ('road', 'street', 'bridge'):
                width = max(.75, min(25, _number(props.get('width', 3))))
                before = None
                for a, b in zip(points, points[1:]):
                    length = math.dist(a, b)
                    dx, dy = (b[0]-a[0])/length, (b[1]-a[1])/length
                    quad = [[x+side*dy*width/2, y-side*dx*width/2]
                            for (x, y), side in ((a, 1), (b, 1), (b, -1), (a, -1))]
                    # Two square-ended legs leave a wedge of bare ground on the
                    # outside of a bend. The later leg takes it in.
                    if before:
                        turn = before[2][0]*dy - before[2][1]*dx
                        if turn > 0:
                            quad = [before[0], *quad, a]
                        elif turn < 0:
                            quad += [before[1], a]
                    before = (
                        [b[0]+dy*width/2, b[1]-dx*width/2], [b[0]-dy*width/2, b[1]+dx*width/2], (dx, dy))
                    road = _clip(quad)
                    if road:
                        paths.append((road, [a, b]))
        elif kind in ('tree', 'well'):
            trees.append((kind, points))
        elif kind in ('lot', 'water'):
            fill = looks.mix(paper, '#708c9c' if kind == 'water' else '#93784b', .55 if kind == 'water' else .18)
            shape(_clip(points), 'Water' if kind == 'water' else 'Plot', fill, fill)
        elif kind == 'building':
            footprints.append((props, points))

    street = looks.mix(paper, '#876f59', .45)
    for road, _ in paths:
        shape(road, 'Street', street, street)
    # Keep a malformed upload from testing every edge against thousands
    # of coincident street segments when looking for the nearest frontage.
    if len(paths)*sum(len(points) for _, points in footprints) > 2_000_000:
        raise ValueError(TOO_MUCH)
    roads = [line for _, line in paths]
    for props, ring in footprints:
        floor = _clip(ring)
        if not floor:
            continue
        title = str(props.get('name') or props.get('use') or 'Building').replace('_', ' ').strip()[:80]
        floor_fill = looks.mix(paper, '#f2d8bc', .55)
        shape(floor, title, floor_fill, floor_fill)
        # Decide the entrance on the uncut footprint. A cut through the
        # house at the edge of the sheet must never become a blocking wall.
        front = _door_edge(ring, roads)
        for i, (a, b) in enumerate(zip(ring, ring[1:] + ring[:1])):
            length = math.dist(a, b)
            if length < .01:
                continue
            pieces = [(a, b)]
            if i == front and length >= 1.5 * DOOR_M:
                jambs = [[(x+y)/2 + s*(y-x)*DOOR_M/(2*length) for x, y in zip(a, b)] for s in (-1, 1)]
                if all(0 <= v <= SPAN for p in jambs for v in p):
                    door = _door('Door', *[[v*UNITS for v in p] for p in jambs],
                                 lambda p: _inside([v/UNITS for v in p], ring), 1000)
                    if all(0 <= door[k] <= 100 for k in ('x', 'y')):
                        objects.append(door)
                        pieces = [(a, jambs[0]), (jambs[1], b)]
            for segment in pieces:
                shape(_clip(segment, False), 'Wall', 'none', ink, WALL_FT)
    for kind, ring in trees:
        x, y = [sum(axis)/len(ring) for axis in zip(*ring)]
        if 0 <= x <= SPAN and 0 <= y <= SPAN:
            stamp = 'well' if kind == 'well' else 'tree_canopy'
            spec = BATTLE_SYMBOLS[stamp]
            style = spec['look']
            objects.append(dict(id=f'street-{len(objects)}', kind=stamp, name=spec['label'],
                                x=x*100/SPAN, y=y*100/SPAN, size=style['cells']*2.5,
                                fill=style['fill'], height=style['height_ft'], stroke=ink))
    return appearance


def create(body):
    city = scene_projects.clean_city(body.get('city'))
    if not city.get('viewport'):
        raise ValueError('Choose a spot on the preview')
    appearance = layout(body.get('geojson'), city['viewport']['centre'], body.get('look'))
    return scene_projects.create(body.get('name'), city=city, link=body.get('link'), imported_appearance=appearance)

"""Fog of war: what a scene's players have been shown.

A game master runs a scene at the table and reveals it as the party explores:
what a point can see (the walls and closed doors a tabletop export would
carry block it, ``vtt_export.scene_features``), or an area by hand, and can
cover an area again. The fog is kept per saved map and per floor, as the
ordered steps that made it, each revealing or covering one polygon in sheet
percentages (0-100 across and down). Playing them over a covered sheet gives
the fog, so undo is putting back the previous steps.

The fog is table state, not map design: a scene backup does not carry it,
and changing the map does not change it. The players' view renders the
saved map and plays these steps over it.
"""
import math
import re

from .manifest import atomic_write_json
from .map_documents import DocumentConflict, read_document, synchronized

FILENAME = 'fog.json'
MAX_BYTES = 2 * 1024 * 1024
MAX_STEPS = 400
MAX_POINTS = 4000
#: The least share of a sheet one reveal or cover may span, in percent.
MIN_SPAN = 0.05
OPS = ('reveal', 'cover')
_DOCUMENT = re.compile(r'[a-zA-Z0-9_-]{1,80}')
_KEY = re.compile(r'([a-zA-Z0-9_-]{1,80})@(-?\d{1,2})')


def key(document, floor):
    return f'{document}@{int(floor)}'


def _point(value):
    return (isinstance(value, list) and len(value) == 2
            and all(type(v) in (int, float) and -0.001 <= v <= 100.001 and math.isfinite(v) for v in value))


def clean_step(step):
    if (not isinstance(step, dict) or set(step) - {'op', 'points', 'from'} or step.get('op') not in OPS
            or not isinstance(step.get('points'), list) or not 3 <= len(step['points']) <= MAX_POINTS
            or not all(_point(p) for p in step['points'])
            or ('from' in step and step['from'] is not None and not _point(step['from']))):
        raise ValueError('A fog step reveals or covers one polygon of 3 to 4,000 points on the sheet')
    return step


def clean(value):
    if (not isinstance(value, dict) or set(value) != {'version', 'revision', 'maps'}
            or value['version'] != 1 or type(value['revision']) is not int or value['revision'] < 0
            or not isinstance(value['maps'], dict)):
        raise ValueError('Invalid scene fog')
    for name, steps in value['maps'].items():
        if not isinstance(name, str) or not _KEY.fullmatch(name) or not isinstance(steps, list) \
                or len(steps) > MAX_STEPS:
            raise ValueError('Invalid scene fog: up to 400 steps a map and floor')
        for step in steps:
            clean_step(step)
    return value


def read_folder(folder):
    import json
    path = folder / FILENAME
    if path.is_symlink():
        raise ValueError('Scene fog must not be a symbolic link')
    if not path.exists():
        return dict(version=1, revision=0, maps={})
    if path.stat().st_size > MAX_BYTES:
        raise ValueError('Scene fog exceeds 2 MiB')
    return clean(json.loads(path.read_text(encoding='utf-8')))


def write_folder(folder, value):
    import json
    clean(value)
    if len(json.dumps(value, separators=(',', ':')).encode()) > MAX_BYTES:
        raise ValueError('This fog is too detailed to keep (over 2 MiB). Reveal all, or reset it, and go on.')
    atomic_write_json(str(folder / FILENAME), value)


def _floor(appearance):
    """The floor a saved map shows (``map_scene`` ``level``), 0 the ground."""
    level = (appearance.get('scene') or {}).get('level', 0)
    return level if type(level) is int else 0


def _view(folder, value, document):
    saved = read_document(folder, document)
    floor = _floor(saved['settings'].get('appearance') or {})
    return {'revision': value['revision'], 'document': document, 'floor': floor,
            'map_revision': saved['revision'], 'steps': value['maps'].get(key(document, floor), [])}


@synchronized
def read(identifier, document='composition'):
    from . import scene_projects as scenes
    if not isinstance(document, str) or not _DOCUMENT.fullmatch(document):
        raise ValueError('Choose a saved map')
    folder = scenes.resolve(identifier); scenes.metadata(folder)
    return _view(folder, read_folder(folder), document)


def _simplify(points, tolerance=0.02):
    """Drop points lying on the line between their neighbours (sheet %)."""
    if len(points) <= 3:
        return points
    kept = []
    for index, point in enumerate(points):
        before, after = points[index - 1], points[(index + 1) % len(points)]
        ex, ey = after[0] - before[0], after[1] - before[1]
        length = math.hypot(ex, ey)
        if length > 0 and abs((point[0] - before[0]) * ey - (point[1] - before[1]) * ex) / length < tolerance \
                and min(before[0], after[0]) - tolerance <= point[0] <= max(before[0], after[0]) + tolerance \
                and min(before[1], after[1]) - tolerance <= point[1] <= max(before[1], after[1]) + tolerance:
            continue
        kept.append(point)
    return kept if len(kept) >= 3 else points


def blockers(appearance):
    """The segments that stop sight, in metres, and the sheet's size in metres.

    Walls are every shape at least eye height; doors block unless open --
    exactly what a tabletop receives from ``vtt_export.scene_features``.
    """
    from .vtt_export import scene_features
    geojson, extent, _square, _lights = scene_features(appearance)
    segments = []
    for feature in geojson['features']:
        properties = feature['properties']
        if properties['kind'] == 'wall' or (properties['kind'] == 'door'
                                             and properties.get('door_state') != 'open'):
            line = feature['geometry']['coordinates']
            segments.extend((line[i - 1], line[i]) for i in range(1, len(line)))
    return segments, extent[2], extent[3]


def sight(appearance, x, y):
    """The polygon (sheet %) that can be seen from (x, y) %, walls and closed doors in the way.

    The same angular sweep as the Studio's line-of-sight check
    (``web/render-sight.js``): a ray just either side of every blocker's end,
    each stopped at the nearest blocker or the sheet's edge, in angle order.
    """
    import numpy as np
    segments, width, height = blockers(appearance)
    ox, oy = x / 100.0 * width, y / 100.0 * height
    edges = [((0, 0), (width, 0)), ((width, 0), (width, height)), ((width, height), (0, height)),
             ((0, height), (0, 0))]
    every = np.array([[a[0], a[1], b[0], b[1]] for a, b in list(segments) + edges], dtype=float)
    ends = np.concatenate([every[:, 0:2], every[:, 2:4]])
    base = np.unique(np.round(np.arctan2(ends[:, 1] - oy, ends[:, 0] - ox), 9))
    angles = np.sort(np.concatenate([base - 1e-5, base, base + 1e-5]))
    x1, y1, ex, ey = every[:, 0], every[:, 1], every[:, 2] - every[:, 0], every[:, 3] - every[:, 1]
    polygon = []
    for start in range(0, len(angles), 1024):
        chunk = angles[start:start + 1024]
        dx, dy = np.cos(chunk)[:, None], np.sin(chunk)[:, None]
        denominator = dx * ey - dy * ex
        with np.errstate(divide='ignore', invalid='ignore'):
            t = ((x1 - ox) * ey - (y1 - oy) * ex) / denominator
            u = ((x1 - ox) * dy - (y1 - oy) * dx) / denominator
        ok = (np.abs(denominator) > 1e-12) & (t >= 0) & (u >= -1e-9) & (u <= 1 + 1e-9)
        nearest = np.where(ok, t, np.inf).min(axis=1)
        for angle, distance in zip(chunk, nearest):
            if np.isfinite(distance):
                polygon.append([round(float((ox + math.cos(angle) * distance) / width * 100), 3),
                                round(float((oy + math.sin(angle) * distance) / height * 100), 3)])
    return _simplify(polygon)


@synchronized
def save(identifier, command):
    """Add one reveal or cover, or put back a whole list of steps (undo, reset).

    ``command`` is ``{revision, document, action, ...}``: ``sight`` with
    ``x, y`` reveals what that point sees on the saved map; ``reveal`` or
    ``cover`` with ``points`` takes that polygon; ``replace`` with ``steps``
    sets this map and floor's steps outright.
    """
    from . import scene_projects as scenes
    folder = scenes.resolve(identifier); scenes.metadata(folder)
    document = command.get('document')
    if not isinstance(document, str) or not _DOCUMENT.fullmatch(document):
        raise ValueError('Choose a saved map')
    before = read_folder(folder)
    if type(command.get('revision')) is not int or command['revision'] != before['revision']:
        raise DocumentConflict('The fog changed in another window. Reload the fog before changing it.')
    saved = read_document(folder, document)
    appearance = saved['settings'].get('appearance') or {}
    name = key(document, _floor(appearance))
    steps = list(before['maps'].get(name, []))
    action = command.get('action')
    if action == 'sight':
        x, y = command.get('x'), command.get('y')
        if not all(type(v) in (int, float) and 0 <= v <= 100 and math.isfinite(v) for v in (x, y)):
            raise ValueError('Choose a point on the map')
        if not appearance.get('scene'):
            raise ValueError('This map has no scene sheet to see across')
        steps.append({'op': 'reveal', 'points': sight(appearance, float(x), float(y)),
                      'from': [round(float(x), 3), round(float(y), 3)]})
    elif action in OPS:
        step = clean_step({'op': action, 'points': command.get('points')})
        xs, ys = [p[0] for p in step['points']], [p[1] for p in step['points']]
        if max(xs) - min(xs) < MIN_SPAN or max(ys) - min(ys) < MIN_SPAN:
            raise ValueError('Drag across the map to choose an area')
        steps.append({'op': action, 'points': [[round(float(v), 3) for v in p] for p in step['points']]})
    elif action == 'replace':
        if not isinstance(command.get('steps'), list):
            raise ValueError('Invalid fog steps')
        steps = [clean_step(dict(step)) for step in command['steps']]
    else:
        raise ValueError('Choose reveal, cover, sight or replace')
    if len(steps) > MAX_STEPS:
        raise ValueError('This map has 400 fog steps. Reveal all or reset the fog, and go on.')
    maps = dict(before['maps'])
    if steps:
        maps[name] = steps
    else:
        maps.pop(name, None)
    value = dict(version=1, revision=before['revision'] + 1, maps=maps)
    write_folder(folder, value)
    return _view(folder, value, document)

"""A Universal VTT battle map (``.dd2vtt``/``.uvtt``) as a new scene.

Dungeondraft, Dungeon Alchemist, Arkenforge and others write the same JSON:
a ``resolution`` block (``map_origin``, ``map_size`` in grid squares and
``pixels_per_grid``), sight-blocking ``line_of_sight`` polylines, lower
``objects_line_of_sight`` polylines, ``portals`` (doors, with ``bounds``,
``rotation`` and ``closed``), ``lights`` (``position``, ``range`` in squares,
``intensity``, an ``AARRGGBB`` ``color``), ``environment`` and the map
picture as base64 in ``image``. CartoVox writes it too
(world/vtt_export.py ``universal_vtt``); this is the other direction.

What becomes what, so that exporting the scene again gives back the same
walls, doors and lights (to 1e-6 of a square):

* the sheet's grid square is the map's square, its top left the map's
  origin, and the sheet at least as large as the map (a ratio CartoVox
  cannot draw exactly leaves clear squares to the right or below);
* a sight wall is a freeform path 10 ft tall (vtt_export ``EYE_LEVEL_M``
  makes it a wall again), a lower obstacle a path 3 ft tall;
* a portal is a Door across the same opening, closed, open, locked or
  secret (CartoVox's own ``state`` key when present, else ``closed``);
* a light is a scene lamp at the same place and reach, lighting turned on.

Nothing in the file is run or followed: it is parsed as bounded JSON, its
numbers must be finite, its picture is decoded by Pillow as PNG, JPEG or
WebP only and only after its header is within limits, and nothing in it is
used as a path. A file that breaks a rule is refused whole, with a message
the interface says in the reader's language.
"""
from __future__ import annotations

import base64
import binascii
import io
import json
import math
from fractions import Fraction

from .ui_text import Text

#: The largest file read, before decoding. A Dungeondraft export of a
#: 40 x 40 map at 256 pixels a square in WebP is about 30 MiB.
MAX_FILE_BYTES = 128 * 1024 * 1024
#: JSON containers ({...} and [...]) a file may hold: every wall point is
#: one, so this bounds the parse to a few hundred megabytes of memory.
MAX_CONTAINERS = 400_000
#: How deep the document nests. The format needs four levels.
MAX_DEPTH = 8
MAX_WALL_POINTS = 200_000
MAX_PORTALS = 10_000
MAX_LIGHTS = 256
#: The picture's own limits, checked from its header before it is decoded.
MAX_IMAGE_SIDE = 16384
MAX_IMAGE_PIXELS = 64_000_000
#: The largest map, in squares across and down (map_scene MAX_LOCAL_COLUMNS).
MAX_SQUARES_ACROSS = 400
MAX_SQUARES_DOWN = 800
#: Coordinates beyond this many squares are not a battle map.
MAX_COORDINATE = 1_000_000.0

#: Feet a square (the convention every exporter assumes) and the heights
#: that make a path a wall, a low obstacle or a door when exported again
#: (vtt_export EYE_LEVEL_M is 1.5 m, about 4.9 ft).
SQUARE_FEET = 5
WALL_FEET = 10
LOW_FEET = 3
DOOR_FEET = 7
#: A sheet is 1000 editor units wide (vtt_export.scene_features).
SHEET = 1000.0

NOT_UVTT = "Choose a Universal VTT battle map (.dd2vtt, .uvtt or .df2vtt)."
TOO_LARGE = "Universal VTT battle maps can be at most 128 MiB."
NOT_JSON = "This battle map is not a readable Universal VTT file."
TOO_DEEP = "This battle map nests its data too deeply or holds too many entries to be a Universal VTT file."
BAD_GRID = "This battle map has no usable grid: its map size and pixels per square must be positive numbers."
TOO_BIG_MAP = "This battle map is larger than a scene can hold: at most 400 squares across and 800 down."
BAD_ENTRY = "This battle map has a damaged wall, door or light."
TOO_MANY = "This battle map has more walls, doors or lights than a scene can hold."
BAD_IMAGE = "The picture in this battle map is damaged or is not a PNG, JPEG or WebP image."
HUGE_IMAGE = ("The picture in this battle map is too large: at most 16,384 pixels a side and 64 million "
              "pixels. Export it at fewer pixels per grid square.")
BAD_NAME = "Give the battle map a name of 1–80 printable characters."


def _refuse(message):
    return ValueError(Text(message))


def _number(value, low=-MAX_COORDINATE, high=MAX_COORDINATE):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _refuse(BAD_ENTRY)
    value = float(value)
    if not math.isfinite(value) or not low <= value <= high:
        raise _refuse(BAD_ENTRY)
    return value


def _point(value):
    if not isinstance(value, dict):
        raise _refuse(BAD_ENTRY)
    return _number(value.get('x')), _number(value.get('y'))


def _depth(value, level=1):
    """Refuse a document nested deeper than MAX_DEPTH, without recursion."""
    stack = [(value, level)]
    while stack:
        item, depth = stack.pop()
        if isinstance(item, (dict, list)):
            if depth > MAX_DEPTH:
                raise _refuse(TOO_DEEP)
            stack.extend((child, depth + 1) for child in (item.values() if isinstance(item, dict) else item))


def parse(encoded):
    """The file's JSON document, from base64 of its bytes, within limits."""
    if not isinstance(encoded, str) or not encoded:
        raise _refuse(NOT_UVTT)
    if len(encoded) > (MAX_FILE_BYTES + 2) // 3 * 4:
        raise _refuse(TOO_LARGE)
    try:
        raw = base64.b64decode(encoded, validate=True)
    except (binascii.Error, ValueError):
        raise _refuse(NOT_UVTT) from None
    if len(raw) > MAX_FILE_BYTES:
        raise _refuse(TOO_LARGE)
    # Every container a parse would build is a brace or a bracket; base64
    # has neither, so counting them bounds the parse before it starts.
    if raw.count(b'{') + raw.count(b'[') > MAX_CONTAINERS:
        raise _refuse(TOO_DEEP)

    def constant(_name):
        raise _refuse(NOT_JSON)
    try:
        document = json.loads(raw, parse_constant=constant)
    except RecursionError:
        raise _refuse(TOO_DEEP) from None
    except (UnicodeError, json.JSONDecodeError):
        raise _refuse(NOT_JSON) from None
    if not isinstance(document, dict) or not isinstance(document.get('resolution'), dict):
        raise _refuse(NOT_UVTT)
    _depth(document)
    # ``format`` (0.2, 0.3, ...) is not checked: every version shares the
    # keys read here, and a writer's newer number is no reason to refuse.
    return document


def _polylines(value, budget):
    """A list of point runs, each a list of {x, y}."""
    if value is None:
        return []
    if not isinstance(value, list):
        raise _refuse(BAD_ENTRY)
    runs = []
    for run in value:
        if not isinstance(run, list):
            raise _refuse(BAD_ENTRY)
        budget[0] -= len(run)
        if budget[0] < 0:
            raise _refuse(TOO_MANY)
        runs.append([_point(point) for point in run])
    return runs


def _color(value, fallback):
    """``AARRGGBB`` (the format's), ``RRGGBB`` or ``#RRGGBB`` as ``#rrggbb``."""
    if not isinstance(value, str):
        return fallback
    text = value.strip().lstrip('#').lower()
    if len(text) == 8 and all(c in '0123456789abcdef' for c in text):
        return '#' + text[2:]
    if len(text) == 6 and all(c in '0123456789abcdef' for c in text):
        return '#' + text
    return fallback


def _sheet(across, down):
    """Columns and an ``a:b`` canvas whose sheet holds ``across`` x ``down``
    squares with its top left at the map's: exactly when the ratio can be
    drawn (parts up to 99, between 1:2 and 2:1), else the smallest sheet
    that holds it. Returns ``(columns, canvas, rows)``."""
    columns = max(2, math.ceil(round(across, 9)))
    need = max(round(down, 9), 1e-9)
    if need > 2 * columns:
        columns = math.ceil(need / 2)
    if columns > MAX_SQUARES_ACROSS:
        raise _refuse(TOO_BIG_MAP)
    rows_whole = max(1, math.ceil(need))
    exact = Fraction(columns, rows_whole)
    if exact.numerator <= 99 and exact.denominator <= 99 and Fraction(1, 2) <= exact <= 2:
        return columns, f'{exact.numerator}:{exact.denominator}', rows_whole * 1.0
    # The smallest rows/columns ratio at or above the map's that CartoVox
    # can draw: rows = columns * b / a >= need.
    best = None
    for a in range(1, 100):
        b = max(1, math.ceil(a * need / columns - 1e-12))
        if b > 99 or not .5 <= a / b <= 2:
            continue
        if best is None or Fraction(b, a) < best:
            best = Fraction(b, a)
    if best is None:
        best = Fraction(2, 1)
    return columns, f'{best.denominator}:{best.numerator}', columns * best.numerator / best.denominator


def _picture(document):
    """The map picture as a PNG data URL within the scene's reference limits,
    its source size and format, and whether it was reduced; None without one."""
    data = document.get('image')
    if data is None or data == '':
        return None
    if not isinstance(data, str):
        raise _refuse(BAD_IMAGE)
    if data.startswith('data:'):
        header, _, data = data.partition(',')
        if not header.endswith(';base64'):
            raise _refuse(BAD_IMAGE)
    try:
        raw = base64.b64decode(data, validate=True)
    except (binascii.Error, ValueError):
        raise _refuse(BAD_IMAGE) from None
    from PIL import Image
    from .map_reference import MAX_BYTES, MAX_PIXELS
    try:
        with Image.open(io.BytesIO(raw), formats=('PNG', 'JPEG', 'WEBP')) as image:
            width, height = image.size
            if max(width, height) > MAX_IMAGE_SIDE or width * height > MAX_IMAGE_PIXELS:
                raise _refuse(HUGE_IMAGE)
            if getattr(image, 'n_frames', 1) != 1:
                raise _refuse(BAD_IMAGE)
            source_format = 'jpeg' if image.format == 'JPEG' else 'png'
            image.load()
            picture = image.convert('RGBA')
    except ValueError as error:
        if isinstance(error.args[0] if error.args else None, Text):
            raise
        raise _refuse(BAD_IMAGE) from None
    except Image.DecompressionBombError:
        raise _refuse(HUGE_IMAGE) from None
    except (OSError, SyntaxError):
        raise _refuse(BAD_IMAGE) from None
    scale = min(1., math.sqrt(MAX_PIXELS / (width * height)), 8192 / max(width, height))
    if scale < 1:
        picture = picture.resize((max(1, int(width * scale)), max(1, int(height * scale))), Image.Resampling.LANCZOS)
    while True:
        output = io.BytesIO()
        picture.save(output, 'PNG')
        if output.tell() <= MAX_BYTES:
            break
        picture = picture.resize((max(1, int(picture.width * .8)), max(1, int(picture.height * .8))),
                                 Image.Resampling.LANCZOS)
    return dict(data='data:image/png;base64,' + base64.b64encode(output.getvalue()).decode('ascii'),
                width=picture.width, height=picture.height, source=(width, height),
                source_format=source_format, reduced=picture.size != (width, height))


def _fit_path(points, width, height):
    """A freeform path object's placement whose drawn line is ``points``
    (sheet units), or None when CartoVox cannot place it as one."""
    xs, ys = [p[0] for p in points], [p[1] for p in points]
    cx, cy = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
    if not (0 <= cx <= width and 0 <= cy <= height):
        return None
    half_x, half_y = (max(xs) - min(xs)) / 2, (max(ys) - min(ys)) / 2
    upright = half_y > half_x
    along, across = (half_y, half_x) if upright else (half_x, half_y)
    # transform_points: a point p becomes p * (scale * aspect, scale),
    # turned by the angle, about the centre; scale is width * size / 200.
    sy = max(across, along / 4, width * .25 / 200)
    sx = max(along, sy / 4)
    if sy > width / 2:
        return None
    local = []
    for x, y in points:
        dx, dy = x - cx, y - cy
        # Turned a quarter, the object's own x runs down the sheet.
        u, v = (dy / sx, -dx / sy) if upright else (dx / sx, dy / sy)
        local.append([min(1., max(-1., u)), min(1., max(-1., v))])
    return dict(x=cx / width * 100, y=cy / height * 100, size=sy * 200 / width,
                aspect=sx / sy, angle=90.0 if upright else 0.0, points=local)


def _fit_door(start, end, width, height):
    """A Door object whose leaf (map_objects DOOR_SPAN) runs from ``start``
    to ``end`` (sheet units), or None."""
    from .map_objects import DOOR_SPAN
    length = math.hypot(end[0] - start[0], end[1] - start[1])
    if not length:
        return None
    sx = length / 2
    low, high = max(width * .25 / 200, sx / 4), min(width / 2, sx * 4)
    if low > high:
        return None
    sy = min(high, max(low, sx))
    theta = math.atan2(end[1] - start[1], end[0] - start[0])
    mid = ((start[0] + end[0]) / 2, (start[1] + end[1]) / 2)
    offset = DOOR_SPAN[0][1] * sy
    # The leaf is the object's lower edge. Mirrored and turned half round,
    # the same leaf has its door on the other side of the line, for a door
    # whose own square would leave the sheet.
    for flip in (False, True):
        sign = -1 if flip else 1
        cx = mid[0] + sign * math.sin(theta) * offset
        cy = mid[1] - sign * math.cos(theta) * offset
        if 0 <= cx <= width and 0 <= cy <= height:
            angle = math.degrees(theta) + (180 if flip else 0)
            angle = (angle + 180) % 360 - 180
            return dict(x=cx / width * 100, y=cy / height * 100, size=sy * 200 / width,
                        aspect=sx / sy, angle=angle, flip=flip)
    return None


def _runs(points, limit):
    """A polyline as runs of at most ``limit`` points, sharing their ends."""
    if len(points) <= limit:
        return [points]
    return [points[start:start + limit] for start in range(0, len(points) - 1, limit - 1)
            if len(points[start:start + limit]) >= 2]


def _pieces(points, width, height, limit):
    """Path placements for a polyline, halved until each piece fits."""
    out, pending, left = [], [run for run in _runs(points, limit)], 0
    while pending:
        run = pending.pop(0)
        fitted = _fit_path(run, width, height)
        if fitted is not None:
            out.append(fitted)
        elif len(run) > 2:
            middle = len(run) // 2
            pending[:0] = [run[:middle + 1], run[middle:]]
        else:
            left += 1
    return out, left


def prepare(encoded, name):
    """The scene a Universal VTT map makes: ``(name, appearance, report)``."""
    if not isinstance(name, str):
        name = ''
    name = ' '.join(name.split())[:80].strip() or 'Battle map'
    if any(ord(c) < 32 for c in name):
        raise _refuse(BAD_NAME)
    document = parse(encoded)
    resolution = document['resolution']
    try:
        size = _point(resolution.get('map_size'))
        origin = _point(resolution.get('map_origin') or {'x': 0, 'y': 0})
        density = _number(resolution.get('pixels_per_grid'), 1, 4096)
    except ValueError:
        raise _refuse(BAD_GRID) from None
    if size[0] <= 0 or size[1] <= 0:
        raise _refuse(BAD_GRID)
    budget = [MAX_WALL_POINTS]
    # Some writers name the sight walls "walls"; the format's own key wins.
    sight = _polylines(document['line_of_sight'] if 'line_of_sight' in document else document.get('walls'), budget)
    low = _polylines(document.get('objects_line_of_sight'), budget)
    portals = document.get('portals') or []
    lights = document.get('lights') or []
    environment = document.get('environment') or {}
    if not isinstance(portals, list) or not isinstance(lights, list) or not isinstance(environment, dict):
        raise _refuse(BAD_ENTRY)
    if len(portals) > MAX_PORTALS or len(lights) > MAX_LIGHTS:
        raise _refuse(TOO_MANY)
    picture = _picture(document)
    across, down = size
    if picture is not None:
        # The tabletop lays the picture at its own pixels a square.
        across = max(across, picture['source'][0] / density)
        down = max(down, picture['source'][1] / density)
    if across > MAX_SQUARES_ACROSS + 1e-9 or down > MAX_SQUARES_DOWN + 1e-9:
        raise _refuse(TOO_BIG_MAP)
    columns, canvas, rows = _sheet(across, down)
    width = SHEET
    height = SHEET * rows / columns
    unit = width / columns  # editor units a square, both ways

    def sheet(point):
        return ((point[0] - origin[0]) * unit, (point[1] - origin[1]) * unit)

    from .map_objects import DEFAULT, MAX_OBJECTS, MAX_POINTS, clean_objects
    from .map_lighting import DEFAULT as LIGHTING, LIGHT_DEFAULT, clean as clean_lighting
    from .map_scene import clean as clean_scene
    from .map_reference import DEFAULT as REFERENCE, clean as clean_reference
    style = dict(DEFAULT, stroke='#2b2420', width=1, fill='none')
    objects, left_out = [], 0
    for label, runs, tall, prefix in (('Imported wall', sight, WALL_FEET, 'uvtt_wall_'),
                                      ('Imported low wall', low, LOW_FEET, 'uvtt_low_')):
        count = 0
        for run in runs:
            if len(run) < 2:
                left_out += 1
                continue
            placed, missed = _pieces([sheet(point) for point in run], width, height, MAX_POINTS)
            left_out += missed
            for fitted in placed:
                objects.append(dict(style, id=f'{prefix}{count}', kind='path', name=label, height=tall, **fitted))
                count += 1
    doors = 0
    for index, portal in enumerate(portals):
        if not isinstance(portal, dict):
            raise _refuse(BAD_ENTRY)
        bounds = portal.get('bounds')
        if not isinstance(bounds, list) or len(bounds) < 2:
            raise _refuse(BAD_ENTRY)
        start, end = sheet(_point(bounds[0])), sheet(_point(bounds[-1]))
        closed = portal.get('closed', True)
        if not isinstance(closed, bool):
            raise _refuse(BAD_ENTRY)
        state = portal.get('state')
        if state not in ('closed', 'open', 'locked', 'secret') or (state == 'open') == closed:
            state = 'closed' if closed else 'open'
        fitted = _fit_door(start, end, width, height)
        if fitted is None:
            left_out += 1
            continue
        objects.append(dict(DEFAULT, id=f'uvtt_door_{index}', kind='door', name='Imported door',
                            height=DOOR_FEET, door_state=state, **fitted))
        doors += 1
    if len(objects) > MAX_OBJECTS:
        raise _refuse(TOO_MANY)
    lamps = []
    for index, light in enumerate(lights):
        if not isinstance(light, dict):
            raise _refuse(BAD_ENTRY)
        x, y = sheet(_point(light.get('position')))
        reach = _number(light.get('range', 0), 0)
        intensity = _number(light.get('intensity', 1), 0, 1000)
        radius = reach / columns * 100
        if not (0 <= x <= width and 0 <= y <= height) or radius <= 0:
            left_out += 1
            continue
        lamps.append(dict(LIGHT_DEFAULT, id=f'uvtt_light_{index}', name='Imported light',
                          x=x / width * 100, y=y / height * 100, radius=min(100., max(.5, radius)),
                          intensity=min(1., intensity), color=_color(light.get('color'), LIGHT_DEFAULT['color'])))
    baked = environment.get('baked_lighting')
    darkness = LIGHTING['darkness']
    if baked is True:
        # The picture is already lit; a lamp marks its light, not a dark.
        darkness = 0.
    elif 'ambient_light' in environment:
        ambient = _color(environment['ambient_light'], '#ffffff')
        r, g, b = (int(ambient[i:i + 2], 16) / 255 for i in (1, 3, 5))
        darkness = min(.95, max(0., 1 - (.2126 * r + .7152 * g + .0722 * b)))
    lighting = clean_lighting(dict(LIGHTING, enabled=bool(lamps), darkness=darkness, lights=lamps))
    scene = clean_scene(dict(canvas=canvas, space='local', grid='square', columns=columns,
                             cell_size=SQUARE_FEET, unit='ft', opacity=0 if picture else .3))
    appearance = dict(scene=scene, objects=clean_objects(objects), lighting=lighting)
    reduced = False
    if picture is not None:
        drawn = picture['source'][0] / density * unit  # the picture's width on the sheet
        drawn_height = drawn * picture['height'] / picture['width']
        appearance['reference'] = clean_reference(dict(
            REFERENCE, name=name, data=picture['data'], width=picture['width'], height=picture['height'],
            source_format=picture['source_format'], x=drawn / 2 / width * 100,
            y=drawn_height / 2 / height * 100, width_percent=drawn / width * 100,
            opacity=1, export=True, locked=True))
        reduced = picture['reduced']
    report = dict(walls=sum(1 for row in objects if row['name'] == 'Imported wall'),
                  low_walls=sum(1 for row in objects if row['name'] == 'Imported low wall'), doors=doors, lights=len(lamps),
                  left_out=left_out, reduced=reduced, columns=columns, rows=round(rows, 6),
                  squares=[round(size[0], 6), round(size[1], 6)], pixels_per_grid=density)
    return name, appearance, report


def import_scene(encoded, name='', *, link=None, parent_id=''):
    """A new scene from a Universal VTT map: ``(scene, report)``."""
    name, appearance, report = prepare(encoded, name)
    from .scene_projects import create
    if not isinstance(parent_id, str):
        raise ValueError('Invalid parent scene')
    scene = create(name, appearance['scene']['canvas'], parent_id, link=link,
                   imported_appearance=appearance, imported_map='reference' in appearance)
    return scene, report

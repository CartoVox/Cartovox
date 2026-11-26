"""A city's underground as a dungeon level under its street scene (1.0.2).

The city builder lays out the level beneath a city (web/cartovox-city-underground.js):
its sewers, cisterns, catacombs and smugglers' tunnels, and where the two levels meet.
Saved as a scene, that level is a child scene of the street scene made from the same
area, on the same sheet, so a manhole on the street is over the same square of the
sewer below:

* The floor is drawn the way a cave scene's is (world/cave_scenes.py): every passage
  and chamber is laid on one mask in metres, the mask's outlines become the floor and
  its holes the piers between passages, and each outline is a wall a tabletop reads
  (``height`` above nothing). A junction of two sewers is one opening, not two walls
  crossing it.
* Pillars, stairs, trapdoors and manholes are the editor's own stamps.
* Each place the levels meet is a hotspot on both scenes, one leading down and one
  leading back up, as a building's interior has its way in and its way out
  (world/scene_interiors.py). A Foundry export of either scene carries them as map
  notes that say where they lead (world/vtt_export.py).

The page sends the layout in per cent of the street scene's canvas, so nothing here
knows the city; the sheet is the street scene's own (``fitted_scale`` of its side).
"""
from __future__ import annotations

import math
from typing import Any, Dict, List, Mapping
from uuid import uuid4

#: The mask the floor is traced on, pixels a side.
MASK_PX = 2048
#: Walls are this high (metres): a tabletop reads them as blocking sight.
WALL_M = 3.0
#: The most passages and chambers a level takes, and the most stamps.
MAX_SHAPES = 20000
MAX_MARKS = 1200
#: Outlines kept, largest first: each is a floor and a wall object (map_objects.MAX_OBJECTS).
MAX_OUTLINES = 1800
#: The most places the levels meet that become hotspots (scene_hotspots.MAX_PINS).
MAX_LINKS = 60
STAMPS = ('stairs', 'trapdoor', 'pillar')
FLOOR = '#8d8172'
ROCK = '#1d1a17'
WALL = '#4a3f33'
WATER = '#3e5a66'


def _number(value: Any, low: float, high: float, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not low <= value <= high:
        raise ValueError(f'{label} must be a number from {low:g} to {high:g}')
    return float(value)


def _text(value: Any, label: str) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > 80 or any(ord(c) < 32 for c in value):
        raise ValueError(f'{label} is 1–80 printable characters')
    return value.strip()


def _points(value: Any, minimum: int) -> List[List[float]]:
    if not isinstance(value, list) or not minimum <= len(value) <= 4096:
        raise ValueError('Each passage is a list of points')
    out = []
    for point in value:
        if not isinstance(point, list) or len(point) != 2:
            raise ValueError('Each point is two numbers')
        out.append([_number(point[0], -50, 150, 'A point'), _number(point[1], -50, 150, 'A point')])
    return out


def clean(body: Mapping[str, Any]) -> Dict[str, Any]:
    """The layout a page sent, checked: {name, sheet_m, lines, polygons, water, marks, links}."""
    if not isinstance(body, Mapping):
        raise ValueError('Send the underground as an object')
    lines, polygons, water = [], [], []
    for row in body.get('lines') or []:
        if not isinstance(row, Mapping):
            raise ValueError('Each passage is an object')
        lines.append({'points': _points(row.get('points'), 2), 'width_m': _number(row.get('width_m'), .3, 30, 'A passage width')})
    for key, into in (('polygons', polygons), ('water', water)):
        for row in body.get(key) or []:
            if not isinstance(row, Mapping):
                raise ValueError('Each chamber is an object')
            into.append({'points': _points(row.get('points'), 3)})
    if len(lines) + len(polygons) + len(water) > MAX_SHAPES:
        raise ValueError(f'An underground scene holds at most {MAX_SHAPES:,} passages and chambers')
    marks = []
    for row in body.get('marks') or []:
        if not isinstance(row, Mapping) or row.get('kind') not in STAMPS:
            raise ValueError('A mark is stairs, a trapdoor or a pillar')
        marks.append({'kind': row['kind'], 'x': _number(row.get('x'), 0, 100, 'A mark'), 'y': _number(row.get('y'), 0, 100, 'A mark'),
                      'size_m': _number(row.get('size_m'), .2, 40, 'A mark size'), 'name': _text(row.get('name'), 'A mark name')})
    if len(marks) > MAX_MARKS:
        raise ValueError(f'An underground scene holds at most {MAX_MARKS:,} stairs, trapdoors and pillars')
    links = []
    for row in (body.get('links') or [])[:MAX_LINKS]:
        if not isinstance(row, Mapping):
            raise ValueError('Each way down is an object')
        links.append({'x': _number(row.get('x'), 0, 100, 'A way down'), 'y': _number(row.get('y'), 0, 100, 'A way down'),
                      'label': _text(row.get('label'), 'A way down')})
    return {'name': _text(body.get('name'), 'The scene name'), 'sheet_m': _number(body.get('sheet_m'), 10, 200000, 'The sheet'),
            'lines': lines, 'polygons': polygons, 'water': water, 'marks': marks, 'links': links}


def layout(plan: Mapping[str, Any]) -> Dict[str, Any]:
    """The level's objects on a square canvas: floor, piers and walls traced from one mask."""
    import cv2
    import numpy as np
    n = MASK_PX
    per_cent = n / 100.0
    per_m = n / plan['sheet_m']
    mask = np.zeros((n, n), np.uint8)
    wet = np.zeros((n, n), np.uint8)
    to_px = lambda points: np.array([[p[0] * per_cent, p[1] * per_cent] for p in points]).round().astype(np.int32)
    for row in plan['lines']:
        width = max(2, int(round(row['width_m'] * per_m)))
        cv2.polylines(mask, [to_px(row['points'])], False, 255, width, lineType=cv2.LINE_8)
    for row in plan['polygons']:
        cv2.fillPoly(mask, [to_px(row['points'])], 255)
    for row in plan['water']:
        cv2.fillPoly(wet, [to_px(row['points'])], 255)
    wet &= mask
    contours, hierarchy = cv2.findContours(mask, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
    local = lambda x, y: [round(float(x) / (n / 2) - 1, 6), round(float(y) / (n / 2) - 1, 6)]
    shapes = []
    for index, contour in enumerate(contours):
        area = abs(float(cv2.contourArea(contour)))
        if area < 4:
            continue
        shapes.append((hierarchy[0, index, 3] >= 0, area, index, contour))
    # Outlines before their holes, the largest first, so a crowded level keeps its main ways.
    shapes.sort(key=lambda row: (row[0], -row[1], row[2]))
    objects: List[Dict[str, Any]] = []
    walls = 0
    for hole, _area, index, contour in shapes[:MAX_OUTLINES]:
        epsilon = .6
        polygon = cv2.approxPolyDP(contour, epsilon, True).reshape(-1, 2)
        while len(polygon) > 240:
            epsilon *= 1.4
            polygon = cv2.approxPolyDP(contour, epsilon, True).reshape(-1, 2)
        if len(polygon) < 3:
            continue
        points = [local(x, y) for x, y in polygon]
        colour = ROCK if hole else FLOOR
        objects.append({'id': uuid4().hex, 'kind': 'polygon', 'name': 'Rock pier' if hole else 'Underground floor', 'x': 50, 'y': 50, 'size': 100,
                        'points': points, 'fill': colour, 'stroke': colour, 'width': .25, 'height': 0})
        objects.append({'id': uuid4().hex, 'kind': 'path', 'name': 'Vault wall', 'x': 50, 'y': 50, 'size': 100,
                        'points': points + points[:1], 'fill': 'none', 'stroke': WALL, 'width': .8, 'height': WALL_M,
                        'join': 'miter', 'cap': 'square'})
        walls += 1
    # Standing water in the sewers' channels and the cisterns, over the floor.
    if wet.any():
        pools, _ = cv2.findContours(wet, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        for contour in sorted(pools, key=lambda c: -abs(float(cv2.contourArea(c))))[:400]:
            polygon = cv2.approxPolyDP(contour, .8, True).reshape(-1, 2)
            if len(polygon) < 3 or len(polygon) > 240:
                continue
            objects.append({'id': uuid4().hex, 'kind': 'polygon', 'name': 'Water', 'x': 50, 'y': 50, 'size': 100,
                            'points': [local(x, y) for x, y in polygon], 'fill': WATER, 'stroke': WATER, 'width': .25, 'height': 0,
                            'opacity': .85})
    for mark in plan['marks']:
        # A stamp's size is half its width in five-unit steps of the 1,000-unit canvas.
        size = max(.25, min(100.0, mark['size_m'] * 100.0 / plan['sheet_m']))
        colour = {'stairs': '#b9ad97', 'trapdoor': '#7a5634', 'pillar': '#9a9488'}[mark['kind']]
        objects.append({'id': uuid4().hex, 'kind': mark['kind'], 'name': mark['name'], 'x': round(mark['x'], 4), 'y': round(mark['y'], 4),
                        'size': round(size, 4), 'fill': colour, 'stroke': '#2e2822', 'width': 1})
    return {'objects': objects[:5000], 'walls': walls}


def create(parent_id: str, body: Mapping[str, Any]) -> Dict[str, Any]:
    """Make the underground scene under a city's street scene, with the ways down and up."""
    from . import map_documents as documents
    from . import scene_hierarchy as hierarchy
    from . import scene_hotspots as hotspots
    from . import scene_projects as scenes
    from .map_scene import fitted_scale
    plan = clean(body)
    folder = scenes.resolve(parent_id)
    parent = scenes.metadata(folder)
    built = layout(plan)
    scale, _sheet = fitted_scale(plan['sheet_m'])
    child = scenes.create(plan['name'], 'square', parent_id)
    child_folder = scenes.resolve(child['id'])
    try:
        current = documents.read_document(child_folder, 'composition')
        settings = dict(current['settings'])
        made = dict(settings.get('appearance') or {})
        made['scene'] = {**made.get('scene', {}), 'canvas': 'square', 'space': 'local', 'grid': 'square', **scale,
                         'background': ROCK}
        made['objects'] = built['objects']
        settings['appearance'] = made
        documents.save_document(child_folder, {'id': 'composition', 'revision': current['revision'],
                                               'name': current['name'], 'settings': settings})
        up = hierarchy.reference({**parent, 'id': parent_id})
        pins = [{'id': 'up-' + uuid4().hex[:12], 'document': 'composition', 'label': f"Up: {link['label']}"[:80],
                 'x': round(link['x'], 3), 'y': round(link['y'], 3), 'target': up, 'source_target': None}
                for link in plan['links']]
        hotspots.save(child['id'], {'revision': 0, 'pins': pins})
        # The street scene's ways down last: until they are saved nothing leads to the
        # new level, so a failure before leaves no empty level behind.
        down = hierarchy.reference(scenes.metadata(child_folder))
        saved = hotspots.read_folder(folder)
        room = max(0, hotspots.MAX_PINS - len(saved['pins']))
        downs = [{'id': 'down-' + uuid4().hex[:12], 'document': 'composition', 'label': f"Down: {link['label']}"[:80],
                  'x': round(link['x'], 3), 'y': round(link['y'], 3), 'target': down, 'source_target': None}
                 for link in plan['links'][:room]]
        hotspots.save(parent_id, {'revision': saved['revision'], 'pins': saved['pins'] + downs})
    except BaseException:
        import shutil
        shutil.rmtree(child_folder, ignore_errors=True)
        raise
    return {'scene': scenes.metadata(child_folder) | {'id': child['id']}, 'walls': built['walls'],
            'objects': len(built['objects']), 'links': len(plan['links'])}

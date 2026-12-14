"""Cellular rock floors and editable, bounded polygon rims for underground plans."""
import math

import cv2
import numpy as np

from ..map_objects import BATTLE_SYMBOLS


def trace(mask, *, limit, connected=False):
    """Outer rings first, then piers. Simplify within the editor's vertex cap."""
    contours, hierarchy = cv2.findContours(mask, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
    order = sorted((hierarchy[0, i, 3] >= 0, -abs(cv2.contourArea(c)), i)
                   for i, c in enumerate(contours) if abs(cv2.contourArea(c)) >= 4)
    floor = np.zeros_like(mask) if connected else None
    for hole, area, i in order[:limit]:
        if connected and hole and area > -40:
            continue
        epsilon = 1.35 if connected else .6
        polygon = cv2.approxPolyDP(contours[i], epsilon, True).reshape(-1, 2)
        while len(polygon) > 240:
            epsilon *= 1.3 if connected else 1.4
            polygon = cv2.approxPolyDP(contours[i], epsilon, True).reshape(-1, 2)
        if len(polygon) < 3:
            continue
        if connected:
            candidate = floor.copy()
            cv2.fillPoly(candidate, [polygon], 0 if hole else 255)
            if cv2.connectedComponents(candidate, connectivity=4)[0] != 2:
                if hole:
                    continue
                raise ValueError('Try another seed: the editable floor could not retain a connected outline')
            floor = candidate
        yield hole, polygon


def _rock(kind, seed, rooms):
    """Seed chambers, protect their connecting passages and relax the rock.

    A cell opens with five open neighbours, stays with four. Keeping the
    spine open at every step prevents a narrow lava tube pinching shut.
    """
    rng = np.random.default_rng(seed)
    spine = np.zeros((128, 128), np.uint8)
    if kind == 'karst':
        # Distribute chambers across the plate without piling the ruins up.
        centres = []
        for _ in range(rooms):
            candidates = rng.integers(15, 113, (12, 2)).tolist()
            centres.append(max(candidates, key=lambda p: min((math.dist(p, q) for q in centres), default=0)))
    else:
        t = np.linspace(0, 1, rooms)
        if kind == 'lava-tube':
            y = 64 + 30*np.sin(7*t+rng.uniform(0, math.tau)) + rng.uniform(-6, 6, rooms)
        else:
            y = 28 + 70*t + rng.uniform(-9, 9, rooms)
        centres = np.column_stack((13+102*t, y)).round().astype(int).tolist()
    edges = []
    passage = {'karst': 5, 'lava-tube': 5, 'fissure': 3}[kind]
    for i, point in enumerate(centres):
        if i:
            parent = min(range(i), key=lambda k: math.dist(centres[k], point)) if kind == 'karst' else i-1
            edges.append([parent, i])
            other = centres[parent]
        else:
            other = [0, point[1]]
        elbow = [(a+b)//2 + int(rng.integers(-3, 4)) for a, b in zip(point, other)]
        cv2.polylines(spine, [np.int32([other, elbow, point])], False, 1, passage)
        radius = {'karst': 8, 'lava-tube': 6, 'fissure': 4}[kind]
        cv2.circle(spine, point, radius + int(rng.integers(3)), 1, -1)

    band = cv2.dilate(spine, np.ones((11, 11), np.uint8))
    cells = spine | ((rng.random(spine.shape) < .51) & band)
    for _ in range(5):
        count = cv2.boxFilter(cells, -1, (3, 3), normalize=False) - cells
        cells = spine | (count >= 5) | ((count == 4) & (cells != 0))
    _, labels = cv2.connectedComponents(cells, connectivity=4)
    cells = (labels == labels[centres[0][1], 0]).astype(np.uint8)
    # Smooth the lattice at drawing resolution, then threshold to a solid rim.
    field = cv2.resize(cells*255, (512, 512), interpolation=cv2.INTER_CUBIC)
    mask = (cv2.GaussianBlur(field, (7, 7), 1.5) >= 128).astype(np.uint8)
    _, labels = cv2.connectedComponents(mask, connectivity=4)
    mask = (labels == labels[centres[0][1]*4, 0]).astype(np.uint8)
    return mask, [[4*x, 4*y] for x, y in centres], edges


FLOORS = {'karst': '#a99c84', 'lava-tube': '#6f666a', 'fissure': '#968e80'}


def cave(kind, seed, rooms, ruins, *, columns=40, rows=40, starter=False):
    """One layout for saved rock, linked caves and standalone scene starters."""
    mask, centres, edges = _rock(kind, seed, rooms)
    objects, svg = [], []
    normal = lambda x, y: [round(float(x)/256-1, 6), round(float(y)/256-1, 6)]
    down = rows/columns
    for index, (hole, polygon) in enumerate(trace(mask, limit=36, connected=True)):
        color = '#242329' if hole else FLOORS[kind] if starter else '#c5ae83'
        points = [normal(x, y) for x, y in polygon]
        for p in points:
            p[1] *= down
        identifier = 'roomfloor-cave_0' if starter and not hole else f'cave-floor-{index}'
        objects.append(dict(id=identifier, kind='polygon', name='Rock pillar' if hole else 'Connected cave floor',
                            x=50, y=50, size=100, points=points, fill=color, stroke=color, width=.25, height=0))
        svg.append('<polygon points="'+' '.join(f'{x},{y}' for x,y in polygon)+'" fill="'+color+'"/>')
        for j, a in enumerate(points):
            b = points[(j+1) % len(points)]
            if a[0] == b[0] == -1:
                continue
            prefix = 'roomwall' if starter else 'cave-wall'
            objects.append(dict(id=f'{prefix}-{index}-{j}', kind='path', name='Cave boundary',
                                x=50, y=50, size=100, points=[a, b], fill='none', stroke='#514636',
                                width=2 if starter else .7, height=10 if starter else 3))
    for i, (cx, cy) in enumerate(centres):
        if i < ruins:
            half = min(18, 13*down)
            box = [(cx-half,cy+half), (cx-half,cy-half), (cx+half,cy-half), (cx+half,cy+half)]
            local = [normal(*p) for p in box]
            for p in local:
                p[1] *= down
            if starter:
                objects.append(dict(id=f'roomfloor-vault{i}_0', name='Room floor', kind='polygon',
                                    x=50, y=50, size=100, points=local, fill='#c9c0ae', stroke='#796346', height=0))
                width = 2*half/512*100
                objects.append(dict(id=f'cave-door-{i}', name='Door', kind='door', door_state='closed',
                                    x=cx/5.12, y=(cy+half)/5.12-.445*width/down, size=width,
                                    fill='#8a6440', stroke='#514636', height=10))
            objects.append(dict(id=f'roomwall-ruin-{i}' if starter else f'cave-ruin-{i}', kind='path',
                                name=f'Ruined chamber {i+1}', x=50, y=50, size=100, points=local,
                                fill='none', stroke='#796346', width=1.2, height=10 if starter else 3))
            svg.append('<polyline points="'+' '.join(f'{x:.2f},{y:.2f}' for x,y in box)+'" fill="none" stroke="#796346" stroke-width="2"/>')
        elif starter:
            prop = ('rubble', 'boulder', 'web')[i % 3]
            style = BATTLE_SYMBOLS[prop]
            objects.append(dict(id=f'cave-prop-{i}', kind=prop, name=style['label'], x=cx/5.12, y=cy/5.12,
                                size=min(4, 100/columns), fill=style['look']['fill'], height=style['look']['height_ft']))
    # Normalised drawing points are limited to [-1,1]. On portrait
    # sheets the long local axis runs down the page.
    if down > 1:
        for item in objects:
            if 'points' in item:
                item.update(angle=90, aspect=down, points=[[y/down, -x] for x, y in item['points']])
    return dict(objects=objects, rooms=[dict(id=i+1, x_m_fraction=x/512, y_m_fraction=y/512)
                                       for i, (x, y) in enumerate(centres)],
                connections=edges, entrance=[0, centres[0][1]/512],
                svg='<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 512 512"><rect width="512" height="512" fill="#242329"/>'+''.join(svg)+'</svg>')

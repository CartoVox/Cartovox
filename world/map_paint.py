"""Non-destructive artwork compositing and object-local paint masks."""
from __future__ import annotations

import xml.etree.ElementTree as ET

import numpy as np
from PIL import Image, ImageChops

BLENDS = ('normal', 'multiply', 'screen', 'erase')
LAYER_BLENDS = ('normal', 'multiply', 'screen')
MAX_MASK_POINTS = 8192
MASK_KEYS = {'points', 'width', 'feather', 'opacity', 'mode'}
#: Feathered SVG masks are drawn as concentric bands of this many steps.
FEATHER_BANDS = 24


def clean_masks(value):
    from .cartography import _number
    if not isinstance(value, list) or len(value) > 32:
        raise ValueError('use at most 32 mask strokes per object')
    result = []
    for entry in value:
        if not isinstance(entry, dict) or set(entry) != MASK_KEYS:
            raise ValueError('invalid object mask stroke')
        item = dict(entry)
        if item['mode'] not in ('erase', 'restore'):
            raise ValueError('unknown mask brush mode')
        for key, lo, hi in (('width', .02, 2), ('feather', 0, 1), ('opacity', 0, 1)):
            if isinstance(item[key], bool):
                raise ValueError('mask values must be numbers')
            item[key] = _number(item[key], lo, hi, 'mask ' + key)
        points = item['points']
        if not isinstance(points, list) or not 1 <= len(points) <= 128:
            raise ValueError('mask strokes need 1–128 points')
        item['points'] = []
        for point in points:
            if not isinstance(point, list) or len(point) != 2 or any(isinstance(v, bool) for v in point):
                raise ValueError('invalid mask point')
            item['points'].append([_number(v, -4, 4, 'mask coordinate') for v in point])
        result.append(item)
    return result


def clean_layer_masks(value):
    """Validate canvas-space masks stored directly on a drawing layer."""
    from .cartography import _number
    if not isinstance(value, list) or len(value) > 32:
        raise ValueError('use at most 32 mask strokes per drawing layer')
    result = []
    for entry in value:
        if not isinstance(entry, dict) or set(entry) != MASK_KEYS:
            raise ValueError('invalid drawing layer mask stroke')
        item = dict(entry)
        if item['mode'] not in ('erase', 'restore'):
            raise ValueError('unknown mask brush mode')
        for key, lo, hi in (('width', .1, 100), ('feather', 0, 1), ('opacity', 0, 1)):
            if isinstance(item[key], bool):
                raise ValueError('layer mask values must be numbers')
            item[key] = _number(item[key], lo, hi, 'layer mask ' + key)
        points = item['points']
        if not isinstance(points, list) or not 1 <= len(points) <= 128:
            raise ValueError('layer mask strokes need 1–128 points')
        item['points'] = []
        for point in points:
            if not isinstance(point, list) or len(point) != 2 or any(isinstance(v, bool) for v in point):
                raise ValueError('invalid layer mask point')
            item['points'].append([_number(point[0], 0, 100, 'layer mask x'),
                                   _number(point[1], 0, 100, 'layer mask y')])
        result.append(item)
    return result


def mask_geometry(item, stroke, width, height):
    """A stroke's sheet-pixel polyline, brush width and feather distance."""
    from .map_objects import geometry
    probe = {**item, 'kind': 'path', 'points': stroke['points'], 'handles': []}
    probe.pop('rings', None)  # The temporary path is the brush, not the artwork.
    points = geometry(probe, width, height)[0][0]
    scale = width * item['size'] / 200
    return points, max(1, stroke['width'] * scale), stroke['feather'] * scale


def layer_mask_geometry(stroke, width, height):
    points = np.asarray([[point[0] * width / 100, point[1] * height / 100]
                         for point in stroke['points']], dtype=float)
    weight = max(1, stroke['width'] * width / 100)
    return points, weight, stroke['feather'] * weight / 2


def _brush_distance(points, xs, ys):
    """Distance from every pixel centre to the swept round brush."""
    distance = np.full((ys.shape[0], xs.shape[1]), np.inf, dtype=np.float32)
    pairs = zip(points, points[1:]) if len(points) > 1 else [(points[0], points[0])]
    for a, b in pairs:
        vx, vy = b - a
        length = vx * vx + vy * vy
        t = np.clip(((xs - a[0]) * vx + (ys - a[1]) * vy) / length, 0, 1) if length else 0
        squared = (xs - a[0] - t * vx) ** 2 + (ys - a[1] - t * vy) ** 2
        np.minimum(distance, squared, out=distance)
    np.sqrt(distance, out=distance)
    return distance


def _apply_masks(sprite, strokes, origin, geometry):
    if not strokes:
        return sprite
    mask = np.full((sprite.height, sprite.width), 255, dtype=np.uint8)
    # Distance to the swept round brush is evaluated in small row blocks.
    # Even a very broad feather cannot allocate a sheet-sized blur halo.
    xs = (np.arange(sprite.width, dtype=np.float32) + origin[0] + .5)[None, :]
    for stroke in strokes:
        points, weight, feather = geometry(stroke)
        radius = weight / 2
        feather = min(radius, feather)
        for row in range(0, sprite.height, 128):
            rows = min(128, sprite.height - row)
            ys = (np.arange(rows, dtype=np.float32) + row + origin[1] + .5)[:, None]
            distance = _brush_distance(points, xs, ys)
            if feather:
                strength = np.clip((radius - distance) / feather, 0, 1)
                strength = strength * strength * (3 - 2 * strength)
            else:
                strength = np.clip(radius + .5 - distance, 0, 1)
            strength *= stroke['opacity']
            old = mask[row:row + rows].astype(np.float32)
            value = old * (1 - strength) if stroke['mode'] == 'erase' else old + (255 - old) * strength
            mask[row:row + rows] = np.rint(value).astype(np.uint8)
    sprite.putalpha(ImageChops.multiply(sprite.getchannel('A'), Image.fromarray(mask)))
    return sprite


def apply_masks(sprite, item, origin, width, height):
    return _apply_masks(sprite, item['masks'], origin,
                        lambda stroke: mask_geometry(item, stroke, width, height))


def apply_layer_masks(sprite, layer, origin, width, height):
    return _apply_masks(sprite, layer['masks'], origin,
                        lambda stroke: layer_mask_geometry(stroke, width, height))


def composite(canvas, sprite, position, mode):
    if mode == 'normal':
        canvas.alpha_composite(sprite, position)
        return
    x, y = position
    left, top = max(0, x), max(0, y)
    right, bottom = min(canvas.width, x + sprite.width), min(canvas.height, y + sprite.height)
    if right <= left or bottom <= top:
        return
    source = np.asarray(sprite.crop((left - x, top - y, right - x, bottom - y)), dtype=np.float32) / 255
    base = np.asarray(canvas.crop((left, top, right, bottom)), dtype=np.float32) / 255
    sa, ba = source[..., 3:4], base[..., 3:4]
    if mode == 'erase':
        result = base.copy()
        result[..., 3:4] = ba * (1 - sa)
        result[..., :3] = np.where(result[..., 3:4] > 0, result[..., :3], 0)
    else:
        if mode == 'multiply':
            blend = base[..., :3] * source[..., :3]
        else:
            blend = 1 - (1 - base[..., :3]) * (1 - source[..., :3])
        alpha = sa + ba - sa * ba
        premul = source[..., :3] * sa * (1 - ba) + base[..., :3] * ba * (1 - sa) + blend * sa * ba
        rgb = np.divide(premul, alpha, out=np.zeros_like(premul), where=alpha > 0)
        result = np.concatenate((rgb, alpha), axis=2)
    canvas.paste(Image.fromarray(np.rint(np.clip(result, 0, 1) * 255).astype(np.uint8)), (left, top))


def _region(width, height):
    """A filter/mask region large enough for any transform of the sheet."""
    return {'x': str(-width * 4), 'y': str(-height * 4), 'width': str(width * 9), 'height': str(height * 9)}


def svg_filter(defs, identifier, width, height):
    return ET.SubElement(defs, 'filter', {'id': identifier, 'filterUnits': 'userSpaceOnUse',
                                          **_region(width, height), 'color-interpolation-filters': 'sRGB'})


def svg_mask(defs, identifier, width, height):
    mask = ET.SubElement(defs, 'mask', {'id': identifier, 'maskUnits': 'userSpaceOnUse',
                                        'maskContentUnits': 'userSpaceOnUse', **_region(width, height),
                                        'style': 'mask-type:luminance'})
    ET.SubElement(mask, 'rect', {**_region(width, height), 'fill': 'white'})
    return mask


def _svg_mask_strokes(mask, item, width, height):
    for stroke in item['masks']:
        points, weight, feather = mask_geometry(item, stroke, width, height)
        color = 'black' if stroke['mode'] == 'erase' else 'white'
        paint = ET.SubElement(mask, 'g', {'opacity': str(stroke['opacity'])})
        radius = weight / 2
        feather = min(radius, feather)
        bands = FEATHER_BANDS if feather else 1
        previous = 0
        for band in range(1, bands + 1):
            t = band / bands
            coverage = t * t * (3 - 2 * t)
            alpha = (coverage - previous) / max(1e-12, 1 - previous)
            previous = coverage
            r = max(.001, radius - feather * t)
            attrs = {'opacity': str(alpha)}
            if len(points) == 1:
                ET.SubElement(paint, 'circle', {**attrs, 'cx': str(points[0, 0]), 'cy': str(points[0, 1]),
                                                'r': str(r), 'fill': color})
            else:
                ET.SubElement(paint, 'polyline', {**attrs, 'points': ' '.join(f'{x},{y}' for x, y in points),
                                                  'stroke': color, 'fill': 'none', 'stroke-width': str(r * 2),
                                                  'stroke-linecap': 'round', 'stroke-linejoin': 'round'})


def svg_layer_mask(defs, identifier, layer, width, height):
    """Attach a portable canvas-space mask definition for one drawing layer."""
    target = svg_mask(defs, identifier, width, height)
    for stroke in layer['masks']:
        points, weight, feather = layer_mask_geometry(stroke, width, height)
        color = 'black' if stroke['mode'] == 'erase' else 'white'
        paint = ET.SubElement(target, 'g', {'opacity': str(stroke['opacity'])})
        radius = weight / 2
        feather = min(radius, feather)
        bands = FEATHER_BANDS if feather else 1
        previous = 0
        for band in range(1, bands + 1):
            t = band / bands
            coverage = t * t * (3 - 2 * t)
            alpha = (coverage - previous) / max(1e-12, 1 - previous)
            previous = coverage
            r = max(.001, radius - feather * t)
            attrs = {'opacity': str(alpha)}
            if len(points) == 1:
                ET.SubElement(paint, 'circle', {**attrs, 'cx': str(points[0, 0]), 'cy': str(points[0, 1]),
                                                'r': str(r), 'fill': color})
            else:
                ET.SubElement(paint, 'polyline', {**attrs,
                    'points': ' '.join(f'{x},{y}' for x, y in points), 'stroke': color, 'fill': 'none',
                    'stroke-width': str(r * 2), 'stroke-linecap': 'round', 'stroke-linejoin': 'round'})
    return target


def svg_content_parent(group, defs, item, width, height):
    """Compose blur -> mask -> shadow, then outer object opacity/blending."""
    if item['blend'] in ('screen', 'multiply'):
        group.set('style', 'mix-blend-mode:' + item['blend'])
    parent = group
    if item['shadow'] and item['blend'] != 'erase':
        effect = svg_filter(defs, 'shadow-' + item['id'], width, height)
        ET.SubElement(effect, 'feDropShadow', {
            'dx': str(width / 1000 * item['shadow_x']), 'dy': str(width / 1000 * item['shadow_y']),
            'stdDeviation': str(width / 1000 * item['shadow_blur']),
            'flood-color': item['shadow_color'], 'flood-opacity': str(item['shadow'])})
        parent = ET.SubElement(parent, 'g', {'filter': 'url(#shadow-' + item['id'] + ')'})
    if item['masks']:
        identifier = 'mask-' + item['id']
        _svg_mask_strokes(svg_mask(defs, identifier, width, height), item, width, height)
        parent = ET.SubElement(parent, 'g', {'mask': f'url(#{identifier})'})
    if item['blur']:
        identifier = 'soft-' + item['id']
        effect = svg_filter(defs, identifier, width, height)
        ET.SubElement(effect, 'feGaussianBlur', {'stdDeviation': str(width / 1000 * item['blur'])})
        parent = ET.SubElement(parent, 'g', {'filter': f'url(#{identifier})'})
    return parent


def svg_erase(parent, group, defs, item, width, height):
    """Turn an eraser object into a luminance mask over everything below it."""
    if item['blend'] != 'erase' or not item['visible']:
        return
    parent.remove(group)
    identifier = 'erase-' + item['id']
    mask = svg_mask(defs, identifier, width, height)
    effect = svg_filter(defs, 'black-' + item['id'], width, height)
    ET.SubElement(effect, 'feColorMatrix', {'type': 'matrix',
                                            'values': '0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 1 0'})
    ink = ET.SubElement(mask, 'g', {'filter': 'url(#black-' + item['id'] + ')'})
    ink.append(group)
    # Only earlier artwork is erased. Later objects remain independent.
    previous = list(parent)
    wrapper = ET.SubElement(parent, 'g', {'mask': f'url(#{identifier})'})
    for element in previous:
        parent.remove(element)
        wrapper.append(element)

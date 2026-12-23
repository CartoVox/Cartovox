"""Portable caption geometry and tile-stable lettering, independent of geography."""
from __future__ import annotations

from collections import OrderedDict
import math
import re
import unicodedata
import xml.etree.ElementTree as ET

import numpy as np
from PIL import Image, ImageColor, ImageDraw

from .glyph_fallback import face_for, needs_fallback, svg_fallback_css

DEFAULT = {'text': 'New caption', 'role': 'caption', 'source': '',
           'x': 50, 'y': 10, 'size': 1, 'angle': 0, 'curve': 0,
           'spacing': 0, 'font': 'layer', 'path': [], 'path_offset': 50,
           'path_shift': 0, 'upright': True}
FONTS = ('layer', 'serif', 'italic', 'display')
ROLES = ('caption', 'region', 'terrain', 'river', 'road')
ROLE_COLORS = {'region': '#3d3328', 'terrain': '#44513a',
               'river': '#355f78', 'road': '#5b4635'}
GLYPH_CACHE_BYTES = 16 * 1024 * 1024
HALO_ALPHA = 210
#: Scripts shaped as complete runs before a continuous mask follows the curve.
CONTEXTUAL_SCRIPTS = re.compile(
    r'[\u0590-\u08ff\u0900-\u0fff\u1780-\u17ff\u200d\ufb1d-\ufdff\ufe70-\ufeff\U0001e800-\U0001efff]')


def clean_captions(value):
    from .cartography import _number
    if not isinstance(value, list) or len(value) > 50:
        raise ValueError('use at most 50 page captions')
    result = []
    for raw in value:
        if not isinstance(raw, dict) or set(raw) - set(DEFAULT):
            raise ValueError('invalid page caption option')
        item = {**DEFAULT, **raw}
        text = item['text']
        if not isinstance(text, str) or not text.strip() or len(text) > 160 or any(ord(c) < 32 for c in text):
            raise ValueError('caption text must contain 1–160 printable characters')
        item['text'] = text.strip()
        if item['role'] not in ROLES:
            raise ValueError('unknown caption purpose')
        if (not isinstance(item['source'], str) or len(item['source']) > 100
                or (item['source'] and not re.fullmatch(r'[a-zA-Z0-9:_-]+', item['source']))):
            raise ValueError('invalid caption source')
        for key, low, high in (('x', 0, 100), ('y', 0, 100), ('size', .25, 4), ('angle', -180, 180),
                               ('curve', -180, 180), ('spacing', 0, 1), ('path_offset', 0, 100),
                               ('path_shift', -4, 4)):
            if isinstance(item[key], bool):
                raise ValueError(f'caption {key} must be a number')
            item[key] = _number(item[key], low, high, 'caption ' + key)
        from .author_fonts import is_author_font
        if item['font'] not in FONTS and not is_author_font(item['font']):
            raise ValueError('unknown caption typeface')
        if not isinstance(item['upright'], bool):
            raise ValueError('caption upright must be true or false')
        points = item['path']
        if not isinstance(points, list) or len(points) > 256 or len(points) == 1:
            raise ValueError('caption paths need 2–256 points, or an empty path')
        item['path'] = []
        for point in points:
            if not isinstance(point, list) or len(point) != 2 or any(isinstance(v, bool) for v in point):
                raise ValueError('caption path points must be coordinate pairs')
            point = [_number(v, -400, 400, 'caption path coordinate') for v in point]
            if not item['path'] or point != item['path'][-1]:
                item['path'].append(point)
        if points and len(item['path']) < 2:
            raise ValueError('caption path must have distinct points')
        if item['spacing'] and CONTEXTUAL_SCRIPTS.search(item['text']):
            raise ValueError('contextual captions require zero letter spacing to preserve joining')
        result.append(item)
    return result


def clusters(text):
    """Base characters with their combining marks attached."""
    result = []
    for char in text:
        if result and (unicodedata.combining(char) or unicodedata.category(char) in ('Mn', 'Mc', 'Me')):
            result[-1] += char
        else:
            result.append(char)
    return result


def route_point(points, distances, distance):
    index = min(len(points) - 2, max(0, int(np.searchsorted(distances, distance, side='right')) - 1))
    a, b = points[index:index + 2]
    length = distances[index + 1] - distances[index]
    fraction = (distance - distances[index]) / max(length, 1e-12)
    p = a + (b - a) * fraction
    return p, math.degrees(math.atan2(b[1] - a[1], b[0] - a[0]))


def is_straight(record):
    return not (record['angle'] or record['curve'] or record['path'] or record['spacing'])


def halo_weight(size, spec):
    return round(max(1, size / 12) * spec.get('halo_width', 1))


def layout(record, appearance, width, height, cache):
    """Every glyph cluster's sheet position and rotation for one caption."""
    from .render_studio import _font_for
    spec = appearance.get('layer_styles', {}).get('captions', {})
    size = max(9, round(width / 75 * record['size'] * spec.get('size', 1)))
    face = spec.get('font', 'display') if record['font'] == 'layer' else record['font']
    font = face_for(record['text'], _font_for(cache, size, face))
    contextual = None
    if CONTEXTUAL_SCRIPTS.search(record['text']):
        from .contextual_lettering import shape
        contextual = shape(record['text'], font, size)
    chars = clusters(record['text'])
    spacing = record['spacing'] * size
    prefix = ''
    centers = []
    for i, char in enumerate(chars):
        prefix += char
        centers.append(float(font.getlength(prefix)) - float(font.getlength(char)) / 2 + i * spacing)
    length = max(1, float(font.getlength(record['text'])) + max(0, len(chars) - 1) * spacing)
    if contextual is not None:
        length = contextual['length']
        chars, centers = [record['text']], [length / 2]
    center = np.array([width * record['x'] / 100, height * record['y'] / 100])
    angle = math.radians(record['angle'])
    rotate = np.array([[math.cos(angle), -math.sin(angle)], [math.sin(angle), math.cos(angle)]])
    points = None
    fit = 1
    distances = None
    start = 0
    if record['path']:
        points = np.asarray(record['path'], dtype=float) * width / 100 @ rotate.T + center
        if record['upright']:
            trial = np.concatenate(([0], np.cumsum(np.linalg.norm(np.diff(points, axis=0), axis=1))))
            _point, direction = route_point(points, trial, trial[-1] / 2)
            if direction < -90 or direction > 90:
                points = points[::-1]
        distances = np.concatenate(([0], np.cumsum(np.linalg.norm(np.diff(points, axis=0), axis=1))))
        fit = min(1, distances[-1] / length)
        start = max(0, distances[-1] - length * fit) * record['path_offset'] / 100
    glyphs = []
    bend = math.radians(record['curve'])
    for char, advance in zip(chars, centers):
        if points is not None:
            point, rotation = route_point(points, distances, start + advance * fit)
            if record['path_shift']:
                radians = math.radians(rotation)
                point = point + np.array([-math.sin(radians), math.cos(radians)]) * size * record['path_shift']
        else:
            distance = advance - length / 2
            if abs(bend) > 1e-8:
                radius = length / bend
                theta = distance / radius
                point = np.array([radius * math.sin(theta), radius * (1 - math.cos(theta))])
                rotation = math.degrees(theta) + record['angle']
            else:
                point = np.array([distance, 0])
                rotation = record['angle']
            point = point @ rotate.T + center
        glyphs.append({'text': char, 'x': float(point[0]), 'y': float(point[1]), 'angle': rotation})
    return {'record': record, 'font': font, 'face': face, 'size': size, 'length': length, 'fit': fit,
            'glyphs': glyphs, 'points': points, 'center': center, 'spec': spec,
            'contextual': contextual, 'rotate': rotate, 'bend': bend,
            'distances': distances, 'start': start}


def _sprite(item, glyph, phase, cache):
    """One rendered glyph cluster, cached by everything that changes its pixels."""
    from PIL import ImageColor
    spec = item['spec']
    size = item['size']
    fit = item['fit']
    stroke = halo_weight(size, spec) if phase == 'halo' else 0
    if phase == 'halo':
        color = ImageColor.getrgb(spec.get('halo_color', '#ffffff')) + (HALO_ALPHA,)
    else:
        color = ImageColor.getrgb(spec.get(
            'color', ROLE_COLORS.get(item['record']['role'], '#282621'))) + (255,)
    key = (glyph['text'], item['face'], getattr(item['font'], 'path', ''), size, stroke, color, round(glyph['angle'], 6), round(fit, 10))
    sprites = cache.setdefault('caption_glyphs', OrderedDict())
    if key in sprites:
        sprites.move_to_end(key)
        return sprites[key]
    font = item['font']
    left, top, right, bottom = font.getbbox(glyph['text'], anchor='mm', stroke_width=stroke)
    rx = max(1, math.ceil(max(abs(left), abs(right)) + 2))
    ry = max(1, math.ceil(max(abs(top), abs(bottom)) + 2))
    image = Image.new('RGBA', (rx * 2, ry * 2))
    ImageDraw.Draw(image).text((rx, ry), glyph['text'], font=font, anchor='mm', fill=color,
                               stroke_width=stroke, stroke_fill=color)
    if fit < 1:
        image = image.resize((max(1, round(image.width * fit)), max(1, round(image.height * fit))),
                             Image.Resampling.LANCZOS)
    if abs(glyph['angle']) > 1e-8:
        image = image.rotate(-glyph['angle'], resample=Image.Resampling.BICUBIC, expand=True)
    count = image.width * image.height * 4
    if count <= GLYPH_CACHE_BYTES:
        stored = cache.get('caption_glyph_bytes', 0)
        while sprites and stored + count > GLYPH_CACHE_BYTES:
            _, old = sprites.popitem(last=False)
            stored -= old.width * old.height * 4
        sprites[key] = image
        cache['caption_glyph_bytes'] = stored + count
    return image


def render(window, cache):
    from .cartography import color, halo_color
    width, height = (window.plan['resolution'][key] for key in ('width', 'height'))
    appearance = window.plan['appearance']
    if 'caption_layouts' not in cache:
        cache['caption_layouts'] = [layout(record, appearance, width, height, cache)
                                    for record in appearance['page_labels']]
    image = Image.new('RGBA', window.size)
    draw = ImageDraw.Draw(image)
    ox, oy = window.origin
    for item in cache['caption_layouts']:
        record = item['record']
        spec = item['spec']
        size = item['size']
        if item['contextual'] is not None:
            from .contextual_lettering import render as render_contextual
            for phase in ('halo', 'ink'):
                if phase == 'halo' and spec.get('halo_width', 1) == 0:
                    continue
                image.alpha_composite(render_contextual(item, window, phase, cache))
            continue
        if is_straight(record):
            role_ink = ImageColor.getrgb(
                ROLE_COLORS.get(record['role'], '#282621')) + (255,)
            draw.text((record['x'] / 100 * width - ox, record['y'] / 100 * height - oy), record['text'],
                      anchor='mm', font=item['font'], fill=color(window.plan, 'captions', role_ink),
                      stroke_width=halo_weight(size, spec), stroke_fill=halo_color(window.plan, 'captions'))
            continue
        for phase in ('halo', 'ink'):
            if phase == 'halo' and spec.get('halo_width', 1) == 0:
                continue
            for glyph in item['glyphs']:
                bounds = item['font'].getbbox(glyph['text'], anchor='mm', stroke_width=halo_weight(size, spec))
                radius = math.hypot(max(abs(bounds[0]), abs(bounds[2])),
                                    max(abs(bounds[1]), abs(bounds[3]))) * item['fit'] + 8
                if (glyph['x'] + radius < ox or glyph['y'] + radius < oy
                        or glyph['x'] - radius > ox + window.size[0] or glyph['y'] - radius > oy + window.size[1]):
                    continue
                sprite = _sprite(item, glyph, phase, cache)
                # Round on the sheet, never relative to a tile's origin.
                x = round(glyph['x']) - sprite.width // 2 - ox
                y = round(glyph['y']) - sprite.height // 2 - oy
                image.alpha_composite(sprite, (x, y))
    return np.asarray(image)


def svg_document(appearance, width, height):
    """Caption layer with editable text; positions match the raster layout.

    Author-imported fonts are embedded as subsetted ``@font-face`` data URIs
    when their licence permits embedding; built-in faces are named. The PNG
    remains the exact rendered appearance.
    """
    from . import author_fonts
    root = ET.Element('svg', {'xmlns': 'http://www.w3.org/2000/svg', 'width': str(width), 'height': str(height),
                              'viewBox': f'0 0 {width} {height}'})
    ET.SubElement(root, 'desc').text = ('Atlas captions. Imported fonts are embedded as subsets; built-in faces '
                                        'must be available in the receiving editor. PNG layers preserve the exact '
                                        'rendered appearance. Apply the global filter after combining layers.')
    spec = appearance.get('layer_styles', {}).get('captions', {})
    parent = ET.SubElement(root, 'g', {'opacity': str(spec.get('opacity', 1))})
    cache = {}
    used_author_fonts: dict[str, list[str]] = {}
    for index, record in enumerate(appearance['page_labels']):
        item = layout(record, appearance, width, height, cache)
        group = ET.SubElement(parent, 'g', {
            'id': f'caption-{index + 1}',
            'data-label-role': record['role'],
            'data-source': record['source'],
            'data-path-shift': str(record['path_shift']),
            'data-upright': str(record['upright']).lower(),
        })
        ET.SubElement(group, 'title').text = record['text']
        author_css = author_fonts.css_family_name(item['face']) if author_fonts.is_author_font(item['face']) else None
        if author_css:
            used_author_fonts.setdefault(item['face'], []).append(record['text'])
            font_name = f'"{author_css}"'
        else:
            font_name = ', '.join(item['contextual']['families']) if item['contextual'] else item['font'].getname()[0]
        fallback_text = needs_fallback(record['text'])
        if item['contextual'] and (record['curve'] or record['path']):
            if item['points'] is not None:
                positions = []
                for distance in np.linspace(0, item['length'] * item['fit'], 128):
                    point, rotation = route_point(item['points'], item['distances'], item['start'] + distance)
                    radians = math.radians(rotation)
                    positions.append(point + np.array([-math.sin(radians), math.cos(radians)]) * item['size'] * record['path_shift'])
            else:
                radius = item['length'] / item['bend']
                positions = [np.array([radius * math.sin(d / radius), radius * (1 - math.cos(d / radius))]) @ item['rotate'].T + item['center']
                             for d in np.linspace(-item['length']/2, item['length']/2, 128)]
            path_id = f'caption-path-{index + 1}'
            ET.SubElement(group, 'path', {'id': path_id, 'd': 'M' + ' L'.join(f'{p[0]:.6f},{p[1]:.6f}' for p in positions), 'fill': 'none', 'stroke': 'none'})
        weight = halo_weight(item['size'], spec) * item['fit']
        # Halo and ink are separate text elements to retain the PNG halo opacity.
        for phase in ('halo', 'ink'):
            if phase == 'halo' and not weight:
                continue
            attrs = {'font-family': font_name + (", 'CartoVox Fallback Serif', serif" if fallback_text else ', serif'),
                     'font-size': str(item['size'] * item['fit']),
                     'font-style': 'italic' if item['face'] == 'italic' else 'normal', 'text-anchor': 'middle',
                     'dominant-baseline': 'central',
                     'fill': spec.get('halo_color', '#ffffff') if phase == 'halo' else spec.get(
                         'color', ROLE_COLORS.get(record['role'], '#282621'))}
            if phase == 'halo':
                attrs.update({'stroke': spec.get('halo_color', '#ffffff'), 'stroke-width': str(weight * 2),
                              'stroke-linejoin': 'round', 'opacity': str(HALO_ALPHA / 255)})
            text = ET.SubElement(group, 'text', attrs)
            if item['contextual'] and (record['curve'] or record['path']):
                text.set('direction', 'rtl' if next((unicodedata.bidirectional(c) for c in record['text'] if unicodedata.bidirectional(c) in ('L','R','AL')), 'L') in ('R','AL') else 'ltr')
                text.set('unicode-bidi', 'plaintext')
                path_text = ET.SubElement(text, 'textPath', {'href': '#' + path_id, 'startOffset': '50%', 'textLength': str(item['length'] * item['fit']), 'lengthAdjust': 'spacingAndGlyphs'})
                path_text.text = record['text']
            elif item['contextual']:
                text.set('x', str(item['center'][0]))
                text.set('y', str(item['center'][1]))
                text.set('transform', f"rotate({record['angle']} {item['center'][0]} {item['center'][1]})")
                text.text = record['text']
            elif is_straight(record):
                text.set('x', str(item['center'][0]))
                text.set('y', str(item['center'][1]))
                text.text = record['text']
            else:
                for glyph in item['glyphs']:
                    span = ET.SubElement(text, 'tspan', {'x': f"{glyph['x']:.6f}", 'y': f"{glyph['y']:.6f}",
                                                         'rotate': f"{glyph['angle']:.6f}"})
                    span.text = glyph['text']
    css_parts = []
    if used_author_fonts:
        css_parts.append(author_fonts.svg_font_face_css({k: ''.join(v) for k, v in used_author_fonts.items()}))
    if any(needs_fallback(record['text']) for record in appearance['page_labels']):
        css_parts.append(svg_fallback_css(False))
    css = "".join(part for part in css_parts if part)
    if css:
        defs = ET.Element('defs')
        style_el = ET.SubElement(defs, 'style', {'type': 'text/css'})
        style_el.text = css
        root.insert(1, defs)
    return ET.tostring(root, encoding='unicode')


def extents(appearance, width, height):
    """How wide each level caption stands on the sheet, in sheet percent.

    The panel sits a caption left or right of a piece of artwork from this. A
    caption is centred on its x, so how far it reaches either side is its
    measured width, and only the renderer's own faces can say that: the
    browser's fonts are not the ones the sheet is lettered with. ``em`` is the
    caption's letter size, for the gap. The caption's own fields are echoed so
    the panel can tell a measurement of the caption it has now from one made
    before an edit. A caption on a path, turned or bent is None: it has no one
    width across.
    """
    cache = {}
    result = []
    for record in appearance['page_labels']:
        if record['path'] or record['angle'] or record['curve']:
            result.append(None)
            continue
        item = layout(record, appearance, width, height, cache)
        result.append({'text': record['text'], 'size': record['size'], 'font': record['font'],
                       'spacing': record['spacing'],
                       'width': round(item['length'] / width * 100, 4),
                       'em': round(item['size'] / width * 100, 4)})
    return result


def notes(appearance, width, height):
    """Plan warnings: captions that shrink to fit their copied path."""
    cache = {}
    messages = []
    for index, record in enumerate(appearance['page_labels']):
        if record['role'] in ('river', 'road') and not record['path']:
            messages.append(
                f"Caption {index + 1} is a {record['role']} label without a path. "
                "Attach a drawing or add it from a saved map feature.")
        if record['path_shift'] and not record['path']:
            messages.append(
                f"Caption {index + 1} has a path distance but no path; the distance is ignored.")
        if not record['path']:
            continue
        item = layout(record, appearance, width, height, cache)
        if item['fit'] < .95:
            messages.append(f"Caption {index + 1} shrinks to {item['fit'] * 100:.0f}% of its requested size to fit "
                            "the copied path. Lengthen the path or use shorter text for larger lettering.")
    return messages

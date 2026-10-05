"""Offline shaped text runs, kept intact while captions bend along a map path."""
from functools import lru_cache
from pathlib import Path
import math
import unicodedata

import numpy as np
from PIL import Image

from .paths import resource_path
FONT_DIR = Path(resource_path('web')) / 'vendor' / 'fonts'
FALLBACKS = tuple(FONT_DIR / ('NotoSans' + name + '-Variable.ttf')
                  for name in ('Arabic', 'Devanagari', 'Thai', 'Khmer')) + (FONT_DIR / 'NotoSansHebrew-Regular.ttf',)
MAX_MASK_PIXELS = 8 * 1024 * 1024


@lru_cache(maxsize=24)
def coverage(path):
    from fontTools.ttLib import TTFont
    with TTFont(path) as font:
        return frozenset(font.getBestCmap())


def visual_runs(text, preferred):
    """Resolve bidi ordering without reversing a run's logical shaping input."""
    from bidi import algorithm as bidi
    storage = bidi.get_empty_storage()
    storage['base_level'] = bidi.get_base_level(text)
    storage['base_dir'] = ('L', 'R')[storage['base_level']]
    bidi.get_embedding_levels(text, storage)
    for index, char in enumerate(storage['chars']):
        char['index'] = index
    bidi.explicit_embed_and_overrides(storage)
    bidi.resolve_weak_types(storage)
    try:
        bidi.resolve_neutral_types(storage, False)
        bidi.resolve_implicit_levels(storage, False)
    except AssertionError as exc:
        raise ValueError('Remove unsupported directional-isolate controls from the caption.') from exc
    bidi.reorder_resolved_levels(storage, False)
    bidi.apply_mirroring(storage, False)
    candidates = tuple(dict.fromkeys([str(preferred), *map(str, FALLBACKS)]))
    runs = []
    for char in storage['chars']:
        code = ord(char['ch'])
        # Combining marks stay with the preceding visual run when covered.
        prior = runs[-1]['path'] if runs else None
        paths = ([prior] if prior else []) + list(candidates)
        path = next((p for p in paths if code in coverage(p)
                     or unicodedata.category(char['ch']) == 'Cf'), None)
        if path is None:
            raise ValueError(f'No bundled lettering font covers U+{code:04X}; use a supported script or an author font.')
        if (runs and runs[-1]['level'] == char['level'] and runs[-1]['path'] == path
                and abs(runs[-1]['chars'][-1]['index'] - char['index']) == 1):
            runs[-1]['chars'].append(char)
        else:
            runs.append({'level': char['level'], 'path': path, 'chars': [char]})
    for run in runs:
        run['text'] = ''.join(c['ch'] for c in sorted(run.pop('chars'), key=lambda c: c['index']))
    return runs


def shape(text, font, size):
    import uharfbuzz as hb
    from matplotlib.ft2font import FT2Font
    glyphs, families, pen = [], [], 0.0
    for run in visual_runs(text, font.path):
        path = run['path']
        face = hb.Face(hb.Blob.from_file_path(path))
        shaped_font = hb.Font(face)
        shaped_font.scale = (face.upem, face.upem)
        buf = hb.Buffer()
        buf.add_str(run['text'])
        buf.guess_segment_properties()
        buf.direction = 'rtl' if run['level'] % 2 else 'ltr'
        hb.shape(shaped_font, buf)
        scale = size / face.upem
        for info, position in zip(buf.glyph_infos, buf.glyph_positions):
            if info.codepoint == 0:
                raise ValueError('The chosen lettering font cannot shape this caption.')
            glyphs.append({'id': info.codepoint, 'path': path,
                           'x': pen + position.x_offset * scale,
                           'y': -position.y_offset * scale,
                           'advance': position.x_advance * scale})
            pen += position.x_advance * scale
        families.append(FT2Font(path).family_name)
    return {'glyphs': glyphs, 'length': max(1, pen), 'size': size,
            'families': list(dict.fromkeys(families))}


def mask(run, halo):
    """Rasterize shaped glyph IDs at HarfBuzz positions, then bend the whole mask."""
    import cv2
    from matplotlib.ft2font import FT2Font, LoadFlags
    size, length = run['size'], run['length']
    # Bound work even for a very long caption on a 16K sheet.
    scale = min(1.0, math.sqrt(MAX_MASK_PIXELS / max(1, (length + size * 4) * size * 4)))
    pad = math.ceil((size * 1.5 + halo + 3) * scale)
    width, height = math.ceil(length * scale) + pad * 2, pad * 2
    image = np.zeros((height, width), dtype=np.uint8)
    fonts = {}
    for spec in run['glyphs']:
        if spec['path'] not in fonts:
            fonts[spec['path']] = FT2Font(spec['path'])
            fonts[spec['path']].set_size(size * scale, 72)
        font = fonts[spec['path']]
        glyph = font.load_glyph(spec['id'], flags=LoadFlags.NO_HINTING)
        x = round(pad + spec['x'] * scale + glyph.horiBearingX / 64)
        y = round(pad + spec['y'] * scale - glyph.horiBearingY / 64)
        font.draw_glyph_to_bitmap(image, x, y, glyph, antialiased=True)
    if halo:
        radius = max(1, round(halo * scale))
        image = cv2.dilate(image, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (radius * 2 + 1,) * 2))
    return image, scale, pad


def render(item, window, phase, cache):
    import cv2
    from collections import OrderedDict
    from PIL import ImageColor
    from .map_lettering import GLYPH_CACHE_BYTES, HALO_ALPHA, ROLE_COLORS, halo_weight
    run, spec, record = item['contextual'], item['spec'], item['record']
    halo = halo_weight(item['size'], spec) if phase == 'halo' else 0
    key = (record['text'], tuple((g['path'], g['id'], g['x'], g['y']) for g in run['glyphs']), item['size'], halo)
    masks = cache.setdefault('contextual_masks', OrderedDict())
    if key not in masks:
        value = mask(run, halo)
        count = value[0].nbytes
        stored = cache.get('contextual_mask_bytes', 0)
        while masks and stored + count > GLYPH_CACHE_BYTES:
            _, old = masks.popitem(last=False)
            stored -= old[0].nbytes
        if count <= GLYPH_CACHE_BYTES:
            masks[key] = value
            cache['contextual_mask_bytes'] = stored + count
    else:
        value = masks[key]
        masks.move_to_end(key)
    source, scale, pad = value
    ox, oy = window.origin
    # Coordinates stay in full-sheet space for identical independently rendered tiles.
    yy, xx = np.indices((window.size[1], window.size[0]), dtype=float)
    q = np.stack((xx + ox - item['center'][0], yy + oy - item['center'][1]), axis=-1) @ item['rotate']
    if item['points'] is not None:
        points, distances = item['points'], item['distances']
        # Path points are already in full-sheet space; choose the nearest segment.
        absolute = np.stack((xx + ox, yy + oy), axis=-1)
        best = np.full(xx.shape, np.inf)
        distance, normal = np.zeros_like(xx), np.zeros_like(xx)
        for i, (a, b) in enumerate(zip(points[:-1], points[1:])):
            delta = b - a
            segment = float(np.linalg.norm(delta))
            unit = delta / segment
            rel = absolute - a
            along = np.clip(rel @ unit, 0, segment)
            near = rel - along[..., None] * unit
            score = np.sum(near * near, axis=-1)
            choose = score < best
            best = np.minimum(best, score)
            advance = rel @ unit
            if i != 0:
                advance = np.maximum(advance, 0)
            if i != len(points) - 2:
                advance = np.minimum(advance, segment)
            distance[choose] = (distances[i] + advance - item['start'])[choose]
            normal[choose] = (rel @ np.array([-unit[1], unit[0]]))[choose]
        normal -= item['size'] * record['path_shift']
    elif abs(item['bend']) > 1e-8:
        radius = item['length'] / item['bend']
        theta = np.arctan2(q[..., 0] / radius, (radius - q[..., 1]) / radius)
        distance = radius * theta + item['length'] / 2
        normal = radius - math.copysign(1, radius) * np.hypot(q[..., 0], radius - q[..., 1])
    else:
        distance, normal = q[..., 0] + item['length'] / 2, q[..., 1]
    sx = (distance / item['fit'] * scale + pad).astype(np.float32)
    sy = (normal / item['fit'] * scale + pad).astype(np.float32)
    alpha = cv2.remap(source, sx, sy, cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT)
    # A finite path cannot smear its endpoint pixels along the whole sheet.
    if item['points'] is not None:
        alpha[best > (run['size'] * 2 * item['fit'] + halo + 4) ** 2] = 0
    color = ImageColor.getrgb(spec.get('halo_color', '#ffffff') if phase == 'halo'
                              else spec.get('color', ROLE_COLORS.get(record['role'], '#282621')))
    rgba = np.empty((*alpha.shape, 4), dtype=np.uint8)
    rgba[..., :3] = color
    rgba[..., 3] = (alpha.astype(np.uint16) * (HALO_ALPHA if phase == 'halo' else 255) // 255).astype(np.uint8)
    return Image.fromarray(rgba)

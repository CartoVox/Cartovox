"""Editable realm flags, drawn from one bounded spec into SVG and PNG."""
from __future__ import annotations

import io
import random
import re
from html import escape

import numpy as np
from PIL import Image

from . import arms_images
from . import heraldry as h

PATTERNS = ('plain', 'horizontal', 'vertical', 'cross', 'nordic', 'diagonal', 'chevron', 'quartered')
RATIOS = {'3:2': (300, 200), '2:1': (400, 200), '1:1': (200, 200), '5:3': (300, 180)}
POSITIONS = {'centre': .5, 'hoist': .25, 'fly': .75}


def clean_spec(value):
    if not isinstance(value, dict):
        raise ValueError('A flag needs a pattern and colours')
    pattern, ratio = value.get('pattern', 'horizontal'), value.get('ratio', '3:2')
    if not isinstance(pattern, str) or not isinstance(ratio, str) or pattern not in PATTERNS or ratio not in RATIOS:
        raise ValueError('Choose a flag pattern and aspect ratio')
    colours = value.get('colours')
    if not isinstance(colours, list) or len(colours) != 3 or not all(
            isinstance(c, str) and re.fullmatch(r'#[0-9a-fA-F]{6}', c) for c in colours):
        raise ValueError('Choose three six-digit hex colours')
    emblem, position = value.get('emblem', ''), value.get('position', 'centre')
    if not isinstance(emblem, str) or not isinstance(position, str) or emblem not in ('', *h.CHARGES) or position not in POSITIONS:
        raise ValueError('Choose an available emblem and its position')
    size = value.get('size', .55)
    if isinstance(size, bool) or not isinstance(size, (float, int)) or not .15 <= size <= .8:
        raise ValueError('Emblem size must be between 15% and 80%')
    colour = value.get('emblem_colour', '#ffffff')
    if not isinstance(colour, str) or not re.fullmatch(r'#[0-9a-fA-F]{6}', colour):
        raise ValueError('Choose a six-digit hex emblem colour')
    return dict(pattern=pattern, ratio=ratio, colours=[c.lower() for c in colours], emblem=emblem,
                position=position, size=float(size), emblem_colour=colour.lower())


def layers(spec):
    w, y = RATIOS[spec['ratio']]
    p = spec['pattern']
    # Path layers are shared by vector and raster exports.
    if p == 'horizontal':
        return [(f'M0,{y/3} H{w} V{2*y/3} H0 Z', 1), (f'M0,{2*y/3} H{w} V{y} H0 Z', 2)]
    if p == 'vertical':
        return [(f'M{w/3},0 H{2*w/3} V{y} H{w/3} Z', 1), (f'M{2*w/3},0 H{w} V{y} H{2*w/3} Z', 2)]
    if p in ('cross', 'nordic'):
        x = w * (.34 if p == 'nordic' else .5)
        def cross(t):
            return f'M{x-t},0 H{x+t} V{y/2-t} H{w} V{y/2+t} H{x+t} V{y} H{x-t} V{y/2+t} H0 V{y/2-t} H{x-t} Z'
        return [(cross(24), 1), (cross(12), 2)]
    if p == 'diagonal':
        return [(f'M0,0 H{w} V{y} Z', 1), (f'M0,0 L{w},{y} L{w},{y-25} L25,0 Z', 2)]
    if p == 'chevron':
        return [(f'M0,0 L{w*.52},{y/2} L0,{y} Z', 1), (f'M0,20 L{w*.40},{y/2} L0,{y-20} Z', 2)]
    if p == 'quartered':
        return [(f'M{w/2},0 H{w} V{y/2} H{w/2} Z M0,{y/2} H{w/2} V{y} H0 Z', 1)]
    return []


def svg(value, title='Flag'):
    spec = clean_spec(value)
    w, height = RATIOS[spec['ratio']]
    body = [f'<rect width="{w}" height="{height}" fill="{spec["colours"][0]}"/>']
    body += [f'<path d="{path}" fill="{spec["colours"][colour]}"/>' for path, colour in layers(spec)]
    if spec['emblem']:
        body.append(f'<path d="{h._charge_path(spec["emblem"])}" fill="{spec["emblem_colour"]}" '
                    f'transform="translate({w*POSITIONS[spec["position"]]} {height/2}) scale({height*spec["size"]/100})"/>')
    return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {height}" role="img"><title>{escape(title)}</title>{"".join(body)}</svg>'


def png(value, width=1200):
    from .heraldry_png import _Canvas
    spec = clean_spec(value)
    w, height = RATIOS[spec['ratio']]
    scale = width / w * 2
    canvas = _Canvas(round(w*scale), round(height*scale), scale)
    canvas.paint(np.ones((canvas.h, canvas.w), dtype=bool), spec['colours'][0])
    for path, colour in layers(spec):
        canvas.paint(canvas.mask(path), spec['colours'][colour])
    if spec['emblem']:
        canvas.paint(canvas.mask(h._charge_path(spec['emblem']),
                     (w*POSITIONS[spec['position']], height/2, height*spec['size']/100)), spec['emblem_colour'])
    image = Image.fromarray((canvas.rgb.clip(0, 1)*255).astype(np.uint8))
    image = image.resize((width, round(height*width/w)), Image.Resampling.LANCZOS)
    output = io.BytesIO()
    image.save(output, format='PNG')
    return output.getvalue()


def random_spec(seed):
    rng = random.Random(seed)
    return clean_spec(dict(pattern=rng.choice(PATTERNS), ratio='3:2', colours=rng.sample(list(h.TINCTURES.values()), 3),
                           emblem=rng.choice(h.CHARGES), emblem_colour=rng.choice(list(h.TINCTURES.values())), size=.55))


def options():
    return {'patterns': list(PATTERNS), 'ratios': list(RATIOS), 'emblems': list(h.CHARGES),
            'positions': list(POSITIONS), 'default': random_spec(0)}


def write(world_dir, lore):
    import os
    from .manifest import read_json, atomic_write_json
    rows = []
    with h._write_lock(world_dir):
        index = os.path.join(world_dir, 'flags', 'flags.json')
        previous = read_json(index, {}) or {}
        for i, realm in enumerate(lore.get('realms') or [], 1):
            # An imported picture stands in for the drawn flag, and a realm
            # may have one before it has a design of its own.
            image = None
            if realm.get('flag_image') is not None \
                    and arms_images.available(world_dir, 'flags', realm['flag_image']):
                try:
                    image = arms_images.clean_meta(realm['flag_image'], 'flags')
                except ValueError:
                    image = None
            if not realm.get('flag') and image is None:
                continue
            identifier = str(realm.get('id') or f'C{i}')
            if not re.fullmatch(r'[a-zA-Z0-9_-]{1,100}', identifier):
                raise ValueError('Invalid realm identity for a flag')
            spec = clean_spec(realm['flag']) if realm.get('flag') else random_spec(0)
            title = 'Flag of ' + str(realm.get('name') or identifier)
            vector = None
            drawn = None
            if image is not None:
                art = arms_images.artwork(world_dir, 'flags', image, title=title)
                if art is not None:
                    vector, drawn = art
            if vector is None:
                vector = svg(spec, title).encode()
            path = f'flags/{identifier}.svg'
            picture = f'flags/{identifier}.png'
            target = os.path.join(world_dir, path)
            os.makedirs(os.path.dirname(target), exist_ok=True)
            try:
                with open(target, 'rb') as handle:
                    old = handle.read()
            except OSError:
                old = None
            if old != vector or not os.path.isfile(os.path.join(world_dir, picture)):
                h._publish_drawing(os.path.join(world_dir, picture),
                                   drawn if drawn is not None else png(spec))
                h._publish_drawing(target, vector)
            row = dict(id=identifier, name=realm.get('name'), spec=spec, path=path, png=picture)
            if image is not None:
                row['image'] = image
            rows.append(row)
        kept = {row['id'] for row in rows}
        for row in previous.get('flags') or []:
            identifier = str(row.get('id') or '')
            if identifier in kept or not re.fullmatch(r'[a-zA-Z0-9_-]{1,100}', identifier):
                continue
            for extension in ('svg', 'png'):
                try:
                    os.remove(os.path.join(world_dir, 'flags', f'{identifier}.{extension}'))
                except FileNotFoundError:
                    pass
        if rows or previous:
            atomic_write_json(index, {'schema_version': 1, 'flags': rows})
    return rows

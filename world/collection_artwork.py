"""Cartographic collectible artwork, rendered from an existing card receipt.

Ornament is deterministic and cosmetic. The saved map and measured traits are
shown as supplied; rendering never mints a card or changes its edition.
"""
from __future__ import annotations

import hashlib
import io
import math
import random

from PIL import Image, ImageDraw, ImageFont, ImageOps

from . import paths
from .glyph_fallback import draw_text, font_length


PALETTES = {
    'standard': ('#c8af7c', '#172b31', '#eadcc0', 1),
    'common': ('#b7cdbd', '#152d2d', '#e3eee1', 1),
    'uncommon': ('#6dddb4', '#102d2c', '#d5f4e6', 2),
    'rare': ('#74caff', '#14273d', '#ddecff', 3),
    'legendary': ('#f7ca76', '#30291d', '#fff0ce', 4),
    'mythic': ('#d6a8ff', '#29213e', '#f1e5ff', 5),
}


def measure(value):
    """A trait as the app writes numbers (web/formatting.js number()): whole
    values without a trailing .0, thousands grouped with a no-break space,
    which the bundled Archivo draws."""
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return f"{value:,}".replace(',', '\u00a0')


def render_card(card, thumbnail):
    """Return a portable 800 × 1080 PNG without altering any saved state."""
    accent_hex, ground_hex, paper_hex, rank = PALETTES[card['edition']]

    def rgb(value):
        return tuple(bytes.fromhex(value.lstrip('#')))

    accent, ground, paper = map(rgb, (accent_hex, ground_hex, paper_hex))

    def mix(a, b, share):
        return tuple(round(x + (y - x) * share) for x, y in zip(a, b))

    dark = (7, 15, 22)
    image = ImageOps.colorize(Image.linear_gradient('L').resize((800, 1080)), ground, dark)
    draw = ImageDraw.Draw(image)
    ink = mix(ground, accent, .16)
    rng = random.Random(int(hashlib.sha256(card['id'].encode()).hexdigest(), 16))

    # Survey contours and a quiet star chart sit behind the content, never on
    # the map. Their phase follows the receipt identity rather than its seed.
    phase = rng.random() * math.tau
    for baseline in range(40, 1100, 46):
        points = [(x, baseline + 20 * math.sin(x / 103 + phase)
                   + 11 * math.sin(x / 47 + baseline / 130)) for x in range(28, 775, 5)]
        draw.line(points, fill=ink, width=1)
    for _ in range(55 + rank * 8):
        x, y = rng.randrange(40, 760), rng.randrange(40, 1040)
        draw.ellipse((x, y, x + 1, y + 1), fill=mix(ground, accent, rng.uniform(.2, .45)))
    if rank >= 3:
        # Celestial engravings distinguish the upper editions in silhouette,
        # as well as palette. They remain behind the title and map window.
        halo = mix(ground, accent, .24)
        for radius in (108, 123):
            draw.arc((400-radius, 152-radius, 400+radius, 152+radius),
                     195, 345, fill=halo, width=1)
        points = 12 if rank == 4 else 8 if rank == 3 else 5
        ring = [(400 + 134*math.cos(i*math.tau/points-math.pi/2),
                 152 + 134*math.sin(i*math.tau/points-math.pi/2)) for i in range(points)]
        if rank == 5:
            draw.line([ring[i % 5] for i in range(0, 11, 2)], fill=halo, width=1)
        else:
            for x, y in ring:
                draw.line((400+(x-400)*.92, 152+(y-152)*.92, x, y), fill=halo, width=2)

    # Layered light and shadow make a metal rim without a bitmap texture or
    # platform-specific asset. Higher editions add a second engraved circuit.
    for inset, color, width in [
        (10, mix(dark, accent, .4), 8), (13, accent, 3),
        (19, mix(accent, paper, .5), 1), (23, dark, 5),
        (28, mix(dark, accent, .7), 2), (34, mix(dark, accent, .3), 1),
    ]:
        draw.rounded_rectangle((inset, inset, 799-inset, 1079-inset),
                               radius=32-inset//3, outline=color, width=width)
    if rank >= 3:
        for y in range(90, 1000, 20):
            for x in (24, 775):
                tint = mix(accent, paper, .5 + .3 * math.sin(y / 85 + phase))
                draw.line((x, y, x, y + 9), fill=tint, width=2)

    def compass(cx, cy, radius, elaborate=False):
        draw.ellipse((cx-radius, cy-radius, cx+radius, cy+radius), fill=dark,
                     outline=mix(dark, accent, .65), width=2)
        r = radius - 5
        draw.ellipse((cx-r, cy-r, cx+r, cy+r), outline=accent, width=1)
        for i in range(8):
            angle = i * math.pi / 4 - math.pi / 2
            length = r if i % 2 == 0 else r * .58
            tip = (cx + length * math.cos(angle), cy + length * math.sin(angle))
            left = (cx + 3 * math.cos(angle-1.3), cy + 3 * math.sin(angle-1.3))
            right = (cx + 3 * math.cos(angle+1.3), cy + 3 * math.sin(angle+1.3))
            draw.polygon([(cx, cy), left, tip], fill=accent)
            draw.polygon([(cx, cy), tip, right], fill=mix(dark, accent, .45))
        if elaborate:
            draw.ellipse((cx-3, cy-3, cx+3, cy+3), fill=paper)

    for x, y in [(42, 42), (757, 42), (42, 1037), (757, 1037)]:
        compass(x, y, 23, rank >= 3)
        # Small stepped flourishes link the compass mounts to the rim.
        direction = 1 if x < 400 else -1
        down = 1 if y < 500 else -1
        draw.line([(x+direction*27, y), (x+direction*63, y),
                   (x+direction*83, y+down*12)], fill=accent, width=2)
        draw.line([(x, y+down*27), (x, y+down*63),
                   (x+direction*12, y+down*83)], fill=accent, width=2)

    fonts = {}

    def font(size, face='Archivo'):
        key = (face, size)
        if key not in fonts:
            try:
                fonts[key] = ImageFont.truetype(
                    str(paths.resource_root()/f'web/vendor/fonts/{face}-Variable.ttf'), size)
            except OSError:
                fonts[key] = ImageFont.load_default(size=size)
        return fonts[key]

    def fitted(value, size, width, face='Archivo'):
        value = str(value)
        if font_length(value, font(size, face)) <= width:
            return value
        while value and font_length(value + '…', font(size, face)) > width:
            value = value[:-1]
        return value.rstrip() + '…'

    def text(x, y, value, size, color=paper, width=670, center=False, face='Archivo'):
        value = fitted(value, size, width, face)
        if center:
            x -= font_length(value, font(size, face)) / 2
        draw_text(draw, (x, y), value, font(size, face), color)

    text(400, 47, 'C A R T O V O X', 24, accent, center=True)
    draw.line((205, 64, 270, 64), fill=accent, width=1)
    draw.line((530, 64, 595, 64), fill=accent, width=1)

    name = str(card.get('name', 'World'))
    title_font = font(54, 'Newsreader')
    if font_length(name, title_font) <= 660:
        text(400, 111, name, 54, width=660, center=True, face='Newsreader')
    else:
        # Prefer a word boundary, but bound unbroken names too. The complete
        # name remains available in More info and the viewer heading.
        split = 1
        while split < len(name) and font_length(name[:split+1], title_font) <= 660:
            split += 1
        space = name.rfind(' ', 0, split+1)
        if space > split // 2:
            split = space
        text(400, 83, name[:split].strip(), 54, width=660, center=True, face='Newsreader')
        text(400, 140, name[split:].strip(), 54, width=660, center=True, face='Newsreader')

    edition = card['edition'].upper() + ' EDITION'
    draw.rounded_rectangle((218, 216, 582, 257), radius=20,
                           fill=mix(dark, ground, .6), outline=mix(dark, accent, .6))
    text(400, 222, edition, 25, accent, width=340, center=True)
    for i in range(rank):
        x = 400 + (i-(rank-1)/2)*15
        draw.polygon([(x, 268), (x+3, 272), (x, 276), (x-3, 272)], fill=accent)

    # Contain, rather than crop, the actual saved map: imported maps may have
    # a different aspect ratio from a generated equirectangular world.
    draw.rounded_rectangle((42, 284, 758, 648), radius=14, fill=dark,
                           outline=accent, width=2)
    if thumbnail.is_file():
        with Image.open(thumbnail) as source:
            art = ImageOps.contain(source.convert('RGB'), (704, 352), Image.Resampling.LANCZOS)
        image.paste(art, (48+(704-art.width)//2, 290+(352-art.height)//2))
    for x in range(76, 745, 28):
        draw.line((x, 280, x, 284), fill=accent)
        draw.line((x, 648, x, 652), fill=accent)
    draw.line((65, 675, 355, 675), fill=mix(dark, accent, .5))
    draw.line((445, 675, 735, 675), fill=mix(dark, accent, .5))
    if card['edition'] in ('standard', 'common'):
        compass(400, 675, 23, True)
    else:
        cx, cy = 400, 675
        draw.ellipse((cx-23, cy-23, cx+23, cy+23), fill=dark, outline=accent, width=2)
        if rank == 2:
            draw.line((cx-8, cy+13, cx+9, cy-13), fill=accent, width=2)
            draw.polygon([(cx-1, cy+3), (cx-13, cy-1), (cx-10, cy-11), (cx, cy-3)], fill=accent)
            draw.polygon([(cx+1, cy), (cx+14, cy-2), (cx+15, cy-12), (cx+7, cy-8)], fill=mix(accent, paper, .5))
        elif rank == 3:
            draw.ellipse((cx-11, cy-11, cx+11, cy+11), outline=accent, width=2)
            orbit = [(cx+18*math.cos(t)*.85-6*math.sin(t)*.53,
                      cy+18*math.cos(t)*.53+6*math.sin(t)*.85)
                     for t in [i*math.tau/64 for i in range(65)]]
            draw.line(orbit, fill=paper, width=1)
            draw.ellipse((cx+13, cy+7, cx+17, cy+11), fill=paper)
        elif rank == 4:
            draw.ellipse((cx-7, cy-7, cx+7, cy+7), fill=paper, outline=accent)
            for i in range(12):
                a=i*math.tau/12
                draw.line((cx+11*math.cos(a), cy+11*math.sin(a),
                           cx+18*math.cos(a), cy+18*math.sin(a)), fill=accent, width=2)
        else:
            draw.polygon([(cx, cy-17), (cx+13, cy), (cx, cy+17), (cx-13, cy)],
                         fill=mix(dark, accent, .35), outline=accent)
            draw.line([(cx, cy-17), (cx-5, cy), (cx, cy+17), (cx+6, cy), (cx, cy-17)], fill=paper)
            draw.line((cx-13, cy, cx+13, cy), fill=accent)
    # An adopted world may have no recorded seed: a dash, never "None".
    seed = card.get('seed')
    text(400, 708, 'SEED  ' + ('—' if seed is None else str(seed)), 29, accent, center=True)

    traits = card.get('traits', [])[:4]
    for i, trait in enumerate(traits):
        x, y = 70 + (i % 2) * 350, 768 + (i // 2) * 112
        text(x, y, str(trait['label']).upper(), 23, mix(accent, paper, .35), width=300)
        text(x, y+27, measure(trait['value']) + trait['unit'], 49, width=300)
    draw.line((400, 774, 400, 964), fill=mix(dark, accent, .25))
    draw.line((70, 866, 730, 866), fill=mix(dark, accent, .25))
    # A card's origin is worth a footer only when it is news: every card in
    # the collection is saved, so a bare "Saved" said nothing.
    origin = str(card.get('origin') or 'saved')
    if origin != 'saved':
        draw.line((225, 992, 575, 992), fill=mix(dark, accent, .45))
        text(400, 1005, origin.title(), 26, accent, center=True)

    output = io.BytesIO()
    image.save(output, 'PNG')
    return output.getvalue()

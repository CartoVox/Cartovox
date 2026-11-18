"""Portable geographic review snapshots, independent of identity bindings."""
import base64
from collections import Counter
import io
import numpy as np
from PIL import Image
from .rebuild_identity import subject_key

MAX_ROUTE_POINTS = 512
MAX_TOTAL_POINTS = 100000


def backdrop(land, outline=None):
    image = Image.fromarray(np.asarray(land, dtype=np.uint8)*255)
    image.thumbnail((960, 480), Image.Resampling.NEAREST)
    pixels = np.empty((image.height, image.width, 3), dtype=np.uint8)
    pixels[:] = (27, 43, 59); pixels[np.asarray(image) > 0] = (91, 110, 105)
    if outline is not None:
        from .flat_world import VOID_RGB
        mask = Image.fromarray(outline).resize(image.size, Image.Resampling.NEAREST)
        pixels[~np.asarray(mask, dtype=bool)] = VOID_RGB
    image = Image.fromarray(pixels)
    stream = io.BytesIO(); image.save(stream, format='PNG')
    return 'data:image/png;base64,' + base64.b64encode(stream.getvalue()).decode()


def routes(directory):
    from .rebuild_continuity import _routes
    values, invalid = _routes(directory)
    counts = Counter(subject_key('route', row) for row in values or [])
    result = {}; omitted = 0; budget = MAX_TOTAL_POINTS
    for row in values or []:
        key = subject_key('route', row); lines = row['geometry']
        if counts[key] != 1 or not lines:
            omitted += 1; continue
        # Retain both endpoints of every component. Never connect separate lines.
        if len(lines)*2 > MAX_ROUTE_POINTS or budget < min(sum(map(len, lines)), MAX_ROUTE_POINTS):
            omitted += 1; continue
        total = sum(map(len, lines)); remaining = MAX_ROUTE_POINTS; sampled = []
        for index, line in enumerate(lines):
            count = min(len(line), max(2, remaining - 2*(len(lines)-index-1)))
            indices = np.linspace(0, len(line)-1, count, dtype=int)
            sampled.append([list(line[int(i)]) for i in indices]); remaining -= count
        used = sum(map(len, sampled)); budget -= used
        result[key] = dict(lines=sampled, simplified=used < total, source_points=total)
    return dict(records=result, omitted=omitted, invalid=invalid, available=values is not None)


def capture(before, after, before_land, after_land, outline=None):
    from .planar_grid import sheet_of
    sheet = sheet_of(before)
    frame = {"projection": "flat", "wraps": sheet.wraps} if sheet else {"projection": "equirectangular"}
    return dict(version=1, **frame,
                before=dict(land_png=backdrop(before_land, outline), routes=routes(before)),
                after=dict(land_png=backdrop(after_land, outline), routes=routes(after)),
                notice='Saved comparison geography; north at top. Land previews are downsampled and can omit small islands. Route previews may be simplified. These maps show location evidence, not proof of identity.')

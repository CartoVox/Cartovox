"""Reviewed plate geometry, independent of simulated Euler rotations.

Boundary lines are dark closed networks on plain white; plate colours are
opaque, exact colour regions. Both use a cylindrical sheet with longitude
wrapping. Painted lines are rough strokes of one colour over any picture --
often a render of the author's own map -- read with a colour tolerance,
thick strokes thinned to their middles and small gaps bridged; that picture
may cover only part of the sheet, placed where the author's land is. No
format supplies speed, direction or boundary type.
"""
from __future__ import annotations

import base64
import hashlib
import io
import json
import os
from pathlib import Path

import numpy as np
from PIL import Image
from .windows_safe import replacing

SCHEMA_VERSION = 1
FORMATS = ('boundary-lines', 'plate-colors', 'painted-lines')
MAX_PLATES = 16
MAX_PIXELS = 4_194_304
MIN_REGION_SHARE = .01
MOTION_NOTE = 'Plate geometry is supplied; speed, direction and boundary type are simulated, not read from the image.'


def neighbours(array):
    return (np.vstack((array[:1], array[:-1])), np.roll(array, -1, axis=1),
            np.vstack((array[1:], array[-1:])), np.roll(array, 1, axis=1))


def components(mask, *, wrap=True):
    """Four-connected interiors, joined across longitude, with stable scan ids.

    Without ``wrap`` the left and right edges are the edges of a picture
    that covers only part of the sheet, and are not joined."""
    import cv2
    count, labels = cv2.connectedComponents(np.asarray(mask, np.uint8), connectivity=4)
    parent = list(range(count))

    def root(value):
        while parent[value] != value:
            parent[value] = parent[parent[value]]
            value = parent[value]
        return value

    for first, last in zip(labels[:, 0], labels[:, -1]) if wrap else ():
        if first and last:
            a, b = root(int(first)), root(int(last))
            parent[max(a, b)] = min(a, b)
    roots = np.array([root(i) for i in range(count)])
    ids = sorted(set(roots[1:].tolist()))
    lookup = np.zeros(count, np.int16)
    for new, old in enumerate(ids, 1):
        lookup[roots == old] = new
    return lookup[labels], len(ids)


def skeleton(mask):
    """Bounded Zhang–Suen thinning, solely to reject open annotations/lines."""
    work = np.asarray(mask, bool).copy()
    for _ in range(64):
        changed = False
        for second in (False, True):
            # A line that reaches a polar edge carries on past it, so thinning
            # does not wear its end back from the edge into an open end.
            padded = np.pad(work, ((1, 1), (0, 0)), mode='edge')
            p2, p6 = padded[:-2], padded[2:]
            p4, p8 = np.roll(work, -1, 1), np.roll(work, 1, 1)
            ring = [p2, np.roll(p2, -1, 1), p4, np.roll(p6, -1, 1),
                    p6, np.roll(p6, 1, 1), p8, np.roll(p2, 1, 1)]
            degree = sum(point.astype(np.uint8) for point in ring)
            transitions = sum((~ring[i] & ring[(i + 1) % 8]).astype(np.uint8) for i in range(8))
            block = (p2 & p4 & p8) | (p2 & p6 & p8) if second else (p2 & p4 & p6) | (p4 & p6 & p8)
            remove = work & (degree >= 2) & (degree <= 6) & (transitions == 1) & ~block
            if remove.any():
                work[remove] = False
                changed = True
        if not changed:
            return work
    raise ValueError('Tectonic boundary lines are too thick; use thin closed lines on white.')


def fill_lines(labels):
    """Grow the lowest adjacent id into line pixels, one cell per step."""
    result = labels.copy()
    for _ in range(64):
        if (result > 0).all():
            return result - 1
        candidate = np.minimum.reduce([np.where(n > 0, n, MAX_PLATES + 1) for n in neighbours(result)])
        add = (result == 0) & (candidate <= MAX_PLATES)
        if not add.any():
            break
        result[add] = candidate[add]
    raise ValueError('Tectonic boundary lines are too thick or contain an unreadable filled area.')


def validate_regions(ids, *, partial=False):
    ids = np.asarray(ids)
    if partial and (ids < -1).any():
        raise ValueError('Invalid tectonic coverage ids')
    values, counts = np.unique(ids[ids >= 0] if partial else ids, return_counts=True)
    if not 2 <= len(values) <= MAX_PLATES:
        raise ValueError('A tectonic guide needs 2–16 closed plate regions, not open lines or a single background.')
    if not np.array_equal(values, np.arange(len(values))):
        raise ValueError('Invalid tectonic plate ids')
    if counts.min() / counts.sum() < MIN_REGION_SHARE:
        raise ValueError('Every plate must cover at least 1% of the sheet; remove labels, specks and tiny regions.')
    for identity in values:
        _, count = components(ids == identity)
        if count != 1:
            raise ValueError('Each plate must be one connected region, including across the left/right seam.')
    return len(values)


def read(data, filename, main_source, operations=(), *, format='boundary-lines', max_source_bytes=None,
         options=None):
    if format not in FORMATS:
        raise ValueError('Choose Boundary lines, Plate colours or Painted lines for the tectonic guide.')
    if max_source_bytes is not None and len(data) > max_source_bytes:
        raise ValueError('The tectonic guide exceeds the source-file limit.')
    if format == 'painted-lines':
        from .tectonic_painted import read as read_painted
        return read_painted(data, filename, main_source, operations, options or {})
    try:
        with Image.open(io.BytesIO(data)) as image:
            if image.format != 'PNG' or image.width * image.height > MAX_PIXELS or min(image.size) < 8:
                raise ValueError('Use an opaque PNG tectonic guide, at least 8 pixels each way and at most 4 megapixels.')
            rgba = np.asarray(image.convert('RGBA'))
    except (OSError, Image.DecompressionBombError) as error:
        raise ValueError('The tectonic guide could not be read as a PNG.') from error
    if not (rgba[..., 3] == 255).all():
        raise ValueError('The tectonic guide must be opaque; every sheet cell needs a plate region.')
    rgb = rgba[..., :3]
    if format == 'boundary-lines':
        if np.ptp(rgb, axis=2).max() > 4:
            raise ValueError('Boundary lines must be black or grey on plain white, without coloured annotations.')
        lines = rgb.mean(axis=2) <= 128
        if not .0001 < lines.mean() < .15 or np.percentile(rgb.mean(axis=2)[~lines], 1) < 240:
            raise ValueError('Use thin dark boundary lines on a plain white background.')
        thin = skeleton(lines)
        ring = np.pad(thin, ((1, 1), (0, 0)))
        degree = np.zeros(thin.shape, np.uint8)
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                if dy or dx:
                    degree += np.roll(ring[1 + dy:1 + dy + thin.shape[0]], dx, 1)
        endpoints = thin & (degree <= 1)
        endpoints[[0, -1]] = False  # Lines can meet the sheet's polar edges.
        if endpoints.any():
            raise ValueError('The boundary network has open ends or annotations; close the plate regions first.')
        labels, count = components(~lines)
        if not 2 <= count <= MAX_PLATES:
            raise ValueError('A boundary guide needs 2–16 closed interiors; open lines do not define plates.')
        ids = fill_lines(labels)
    else:
        colours, inverse = np.unique(rgb.reshape(-1, 3), axis=0, return_inverse=True)
        if not 2 <= len(colours) <= MAX_PLATES:
            raise ValueError('Use 2–16 exact solid plate colours, without outlines, labels, gradients or antialiasing.')
        ids = inverse.reshape(rgb.shape[:2]).astype(np.int16)
    count = validate_regions(ids)
    original_shape = list(ids.shape)
    main_shape = np.shape(main_source['field'])
    ids = resize(ids, main_shape[1], main_shape[0], whole_plates=True)
    from .import_guides import GEOMETRIC_OPERATIONS
    from .import_workshop import apply_operations
    moved = [step for step in operations if (step or {}).get('op') in GEOMETRIC_OPERATIONS]
    ids = apply_operations({'field': ids}, moved)['field'].astype(np.int16)
    if len(np.unique(ids)) != count:
        raise ValueError('A plate disappeared during fitting or cropping; review a guide covering the same area.')
    validate_regions(ids)
    return {'plate_id': ids, 'report': {
        'kind': 'tectonic', 'label': 'Tectonic plate map', 'filename': str(filename),
        'format': format, 'read_as': format, 'plate_count': count, 'shape': original_shape,
        'fitted_to': list(ids.shape), 'operations_repeated': [step['op'] for step in moved],
        'source_sha256': hashlib.sha256(data).hexdigest(), 'summary': f'{count} supplied plate regions. {MOTION_NOTE}',
        'notes': ['Fitted to the main map and given the same geometric edits; longitude wraps.'],
    }}


def resize(ids, width, height, *, whole_plates=False):
    """Nearest-neighbour ids on another grid.

    With ``whole_plates`` every plate stays in one piece. A plate joined by a
    neck narrower than one new cell is cut in two by nearest sampling -- it
    passed review on the guide's grid, then failed the build on the
    simulation's. Such a plate is given back the new cells its own pixels
    fall in, along the shortest way between its pieces.
    """
    ids = np.asarray(ids)
    out = np.asarray(Image.fromarray(np.asarray(ids, np.int32), mode='I').resize(
        (width, height), Image.Resampling.NEAREST), dtype=np.int16)
    if not whole_plates or out.shape == ids.shape:
        return out
    rows = np.minimum(((np.arange(ids.shape[0]) + .5) * height / ids.shape[0]).astype(int), height - 1)
    columns = np.minimum(((np.arange(ids.shape[1]) + .5) * width / ids.shape[1]).astype(int), width - 1)
    for _ in range(3):
        split = [value for value in np.unique(out[out >= 0]) if components(out == value)[1] > 1]
        if not split:
            break
        for value in split:
            source_rows, source_columns = np.nonzero(ids == value)
            footprint = out == value
            footprint[rows[source_rows], columns[source_columns]] = True
            _join_pieces(out, value, footprint)
    return out


def _join_pieces(out, value, footprint):
    """Join a plate's pieces through its footprint, shortest path first."""
    while True:
        labels, count = components(out == value)
        if count <= 1:
            return
        sizes = np.bincount(labels.ravel(), minlength=count + 1)[1:]
        main = labels == 1 + int(np.argmax(sizes))
        others = (labels > 0) & ~main
        distance = np.where(main, 0, -1)
        frontier, step = main, 0
        while frontier.any() and not (frontier & others).any():
            step += 1
            frontier = np.logical_or.reduce(neighbours(frontier)) & footprint & (distance < 0)
            distance[frontier] = step
        if not frontier.any():
            return  # Unreachable through its own pixels; validation says so.
        row, column = (int(v) for v in np.argwhere(frontier & others)[0])
        height, width = out.shape
        while distance[row, column] > 0:
            out[row, column] = value
            for dy, dx in ((-1, 0), (0, 1), (1, 0), (0, -1)):
                r, c = row + dy, (column + dx) % width
                if 0 <= r < height and distance[r, c] == distance[row, column] - 1:
                    row, column = r, c
                    break


def preview(ids, land):
    palette = np.array([(64, 119, 166), (205, 136, 84), (110, 152, 95), (156, 104, 164),
                        (188, 173, 77), (85, 155, 149), (175, 100, 108), (124, 133, 186)] * 2, np.uint8)
    picture = palette[ids]
    picture[ids < 0] = (58, 62, 68)  # Outside a placed guide: simulated plates.
    coastline = np.asarray(land, bool) & np.logical_or.reduce([n != land for n in neighbours(land)])
    picture[coastline] = 255
    boundary = np.logical_or.reduce([n != ids for n in neighbours(ids)])
    picture[boundary] = (25, 29, 33)
    stream = io.BytesIO(); Image.fromarray(picture).save(stream, format='PNG')
    return 'data:image/png;base64,' + base64.b64encode(stream.getvalue()).decode()


def sidecar_path(source):
    return str(source) + '.tectonics.npz'


def write_sidecar(path, guide):
    with replacing(path) as temporary, open(temporary, 'wb') as stream:
        np.savez_compressed(stream, plate_id=np.asarray(guide['plate_id'], np.int16),
                            authored_land=np.asarray(guide['authored_land'], np.uint8),
                            metadata=np.array(json.dumps(guide['report'], sort_keys=True)))


def load_sidecar(source, width=None, height=None):
    path = sidecar_path(source)
    if not Path(path).exists():
        return None
    try:
        with np.load(path, allow_pickle=False) as archive:
            ids = archive['plate_id']
            land = archive['authored_land']
            report = json.loads(str(archive['metadata']))
            if (ids.ndim != 2 or ids.dtype.kind not in 'iu' or land.shape != ids.shape
                    or not np.isin(land, (0, 1)).all() or ids.size > 8_388_608
                    or not isinstance(report, dict) or report.get('schema_version') != SCHEMA_VERSION):
                raise ValueError('Invalid tectonic guide archive')
            covered = ids >= 0
            values = np.unique(ids[covered])
            if not 2 <= len(values) <= MAX_PLATES or not np.array_equal(values, np.arange(len(values))) or (ids < -1).any():
                raise ValueError('Invalid tectonic guide plate ids')
            validate_regions(ids, partial=True)
            if width is not None:
                ids = resize(ids, width, height, whole_plates=True)
                land = resize(land, width, height) != 0
                if not np.array_equal(np.unique(ids[ids >= 0]), values):
                    raise ValueError('A tectonic guide plate disappears at this simulation resolution; use a larger grid or broader regions.')
                validate_regions(ids, partial=True)
            return {'plate_id': ids, 'authored_land': np.asarray(land, bool), 'report': report}
    except (KeyError, TypeError, OSError, ValueError) as error:
        raise ValueError(f'The archived tectonic guide could not be read: {error}') from error

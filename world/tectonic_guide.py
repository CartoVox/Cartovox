"""Reviewed plate geometry, independent of simulated Euler rotations.

Boundary lines are dark closed networks on white paper; plate colours are
opaque, exact colour regions. Both use a cylindrical sheet with longitude
wrapping. Boundary lines forgive what a drawing picks up on its way to the
importer: antialiased or JPEG-grey edges, stray specks and lettering, gaps
up to BOUNDARY_GAP of the width, spurs past a junction, a line that stops
at the left or right edge with nothing across the seam, and regions under
1% (they join the plate beside them). Open ends left after that refuse the
map, each one ringed on a picture of the lines. Painted lines are rough
strokes of one colour over any picture -- often a render of the author's
own map -- read with a colour tolerance, thick strokes thinned to their
middles and small gaps bridged; that picture may cover only part of the
sheet, placed where the author's land is. No format supplies speed,
direction or boundary type.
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
#: Boundary lines: gaps up to this share of the width are bridged.
BOUNDARY_GAP = .01
#: A mark on its own narrower and shorter than this share of the width,
#: whose box could not hold a plate, is a speck or a letter, not a boundary.
SPECK_REACH = .03
#: Paper is lighter than this grey away from the lines; nearer them,
#: antialiasing and JPEG ringing may be any grey.
PAPER_GREY = 200
#: A pixel whose channels differ by more than this is coloured, not grey.
COLOURED = 48
#: An open end is listed by its place on the picture, up to this many.
LISTED_ENDS = 6


class LooseEnds(ValueError):
    """Boundary lines with open ends left after every forgiveness: where
    they are, as [row, column] shares of the picture, and the picture of
    the lines with each one ringed."""

    def __init__(self, message, loose, preview):
        super().__init__(message)
        self.loose = loose
        self.preview = preview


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
    # Past every id, so regions beyond MAX_PLATES grow too and may be
    # folded into their neighbours before the plates are counted.
    beyond = max(MAX_PLATES, int(result.max())) + 1
    for _ in range(64):
        if (result > 0).all():
            return result - 1
        candidate = np.minimum.reduce([np.where(n > 0, n, beyond) for n in neighbours(result)])
        add = (result == 0) & (candidate < beyond)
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
    import os
    is_path = isinstance(data, (str, os.PathLike))
    size = os.path.getsize(data) if is_path else len(data)
    if format not in FORMATS:
        raise ValueError('Choose Boundary lines, Plate colours or Painted lines for the tectonic guide.')
    if max_source_bytes is not None and size > max_source_bytes:
        raise ValueError('The tectonic guide exceeds the source-file limit.')
    if format == 'painted-lines':
        from .tectonic_painted import read as read_painted
        return read_painted(data, filename, main_source, operations, options or {})
    # Boundary lines may be a JPEG: its grey edges and noise are forgiven.
    # Plate colours must be exact, so only a PNG will do.
    kinds = ('PNG', 'JPEG') if format == 'boundary-lines' else ('PNG',)
    try:
        with Image.open(data if is_path else io.BytesIO(data)) as image:
            if image.format not in kinds or image.width * image.height > MAX_PIXELS or min(image.size) < 8:
                raise ValueError('Use an opaque PNG tectonic guide (or a JPEG, for boundary lines), '
                                 'at least 8 pixels each way and at most 4 megapixels.')
            rgba = np.asarray(image.convert('RGBA'))
    except (OSError, Image.DecompressionBombError) as error:
        raise ValueError('The tectonic guide could not be read as a PNG.') from error
    if not (rgba[..., 3] == 255).all():
        raise ValueError('The tectonic guide must be opaque; every sheet cell needs a plate region.')
    rgb = rgba[..., :3]
    notes = []
    colours = None
    if format == 'boundary-lines':
        ids, notes = boundary_lines(rgb)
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
    from .upload_stream import sha256_of
    return {'plate_id': ids, 'report': {
        'kind': 'tectonic', 'label': 'Tectonic plate map', 'filename': str(filename),
        'format': format, 'read_as': format, 'plate_count': count, 'shape': original_shape,
        'fitted_to': list(ids.shape), 'operations_repeated': [step['op'] for step in moved],
        'source_sha256': sha256_of(data),
        'summary': f'{count} supplied plate regions. {MOTION_NOTE}',
        'notes': ['Fitted to the main map and given the same geometric edits; longitude wraps.', *notes],
        # Each region's own colour on the author's map, by id, so the
        # Tectonic Director can show the regions as they drew them.
        **({'colours': colours.astype(int).tolist()} if colours is not None else {}),
    }}


def _plural(count, one, many):
    return f'{count} {one if count == 1 else many}'


def endpoints(thin):
    """Cells of a thinned network with at most one neighbour. Columns wrap;
    the polar rows do not count, since lines may meet the sheet's poles."""
    ring = np.pad(thin, ((1, 1), (0, 0)))
    degree = np.zeros(thin.shape, np.uint8)
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            if dy or dx:
                degree += np.roll(ring[1 + dy:1 + dy + thin.shape[0]], dx, 1)
    ends = thin & (degree <= 1)
    ends[[0, -1]] = False
    return ends


def specks(lines):
    """The lines without the marks on their own too small to bound a plate
    -- specks, dots, lettering -- and how many there were.

    A mark is one 8-connected piece of line, joined across the left/right
    seam. It is dropped when it reaches less than SPECK_REACH of the width
    each way and its box is under 1% of the sheet: whatever such a mark
    closes is too small to be a plate, so no readable guide holds one."""
    import cv2
    height, width = lines.shape
    count, labels, stats, _ = cv2.connectedComponentsWithStats(lines.astype(np.uint8), connectivity=8)
    if count <= 1:
        return lines, 0
    parent = list(range(count))

    def root(value):
        while parent[value] != value:
            parent[value] = parent[parent[value]]
            value = parent[value]
        return value

    left, right = labels[:, 0], labels[:, -1]
    for dy in (-1, 0, 1):
        rows = np.arange(max(0, -dy), height - max(0, dy))
        for a, b in zip(left[rows], right[rows + dy]):
            if a and b:
                a, b = root(int(a)), root(int(b))
                parent[max(a, b)] = min(a, b)
    groups = {}
    for index in range(1, count):
        groups.setdefault(root(index), []).append(index)
    limit = max(2.0, SPECK_REACH * width)
    small = np.zeros(count, bool)
    for members in groups.values():
        top = min(stats[i, cv2.CC_STAT_TOP] for i in members)
        bottom = max(stats[i, cv2.CC_STAT_TOP] + stats[i, cv2.CC_STAT_HEIGHT] for i in members)
        if len(members) == 1:
            across = int(stats[members[0], cv2.CC_STAT_WIDTH])
        else:  # Across the seam: the columns it covers.
            across = int(np.isin(labels, members).any(axis=0).sum())
        tall = bottom - top
        if max(tall, across) < limit and tall * across < MIN_REGION_SHARE * lines.size:
            small[members] = True
    return lines & ~small[labels], int(sum(small[members[0]] for members in groups.values()))


def boundary_lines(rgb):
    """Plate ids (from 0) read from dark boundary lines on white, and notes
    saying what was forgiven on the way.

    Lines are pixels darker than mid-grey. Specks and lettering go first;
    a network with no open end then reads exactly as it always has. Open
    ends are bridged the way painted lines are (world/tectonic_painted.py)
    -- to the nearest line ahead, or a polar edge, within BOUNDARY_GAP of
    the width -- and spurs that overshoot a junction are let be. An end at
    the left or right edge joins a line within reach across the seam, or,
    with none there, stops at the sheet's edge, as on a flat drawing.
    Any end left over refuses the map as LooseEnds."""
    import cv2
    grey = rgb.mean(axis=2)
    if (np.ptp(rgb, axis=2) > COLOURED).mean() > .001:
        raise ValueError('Boundary lines must be black or grey on plain white, without coloured annotations.')
    lines = grey <= 128
    # Away from the lines the paper is near white; next to them antialiased
    # edges and JPEG ringing may be any grey.
    near = cv2.dilate(lines.astype(np.uint8), np.ones((5, 5), np.uint8)) > 0
    stray = int((~near & (grey < PAPER_GREY)).sum())
    if not .0001 < lines.mean() < .15 or stray > .01 * (~lines).sum():
        raise ValueError('Use thin dark boundary lines on a plain white background.')
    lines, dropped = specks(lines)
    notes = []
    if dropped:
        notes.append(f'{_plural(dropped, "speck or small mark", "specks or small marks")} away from '
                     'the lines, such as dots or lettering, '
                     f'{"was" if dropped == 1 else "were"} left out.')
    if not lines.any():
        raise ValueError('Use thin dark boundary lines on a plain white background.')
    if endpoints(skeleton(lines)).any():
        lines, mended = _mend(rgb, lines)
        notes += mended
    labels, count = components(~lines)
    if count < 2:
        raise ValueError('A boundary guide needs 2–16 closed interiors; open lines do not define plates.')
    ids = fill_lines(labels)
    sizes = np.bincount(ids.ravel(), minlength=count)
    small = np.nonzero(sizes < MIN_REGION_SHARE * ids.size)[0]
    if len(small):
        # Too small to be a plate: each joins the plate beside it.
        from .tectonic_painted import _nearest_fill
        kept = np.setdiff1d(np.arange(count), small)
        if len(kept) < 2:
            raise ValueError('A boundary guide needs 2–16 closed interiors; open lines do not define plates.')
        lookup = np.zeros(count, np.int32)
        lookup[kept] = np.arange(1, len(kept) + 1)
        ids = (_nearest_fill(lookup[ids], wrap=True) - 1).astype(np.int16)
        notes.append(f'{_plural(len(small), "region", "regions")} under 1% of the sheet '
                     f'joined the plate beside {"it" if len(small) == 1 else "them"}.')
    if not 2 <= len(np.unique(ids)) <= MAX_PLATES:
        raise ValueError('A boundary guide needs 2–16 closed interiors; open lines do not define plates.')
    return ids, notes


def _mend(rgb, lines):
    """The lines with their gaps bridged and seam ends joined, and notes;
    LooseEnds when open ends remain."""
    import cv2
    from .tectonic_painted import PREVIEW_WIDTH, _small, bridge, lines_picture
    height, width = lines.shape
    gap = BOUNDARY_GAP
    bridged, loose = bridge(lines, gap, wrap=True, work_width=width, apart=True)
    reach = max(2, int(round(gap * width)))
    open_ends, edge_ends, joined = [], 0, 0
    for share_row, share_column in loose:
        row, column = int(share_row * height), int(share_column * width)
        if reach <= column < width - reach:
            open_ends.append((share_row, share_column))
            continue
        # At the left or right edge: a line within reach across the seam
        # is the same line carrying on; with none, the line stops at the
        # sheet's edge, as on a flat drawing, and divides nothing there.
        here, there = (0, width - 1) if column < reach else (width - 1, 0)
        rows = np.arange(max(0, row - reach), min(height, row + reach + 1))
        across = rows[bridged[rows, there]]
        if not len(across):
            edge_ends += 1
            continue
        meet = int(across[np.argmin(np.abs(across - row))])
        cv2.line(bridged.view(np.uint8), (column, row), (here, row), 1)
        bridged[min(row, meet):max(row, meet) + 1, there] = True
        joined += 1
    added = bridged & ~lines
    count = cv2.connectedComponents(added.astype(np.uint8), connectivity=8)[0] - 1 if added.any() else 0
    notes = []
    if count:
        notes.append(f'{_plural(count, "gap", "gaps")} of up to {gap:.0%} of the width '
                     f'{"was" if count == 1 else "were"} bridged.')
    if edge_ends:
        notes.append(f'{_plural(edge_ends, "line stops", "lines stop")} at the left or right edge '
                     'with nothing across the seam, so '
                     f'{"it divides" if edge_ends == 1 else "they divide"} nothing there.')
    if open_ends:
        where = ', '.join(f'({int(c * width)}, {int(r * height)})' for r, c in open_ends[:LISTED_ENDS])
        more = len(open_ends) - LISTED_ENDS
        preview = lines_picture({'rgb': _small(rgb, PREVIEW_WIDTH), 'strokes': lines, 'lines': bridged,
                                 'loose': np.array(open_ends, float)})
        one = len(open_ends) == 1
        raise LooseEnds(
            f'The boundary network has open ends: {_plural(len(open_ends), "line end", "line ends")} '
            f'{"closes" if one else "close"} nothing, ringed in red on the picture, at pixel '
            f'{where}{f" and {more} more" if more > 0 else ""} (x across, y down). Join '
            f'{"it" if one else "each"} to the line it meets or run it off the edge, or read the map '
            'as Painted lines, which reads black lines too and lets open ends be.',
            [list(end) for end in open_ends], preview)
    return bridged, notes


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


#: The colours a plate map read from lines is shown in, one per region.
PALETTE = np.array([(64, 119, 166), (205, 136, 84), (110, 152, 95), (156, 104, 164),
                    (188, 173, 77), (85, 155, 149), (175, 100, 108), (124, 133, 186)] * 2, np.uint8)
#: Points along each shared edge sent to the Tectonic Director's preview.
EDGE_SAMPLES = 40


def world_regions(ids, colours=None):
    """The regions as the world will hold them, for the Tectonic Director.

    ``ids`` is the guide placed on the whole-planet canvas (rows from the
    north pole, -1 where the guide does not reach). Each region comes with
    its colour, its share of the planet, and its centre on the sphere -- the
    seed the solver gives it, where a drift bearing is read. Each pair of
    regions that touch comes with points along the edge they share and, at
    each, the compass bearing from the lower id across to the higher, so a
    motion given to either side can be read as closing, opening or sliding
    along that edge before anything is built.
    """
    ids = np.asarray(ids)
    height, width = ids.shape
    lat = np.deg2rad(90.0 - (np.arange(height) + 0.5) * 180.0 / height)
    lon = np.deg2rad((np.arange(width) + 0.5) * 360.0 / width - 180.0)
    weights = np.repeat(np.cos(lat)[:, None], width, axis=1)
    xyz = np.stack([np.cos(lat)[:, None] * np.cos(lon)[None, :],
                    np.cos(lat)[:, None] * np.sin(lon)[None, :],
                    np.repeat(np.sin(lat)[:, None], width, axis=1)], axis=-1)
    count = int(ids.max()) + 1 if (ids >= 0).any() else 0
    colours = np.asarray(colours if colours is not None else PALETTE[:max(count, 1)], dtype=int)
    total = float(weights.sum())
    regions = []
    for region in range(count):
        mask = ids == region
        centre = (xyz[mask] * weights[mask, None]).sum(axis=0)
        x, y, z = centre / max(float(np.linalg.norm(centre)), 1e-12)
        regions.append({
            "id": region, "colour": [int(v) for v in colours[region % len(colours)]],
            "share": round(float(weights[mask].sum()) / total, 5),
            "lat": round(float(np.degrees(np.arcsin(np.clip(z, -1, 1)))), 3),
            "lon": round(float(np.degrees(np.arctan2(y, x))), 3)})
    cell_lat, cell_lon = 180.0 / height, 360.0 / width
    rows: dict = {}
    # East neighbours (wrapping) and south neighbours: one entry per touching
    # pair of cells, at the midpoint, with the bearing from the first across.
    east = np.roll(ids, -1, axis=1)
    for a, b, lat_mid, lon_mid, bearing, km in (
            (ids, east, np.repeat(np.degrees(lat)[:, None], width, axis=1),
             np.repeat(((np.degrees(lon) + cell_lon / 2 + 180.0) % 360.0 - 180.0)[None, :], height, axis=0),
             90.0, cell_lat * 111.2 * np.ones((height, width))),
            (ids[:-1], ids[1:], np.repeat((np.degrees(lat)[:-1] - cell_lat / 2)[:, None], width, axis=1),
             np.repeat(np.degrees(lon)[None, :], height - 1, axis=0), 180.0,
             cell_lon * 111.2 * np.repeat(np.cos(lat[:-1] - np.deg2rad(cell_lat / 2))[:, None], width, axis=1))):
        touch = (a >= 0) & (b >= 0) & (a != b)
        first, second = np.minimum(a[touch], b[touch]), np.maximum(a[touch], b[touch])
        across = np.where(a[touch] == first, bearing, (bearing + 180.0) % 360.0)
        for key in set(zip(first.tolist(), second.tolist())):
            pick = (first == key[0]) & (second == key[1])
            row = rows.setdefault(key, [[], [], [], 0.0])
            row[0].append(lat_mid[touch][pick])
            row[1].append(lon_mid[touch][pick])
            row[2].append(across[pick])
            row[3] += float(km[touch][pick].sum())
    edges = []
    for (first, second), (lats, lons, bearings, km) in sorted(rows.items()):
        lats, lons, bearings = (np.concatenate(part) for part in (lats, lons, bearings))
        if len(lats) < 3:
            continue  # A corner, not an edge.
        # A staircase edge is east and south steps; the way across it is
        # their average over the steps nearby.
        east_part, north_part = np.sin(np.deg2rad(bearings)), np.cos(np.deg2rad(bearings))
        order = np.argsort(lons * 1000 + lats)
        step = max(1, len(order) // EDGE_SAMPLES)
        points = []
        reach = 3.0 * max(cell_lat, cell_lon)
        for index in order[::step][:EDGE_SAMPLES]:
            near = (np.abs(lats - lats[index]) <= reach) & (
                np.abs((lons - lons[index] + 180.0) % 360.0 - 180.0) <= reach)
            angle = np.degrees(np.arctan2(east_part[near].sum(), north_part[near].sum())) % 360.0
            points.append([round(float(lats[index]), 3), round(float(lons[index]), 3),
                           round(float(angle), 1)])
        edges.append({"between": [int(first), int(second)],
                      "length_km": round(km), "points": points})
    return {"regions": regions, "edges": edges}


def world_picture(ids, colours=None):
    """The placed regions in their own colours, softened, with their edges
    in dark ink and nothing where the guide does not reach: the Tectonic
    Director's backdrop, on the same longitude/latitude sheet as its map."""
    ids = np.asarray(ids)
    count = int(ids.max()) + 1 if (ids >= 0).any() else 1
    palette = np.asarray(colours if colours is not None else PALETTE[:count], dtype=np.uint8)
    picture = np.zeros((*ids.shape, 4), np.uint8)
    covered = ids >= 0
    picture[covered, :3] = palette[ids[covered] % len(palette)]
    picture[covered, 3] = 150
    boundary = covered & np.logical_or.reduce([n != ids for n in neighbours(ids)])
    picture[boundary] = (25, 29, 33, 230)
    stream = io.BytesIO()
    Image.fromarray(picture, mode='RGBA').save(stream, format='PNG', optimize=True)
    return 'data:image/png;base64,' + base64.b64encode(stream.getvalue()).decode()


def place_on_canvas(ids, placement, trim=None, shape=(512, 1024), *, whole_plates=True):
    """The guide's ids where the main map is placed on the planet; with
    ``whole_plates`` off, any small-integer sheet (a mask) placed the same way."""
    from .import_workshop import _crop_to_box
    bounds = (placement or {}).get("placed_bounds_pixels")
    if not (placement or {}).get("enabled") or not bounds:
        return resize(ids, shape[1], shape[0], whole_plates=whole_plates)
    top, left, bottom, right = (int(value) for value in bounds)
    canvas = np.full(tuple((placement.get("canvas_shape") or shape)), -1, np.int16)
    canvas[top:bottom, left:right] = resize(_crop_to_box(ids, trim), right - left, bottom - top,
                                            whole_plates=whole_plates)
    return canvas


def preview(ids, land):
    palette = PALETTE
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
                    or not np.isin(land, (0, 1)).all()
                    or not isinstance(report, dict) or report.get('schema_version') != SCHEMA_VERSION
                    or ids.size > (16_777_216 if report.get('rebuild_snapshot') is True else 8_388_608)):
                raise ValueError('Invalid tectonic guide archive')
            covered = ids >= 0
            values = np.unique(ids[covered])
            saved_regions = report.get('rebuild_snapshot') is True
            limit = 64 if saved_regions else MAX_PLATES
            if not 2 <= len(values) <= limit or not np.array_equal(values, np.arange(len(values))) or (ids < -1).any():
                raise ValueError('Invalid tectonic guide plate ids')
            from .terrain_snapshot import validate_saved_plates
            if saved_regions:
                validate_saved_plates(ids)
            else:
                validate_regions(ids, partial=True)
            if width is not None:
                ids = resize(ids, width, height, whole_plates=True)
                land = resize(land, width, height) != 0
                if not np.array_equal(np.unique(ids[ids >= 0]), values):
                    raise ValueError('A tectonic guide plate disappears at this simulation resolution; use a larger grid or broader regions.')
                if saved_regions:
                    validate_saved_plates(ids)
                else:
                    validate_regions(ids, partial=True)
            return {'plate_id': ids, 'authored_land': np.asarray(land, bool), 'report': report}
    except (KeyError, TypeError, OSError, ValueError) as error:
        raise ValueError(f'The archived tectonic guide could not be read: {error}') from error

"""Bounded GeoJSON coastlines and Z-up OBJ/STL terrain interchange.

Meshes use X east, Y north, Z elevation in source units (metres in CartoVox).
Imports sample the upper surface; holes outside triangles become ocean.
"""
from __future__ import annotations

import io
import json
import os
import struct
import tempfile

import numpy as np
from .windows_safe import replace_file

# Guards on *imported* meshes, which are untrusted input. They have never
# been export limits, which is how the export came to sample a tenth of what
# they allow.
MAX_TRIANGLES = 300_000
MAX_VERTICES = 900_000

#: What an exported mesh may reach. A Full world is 1440 x 720, which is
#: 2.07M triangles and about 100 MB in either format -- large, but it is the
#: detail the simulation actually holds, and asking for it is a deliberate act.
#: Beyond this the request is refused rather than silently reduced.
MAX_EXPORT_TRIANGLES = 2_200_000

#: Named detail levels, as fractions of the world's own grid width. `full`
#: exports every cell; the rest exist because a 100 MB STL is not what someone
#: sketching a printable relief wants.
MESH_DETAIL = {
    "full": 1.0,
    "half": 0.5,
    "quarter": 0.25,
    "preview": 256,      # an absolute width, not a fraction: the old default
}


# ---------------------------------------------------------------------------
# Shapefiles
# ---------------------------------------------------------------------------
#
# A shapefile is not a file. It is a set -- `.shp` geometry, `.shx` index,
# `.dbf` attributes, `.prj` coordinate system -- and it travels as a folder or
# a zip. Only the geometry is needed to raise land from it, and the `.prj` is
# worth reading to say whether those coordinates are degrees.
#
# The format is parsed here rather than through pyshp or GDAL because it is a
# fixed-width header and a list of records, and a new dependency for that is
# a larger thing to carry than the fifty lines below.

SHAPEFILE_MAGIC = 9994
SHAPEFILE_HEADER_BYTES = 100
#: Polygon, PolygonZ, PolygonM. The only types that enclose an area.
SHAPEFILE_POLYGON_TYPES = (5, 15, 25)
#: What each other type is, so a refusal can name it.
SHAPEFILE_TYPE_NAMES = {
    0: 'null shapes', 1: 'points', 3: 'lines', 8: 'point clusters',
    11: 'points', 13: 'lines', 18: 'point clusters',
    21: 'points', 23: 'lines', 28: 'point clusters',
    31: 'multipatches',
}
MAX_SHAPEFILE_PARTS = 200_000


def _ring_is_clockwise(points) -> bool:
    """Shapefile outer rings run clockwise and holes run the other way.

    There is no flag for it in the format; the winding *is* the flag.
    """
    x = points[:, 0]
    y = points[:, 1]
    return float(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1))) < 0


def shapefile_polygons(data: bytes, rows=None):
    """The polygon rings in a `.shp`, outer ring first with its holes after.

    Returns GeoJSON-shaped coordinate lists so the same rasteriser reads
    them, rather than a second copy of its bounds and work budgets. A list
    given as ``rows`` is filled with the record each outline came from,
    counted from 0, which is its row in the `.dbf`.
    """
    if len(data) < SHAPEFILE_HEADER_BYTES:
        raise ValueError('That .shp file is too short to be a shapefile')
    magic, = struct.unpack_from('>i', data, 0)
    if magic != SHAPEFILE_MAGIC:
        raise ValueError('That file does not start like a shapefile')
    declared = struct.unpack_from('>i', data, 24)[0] * 2
    # Byte 28 is the version and byte 32 the shape type; 36 is already Xmin.
    file_type = struct.unpack_from('<i', data, 32)[0]
    if file_type not in SHAPEFILE_POLYGON_TYPES:
        name = SHAPEFILE_TYPE_NAMES.get(file_type, f'type {file_type}')
        raise ValueError(
            f'That shapefile holds {name}. Land has to be enclosed, so '
            'CartoVox needs a polygon shapefile -- a coastline drawn as '
            'lines cannot say which side is sea')
    end = min(len(data), declared) if declared > SHAPEFILE_HEADER_BYTES else len(data)

    polygons = []
    parts_seen = 0
    record = -1
    offset = SHAPEFILE_HEADER_BYTES
    while offset + 8 <= end:
        record += 1
        content_words = struct.unpack_from('>i', data, offset + 4)[0]
        content = content_words * 2
        body = offset + 8
        offset = body + content
        if content <= 0 or offset > end:
            break
        shape_type, = struct.unpack_from('<i', data, body)
        if shape_type == 0:
            continue
        if shape_type not in SHAPEFILE_POLYGON_TYPES:
            continue
        n_parts, n_points = struct.unpack_from('<ii', data, body + 36)
        if n_parts <= 0 or n_points <= 0:
            continue
        parts_seen += n_parts
        if parts_seen > MAX_SHAPEFILE_PARTS or n_points > MAX_VERTICES:
            raise ValueError('That shapefile has too many outlines; simplify '
                             'it before importing')
        starts = np.frombuffer(data, dtype='<i4', count=n_parts,
                               offset=body + 44).astype(int)
        points = np.frombuffer(data, dtype='<f8', count=n_points * 2,
                               offset=body + 44 + n_parts * 4).reshape(-1, 2)
        if not np.isfinite(points).all():
            raise ValueError('That shapefile holds coordinates that are not numbers')
        bounds = list(starts) + [n_points]
        for index in range(n_parts):
            ring = points[bounds[index]:bounds[index + 1]]
            if len(ring) < 4:
                continue
            if not np.array_equal(ring[0], ring[-1]):
                ring = np.vstack([ring, ring[:1]])
            coordinates = [[float(x), float(y)] for x, y in ring]
            if polygons and not _ring_is_clockwise(ring):
                polygons[-1].append(coordinates)    # a hole in the last outline
            else:
                polygons.append([coordinates])
                if rows is not None:
                    rows.append(record)
    if not polygons:
        raise ValueError('That shapefile has no polygon outlines in it')
    return polygons


#: The shapes that are points, point clusters and lines, flat or with Z or M.
SHAPEFILE_POINT_TYPES = (1, 11, 21)
SHAPEFILE_CLUSTER_TYPES = (8, 18, 28)
SHAPEFILE_LINE_TYPES = (3, 13, 23)


def shapefile_marks(data: bytes):
    """The points and lines of a `.shp` as ``(row, GeoJSON geometry)``, or
    None when the file holds neither (a polygon shapefile, or not one)."""
    if len(data) < SHAPEFILE_HEADER_BYTES or struct.unpack_from('>i', data, 0)[0] != SHAPEFILE_MAGIC:
        return None
    file_type = struct.unpack_from('<i', data, 32)[0]
    if file_type not in SHAPEFILE_POINT_TYPES + SHAPEFILE_CLUSTER_TYPES + SHAPEFILE_LINE_TYPES:
        return None
    marks, seen, record, offset = [], 0, -1, SHAPEFILE_HEADER_BYTES
    try:
        while offset + 8 <= len(data):
            record += 1
            content = struct.unpack_from('>i', data, offset + 4)[0] * 2
            body = offset + 8
            offset = body + content
            if content <= 0 or offset > len(data):
                break
            shape_type, = struct.unpack_from('<i', data, body)
            if shape_type in SHAPEFILE_POINT_TYPES:
                points = np.frombuffer(data, '<f8', 2, body + 4).reshape(1, 2)
                starts = None
            elif shape_type in SHAPEFILE_CLUSTER_TYPES:
                count, = struct.unpack_from('<i', data, body + 36)
                points = np.frombuffer(data, '<f8', max(0, count) * 2, body + 40).reshape(-1, 2)
                starts = None
            elif shape_type in SHAPEFILE_LINE_TYPES:
                n_parts, count = struct.unpack_from('<ii', data, body + 36)
                starts = np.frombuffer(data, '<i4', max(0, n_parts), body + 44).astype(int)
                points = np.frombuffer(data, '<f8', max(0, count) * 2,
                                       body + 44 + max(0, n_parts) * 4).reshape(-1, 2)
            else:
                continue
            seen += len(points)
            if seen > MAX_VERTICES:
                raise ValueError('That shapefile has too many points; simplify '
                                 'it before importing')
            if not len(points) or not np.isfinite(points).all():
                continue
            if starts is None:
                marks.append((record, {'type': 'Point', 'coordinates': points[0].tolist()}
                              if len(points) == 1 else
                              {'type': 'MultiPoint', 'coordinates': points.tolist()}))
                continue
            bounds = list(starts) + [len(points)]
            lines = [points[a:b].tolist() for a, b in zip(bounds, bounds[1:]) if b - a >= 2]
            if lines:
                marks.append((record, {'type': 'LineString', 'coordinates': lines[0]}
                              if len(lines) == 1 else
                              {'type': 'MultiLineString', 'coordinates': lines}))
    except struct.error as exc:
        raise ValueError('That shapefile is cut short; export it again') from exc
    return marks


def dbf_rows(data: bytes, encoding: str = ''):
    """The rows of a shapefile's `.dbf`, one dict each, in the `.shp`'s order.

    ``encoding`` is what the `.cpg` beside it says. A table that cannot be
    read gives no rows: the outlines are still good without their names.
    """
    if len(data) < 33:
        return []
    count, header, width = struct.unpack_from('<IHH', data, 4)
    fields, offset, column = [], 32, 1
    while offset + 32 <= min(header, len(data)) and data[offset] != 0x0D:
        name = data[offset:offset + 11].split(b'\0', 1)[0].decode('ascii', 'replace').strip()
        kind, length = chr(data[offset + 11]), data[offset + 16]
        fields.append((name, kind, column, length))
        column += length
        offset += 32
    if width <= 0 or not fields:
        return []
    said = str(encoding or '').strip().lower().replace('ansi ', 'cp')
    said = {'65001': 'utf-8', '1252': 'cp1252'}.get(said, f'cp{said}' if said.isdigit() else said)

    def text(raw):
        for codec in (said, 'utf-8', 'cp1252'):
            try:
                return raw.decode(codec) if codec else raw.decode('utf-8')
            except (LookupError, UnicodeDecodeError):
                continue
        return raw.decode('latin-1')

    rows = []
    for index in range(min(count, (len(data) - header) // width)):
        start = header + index * width
        row = {}
        for name, kind, column, length in fields:
            value = text(data[start + column:start + column + length]).strip(' \0')
            if not value or kind not in 'CNFL':
                continue
            if kind in 'NF':
                try:
                    value = float(value)
                    value = int(value) if value.is_integer() else value
                except (ValueError, OverflowError):
                    continue
            elif kind == 'L':
                value = value in 'YyTt'
            row[name] = value
        rows.append(row)
    return rows


def _zip_layers(names):
    """The `.shp` members of a zip, without a Mac's shadow copies."""
    return [name for name in names
            if name.lower().endswith('.shp') and not name.startswith('__MACOSX/')]


def holds_shapefile(data: bytes) -> bool:
    import zipfile

    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            return bool(_zip_layers(archive.namelist()))
    except (zipfile.BadZipFile, OSError):
        return False


def shapefile_field(data: bytes, filename: str = '', width=1024, height=512):
    """A shapefile as a land mask.

    Accepts the `.shp` on its own or the zip a shapefile is usually shared
    in. The `.prj` says what the coordinates are (world/crs.py): a shapefile
    in Web Mercator or a UTM zone is turned back into longitude and latitude
    before its outlines are read, and one in a system CartoVox cannot undo
    is refused by that system's name. A `.prj` that is not WKT at all is
    ignored, as every `.prj` used to be.
    """
    document, found, projection = shapefile_document(data, filename)
    try:
        field = geojson_field(json.dumps(document).encode(), width, height)
    except ValueError as exc:
        if 'longitude/latitude' in str(exc):
            raise ValueError(shapefile_degrees_message(found, projection)) from exc
        raise
    meta = {'source': 'shapefile', 'outlines': outline_count(document['features']),
            'projection': _projection_name(projection)}
    if found is not None:
        meta['crs'] = found.summary()
    return field, meta


def shapefile_degrees_message(found, projection: str) -> str:
    """Why a shapefile's outlines cannot be read as longitude and latitude."""
    projected = _projection_name(projection)
    if found is not None and found.geographic:
        return (f'That shapefile\'s .prj says {found.label}, which is '
                'longitude and latitude, but its coordinates are not '
                'degrees. Export it again with the .prj that matches '
                'its coordinates.')
    if projected:
        return ('That shapefile is not in longitude and latitude -- its '
                f'.prj says {projected}. Reproject it to WGS 84 '
                '(EPSG:4326) and export again.')
    return ('That shapefile is not in longitude and latitude, and '
            'there is no .prj with it to say what it is in. Import '
            'the zip with its .prj, or reproject it to WGS 84 '
            '(EPSG:4326) and export again.')


def shapefile_document(data: bytes, filename: str = '', marks: bool = False):
    """A shapefile's polygons as a GeoJSON FeatureCollection, with the system
    its `.prj` names (or None) and the `.prj` text. Outlines in a system that
    reprojects are already longitude and latitude here.

    A zip's `.dbf` gives each feature its properties, and the collection's
    ``name`` is the layer's. ``marks`` accepts a shapefile of points or lines
    too; without it one is refused, since it cannot say where the land is.
    """
    from . import crs as crs_module

    projection, table, encoding = '', b'', ''
    layer = os.path.splitext(os.path.basename(filename))[0]
    if filename.lower().endswith('.zip'):
        import zipfile

        try:
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                members = _zip_layers(archive.namelist())
                if not members:
                    raise ValueError(
                        'That zip has no .shp in it. A shapefile export '
                        'should contain at least .shp, .shx and .dbf')
                if len(members) > 1:
                    raise ValueError(
                        f'That zip holds {len(members)} shapefiles. Unzip it and '
                        'choose the ones you want together, or import one on its own')
                shp_name = members[0]
                if archive.getinfo(shp_name).file_size > MAX_SHAPEFILE_BYTES:
                    raise ValueError('That shapefile is larger than CartoVox will read')
                data = archive.read(shp_name)
                stem = shp_name[:-4]
                layer = os.path.basename(stem)
                beside = {name.lower(): name for name in reversed(archive.namelist())}
                for ending, limit in (('.prj', MAX_PRJ_BYTES), ('.cpg', MAX_PRJ_BYTES),
                                      ('.dbf', MAX_SHAPEFILE_BYTES)):
                    name = beside.get(f'{stem.lower()}{ending}')
                    if name is None or archive.getinfo(name).file_size > limit:
                        continue
                    if ending == '.dbf':
                        table = archive.read(name)
                    elif ending == '.prj':
                        projection = archive.read(name).decode('utf-8', 'replace')
                    else:
                        encoding = archive.read(name).decode('ascii', 'replace')
        except zipfile.BadZipFile as exc:
            raise ValueError(f'That .zip could not be opened: {exc}') from exc

    properties = dbf_rows(table, encoding)

    def said(row):
        return properties[row] if row < len(properties) else {}

    drawn, rows = shapefile_marks(data) if marks else None, []
    polygons = shapefile_polygons(data, rows) if drawn is None else []
    found = None
    if projection.strip():
        try:
            found = crs_module.from_wkt(projection)
        except crs_module.CRSError as exc:
            if not exc.unreadable:
                raise exc.about('That shapefile') from None
    if found is not None and found.reprojects:
        polygons = [[_ring_to_lonlat(ring, found) for ring in rings]
                    for rings in polygons]
    if drawn is not None:
        features = [{'type': 'Feature', 'properties': said(row), 'geometry': geometry}
                    for row, geometry in drawn]
    else:
        # One record is one feature: a country and its islands share a name.
        by_row = {}
        for row, rings in zip(rows, polygons):
            by_row.setdefault(row, []).append(rings)
        features = [{'type': 'Feature', 'properties': said(row), 'geometry': (
            {'type': 'Polygon', 'coordinates': outlines[0]} if len(outlines) == 1
            else {'type': 'MultiPolygon', 'coordinates': outlines})}
            for row, outlines in by_row.items()]
    document = {'type': 'FeatureCollection', 'name': layer, 'features': features}
    if drawn and found is not None and found.reprojects:
        document = crs_module.reproject_geojson(document, found)
    return document, found, projection


def outline_count(features) -> int:
    """How many separate outlines the features' polygons hold."""
    count = 0
    for feature in features:
        geometry = feature.get('geometry') or {}
        count += (1 if geometry.get('type') == 'Polygon'
                  else len(geometry.get('coordinates') or [])
                  if geometry.get('type') == 'MultiPolygon' else 0)
    return count


def _ring_to_lonlat(ring, found):
    """One ring of projected coordinates as longitude/latitude, still closed
    -- through the pole when it was drawn round one (crs.ring_to_lonlat)."""
    from .crs import ring_to_lonlat

    points = np.asarray(ring, dtype=np.float64)
    lon, lat, _index = ring_to_lonlat(found, points[:, 0], points[:, 1])
    out = [[float(x), float(y)] for x, y in zip(lon, lat)]
    if len(out) > 1 and ring[0] == ring[-1]:
        out[-1] = list(out[0])
    return out


#: A `.prj` is one line of WKT; anything this long is not one.
MAX_PRJ_BYTES = 64 * 1024


#: Enough for a national coastline at full detail; past it, the import is
#: refused rather than left to swap.
MAX_SHAPEFILE_BYTES = 200 * 1024 * 1024


def _projection_name(projection: str) -> str:
    """The human name out of a `.prj`, which is one long WKT line."""
    text = str(projection or '').strip()
    if not text:
        return ''
    for key in ('PROJCS["', 'GEOGCS["'):
        if text.startswith(key):
            return text[len(key):].split('"', 1)[0][:80]
    return ''


#: A Fantasy Map Generator grid is coarse -- tens of thousands of cells, not
#: millions -- so anything past this is not one of its exports.
MAX_AZGAAR_CELLS = 4_000_000

#: FMG's own height scale: 0-100, with 20 the waterline. `getHeight` in their
#: source raises (h - 18) to the settings exponent for land and interpolates
#: the shelf below it. Default exponent is 2; the file carries its own.
AZGAAR_SEA_LEVEL = 20


#: The GeoTIFF tags that say where a raster sits and how big its pixels are.
#: A TIFF carrying both is georeferenced; one carrying neither is a picture.
GEOTIFF_PIXEL_SCALE = 33550   # ModelPixelScaleTag
GEOTIFF_TIEPOINT = 33922      # ModelTiepointTag
GEOTIFF_TRANSFORM = 34264     # ModelTransformationTag
GEOTIFF_NODATA = 42113        # GDAL_NODATA
#: Anything past this is not a DEM someone meant to hand a world generator.
MAX_GEOTIFF_PIXELS = 80_000_000


def geotiff_reference(image):
    """Where this raster sits, or None when it is an ordinary TIFF.

    Read from the tags rather than through GDAL: a GeoTIFF is a TIFF, and
    the two tags that matter are a pixel size and one tie point. Without
    them the file is a picture and belongs on the image path, where a
    `.tif` has always gone.
    """
    tags = getattr(image, 'tag_v2', None)
    if not tags:
        return None
    scale = tags.get(GEOTIFF_PIXEL_SCALE)
    tie = tags.get(GEOTIFF_TIEPOINT)
    if scale and tie and len(scale) >= 2 and len(tie) >= 6:
        try:
            sx, sy = abs(float(scale[0])), abs(float(scale[1]))
            x0, y0 = float(tie[3]), float(tie[4])
        except (TypeError, ValueError):
            return None
        if not (sx > 0 and sy > 0):
            return None
        return {'pixel_size': [sx, sy], 'origin': [x0, y0], 'source': 'tiepoint'}
    matrix = tags.get(GEOTIFF_TRANSFORM)
    if matrix and len(matrix) >= 16:
        try:
            sx, sy = abs(float(matrix[0])), abs(float(matrix[5]))
            x0, y0 = float(matrix[3]), float(matrix[7])
        except (TypeError, ValueError):
            return None
        if not (sx > 0 and sy > 0):
            return None
        return {'pixel_size': [sx, sy], 'origin': [x0, y0], 'source': 'transform'}
    return None


#: How far below the datum a cell the file leaves blank lies, at least.
MISSING_SEA_M = -100.0
#: Heights spanning less than this are not metres (a 0-1 or 0-10 grid), and
#: the blank sea goes a tenth of their span under them instead.
MISSING_METRES_SPAN = 20.0
#: A blank patch wholly inside the sheet whose rim is nowhere lower than this
#: is a gap in the survey, not a sea.
GAP_RIM_M = 5.0


def _survey_gaps(field, missing):
    """The blank cells that are holes in high ground rather than sea: radar
    surveys leave them on steep slopes, and a sea there would sit on a
    mountainside."""
    import cv2
    count, labels, stats, _centres = cv2.connectedComponentsWithStats(
        missing.astype(np.uint8), connectivity=8)
    height, width = missing.shape
    left, top = stats[:, cv2.CC_STAT_LEFT], stats[:, cv2.CC_STAT_TOP]
    inside = ((left > 0) & (top > 0)
              & (left + stats[:, cv2.CC_STAT_WIDTH] < width)
              & (top + stats[:, cv2.CC_STAT_HEIGHT] < height))
    inside[0] = False
    if not inside.any():
        return np.zeros_like(missing)
    rim = np.full(count, np.inf)
    for blank, beside in ((np.s_[1:, :], np.s_[:-1, :]), (np.s_[:-1, :], np.s_[1:, :]),
                          (np.s_[:, 1:], np.s_[:, :-1]), (np.s_[:, :-1], np.s_[:, 1:])):
        edge = missing[blank] & ~missing[beside]
        np.minimum.at(rim, labels[blank][edge], field[beside][edge])
    return (inside & np.isfinite(rim) & (rim > GAP_RIM_M))[labels]


def _filled(field, known):
    """`field` with its unknown cells filled smoothly from the known ones,
    coarse to fine."""
    import cv2
    if known.all() or min(field.shape) < 2:
        return np.where(known, field, field[known].mean() if known.any() else 0.0)
    half = (max(1, field.shape[1] // 2), max(1, field.shape[0] // 2))
    weight = cv2.resize(known.astype(np.float64), half, interpolation=cv2.INTER_AREA)
    total = cv2.resize(np.where(known, field, 0.0), half, interpolation=cv2.INTER_AREA)
    seen = weight > 0
    coarse = _filled(np.divide(total, weight, out=np.zeros_like(total), where=seen), seen)
    return np.where(known, field, cv2.resize(coarse, field.shape[::-1],
                                            interpolation=cv2.INTER_LINEAR))


def sea_where_missing(field, missing):
    """``(grid, filled)``: the grid with its blank cells under water, and how
    many were gaps in high ground filled from the heights around them.

    An elevation file cut to a coast marks the sea as missing. Given the
    lowest height the file does hold, that sea stood a few metres above the
    datum and the whole sheet read as land.
    """
    known = ~missing & np.isfinite(field)
    if not known.any() or not missing.any():
        return np.where(missing, 0.0, field), 0
    lowest, highest = float(field[known].min()), float(field[known].max())
    span = highest - lowest
    floor = (min(lowest, MISSING_SEA_M) if span >= MISSING_METRES_SPAN
             else min(lowest, 0.0) - (0.1 * span or 1.0))
    gaps = _survey_gaps(field, missing)
    filled = int(gaps.sum())
    grid = np.where(missing, floor, field)
    if filled:
        grid[gaps] = _filled(np.where(known, field, 0.0), known)[gaps]
    return grid, filled


def geotiff_field(image):
    """A georeferenced single-band raster as elevation in its own units.

    A DEM's values are already metres; reading it as a picture threw that
    away and kept only how bright each pixel looked. Nodata is the other
    half: a GeoTIFF marks sea and gaps with a sentinel like -9999, and left
    in place that sentinel becomes the deepest trench on the planet.

    Returns `(field, meta)`, or raises when the raster is not a single band
    of numbers.
    """
    from PIL import Image as PILImage

    if getattr(image, 'n_frames', 1) > 1:
        image.seek(0)
    if image.mode not in ('F', 'I', 'I;16', 'I;16B', 'I;16L', 'I;32', 'L'):
        raise ValueError(
            'That GeoTIFF is a colour image rather than a single band of '
            'elevations, so it is read as a picture instead')
    width, height = image.size
    if width * height > MAX_GEOTIFF_PIXELS:
        raise ValueError('That GeoTIFF is larger than CartoVox will read')
    field = np.asarray(image, dtype=np.float64)
    if field.ndim != 2:
        raise ValueError('That GeoTIFF does not hold one band of elevations')

    reference = geotiff_reference(image) or {}
    tags = getattr(image, 'tag_v2', None) or {}
    nodata = None
    raw_nodata = tags.get(GEOTIFF_NODATA)
    if raw_nodata is not None:
        try:
            nodata = float(str(raw_nodata).strip().split()[0])
        except (TypeError, ValueError, IndexError):
            nodata = None
    # What the GeoKeys say the coordinates are (world/crs.py). A raster in
    # Web Mercator or a UTM zone is resampled onto longitude and latitude;
    # one in a system CartoVox cannot undo is read in its own grid, as every
    # GeoTIFF was, and the refusal travels with it for the review to show.
    from . import crs as crs_module
    found, refused = None, ''
    try:
        found = crs_module.from_geokeys(tags)
    except crs_module.CRSError as exc:
        refused = str(exc.about('That GeoTIFF'))
    if found is not None and found.reprojects and reference:
        return _projected_geotiff(field, tags, reference, nodata, found)
    holes = filled = 0
    if nodata is not None:
        mask = np.isclose(field, nodata)
        holes = int(mask.sum())
        if holes:
            # Sea, not a trench. The rest of the pipeline solves a water line
            # anyway; what matters is that the sentinel stops being a depth.
            field, filled = sea_where_missing(field, mask)
    if not np.isfinite(field).all():
        finite = field[np.isfinite(field)]
        field = np.nan_to_num(field, nan=float(finite.min()) if finite.size else 0.0,
                              posinf=float(finite.max()) if finite.size else 0.0,
                              neginf=float(finite.min()) if finite.size else 0.0)

    pixel = reference.get('pixel_size')
    meta = {
        'source': 'geotiff',
        'pixel_size': pixel,
        'origin': reference.get('origin'),
        'nodata': nodata,
        'nodata_pixels': holes,
        **({'filled_pixels': filled} if filled else {}),
        'size': [width, height],
        # A raster whose whole extent fits inside the globe's own degrees is
        # in a geographic CRS; one spanning millions is projected, and its
        # units are metres rather than degrees of longitude.
        'degrees': bool(pixel and width * pixel[0] <= 361.0
                        and height * pixel[1] <= 181.0),
    }
    if found is not None:
        meta['crs'] = found.summary()
    if refused:
        meta['crs_refused'] = refused
    return field, meta


#: GTRasterTypeGeoKey: 2 is PixelIsPoint, where the tie point is a pixel's
#: centre rather than its corner.
GEOKEY_RASTER_TYPE = 1025


def _geotiff_affine(tags, reference):
    """(a, b, c, d, e, f): X = a*col + b*row + c, Y = d*col + e*row + f.

    In raster coordinates whose pixel corners are whole numbers. The tie
    point's own raster position counts, and so does PixelIsPoint, which
    puts the model coordinates on pixel centres.
    """
    from . import crs as crs_module

    if reference.get('source') == 'tiepoint':
        tie = tags.get(GEOTIFF_TIEPOINT)
        scale = tags.get(GEOTIFF_PIXEL_SCALE)
        sx, sy = float(scale[0]), float(scale[1])
        i, j, x, y = float(tie[0]), float(tie[1]), float(tie[3]), float(tie[4])
        affine = [sx, 0.0, x - i * sx, 0.0, -sy, y + j * sy]
    else:
        m = [float(v) for v in tags.get(GEOTIFF_TRANSFORM)]
        affine = [m[0], m[1], m[3], m[4], m[5], m[7]]
    keys = crs_module.geokeys(tags) or {}
    if keys.get(GEOKEY_RASTER_TYPE) == 2:
        a, b, c, d, e, f = affine
        affine = [a, b, c - 0.5 * (a + b), d, e, f - 0.5 * (d + e)]
    return affine


def _projected_geotiff(field, tags, reference, nodata, found):
    """A projected DEM resampled onto longitude/latitude, then read as one.

    Each output pixel is projected forward into the source and sampled
    bilinearly; no-data stays no-data, and so does ground outside the
    source's footprint (the corners a rotated tile leaves). Both are then
    read as sea, but for the gaps in high ground. The meta reads exactly as an
    EPSG:4326 GeoTIFF's would, plus where it came from.
    """
    from . import crs as crs_module

    source_height, source_width = field.shape
    valid = np.isfinite(field)
    if nodata is not None:
        valid &= ~np.isclose(field, nodata)
    grid, (west, south, east, north), (dlon, dlat), outside = \
        crs_module.reproject_raster(field, valid, _geotiff_affine(tags, reference), found)
    missing = ~np.isfinite(grid)
    holes, filled = int(missing.sum()), 0
    if holes:
        grid, filled = sea_where_missing(grid, missing)
    height, width = grid.shape
    pixel = [dlon, dlat]
    meta = {
        'source': 'geotiff',
        'pixel_size': pixel,
        'origin': [west, north],
        'nodata': nodata,
        'nodata_pixels': holes,
        **({'filled_pixels': filled} if filled else {}),
        'size': [width, height],
        'degrees': bool(width * pixel[0] <= 361.0 and height * pixel[1] <= 181.0),
        'crs': found.summary(),
        'reprojected': {
            'from': found.label,
            'source_size': [source_width, source_height],
            'source_pixel_size': reference.get('pixel_size'),
            'outside_footprint_pixels': int(outside),
            'extent': [west, south, east, north],
        },
    }
    return grid, meta


def looks_like_azgaar(document) -> bool:
    """Whether a parsed .json is a Fantasy Map Generator export.

    Checked before the GeoJSON reader, because FMG writes plain `.json` and
    the coastline reader's refusal ("Unsupported GeoJSON geometry") tells an
    author nothing about the file they actually chose.
    """
    if not isinstance(document, dict):
        return False
    grid = document.get('grid')
    if not isinstance(grid, dict) or _azgaar_heights(grid) is None:
        return False
    return any(isinstance(document.get(key), dict)
               for key in ('info', 'settings', 'pack', 'mapCoordinates'))


def _azgaar_heights(grid):
    """The grid's heights as one flat list, or None.

    FMG's full JSON export writes one object per grid cell with its height
    under ``h`` (``grid.cells[i].h``); an older shape kept a flat ``heights``
    list. Only the flat list was read, so an export straight from FMG was
    refused as "not a Fantasy Map Generator export".
    """
    heights = grid.get('heights')
    if isinstance(heights, list):
        return heights
    cells = grid.get('cells')
    if isinstance(cells, list) and cells and all(
            isinstance(cell, dict) and 'h' in cell for cell in cells[:8]):
        return [cell.get('h') for cell in cells]
    return None


def _azgaar_feature_surface(document, field):
    """Use FMG's final feature rings, rather than its pre-packed height grid.

    Full JSON exports carry island and lake boundaries in canvas coordinates.
    Minimal/older exports without complete rings retain their grid silhouette.
    Raster size and total ring work are bounded for untrusted uploads.
    """
    from PIL import Image, ImageDraw
    pack = document.get('pack') if isinstance(document.get('pack'), dict) else {}
    vertices, features = pack.get('vertices'), pack.get('features')
    if not isinstance(vertices, list) or not isinstance(features, list):
        return field, {'method': 'height-grid waterline', 'lakes': 0}
    info = document.get('info') if isinstance(document.get('info'), dict) else {}
    grid = document['grid']
    width = float(info.get('width') or float(grid.get('spacing') or 1) * grid['cellsX'])
    height = float(info.get('height') or float(grid.get('spacing') or 1) * grid['cellsY'])
    if not np.isfinite([width, height]).all() or min(width, height) <= 0:
        raise ValueError('Invalid Azgaar canvas size')
    if len(vertices) > MAX_VERTICES or len(features) > MAX_AZGAAR_CELLS:
        raise ValueError('That map has too many feature vertices')
    points = {int(v.get('i', i)): v.get('p') for i, v in enumerate(vertices)
              if isinstance(v, dict)}
    rings = []
    work = 0
    for feature in features:
        if not isinstance(feature, dict) or feature.get('type') not in ('island', 'lake'):
            continue
        ids = feature.get('vertices') or []
        if not isinstance(ids, list):
            raise ValueError('Invalid Azgaar feature vertices')
        work += len(ids)
        if work > MAX_VERTICES:
            raise ValueError('That map has too many feature vertices')
        ring = [points.get(int(i)) for i in ids]
        if len(ring) < 3 or any(not isinstance(p, (list, tuple)) or len(p) != 2 for p in ring):
            return field, {'method': 'height-grid waterline', 'lakes': 0}
        ring = np.asarray(ring, dtype=float)
        if not np.isfinite(ring).all():
            raise ValueError('Invalid Azgaar feature coordinates')
        area = abs(float(np.sum(ring[:, 0] * np.roll(ring[:, 1], -1)
                                - ring[:, 1] * np.roll(ring[:, 0], -1))))
        rings.append((area, feature['type'], ring))
    if not any(kind == 'island' for _, kind, _ in rings):
        return field, {'method': 'height-grid waterline', 'lakes': 0}
    # Keep small supplied lakes visible before sampling onto the simulation.
    scale = min(1.0, 2048 / max(width, height))
    raster_w = max(2, int(round(width * scale)))
    raster_h = max(2, int(round(height * scale)))
    mask = Image.new('L', (raster_w, raster_h))
    draw = ImageDraw.Draw(mask)
    # Nested lakes and islands paint over their containing land/water rings.
    for _, kind, ring in sorted(rings, key=lambda item: item[0], reverse=True):
        draw.polygon([(float(x / width * raster_w - .5),
                       float(y / height * raster_h - .5)) for x, y in ring],
                     fill=255 if kind == 'island' else 0)
    land = np.asarray(mask) > 0
    surface = np.asarray(Image.fromarray(field.astype(np.float32)).resize(
        (raster_w, raster_h), Image.Resampling.BILINEAR))
    surface = np.where(land, np.maximum(surface, 1.0), np.minimum(surface, -1.0))
    return surface, {'method': 'packed feature polygons',
                     'lakes': sum(kind == 'lake' for _, kind, _ in rings)}


def azgaar_field(data: bytes):
    """A Fantasy Map Generator export as elevation in metres.

    FMG stores one byte of height per grid cell, 0-100, with 20 as the
    waterline -- not metres, and not a picture. Converting with their own
    formula keeps the author's coastline exactly where they drew it, and
    shifting it so the waterline lands on 0 m means the importer needs no
    sea-level guess at all.

    Returns `(field, meta)`; meta carries what the file says about itself so
    the review can report it.
    """
    try:
        document = json.loads(data)
    except (ValueError, UnicodeDecodeError) as exc:
        raise ValueError(f'That .json file could not be read: {exc}') from exc
    if not looks_like_azgaar(document):
        raise ValueError('Not a Fantasy Map Generator export')

    grid = document['grid']
    heights = _azgaar_heights(grid)
    cells_x = int(grid.get('cellsX') or 0)
    cells_y = int(grid.get('cellsY') or 0)
    if cells_x < 2 or cells_y < 2:
        raise ValueError('This map has no grid size; re-export it from Azgaar '
                         'with "Save to machine" or "Export to JSON"')
    if cells_x * cells_y > MAX_AZGAAR_CELLS:
        raise ValueError('That map grid is larger than CartoVox will read')
    if len(heights) < cells_x * cells_y:
        raise ValueError(
            f'This map says it is {cells_x} by {cells_y} cells but carries '
            f'{len(heights)} heights, so it is incomplete')

    raw = np.asarray(heights[:cells_x * cells_y], dtype=float)
    if not np.isfinite(raw).all():
        raise ValueError('That map grid holds values that are not numbers')
    raw = raw.reshape(cells_y, cells_x)

    settings = document.get('settings')
    exponent = 2.0
    if isinstance(settings, dict):
        try:
            exponent = float(settings.get('heightExponent') or 2.0)
        except (TypeError, ValueError):
            exponent = 2.0
    exponent = float(min(4.0, max(1.0, exponent)))

    # Land, by FMG's own curve, shifted so the waterline is 0 m rather than
    # the 4 m their formula puts it at.
    datum = (AZGAAR_SEA_LEVEL - 18) ** exponent
    # FMG's lowest land (h = 20) is land, but its curve puts it at exactly the
    # waterline, which the importer reads as sea: every such coastal plain
    # was lost. A metre above it keeps the author's coastline.
    land = np.maximum(np.power(np.maximum(raw - 18.0, 0.0), exponent) - datum, 1.0)
    # Their shelf: a linear run from the waterline down to the deep floor.
    with np.errstate(divide='ignore', invalid='ignore'):
        shelf = np.where(raw > 0, (raw - AZGAAR_SEA_LEVEL) / np.maximum(raw, 1e-9) * 50.0, -990.0)
    field = np.where(raw >= AZGAAR_SEA_LEVEL, land, shelf)
    field, water_boundaries = _azgaar_feature_surface(document, field)

    coordinates = document.get('mapCoordinates')
    extent = None
    if isinstance(coordinates, dict):
        try:
            extent = {'longitude_span_deg': float(coordinates.get('lonT') or 0.0),
                      'latitude_span_deg': float(coordinates.get('latT') or 0.0)}
        except (TypeError, ValueError):
            extent = None
    info = document.get('info') if isinstance(document.get('info'), dict) else {}
    name = ''
    if isinstance(settings, dict):
        name = str(settings.get('mapName') or '')[:120]
    meta = {
        'source': 'azgaar-fmg',
        'version': str(info.get('version') or '')[:40],
        'map_name': name,
        'cells': [cells_x, cells_y],
        'height_exponent': exponent,
        'extent': extent,
        'land_share': float((field > 0).mean()),
        'water_boundaries': water_boundaries,
    }
    return field, meta


def geojson_field(data: bytes, width=1024, height=512):
    return geojson_land(data, width, height)[0]


#: How many crossings of an outline ring_cells counts at once.
RING_CROSSINGS_AT_ONCE = 2_000_000


def ring_cells(ring, bounds):
    """The cells of ``bounds`` (x0, y0, x1, y1, inclusive) whose centres lie
    inside a closed ring given in cell coordinates, by the even-odd rule.

    Each edge is met once per row it crosses, so the work follows the length
    of the outline. Testing every cell against every vertex refused a
    detailed coastline as too complex: the outline of one country.
    """
    x0, y0, x1, y1 = (int(v) for v in bounds)
    rows, columns = max(0, y1 - y0 + 1), max(0, x1 - x0 + 1)
    if not rows or not columns:
        return np.zeros((rows, columns), dtype=bool)
    ring = np.asarray(ring, dtype=float)
    ax, ay = ring[:-1, 0], ring[:-1, 1]
    bx, by = ring[1:, 0], ring[1:, 1]
    # An edge crosses the rows above its lower end, up to its upper end.
    first = np.clip(np.floor(np.minimum(ay, by)).astype(np.int64) + 1, y0, y1 + 1)
    last = np.clip(np.floor(np.maximum(ay, by)).astype(np.int64), y0 - 1, y1)
    spans = np.maximum(0, last - first + 1)
    # In batches: a jagged outline crosses every row at every vertex, and all
    # of its crossings at once would not fit in memory.
    crossings = np.zeros(rows * (columns + 1), dtype=np.int64)
    before = np.concatenate([[0], np.cumsum(spans)])
    start = 0
    while start < len(spans):
        stop = max(start + 1, int(np.searchsorted(
            before, before[start] + RING_CROSSINGS_AT_ONCE, side='right')) - 1)
        counts = spans[start:stop]
        edge = start + np.repeat(np.arange(len(counts)), counts)
        row = np.arange(len(edge)) - (before[edge] - before[start]) + first[edge]
        at = ax[edge] + (row - ay[edge]) * (bx[edge] - ax[edge]) / (by[edge] - ay[edge])
        # A cell is inside when an odd number of crossings lie at or right of it.
        column = np.clip(np.floor(at).astype(np.int64), x0 - 1, x1) - x0 + 1
        crossings += np.bincount((row - y0) * (columns + 1) + column,
                                 minlength=len(crossings))
        start = stop
    crossings = crossings.reshape(rows, columns + 1)
    return (np.cumsum(crossings[:, ::-1], axis=1)[:, ::-1][:, 1:] & 1).astype(bool)


def geojson_land(data: bytes, width=1024, height=512):
    """GeoJSON land polygons as a mask, with what its ``crs`` member said.

    RFC 7946 GeoJSON is longitude/latitude and is read as it always was. A
    file whose legacy ``crs`` names Web Mercator or a UTM zone is turned
    back into degrees first (world/crs.py); one naming a system CartoVox
    cannot undo is refused by name, and one naming nothing whose numbers
    are not degrees is told to name it.

    Returns ``(mask, meta)``; ``meta['crs']`` is None for a file without a
    ``crs`` member. A polygon whose properties say it is a lake or a sea is
    water, not land: a lake is cut out of the land under it, and a file that
    outlines only its water is land everywhere else. ``meta['water']`` counts
    them.
    """
    from . import crs as crs_module
    from .geojson_geometry import water_polygon

    try:
        document = json.loads(data)
        found = crs_module.from_geojson(document)
        if found is not None and found.reprojects:
            document = crs_module.reproject_geojson(document, found)
        layers = {side: np.zeros((height, width), dtype=bool) for side in ('', 'lake', 'sea')}
        counts = dict.fromkeys(layers, 0)
        points_count = 0

        def geometry(item, depth=0, side=''):
            nonlocal points_count
            if depth > 16 or not isinstance(item, dict):
                raise ValueError('Invalid or excessively nested GeoJSON')
            kind = item.get('type')
            if kind in {'FeatureCollection', 'GeometryCollection'}:
                for child in item.get('features' if kind == 'FeatureCollection' else 'geometries', []):
                    geometry(child, depth + 1, side)
            elif kind == 'Feature':
                if item.get('geometry') is not None:
                    said = item.get('properties')
                    geometry(item['geometry'], depth + 1,
                             water_polygon(said) if isinstance(said, dict) else '')
            elif kind in {'Polygon', 'MultiPolygon'}:
                polygons = [item['coordinates']] if kind == 'Polygon' else item['coordinates']
                for rings in polygons:
                    polygon_mask = None
                    bounds = None
                    if not rings:
                        raise ValueError('GeoJSON polygons need an exterior ring')
                    for index, ring in enumerate(rings):
                        points_count += len(ring)
                        if points_count > MAX_VERTICES:
                            raise ValueError('GeoJSON has too many coordinates')
                        coords = np.asarray(ring, dtype=float)
                        if (coords.ndim != 2 or coords.shape[1] < 2 or len(coords) < 4
                                or not np.isfinite(coords).all()
                                or not np.array_equal(coords[0], coords[-1])):
                            raise ValueError('GeoJSON needs closed longitude/latitude rings in degrees')
                        outside = (np.abs(coords[:, 0]) > 180) | (np.abs(coords[:, 1]) > 90)
                        if outside.any():
                            if found is not None and not found.geographic:
                                raise ValueError('GeoJSON needs closed longitude/latitude rings in degrees')
                            x, y = coords[int(np.argmax(outside)), :2]
                            raise crs_module.not_degrees(found, float(x), float(y))
                        # A ring that crosses the antimeridian is read unwrapped
                        # and folded back onto the sheet below, so an island on
                        # 180 degrees is not a band round the world. One that
                        # goes once round the globe without saying how it closes
                        # is closed through the pole on its side of the equator.
                        lon, lat = crs_module.unwrap_longitudes(coords[:, 0]), coords[:, 1]
                        if abs(crs_module.turns_round_pole(lon)) == 1:
                            lon, lat, _index = crs_module.close_round_pole(
                                lon, lat, 90.0 if float(np.mean(lat)) >= 0 else -90.0)
                        xy = np.column_stack(((lon + 180) / 360 * width - .5,
                                              (90 - lat) / 180 * height - .5))
                        if index == 0:
                            x0, y0 = np.ceil(xy.min(axis=0)).astype(int)
                            x1, y1 = np.floor(xy.max(axis=0)).astype(int)
                            y0, y1 = max(0, y0), min(height - 1, y1)
                            bounds = (x0, y0, x1, y1)
                            polygon_mask = np.ones((max(0, y1 - y0 + 1), max(0, x1 - x0 + 1)),
                                                   dtype=bool)
                            shifts = (0,)
                        else:
                            # A hole may be unwrapped onto the other side of the
                            # antimeridian from its outline.
                            shifts = [shift for shift in (-width, 0, width)
                                      if xy[:, 0].min() + shift <= bounds[2]
                                      and xy[:, 0].max() + shift >= bounds[0]]
                        inside = np.zeros(polygon_mask.shape, dtype=bool)
                        for shift in shifts:
                            inside |= ring_cells(xy + (shift, 0), bounds)
                        polygon_mask &= ~inside if index else inside
                    x0, y0, x1, y1 = bounds
                    rows = layers[side][y0:y1+1]
                    columns = np.arange(x0, x1 + 1) % width
                    for start in range(0, len(columns), width):
                        part = columns[start:start + width]
                        rows[:, part] |= polygon_mask[:, start:start + width]
                    counts[side] += 1
            elif kind not in {'Point', 'MultiPoint', 'LineString', 'MultiLineString'}:
                raise ValueError('Unsupported GeoJSON geometry')

        geometry(document)
        if not any(counts.values()):
            raise ValueError('GeoJSON needs Polygon or MultiPolygon land outlines; points and lines alone cannot define terrain')
        mask = (layers[''] & ~layers['lake'] if counts['']
                else ~(layers['lake'] | layers['sea']))
        return np.asarray(mask, dtype=float), {
            'water': counts['lake'] + counts['sea'],
            'crs': found.summary() if found is not None else None}
    except (TypeError, KeyError, UnicodeError, json.JSONDecodeError, RecursionError, OverflowError) as exc:
        raise ValueError(f'Could not read GeoJSON: {exc}') from exc


def mesh_triangles(data: bytes, extension: str):
    try:
        if extension == '.stl' and len(data) >= 84:
            count = struct.unpack_from('<I', data, 80)[0]
            if len(data) == 84 + count * 50:
                if count > MAX_TRIANGLES:
                    raise ValueError('Mesh exceeds 300,000 triangles')
                dtype = np.dtype([('normal', '<f4', (3,)), ('vertices', '<f4', (3, 3)), ('attribute', '<u2')])
                triangles = np.frombuffer(data, dtype=dtype, offset=84)['vertices'].astype(float)
                return _validate_triangles(triangles)
        text = data.decode('utf-8-sig')
        vertices, faces = [], []
        for line in text.splitlines():
            parts = line.partition('#')[0].split()
            if not parts:
                continue
            if (extension == '.obj' and parts[0] == 'v') or (extension == '.stl' and parts[0] == 'vertex'):
                if len(parts) < 4:
                    raise ValueError('Mesh vertex needs X, Y and Z')
                vertices.append([float(v) for v in parts[1:4]])
                if len(vertices) > MAX_VERTICES:
                    raise ValueError('Mesh has too many vertices')
            elif extension == '.obj' and parts[0] == 'f':
                if len(parts) - 3 + len(faces) > MAX_TRIANGLES:
                    raise ValueError('Mesh exceeds 300,000 triangles')
                indices = [int(part.split('/')[0]) for part in parts[1:]]
                if len(indices) < 3 or any(i == 0 or i > len(vertices) or i < -len(vertices) for i in indices):
                    raise ValueError('OBJ face refers to an invalid vertex')
                indices = [i - 1 if i > 0 else len(vertices) + i for i in indices]
                for i in range(1, len(indices) - 1):
                    faces.append([indices[0], indices[i], indices[i + 1]])
                if len(faces) > MAX_TRIANGLES:
                    raise ValueError('Mesh exceeds 300,000 triangles')
        if extension == '.obj':
            triangles = np.asarray(vertices, dtype=float)[np.asarray(faces, dtype=int)] if faces else np.empty((0, 3, 3))
        else:
            triangles = np.asarray(vertices, dtype=float).reshape(-1, 3, 3)
        return _validate_triangles(triangles)
    except (UnicodeError, IndexError, OverflowError) as exc:
        raise ValueError(f'Could not read terrain mesh: {exc}') from exc


def _validate_triangles(triangles):
    if not len(triangles) or len(triangles) > MAX_TRIANGLES or not np.isfinite(triangles).all():
        raise ValueError('Mesh must contain 1–300,000 finite triangles')
    if np.max(np.abs(triangles)) > 1e12:
        raise ValueError('Mesh coordinates are too large')
    return triangles


def mesh_field(data: bytes, extension: str, width=512):
    triangles = mesh_triangles(data, extension)
    lo, hi = triangles.min(axis=(0, 1)), triangles.max(axis=(0, 1))
    span = hi - lo
    if min(span[:2]) <= 0:
        raise ValueError('Terrain mesh needs a surface in X/Y with Z as elevation')
    height = max(8, min(512, round(width * span[1] / span[0])))
    field = np.full((height, width), -np.inf)
    work = 0
    for triangle in triangles:
        p = triangle.copy()
        p[:, 0] = (p[:, 0] - lo[0]) / span[0] * (width - 1)
        p[:, 1] = (hi[1] - p[:, 1]) / span[1] * (height - 1)
        a, b, c = p
        determinant = (b[1] - c[1]) * (a[0] - c[0]) + (c[0] - b[0]) * (a[1] - c[1])
        if abs(determinant) < 1e-12:
            continue
        x0, y0 = np.maximum(0, np.floor(p[:, :2].min(axis=0)).astype(int))
        x1, y1 = np.minimum([width - 1, height - 1], np.ceil(p[:, :2].max(axis=0)).astype(int))
        work += (x1 - x0 + 1) * (y1 - y0 + 1)
        if work > 30_000_000:
            raise ValueError('Mesh has too many overlapping faces; simplify the terrain before importing')
        y, x = np.mgrid[y0:y1+1, x0:x1+1]
        u = ((b[1]-c[1])*(x-c[0]) + (c[0]-b[0])*(y-c[1])) / determinant
        v = ((c[1]-a[1])*(x-c[0]) + (a[0]-c[0])*(y-c[1])) / determinant
        inside = (u >= -1e-8) & (v >= -1e-8) & (u+v <= 1+1e-8)
        z = u*a[2] + v*b[2] + (1-u-v)*c[2]
        region = field[y0:y1+1, x0:x1+1]
        np.maximum(region, np.where(inside, z, -np.inf), out=region)
    if not np.isfinite(field).any():
        raise ValueError('Mesh has no terrain surface facing the Z axis')
    field[~np.isfinite(field)] = min(-1., float(lo[2]))
    return field


def mesh_sample_width(elevation, detail='full'):
    """How many columns an export at ``detail`` will sample.

    The answer is the world's own width for `full`, so the mesh carries the
    terrain the simulation solved rather than a tenth of it.
    """
    elevation = np.asarray(elevation)
    if elevation.ndim != 2:
        raise ValueError('Saved terrain must be a 2D elevation grid')
    w = elevation.shape[1]
    if detail not in MESH_DETAIL:
        raise ValueError(
            f"Choose a mesh detail of {', '.join(sorted(MESH_DETAIL))}")
    share = MESH_DETAIL[detail]
    width = int(share) if share > 1 else max(2, round(w * share))
    return max(2, min(w, width))


def mesh_plan(elevation, detail='full'):
    """What an export would cost, before anyone waits for it."""
    elevation = np.asarray(elevation)
    height, width = elevation.shape
    columns = mesh_sample_width(elevation, detail)
    rows = max(2, round(columns * height / width))
    triangles = 2 * (columns - 1) * (rows - 1)
    return {
        'detail': detail,
        'samples': [columns, rows],
        'grid': [width, height],
        'cell_share': round(columns * rows / float(width * height), 4),
        'vertices': columns * rows,
        'triangles': triangles,
        # Binary STL is a fixed 50 bytes a triangle plus an 84-byte header;
        # OBJ text measures close enough to the same for a warning.
        'bytes': 84 + triangles * 50,
        'within_limit': triangles <= MAX_EXPORT_TRIANGLES,
    }


def _sheet_surface(rows, cols, elevation, grid):
    """Sample flat terrain at cell centres and omit quads spanning the void."""
    h, w = elevation.shape
    if (h, w) != grid.inside.shape:
        raise ValueError('Saved terrain and sheet outline must use the same grid')
    x, y = np.meshgrid(grid.x_km[cols] + grid.width_km / 2, grid.y_km[rows] + grid.height_km / 2)
    vertices = np.column_stack((1000 * x.ravel(), 1000 * y.ravel(), elevation[np.ix_(rows, cols)].ravel()))
    faces = _grid_faces(len(rows), len(cols))
    if grid.inside.all():
        return vertices, faces

    # Count outside cells over each sampled quad, including between its
    # four corners. A lower detail must never stitch across a narrow gap.
    void = np.pad(~grid.inside, ((1, 0), (1, 0))).cumsum(0, dtype=np.int32).cumsum(1, dtype=np.int32)
    north, south = rows[:-1], rows[1:] + 1
    west, east = cols[:-1], cols[1:] + 1
    count = (void[np.ix_(south, east)] - void[np.ix_(north, east)]
             - void[np.ix_(south, west)] + void[np.ix_(north, west)])
    keep = (count == 0).ravel()
    faces = faces[np.tile(keep, 2)]
    if not faces.size:
        raise ValueError('No terrain faces fit inside the sheet at this detail')
    used, indices = np.unique(faces.ravel(), return_inverse=True)
    return vertices[used], indices.reshape(faces.shape)


def _sheet_metres(radius_km, grid=None):
    """The surface's width and height in metres: the world's own equator and
    meridian, or a drawing's with no radius yet, taken as the Earth's."""
    if grid is not None:
        return grid.width_km * 1000, grid.height_km * 1000
    width = 2.0 * np.pi * float(radius_km) * 1000.0 if radius_km else 40_000_000.0
    return width, width / 2.0


def terrain_mesh(elevation, width=None, detail='full', *, grid=None, radius_km=None):
    elevation = np.asarray(elevation, dtype=float)
    if elevation.ndim != 2 or min(elevation.shape) < 2 or not np.isfinite(elevation).all():
        raise ValueError('Saved terrain must be a finite 2D elevation grid')
    h, w = elevation.shape
    if width is None:
        width = mesh_sample_width(elevation, detail)
    rows_wanted = max(2, round(width * h / w))
    if 2 * (min(w, width) - 1) * (min(h, rows_wanted) - 1) > MAX_EXPORT_TRIANGLES:
        raise ValueError(
            'That mesh would exceed '
            f'{MAX_EXPORT_TRIANGLES:,} triangles. Choose a lower detail.')
    cols = np.unique(np.linspace(0, w-1, min(w, width)).round().astype(int))
    rows = np.unique(np.linspace(0, h-1, min(h, max(2, round(width*h/w)))).round().astype(int))
    if grid is not None:
        return _sheet_surface(rows, cols, elevation, grid)
    # Flat equirectangular terrain in metres, each height at the middle of its
    # cell. No extra simulation detail is invented.
    across, up = _sheet_metres(radius_km)
    x, y = np.meshgrid((cols + .5) / w * across, (1 - (rows + .5) / h) * up)
    vertices = np.column_stack((x.ravel(), y.ravel(), elevation[np.ix_(rows, cols)].ravel()))
    return vertices, _grid_faces(*x.shape)


#: A printable solid: the world's relief on a base, sized in millimetres.
#: Bounds are what a desktop printer and slicer can take, not taste.
PRINT_LIMITS = {
    'width_mm': (50.0, 500.0),
    'relief_mm': (1.0, 60.0),
    'base_mm': (1.0, 20.0),
}
PRINT_DEFAULTS = {'width_mm': 200.0, 'relief_mm': 12.0, 'base_mm': 3.0, 'sea': 'flat'}
PRINT_SEAS = ('flat', 'floor')


def print_settings(values=None):
    """Checked print settings; a value out of range is refused by name."""
    values = dict(values or {})
    out = dict(PRINT_DEFAULTS)
    names = {'width_mm': 'Model width', 'relief_mm': 'Relief height', 'base_mm': 'Base thickness'}
    for key, (low, high) in PRINT_LIMITS.items():
        if values.get(key) in (None, ''):
            continue
        try:
            number = float(values[key])
        except (TypeError, ValueError):
            raise ValueError(f'{names[key]} must be a number of millimetres') from None
        if not np.isfinite(number) or not low <= number <= high:
            raise ValueError(f'{names[key]} must be between {low:g} and {high:g} mm')
        out[key] = number
    sea = values.get('sea') or out['sea']
    if sea not in PRINT_SEAS:
        raise ValueError('Choose a flat sea or the sea floor')
    out['sea'] = sea
    return out


def _sample(elevation, detail):
    h, w = elevation.shape
    width = mesh_sample_width(elevation, detail)
    cols = np.unique(np.linspace(0, w-1, min(w, width)).round().astype(int))
    rows = np.unique(np.linspace(0, h-1, min(h, max(2, round(width*h/w)))).round().astype(int))
    return rows, cols


def _grid_faces(nh, nw):
    """Two upward triangles per quad of an nh x nw vertex grid, row 0 north."""
    a = (np.arange(nh - 1)[:, None] * nw + np.arange(nw - 1)[None, :]).ravel()
    return np.concatenate([np.column_stack((a, a + nw, a + 1)),
                           np.column_stack((a + 1, a + nw, a + nw + 1))])


def print_mesh(elevation, land=None, radius_km=6371.0, detail='half', settings=None):
    """A closed, outward-facing solid of the terrain for 3D printing.

    The top is the sampled relief scaled so its lowest printed point sits
    ``base_mm`` above the bed and its highest ``relief_mm`` above that; four
    walls close it down to a flat bottom. A flat sea prints the ocean as the
    plate the continents stand on, which is how a relief globe is usually
    printed; ``floor`` keeps the sea floor. True vertical scale on a map a
    hand across is a twentieth of a millimetre for Everest, so the result
    reports the exaggeration it used rather than pretending to none.
    """
    cfg = print_settings(settings)
    elevation = np.asarray(elevation, dtype=float)
    if elevation.ndim != 2 or min(elevation.shape) < 2 or not np.isfinite(elevation).all():
        raise ValueError('Saved terrain must be a finite 2D elevation grid')
    h, w = elevation.shape
    rows, cols = _sample(elevation, detail)
    nh, nw = len(rows), len(cols)
    ring_count = 2 * (nw + nh) - 4
    triangles = 2 * (nw - 1) * (nh - 1) + 3 * ring_count
    if triangles > MAX_EXPORT_TRIANGLES:
        raise ValueError(
            f'That mesh would exceed {MAX_EXPORT_TRIANGLES:,} triangles. Choose a lower detail.')
    surface = elevation[np.ix_(rows, cols)]
    if cfg['sea'] == 'flat':
        ocean = (~np.asarray(land, dtype=bool)[np.ix_(rows, cols)]) if land is not None else surface < 0
        surface = np.where(ocean, 0.0, surface)
    low, high = float(surface.min()), float(surface.max())
    span = max(high - low, 1e-6)
    width_mm = cfg['width_mm']
    depth_mm = width_mm * h / w
    x, y = np.meshgrid(cols / max(w - 1, 1) * width_mm, (1 - rows / max(h - 1, 1)) * depth_mm)
    z = cfg['base_mm'] + (surface - low) / span * cfg['relief_mm']
    top = np.column_stack((x.ravel(), y.ravel(), z.ravel()))
    # The boundary ring, anticlockwise seen from above: east along the south
    # edge, north up the east edge, west along the north edge, south down the
    # west edge. Each wall quad is outward-facing for that order.
    index = np.arange(nh * nw).reshape(nh, nw)
    ring = np.concatenate([index[-1, :], index[-2::-1, -1], index[0, -2::-1], index[1:-1, 0]])
    bottom = top[ring].copy()
    bottom[:, 2] = 0.0
    centre = np.array([[width_mm / 2.0, depth_mm / 2.0, 0.0]])
    vertices = np.concatenate([top, bottom, centre])
    base = len(top)
    k = np.arange(ring_count)
    t0, t1 = ring[k], ring[(k + 1) % ring_count]
    b0, b1 = base + k, base + (k + 1) % ring_count
    middle = base + ring_count
    faces = np.concatenate([
        _grid_faces(nh, nw),
        np.column_stack((t0, b0, b1)), np.column_stack((t0, b1, t1)),
        np.column_stack((np.full(ring_count, middle), b1, b0)),
    ]).astype(np.int64)
    true_mm_per_m = width_mm / (2.0 * np.pi * float(radius_km) * 1000.0)
    exaggeration = cfg['relief_mm'] / (span * true_mm_per_m)
    report = {
        **cfg, 'detail': detail, 'samples': [nw, nh], 'triangles': int(len(faces)),
        'size_mm': [round(width_mm, 1), round(depth_mm, 1), round(cfg['base_mm'] + cfg['relief_mm'], 1)],
        'relief_m': [round(low), round(high)], 'vertical_exaggeration': round(float(exaggeration)),
    }
    return vertices, faces, report


def _encode(vertices, faces, kind, header):
    if kind == 'obj':
        output = io.StringIO()
        output.write(f'# {header}\n')
        np.savetxt(output, vertices, fmt='v %.9g %.9g %.9g')
        np.savetxt(output, faces + 1, fmt='f %d %d %d')
        return output.getvalue().encode()
    triangles = vertices[faces]
    normals = np.cross(triangles[:, 1]-triangles[:, 0], triangles[:, 2]-triangles[:, 0])
    normals /= np.maximum(np.linalg.norm(normals, axis=1, keepdims=True), 1e-30)
    dtype = np.dtype([('normal', '<f4', (3,)), ('vertices', '<f4', (3, 3)), ('attribute', '<u2')])
    records = np.zeros(len(faces), dtype=dtype)
    records['normal'], records['vertices'] = normals, triangles
    return header.encode('ascii', 'replace')[:80].ljust(80, b'\0') + struct.pack('<I', len(faces)) + records.tobytes()


def mesh_bytes(elevation, kind: str, detail: str = 'full', *, grid=None, radius_km=None):
    if kind not in {'obj', 'stl'}:
        raise ValueError('Choose OBJ or STL')
    vertices, faces = terrain_mesh(elevation, detail=detail, grid=grid, radius_km=radius_km)
    header = ('CartoVox terrain: X east, Y north, Z up; metres; open surface' if kind == 'obj'
              else 'CartoVox terrain; metres; X east Y north Z up; open surface')
    return _encode(vertices, faces, kind, header)


#: The widest texture a GLB carries. 8,192 px is what engines and Blender
#: take without complaint; a Full world's relief sheet is already that wide.
GLB_TEXTURE_WIDTH = 8192


def _vertex_normals(positions, faces):
    face = np.cross(positions[faces[:, 1]] - positions[faces[:, 0]],
                    positions[faces[:, 2]] - positions[faces[:, 0]])
    normals = np.zeros_like(positions)
    for corner in range(3):
        np.add.at(normals, faces[:, corner], face)
    length = np.linalg.norm(normals, axis=1, keepdims=True)
    normals /= np.where(length > 0, length, 1.0)
    normals[length[:, 0] == 0] = (0.0, 1.0, 0.0)
    return normals


def glb_bytes(elevation, detail: str = 'full', texture: bytes | None = None, *, grid=None,
              radius_km=None):
    """The terrain as binary glTF 2.0, textured with the relief sheet if given.

    Same grid and metres as the STL/OBJ surface, turned to glTF's axes (X
    east, Y up, Z south) and centred on the sheet's middle so a viewer frames
    it. ``texture`` is JPEG bytes of a whole-world equirectangular sheet; the
    UVs lay it exactly over the grid.
    """
    vertices, faces = terrain_mesh(elevation, detail=detail, grid=grid, radius_km=radius_km)
    x, y, z = vertices[:, 0], vertices[:, 1], vertices[:, 2]
    width, height = _sheet_metres(radius_km, grid)
    positions = np.column_stack((x - width / 2, z, height / 2 - y))
    normals = _vertex_normals(positions, faces).astype('<f4')
    uvs = np.column_stack((x / width, 1.0 - y / height)).astype('<f4')
    positions = positions.astype('<f4')
    indices = faces.astype('<u4').ravel()

    blobs, views = [], []
    offset = 0
    for data, target in ((positions.tobytes(), 34962), (normals.tobytes(), 34962),
                         (uvs.tobytes(), 34962), (indices.tobytes(), 34963),
                         (texture or b'', None)):
        if target is None and not data:
            continue
        view = {'buffer': 0, 'byteOffset': offset, 'byteLength': len(data)}
        if target is not None:
            view['target'] = target
        views.append(view)
        pad = (-len(data)) % 4
        blobs.append(data + b'\0' * pad)
        offset += len(data) + pad
    binary = b''.join(blobs)
    count = len(positions)
    material = {'name': 'Relief', 'doubleSided': True,
                'pbrMetallicRoughness': {'metallicFactor': 0.0, 'roughnessFactor': 1.0}}
    document = {
        'asset': {'version': '2.0', 'generator': 'CartoVox',
                  'extras': {'units': 'metres', 'axes': 'X east, Y up, Z south',
                             'origin': 'centre of the world sheet',
                             'relief': 'true scale, not exaggerated'}},
        'scene': 0, 'scenes': [{'nodes': [0]}],
        'nodes': [{'mesh': 0, 'name': 'Terrain'}],
        'meshes': [{'name': 'Terrain', 'primitives': [{
            'attributes': {'POSITION': 0, 'NORMAL': 1, 'TEXCOORD_0': 2},
            'indices': 3, 'material': 0, 'mode': 4}]}],
        'materials': [material],
        'buffers': [{'byteLength': len(binary)}],
        'bufferViews': views,
        'accessors': [
            {'bufferView': 0, 'componentType': 5126, 'count': count, 'type': 'VEC3',
             'min': positions.min(axis=0).astype(float).tolist(),
             'max': positions.max(axis=0).astype(float).tolist()},
            {'bufferView': 1, 'componentType': 5126, 'count': count, 'type': 'VEC3'},
            {'bufferView': 2, 'componentType': 5126, 'count': count, 'type': 'VEC2'},
            {'bufferView': 3, 'componentType': 5125, 'count': int(indices.size),
             'type': 'SCALAR'},
        ],
    }
    if texture:
        material['pbrMetallicRoughness']['baseColorTexture'] = {'index': 0}
        document['samplers'] = [{'magFilter': 9729, 'minFilter': 9987,
                                 'wrapS': 33071, 'wrapT': 33071}]
        document['images'] = [{'bufferView': 4, 'mimeType': 'image/jpeg'}]
        document['textures'] = [{'sampler': 0, 'source': 0}]
    else:
        material['pbrMetallicRoughness']['baseColorFactor'] = [0.62, 0.58, 0.48, 1.0]
    text = json.dumps(document, separators=(',', ':')).encode('utf-8')
    text += b' ' * ((-len(text)) % 4)
    total = 12 + 8 + len(text) + 8 + len(binary)
    return (struct.pack('<4sII', b'glTF', 2, total)
            + struct.pack('<I4s', len(text), b'JSON') + text
            + struct.pack('<I4s', len(binary), b'BIN\0') + binary)


def _relief_texture(world_dir: str) -> bytes | None:
    """The clean relief sheet as JPEG, or nothing if the world has none."""
    try:
        from PIL import Image
        from .interactive_map import _sheet
        sheet, _relative = _sheet(world_dir, 'relief', max_width=GLB_TEXTURE_WIDTH)
        stream = io.BytesIO()
        sheet.convert('RGB').save(stream, format='JPEG', quality=90)
        return stream.getvalue()
    except (OSError, ValueError, KeyError, FileNotFoundError, ImportError):
        return None


def print_bytes(elevation, kind: str, land=None, radius_km=6371.0, detail='half', settings=None):
    if kind not in {'obj', 'stl'}:
        raise ValueError('Choose OBJ or STL')
    vertices, faces, report = print_mesh(elevation, land, radius_km, detail, settings)
    size = 'x'.join(f'{value:g}' for value in report['size_mm'])
    header = (f"CartoVox print; mm; {size}; {report['vertical_exaggeration']}x vertical; "
              f"{report['sea']} sea; solid")
    return _encode(vertices, faces, kind, header), report


def globe_bytes(elevation, kind: str, land=None, radius_km=6371.0, detail='half', settings=None):
    """The world as a printable globe (world/print_globe.py), encoded.

    ``detail`` picks how many samples run round the equator, as it picks how
    many run across a flat print.
    """
    from .print_globe import globe_header, globe_mesh
    if kind not in {'obj', 'stl'}:
        raise ValueError('Choose OBJ or STL')
    columns = mesh_sample_width(elevation, detail)
    vertices, faces, report = globe_mesh(elevation, land, radius_km, columns, settings)
    report['detail'] = detail
    return _encode(vertices, faces, kind, globe_header(report)), report


def export_mesh(world_dir: str, kind: str, detail: str = 'full', printed=None):
    """Write the terrain mesh under ``exports/``; ``printed`` asks for a solid."""
    report = None
    if kind == 'glb' and printed is not None:
        raise ValueError('A printable solid is STL or OBJ')
    with np.load(os.path.join(world_dir, 'world_data.npz'), allow_pickle=False) as saved:
        # The terrain as it is seen: an ice sheet stands at its surface
        # (world/ice_sheets.py), as the relief sheet draping a glTF shows it.
        elevation = saved['elevation']
        if 'ice_thickness_m' in saved.files:
            from .ice_sheets import ice_surface
            elevation = ice_surface(elevation, saved['land'] if 'land' in saved.files else elevation > 0,
                                    saved['ice_thickness_m'])
        from .grid_for import world_config
        from .planar_grid import saved_planar_grid
        config = world_config(world_dir) or {}
        grid = None
        if config.get('world_shape') == 'flat':
            if printed is not None:
                raise ValueError('Choose an open terrain surface for this flat world')
            h, w = elevation.shape
            grid = saved_planar_grid(config, w, h, inside=saved.get('flat_inside'))
        try:
            radius = float(config.get('radius_km') or 6371.0)
        except (ValueError, TypeError):
            radius = 6371.0
        if kind == 'glb':
            data = glb_bytes(elevation, detail, _relief_texture(world_dir), grid=grid, radius_km=radius)
        elif printed is None:
            data = mesh_bytes(elevation, kind, detail, grid=grid, radius_km=radius)
        else:
            land = saved['land'] if 'land' in saved.files else None
            shape = printed.get('shape') or 'flat'
            if shape not in ('flat', 'globe'):
                raise ValueError('Choose a flat print or a globe')
            build = globe_bytes if shape == 'globe' else print_bytes
            data, report = build(elevation, kind, land, radius, detail, printed)
    directory = os.path.join(world_dir, 'exports')
    os.makedirs(directory, exist_ok=True)
    # The detail is in the filename: two exports of the same world at
    # different detail are different files, not one that silently changed.
    suffix = '' if detail == 'full' else f'-{detail}'
    if report is not None and report.get('shape') == 'globe':
        halves = '-halves' if report['split'] == 'halves' else ''
        suffix = f"-globe-{report['diameter_mm']:g}mm-{report['body']}{halves}{suffix}"
    elif report is not None:
        suffix = f"-print-{report['width_mm']:g}mm{suffix}"
    target = os.path.join(directory, f'terrain{suffix}.{kind}')
    fd, temporary = tempfile.mkstemp(dir=directory, suffix='.tmp')
    try:
        with os.fdopen(fd, 'wb') as stream:
            stream.write(data)
        replace_file(temporary, target)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
    return target


def land_features(land):
    """Land as traced coastlines, with lakes and inland seas as holes.

    This used to emit one axis-aligned rectangle per run of wet cells -- 8,899
    of them for a single Quick world. Each was accurate and the set was
    useless: a staircase rather than a coastline, with no islands or lakes as
    such. `world.coastline` traces the line the simulation solved for instead.
    """
    from .coastline import land_feature
    return land_feature(land)

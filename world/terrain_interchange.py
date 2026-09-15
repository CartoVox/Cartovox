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
from matplotlib.path import Path as PolygonPath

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


def geojson_field(data: bytes, width=1024, height=512):
    try:
        document = json.loads(data)
        mask = np.zeros((height, width), dtype=bool)
        work = 0
        count = 0
        points_count = 0

        def geometry(item, depth=0):
            nonlocal count, points_count, work
            if depth > 16 or not isinstance(item, dict):
                raise ValueError('Invalid or excessively nested GeoJSON')
            kind = item.get('type')
            if kind in {'FeatureCollection', 'GeometryCollection'}:
                for child in item.get('features' if kind == 'FeatureCollection' else 'geometries', []):
                    geometry(child, depth + 1)
            elif kind == 'Feature':
                if item.get('geometry') is not None:
                    geometry(item['geometry'], depth + 1)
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
                                or not np.array_equal(coords[0], coords[-1])
                                or np.any(np.abs(coords[:, 0]) > 180)
                                or np.any(np.abs(coords[:, 1]) > 90)):
                            raise ValueError('GeoJSON needs closed longitude/latitude rings in degrees')
                        # RFC 7946 polygons that cross the seam should be split there.
                        xy = np.column_stack(((coords[:, 0] + 180) / 360 * width - .5,
                                              (90 - coords[:, 1]) / 180 * height - .5))
                        if index == 0:
                            x0, y0 = np.maximum(0, np.ceil(xy.min(axis=0)).astype(int))
                            x1, y1 = np.minimum([width-1, height-1], np.floor(xy.max(axis=0)).astype(int))
                            bounds = (x0, y0, x1, y1)
                            y, x = np.mgrid[y0:y1+1, x0:x1+1]
                            samples = np.column_stack((x.ravel(), y.ravel()))
                            polygon_mask = np.ones(x.shape, dtype=bool)
                        work += len(samples) * len(coords)
                        if work > 100_000_000:
                            raise ValueError('GeoJSON is too complex; simplify the land outlines first')
                        inside = PolygonPath(xy).contains_points(samples).reshape(polygon_mask.shape)
                        polygon_mask &= ~inside if index else inside
                    x0, y0, x1, y1 = bounds
                    mask[y0:y1+1, x0:x1+1] |= polygon_mask
                    count += 1
            elif kind not in {'Point', 'MultiPoint', 'LineString', 'MultiLineString'}:
                raise ValueError('Unsupported GeoJSON geometry')

        geometry(document)
        if not count:
            raise ValueError('GeoJSON needs Polygon or MultiPolygon land outlines; points and lines alone cannot define terrain')
        return np.asarray(mask, dtype=float)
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


def terrain_mesh(elevation, width=None, detail='full'):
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
    # Flat equirectangular terrain in metres. No extra simulation detail is invented.
    x, y = np.meshgrid(cols / max(w-1, 1) * 40_000_000, (1-rows / max(h-1, 1)) * 20_000_000)
    vertices = np.column_stack((x.ravel(), y.ravel(), elevation[np.ix_(rows, cols)].ravel()))
    nh, nw = x.shape
    faces = []
    for r in range(nh-1):
        for c in range(nw-1):
            a = r*nw+c
            faces.extend(((a, a+nw, a+1), (a+1, a+nw, a+nw+1)))
    return vertices, np.asarray(faces, dtype=int)


def mesh_bytes(elevation, kind: str, detail: str = 'full'):
    if kind not in {'obj', 'stl'}:
        raise ValueError('Choose OBJ or STL')
    vertices, faces = terrain_mesh(elevation, detail=detail)
    if kind == 'obj':
        output = io.StringIO()
        output.write('# CartoVox terrain: X east, Y north, Z up; metres; open surface\n')
        np.savetxt(output, vertices, fmt='v %.9g %.9g %.9g')
        np.savetxt(output, faces + 1, fmt='f %d %d %d')
        data = output.getvalue().encode()
    else:
        triangles = vertices[faces]
        normals = np.cross(triangles[:, 1]-triangles[:, 0], triangles[:, 2]-triangles[:, 0])
        normals /= np.maximum(np.linalg.norm(normals, axis=1, keepdims=True), 1e-30)
        dtype = np.dtype([('normal', '<f4', (3,)), ('vertices', '<f4', (3, 3)), ('attribute', '<u2')])
        records = np.zeros(len(faces), dtype=dtype)
        records['normal'], records['vertices'] = normals, triangles
        data = b'CartoVox terrain; metres; X east Y north Z up; open surface'.ljust(80, b'\0') + struct.pack('<I', len(faces)) + records.tobytes()
    return data


def export_mesh(world_dir: str, kind: str, detail: str = 'full'):
    with np.load(os.path.join(world_dir, 'world_data.npz'), allow_pickle=False) as saved:
        data = mesh_bytes(saved['elevation'], kind, detail)
    directory = os.path.join(world_dir, 'exports')
    os.makedirs(directory, exist_ok=True)
    # The detail is in the filename: two exports of the same world at
    # different detail are different files, not one that silently changed.
    suffix = '' if detail == 'full' else f'-{detail}'
    target = os.path.join(directory, f'terrain{suffix}.{kind}')
    fd, temporary = tempfile.mkstemp(dir=directory, suffix='.tmp')
    try:
        with os.fdopen(fd, 'wb') as stream:
            stream.write(data)
        os.replace(temporary, target)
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

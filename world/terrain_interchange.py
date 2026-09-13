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

MAX_TRIANGLES = 300_000
MAX_VERTICES = 900_000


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


def terrain_mesh(elevation, width=256):
    elevation = np.asarray(elevation, dtype=float)
    if elevation.ndim != 2 or min(elevation.shape) < 2 or not np.isfinite(elevation).all():
        raise ValueError('Saved terrain must be a finite 2D elevation grid')
    h, w = elevation.shape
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


def mesh_bytes(elevation, kind: str):
    if kind not in {'obj', 'stl'}:
        raise ValueError('Choose OBJ or STL')
    vertices, faces = terrain_mesh(elevation)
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


def export_mesh(world_dir: str, kind: str):
    with np.load(os.path.join(world_dir, 'world_data.npz'), allow_pickle=False) as saved:
        data = mesh_bytes(saved['elevation'], kind)
    directory = os.path.join(world_dir, 'exports')
    os.makedirs(directory, exist_ok=True)
    target = os.path.join(directory, f'terrain.{kind}')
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
    """Lossless cell-edge land polygons, merged horizontally per row."""
    land = np.asarray(land, dtype=bool)
    h, w = land.shape
    polygons = []
    for row in range(h):
        edges = np.diff(np.r_[False, land[row], False].astype(int))
        for left, right in zip(np.flatnonzero(edges == 1), np.flatnonzero(edges == -1)):
            west, east = -180 + left/w*360, -180 + right/w*360
            north, south = 90-row/h*180, 90-(row+1)/h*180
            polygons.append([[[west, south], [east, south], [east, north], [west, north], [west, south]]])
    return {'type': 'Feature', 'properties': {'type': 'Land', 'name': 'Land outlines'},
            'geometry': {'type': 'MultiPolygon', 'coordinates': polygons}}

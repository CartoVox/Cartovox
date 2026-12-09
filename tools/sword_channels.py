"""Cut a downstream forest at each shipping grid from published SWORD v17b reaches.

The GeoPackage geometry is ordered from mouth to head. Downstream reach IDs
join adjacent geometries, including reaches through lakes. At subcell bends
several nodes may occupy the same grid cell. Build from the outlet upstream
so revisiting a cell cannot leave a cycle. A shared cell keeps the course of
the larger drainage basin. Requires only the development cutter's NumPy.
"""

import heapq
import json
from pathlib import Path
import shutil
import sqlite3
import struct
import tempfile
import zipfile

import numpy as np

ARCHIVE = "SWORD_v17b_gpkg.zip"
URL = "https://zenodo.org/records/15299138/files/" + ARCHIVE


def points(blob):
    if blob[:2] != b"GP" or blob[3] != 3 or struct.unpack_from("<BI", blob, 40) != (1, 2):
        raise ValueError("Expected a WGS84 XY LineString in the SWORD GeoPackage")
    return np.frombuffer(blob, "<f8", offset=49).reshape(-1, 2)


def footprint(xy, h):
    """Ordered cells of a polyline, preserving the local step across the dateline."""
    w = 2 * h
    rows = np.clip(((90 - xy[:, 1]) * h / 180).astype(int), 0, h - 1)
    cols = ((180 + xy[:, 0]) * w / 360).astype(int) % w
    cells = rows * w + cols
    cells = cells[np.r_[True, np.diff(cells) != 0]]
    if len(cells) < 2:
        return cells
    row, col = np.divmod(cells, w)
    dr, dc = np.diff(row), (np.diff(col) + h) % w - h
    gaps = np.maximum(abs(dr), abs(dc))
    if gaps.max() <= 1:
        return cells
    steps = [cells[0]]
    for r, c, dy, dx, n in zip(row, col, dr, dc, gaps):
        steps.extend((r + round(dy * i / n)) * w + (c + round(dx * i / n)) % w for i in range(1, n + 1))
    return steps


def read_reaches(path, h):
    reaches = {}
    with sqlite3.connect(path) as db:
        for rid, downstream, area, side, distance, blob in db.execute(
            "select reach_id, rch_id_dn, facc, main_side, dist_out, geom from reaches"
        ):
            reaches[rid] = (
                tuple(int(s) for s in str(downstream).split() if s.isdigit()),
                area,
                side,
                distance,
                footprint(points(blob), h),
            )
    return reaches


def network(reaches, h):
    """Choose one connected route per cell using the actual reach relationships."""
    w = 2 * h
    upstream = {}
    mouths = []
    for rid, (children, area, side, distance, path) in reaches.items():
        candidates = [ch for ch in children if ch in reaches and ch != rid]
        if candidates:
            # Main arm before a side channel, then the greatest contributing area.
            target = min(candidates, key=lambda i: (reaches[i][2] != 0, -reaches[i][1], i))
            upstream.setdefault(target, []).append(rid)
        else:
            mouths.append(rid)
    visited = set()
    receiver = np.full(w * h, -2, np.int32)

    def attach(cell, down):
        if receiver[cell] == -2:
            receiver[cell] = down

    for mouth in sorted(mouths, key=lambda rid: (reaches[rid][2] != 0, -reaches[rid][1], rid)):
        queue = [(-reaches[mouth][1], mouth, -1)]
        while queue:
            _, rid, anchor = heapq.heappop(queue)
            if rid in visited:
                continue
            visited.add(rid)
            path = reaches[rid][4]
            if anchor >= 0:
                # Most shared ends coincide. A paired short connector fills
                # just the interval between ends explicitly linked by SWORD.
                r, c = divmod(int(path[0]), w)
                y, x = divmod(anchor, w)
                dy, dx = r - y, (c - x + h) % w - h
                n = max(abs(dx), abs(dy))
                for i in range(1, n):
                    step = (y + round(dy * i / n)) * w + (x + round(dx * i / n)) % w
                    attach(step, anchor)
                    anchor = step
            for cell in path:
                cell = int(cell)
                attach(cell, anchor)
                anchor = cell
            for parent in upstream.get(rid, ()):
                heapq.heappush(queue, (-reaches[parent][1], parent, anchor))
    return receiver


def encode(receiver, h):
    w = 2 * h
    cells = np.flatnonzero(receiver >= 0)
    dst = receiver[cells]
    dy, dx = dst // w - cells // w, (dst % w - cells % w + h) % w - h
    if np.any(np.maximum(abs(dx), abs(dy)) != 1):
        raise ValueError("Non-neighbouring SWORD channel step")
    codes = np.where(receiver == -1, 0, -1).astype(np.int8)
    codes[cells] = 1 + (dy + 1) * 3 + dx + 1
    return codes.reshape(h, w)


def arm_edges(path, height):
    """Retain downstream crossings and widths of individual mapped coastal arms."""
    edges = {}
    with sqlite3.connect(path) as db:
        for geom, area, width in db.execute(
            "select geom,facc,width from reaches where facc>1000 and dist_out<450000"
        ):
            cells = footprint(points(geom), height)
            for dst, src in zip(cells, cells[1:]):
                key = int(src), int(dst)
                edges[key] = max(edges.get(key, (0, 0)), (int(area), max(1, int(width))))
    return edges


def cut(archive, height=720, coast=None):
    tiers = (height, height // 2)
    outputs = {h: np.full((h, 2 * h), -1, np.int8) for h in tiers}
    edges = {h: {} for h in tiers}
    names = {"": 0}
    labels = {h: np.zeros(outputs[h].shape, np.uint16) for h in tiers}
    areas = {h: np.zeros(outputs[h].shape, np.float32) for h in tiers}
    with zipfile.ZipFile(archive) as source, tempfile.TemporaryDirectory(prefix="cvx-sword-") as scratch:
        for member in sorted(m for m in source.namelist() if m.startswith("gpkg/") and "_reaches_" in m):
            path = Path(scratch) / "reaches.gpkg"
            with source.open(member) as src, path.open("wb") as dst:
                shutil.copyfileobj(src, dst, 1024 * 1024)
            with sqlite3.connect(path) as db:
                for geom, label, area in db.execute(
                    "select geom,river_name,facc from reaches where river_name not in ('NODATA','') order by reach_id"
                ):
                    if not label or area <= 0:
                        continue
                    index = names.setdefault(label, len(names))
                    for h in tiers:
                        cs = np.asarray(footprint(points(geom), h))
                        use = cs[area > areas[h].ravel()[cs]]
                        areas[h].ravel()[use] = area
                        labels[h].ravel()[use] = index
            if coast is not None:
                coast.sample(path)
            for h in tiers:
                edges[h].update(arm_edges(path, h))
                packed = encode(network(read_reaches(path, h), h), h)
                outputs[h][packed >= 0] = packed[packed >= 0]
            path.unlink()
    result = {"sword_names": json.dumps(list(names), ensure_ascii=False)}
    for i, h in enumerate(tiers):
        prefix = "quick_" if i else ""
        result[prefix + "sword_labels"] = labels[h]
        result[prefix + "sword_flow"] = outputs[h]
        result[prefix + "sword_edges"] = np.array(
            [(*k, *v) for k, v in sorted(edges[h].items())], np.int32
        ).reshape(-1, 4)
    if coast is not None:
        result.update(coast.finish())
    return result

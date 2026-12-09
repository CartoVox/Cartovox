"""Compare the world's largest lakes to the independent HydroLAKES v1 shorelines.

Run with WORLD and the original HydroLAKES_polys_v10_shp.zip. The published
Lake_area field ranks all lakes, including the Caspian. Count the fraction
of each polygon, sampled at four times the world's resolution, that landed
on a saved lake cell. Polygon holes are dry. Shoreline area is weighted by
latitude. Lake IDs, names, reference area and coverage are printed for review.
"""
import argparse
import json
from pathlib import Path
import struct
import sys
import zipfile

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.river_atlas_reference import dbf_batches


def largest(stream):
    fields = {"Hylak_id", "Lake_name", "Lake_area", "Elevation"}
    top = []
    for begin, rows in dbf_batches(stream, fields):
        areas = rows["Lake_area"].astype(float)
        selected = np.argsort(areas)[-50:]
        for i in selected:
            top.append((areas[i], int(rows["Hylak_id"][i]), begin + int(i),
                        rows["Lake_name"][i].decode("latin1").strip(),
                        int(rows["Elevation"][i])))
        top = sorted(top, reverse=True)[:50]
    return top


def polygon_coverage(lake, rings):
    """Fractional land/water sampling in the lake's bounding box."""
    h, w = lake.shape
    scale = 4
    projected = []
    for points in rings:
        cells = np.empty_like(points)
        cells[:, 0] = (points[:, 0] + 180) * w / 360
        cells[:, 1] = (90 - points[:, 1]) * h / 180
        projected.append(cells)
    xy = np.concatenate(projected)
    x0, y0 = np.maximum(0, np.floor(xy.min(axis=0)).astype(int))
    x1, y1 = np.minimum((w, h), np.ceil(xy.max(axis=0)).astype(int))
    mask = np.zeros(((y1-y0)*scale, (x1-x0)*scale), np.uint8)
    if not mask.size:
        return 0.
    paths = [np.rint(((path - [x0, y0])*scale - .5)*256).astype(np.int32) for path in projected]
    cv2.fillPoly(mask, paths, 1, shift=8)
    coverage = mask.reshape(y1-y0, scale, x1-x0, scale).sum(axis=(1, 3))
    weights = np.cos(np.deg2rad(90 - (np.arange(y0, y1) + .5)*180/h))[:, None] * coverage
    return float((weights * lake[y0:y1, x0:x1]).sum() / weights.sum()) if weights.sum() else 0.


def measure(lake, archive):
    with zipfile.ZipFile(archive) as source:
        stem, = [name[:-4] for name in source.namelist() if name.lower().endswith(".dbf")]
        with source.open(stem + ".dbf") as stream:
            rows = largest(stream)
        index = np.frombuffer(source.read(stem + ".shx"), dtype=">i4", offset=100).reshape(-1, 2)
        results = []
        with source.open(stem + ".shp") as stream:
            for area, identifier, row, name, level in sorted(rows, key=lambda x: x[2]):
                offset, length = map(int, index[row])
                stream.seek(offset*2 + 8)
                record = stream.read(length*2)
                parts, count = struct.unpack_from("<ii", record, 36)
                starts = np.frombuffer(record, dtype="<i4", count=parts, offset=44)
                coords = np.frombuffer(record, dtype="<f8", count=count*2, offset=44+parts*4).reshape(-1, 2)
                fraction = polygon_coverage(lake, np.split(coords, starts[1:]))
                results.append(dict(id=identifier, name=name, area_km2=area,
                                    surface_m=level, covered_percent=100*fraction))
    return {"passing": sum(r["covered_percent"] >= 80 for r in results),
            "lakes": sorted(results, key=lambda r: r["area_km2"], reverse=True)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("world", type=Path)
    parser.add_argument("source", type=Path)
    args = parser.parse_args()
    with np.load(args.world / "world_data.npz") as saved:
        print(json.dumps(measure(saved["lake"], args.source), indent=2))

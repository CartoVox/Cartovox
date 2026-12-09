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
import sys

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.hydrolakes_shapes import lake_shapes


def reference_areas(shape, rings, scale=4):
    """Return the bounding slice and fractional cell areas of a surveyed lake."""
    h, w = shape
    projected = []
    for points in rings:
        cells = np.empty_like(points)
        cells[:, 0] = (points[:, 0] + 180) * w / 360
        cells[:, 1] = (90 - points[:, 1]) * h / 180
        projected.append(cells)
    xy = np.concatenate(projected)
    x0, y0 = np.maximum(0, np.floor(xy.min(axis=0)).astype(int))
    x1, y1 = np.minimum((w, h), np.ceil(xy.max(axis=0)).astype(int))
    mask = np.zeros(((y1 - y0) * scale, (x1 - x0) * scale), np.uint8)
    window = np.s_[y0:y1, x0:x1]
    if not mask.size:
        return window, np.zeros((y1 - y0, x1 - x0))
    paths = [np.rint(((path - [x0, y0]) * scale - 0.5) * 256).astype(np.int32) for path in projected]
    cv2.fillPoly(mask, paths, 1, shift=8)
    coverage = mask.reshape(y1 - y0, scale, x1 - x0, scale).sum(axis=(1, 3))
    weights = np.cos(np.deg2rad(90 - (np.arange(y0, y1) + 0.5) * 180 / h))[:, None] * coverage
    return window, weights / scale**2


def polygon_coverage(lake, rings):
    window, reference = reference_areas(lake.shape, rings)
    return float((reference * lake[window]).sum() / reference.sum()) if reference.sum() else 0.0


def lake_areas(lake_ids):
    """Surface area of each entire model lake, in equatorial grid cells."""
    h, w = lake_ids.shape
    row_areas = np.cos(np.deg2rad(90 - (np.arange(h) + 0.5) * 180 / h))
    keep = lake_ids >= 0
    return np.bincount(lake_ids[keep], weights=np.broadcast_to(row_areas[:, None], (h, w))[keep])


def overlap(lake, lake_ids, totals, rings):
    window, area = reference_areas(lake.shape, rings)
    survey = area.sum()
    if not survey:
        return 0.0, 0.0
    fraction = float((area * lake[window]).sum() / survey)
    ids = lake_ids[window]
    present = (ids >= 0) & (area > 0)
    if not present.any():
        return fraction, 0.0
    ids, inverse = np.unique(ids[present], return_inverse=True)
    intersection = np.bincount(inverse, weights=area[present])
    union = survey + totals[ids] - intersection
    return fraction, float(np.max(intersection / union))


def fractional_iou(shape, rings, ids, frac, totals):
    """Compare represented water area per cell using a finer, independent 16× shore raster."""
    window, reference = reference_areas(shape, rings, scale=16)
    weights = np.cos(np.deg2rad(90 - (np.arange(shape[0]) + 0.5) * 180 / shape[0]))[:, None]
    represented = weights[window[0]] * frac[window]
    groups = ids[window]
    candidates = (groups > 0) & (reference > 0)
    if not candidates.any():
        return 0.0
    common = np.bincount(
        groups[candidates], weights=np.minimum(reference, represented)[candidates], minlength=len(totals)
    )
    present = np.flatnonzero(common)
    return float(np.max(common[present] / (reference.sum() + totals[present] - common[present])))


def subcell_areas(ids, bits):
    """Whole area of each model lake in subcell units, including water outside the survey."""
    h, w = ids.shape
    r, c = np.nonzero(ids)
    totals = np.zeros(int(ids.max()) + 1)
    for y in range(16):
        row = (bits[y // 4, r, c] >> np.uint64(16 * (y % 4))) & np.uint64(65535)
        weights = np.cos(np.deg2rad(90 - (r + (y + 0.5) / 16) * 180 / h))
        totals += np.bincount(ids[r, c], weights=weights * np.bitwise_count(row), minlength=totals.size)
    return totals


def subcell_overlap(ids, bits, totals, rings):
    """Intersect real occupied locations in the saved shoreline with the original polygon."""
    h, w = ids.shape
    window, area = reference_areas((h * 16, w * 16), rings, scale=4)
    yy = np.arange(window[0].start, window[0].stop)[:, None]
    xx = np.arange(window[1].start, window[1].stop)[None, :]
    groups = ids[yy // 16, xx // 16]
    index = (yy % 16) * 16 + xx % 16
    occupied = (bits[index // 64, yy // 16, xx // 16] >> (index % 64).astype(np.uint64)) & 1
    both = (groups > 0) & (area > 0) & occupied.astype(bool)
    if not both.any():
        return 0.0
    common = np.bincount(groups[both], weights=area[both], minlength=totals.size)
    keys = np.flatnonzero(common)
    return float(np.max(common[keys] / (area.sum() + totals[keys] - common[keys])))


def measure(lake, archive, lake_ids, shore=None, frac=None, bits=None):
    totals = lake_areas(lake_ids)
    if shore is not None:
        row = np.cos(np.deg2rad(90 - (np.arange(lake.shape[0]) + 0.5) * 180 / lake.shape[0]))[:, None]
        shore_area = np.bincount(shore.ravel(), weights=(row * frac).ravel())
    bits_area = subcell_areas(shore, bits) if bits is not None else None
    results = []
    for area, identifier, name, level, rings in lake_shapes(archive, limit=50):
        fraction, iou = overlap(lake, lake_ids, totals, rings)
        reported = (
            {}
            if shore is None
            else {
                "fractional_iou_percent": 100 * fractional_iou(lake.shape, rings, shore, frac, shore_area)
            }
        )
        if bits is not None:
            reported["shoreline_iou_percent"] = 100 * subcell_overlap(shore, bits, bits_area, rings)
        results.append(
            dict(
                **reported,
                id=identifier,
                name=name,
                area_km2=area,
                surface_m=level,
                covered_percent=100 * fraction,
                best_lake_iou_percent=100 * iou,
            )
        )
    return {
        "passing": sum(r["covered_percent"] >= 80 for r in results),
        "iou_passing": sum(r["best_lake_iou_percent"] >= 80 for r in results),
        "shoreline_iou_passing": None
        if bits is None
        else sum(r["shoreline_iou_percent"] >= 80 for r in results),
        "fractional_iou_passing": None
        if shore is None
        else sum(r["fractional_iou_percent"] >= 80 for r in results),
        "lakes": sorted(results, key=lambda r: r["area_km2"], reverse=True),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("world", type=Path)
    parser.add_argument("source", type=Path)
    args = parser.parse_args()
    with np.load(args.world / "world_data.npz") as saved:
        print(
            json.dumps(
                measure(
                    saved["lake"],
                    args.source,
                    saved["lake_id"],
                    saved.get("observed_shore_id"),
                    saved.get("observed_lake_fraction"),
                    saved.get("observed_lake_subcells"),
                ),
                indent=2,
            )
        )

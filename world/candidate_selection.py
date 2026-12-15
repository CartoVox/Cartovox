"""The chosen candidate's native land index. Only tiles and pages leave this process."""

from __future__ import annotations

import base64
from dataclasses import dataclass
import hashlib

import numpy as np

from .analysis import label_components
from .progress import checkpoint
from .sphere import jump_flood_distance


@dataclass
class Selection:
    # Zero at sea, one-based indexes into parts on land. These numbers are
    # local to one render. Only the source-bound IDs enter an edit history.
    labels: np.ndarray
    parts: list[dict]

    def hit(self, x, y):
        label = int(self.labels[y, x])
        return self.parts[label - 1] if label else None

    def tile(self, x, y, width, height):
        tile = self.labels[y:y + height, x:x + width]
        return base64.b64encode(tile.astype("<u4", copy=False).tobytes()).decode("ascii")


def _part(grid, row, depth, prefix, label):
    cells = row["cells"]
    flat = np.sort(cells[:, 0] * grid.w + cells[:, 1])
    y, x = np.divmod(flat, grid.w)
    # Stable row-major tie at symmetric coasts, even across math libraries.
    depth_km = np.round(depth[y, x], 8)
    anchor = int(np.argmax(depth_km))
    digest = prefix.copy()
    digest.update(flat[anchor:anchor + 1].astype("<u4").tobytes())
    digest.update(flat.astype("<u4").tobytes())
    # Farthest-point witnesses among the deeper half, independent of flood
    # traversal. A tiny or thin piece may have no cells away from its coast.
    chosen = [anchor]
    if flat.size > 1:
        xyz = grid.xyz[y, x]
        interior = depth_km >= depth_km[anchor] * 0.5
        distance = np.full(len(flat), np.inf)
        while len(chosen) < min(4, len(flat)):
            delta = xyz - xyz[chosen[-1]]
            distance = np.minimum(distance, np.einsum("ij,ij->i", delta, delta))
            distance[~interior] = -1
            other = int(np.round(distance, 14).argmax())
            if distance[other] <= 0:
                break
            chosen.append(other)
    # Smallest wrapped column span. Endpoints are inclusive, west > east
    # means that the component crosses the seam.
    cols = np.unique(x)
    gap = len(cols) - 1 if len(cols) == grid.w else int(np.argmax(np.diff(cols, append=cols[0] + grid.w)))
    return {
        "id": digest.hexdigest()[:32], "label": label, "cells": int(flat.size),
        "area_km2": float(row["area_km2"]),
        "anchor": [int(x[anchor]), int(y[anchor])],
        "extent": [int(cols[(gap + 1) % len(cols)]), int(y[0]), int(cols[gap]), int(y[-1])],
        "witnesses": [[float(grid.lon_deg[x[i]]), float(grid.lat_deg[y[i]])] for i in chosen],
    }


def selection(grid, land, source: str) -> Selection:
    """Label every native cell, with the globe's usual four neighbours."""
    land = np.asarray(land, dtype=bool)
    if land.shape != (grid.h, grid.w):
        raise ValueError("grid")
    raw, rows = label_components(grid, land, min_area_km2=0, describe=False)
    labels = np.zeros(land.shape, dtype=np.int32)
    if not rows:
        return Selection(labels, [])
    checkpoint()
    depth = (np.ones_like(land, dtype=float) if land.all()
             else jump_flood_distance(grid, ~land)[0])
    prefix = hashlib.sha256(f"SH1:1:{source}:{grid.w}:{grid.h}:".encode())
    parts = []
    by_id = np.empty(len(rows), dtype=np.int32)
    for label, row in enumerate(rows, 1):
        checkpoint()
        by_id[row["id"]] = label
        parts.append(_part(grid, row, depth, prefix, label))
    labels[land] = by_id[raw[land]]
    return Selection(labels, parts)


def _overlap(grid, source, part, other, shift):
    """Registered cells and interior witnesses must agree on a single piece."""
    h, w = other.labels.shape
    y, x = np.nonzero(source.labels == part["label"])
    row = ((y + .5) * h / grid.h).astype(int)
    col = np.floor(((x + .5) / grid.w + shift) * w).astype(int) % w
    labels = other.labels[row, col]
    occupied = labels > 0
    area = grid.cell_area_km2[y, x]
    if area[occupied].sum() <= area.sum() / 2:
        return None
    label = labels[occupied][0]
    if np.any(labels[occupied] != label):
        return None
    for lon, lat in part["witnesses"]:
        cx = int(np.floor(((lon + 180) / 360 + shift) * w)) % w
        cy = int((90 - lat) * h / 180)
        if other.labels[cy, cx] != label:
            return None
    # A split can be narrower than the old grid spacing. Also test
    # other occupied centres against this footprint, in reverse.
    yy, xx = np.nonzero((other.labels != 0) & (other.labels != label))
    rows = ((yy + .5) * grid.h / h).astype(int)
    cols = np.floor(((xx + .5) / w - shift) * grid.w).astype(int) % grid.w
    if np.any(source.labels[rows, cols] == part["label"]):
        return None
    return other.parts[label - 1]


def rematch(grid, index, part_id, new_grid, new_index, *, shift_turns):
    """Propose a reciprocal match for a tier change, never silently retarget.

    shift_turns is new seam roll minus old roll. Check both rasters since
    a small new island can fall entirely between the old cell centres.
    """
    from .candidate_transforms import Conflict
    part = next((part for part in index.parts if part["id"] == part_id), None)
    if part is not None:
        match = _overlap(grid, index, part, new_index, shift_turns)
        if match is not None and _overlap(new_grid, new_index, match, index, -shift_turns) is part:
            return match
    raise Conflict("target")

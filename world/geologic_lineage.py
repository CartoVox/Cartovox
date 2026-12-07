"""Follow connected land across the recorded Deep Time rasters."""

from __future__ import annotations

import os

import numpy as np

from .geologic_history_eras import _era_row, _manifest, era_land
from .sphere import Grid
from .ui_text import Text


def _related(before, after, followed, area):
    """Follow a significant overlap in either direction, including a split.

    Compare to the smaller of the two landmasses so parts of a split or a
    merge can keep their links. Use physical area so the narrow polar cells
    do not outweigh a continental overlap at lower latitudes.
    """
    target_area = np.bincount(after.ravel() + 1, weights=area.ravel())
    related = set()
    for component in followed:
        mask = before == component
        overlap = np.bincount(after[mask] + 1, weights=area[mask], minlength=target_area.size)
        smaller = np.minimum(area[mask].sum(), target_area)
        substantial = (overlap > 0) & (overlap >= smaller * .15)
        related.update(int(label - 1) for label in np.flatnonzero(substantial[1:]) + 1)
    return related


def _runs(mask):
    # Rectangles in grid cells, left inclusive and right exclusive. The
    # longitude seam is drawn on both edges of the frame, never across it.
    padded = np.pad(mask, ((0, 0), (1, 1)), constant_values=False)
    rows, starts = np.nonzero(~padded[:, :-1] & padded[:, 1:])
    _, ends = np.nonzero(padded[:, :-1] & ~padded[:, 1:])
    return np.column_stack((rows, starts, ends)).tolist()


def continent_lineage(directory: str, index: int, x: float, y: float) -> dict:
    """Read one lineage from an author's click. This never updates a history.

    A click on sea answers every era empty, with ``note`` saying why."""
    manifest = _manifest(directory)
    _era_row(manifest, index)
    rows = manifest["snapshots"]
    config = manifest.get("config") or {}
    archive = os.path.join(directory, os.path.basename(manifest.get("history_data_file") or "history_data.npz"))
    result = [None] * len(rows)
    with np.load(archive, allow_pickle=False) as data:
        def arrays_at(at):
            prefix = rows[at]["array_prefix"]
            required = ("elevation_m", "terrane_id", "crust_kind")
            arrays = {name: data[f"{prefix}_{name}"] for name in required}
            key = f"{prefix}_ice_thickness_m"
            if key in data:
                arrays["ice_thickness_m"] = data[key]
            return arrays

        origin = arrays_at(index)
        height, width = origin["elevation_m"].shape
        grid = Grid(width, height, float(config.get("radius_km") or 6371.0))

        def annotate(at, arrays):
            if any(array.shape != (height, width) for array in arrays.values()):
                raise ValueError(Text("The saved eras use different map sizes."))
            sea = float((rows[at].get("metrics") or {}).get("sea_level_m") or 0.0)
            era = {"arrays": arrays, "sea_level_m": sea, "manifest": manifest, "grid": grid}
            _, labels, _, names, _ = era_land(era, at)
            labels[~np.isin(labels, list(names))] = -1
            return labels, names

        def mark(at, labels, names, followed):
            result[at] = {"names": list(dict.fromkeys(names[body] for body in sorted(followed))),
                          "runs": _runs(np.isin(labels, list(followed)))}

        initial, names = annotate(index, origin)
        row, col = min(int(y * height), height - 1), min(int(x * width), width - 1)
        chosen = int(initial[row, col])
        if chosen not in names:
            # Sea, or land too small to name: a fair click with nothing to
            # follow, so an empty lineage and why, not an error.
            note = Text("Choose a continent on the map to follow.")
            return {"width": width, "height": height, "eras": result,
                    "note": str(note), "i18n": {"note": note.message()}}
        mark(index, initial, names, {chosen})

        for direction in (-1, 1):
            before, followed = initial, {chosen}
            boundary = -1 if direction < 0 else len(rows)
            for at in range(index + direction, boundary, direction):
                after, names = annotate(at, arrays_at(at))
                followed = _related(before, after, followed, grid.cell_area_km2)
                if not followed:
                    break
                mark(at, after, names, followed)
                before = after

    return {"width": width, "height": height, "eras": result}

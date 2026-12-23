"""A disc world's saved ground for World › 3D terrain.

The viewer's sample (world/voxels.py) is a window of the globe's grid. A
disc's globe is hidden: its ground is the round map drawn on the plane
(world/disc_worlds.py), so the sample is read from that map, one face at a
time. Cells past the rim are marked ``outside``; the browser leaves them out
and cuts the ground on the rim (web/terrain-geometry.js).
"""

from __future__ import annotations

import math
from typing import Any, Dict, Mapping, Optional

import numpy as np

from .biomes import BIOME_COLORS, BIOME_NAMES
from .custom_biomes import listed
from .manifest import load_manifest

#: The fields the viewer reads from the map, and what its colour needs.
READ = ("elevation", "biome_id", "is_river", "lake", "temp_annual", "precip_annual")
#: Source rows read at a time, so a fine map is never held whole.
BAND_ROWS = 512
#: The narrowest window, km across: below this a sample is a few cells.
MIN_WINDOW_KM = 20.0
SAMPLING = ("Source-cell samples; small features can be omitted at lower detail. "
            "Regional views reveal available saved detail.")


def _window(disc: Mapping[str, Any], lat: float, lon: float, span: Optional[float]):
    """The square of the plane shown, km (west, east, south, north): the whole
    disc, or ``span`` of its hidden globe's degrees round a point."""
    from .disc_worlds import plane_km
    rim = float(disc["rim_km"])
    if span is None:
        return -rim, rim, -rim, rim
    half = max(MIN_WINDOW_KM, math.radians(span) * float(disc["globe_radius_km"])) / 2.0
    if half >= rim:
        return -rim, rim, -rim, rim
    x, y = (float(v) for v in plane_km(disc, lat, lon))
    if not (math.isfinite(x) and math.isfinite(y)):
        x = y = 0.0
    # Kept on the disc, so a point near the rim shows as much ground as one
    # near the hub.
    x = min(max(x, -rim + half), rim - half)
    y = min(max(y, -rim + half), rim - half)
    return x - half, x + half, y - half, y + half


def _step(steps, across_km: float, detail: int):
    """The coarsest step with a cell for every sample across ``across_km``."""
    for sf in steps:
        if across_km / sf.frame.cell_km >= detail:
            return sf
    return steps[-1]


def _realms(world_dir: str, disc: Mapping[str, Any], lat, lon, land) -> np.ndarray:
    """The realm of each cell's place, off the sea."""
    import os
    with np.load(os.path.join(world_dir, "world_data.npz"), allow_pickle=False) as saved:
        if "realm" not in saved.files:
            return np.full(land.shape, -1, dtype=np.int32)
        realm = np.asarray(saved["realm"])
    h, w = realm.shape
    rows = np.clip(np.floor((90.0 - lat) / 180.0 * h), 0, h - 1).astype(int)
    cols = np.floor((lon + 180.0) / 360.0 * w).astype(int) % w
    return np.where(land, realm[rows, cols], -1).astype(np.int32)


def sample(world_dir: str, disc: Mapping[str, Any], *, detail: int, face: str = "front",
           lat: float = 90.0, lon: float = 0.0, span: Optional[float] = None) -> Dict[str, Any]:
    """The disc's sample for the 3D view, in ``voxel_data``'s own form with
    ``shape`` "disc", its ``face``, the plane's measures in km and a mask of
    the cells ``outside`` the rim."""
    from pathlib import Path

    from . import region_views as rv
    from .disc_worlds import face_region, outside, saved_level, two_sided
    from .ui_text import Text
    from .voxels import COLOUR_FIELDS, DTYPES, MAX_SAMPLES
    if face not in ("front", "back") or face_region(disc, face) is None:
        raise ValueError(Text("This disc has only one face."))
    rid, level = str(face_region(disc, face)), saved_level(world_dir)
    revision = (load_manifest(world_dir) or {}).get("active_revision")
    try:
        plan, record = rv._plan(world_dir, rid, level)
    except (OSError, ValueError, KeyError):
        raise FileNotFoundError(Text("This disc's own map is not built yet.")) from None
    west, east, south, north = _window(disc, lat, lon, span)
    detail = min(int(detail), int(math.isqrt(MAX_SAMPLES)))
    sf = _step(plan["steps"], east - west, detail)
    frame = sf.frame
    cell = float(frame.cell_km)
    # One size of cell both ways, so the round rim stays round, and a cell
    # to spare all round, so the ground always ends on the rim and never on
    # the side of the square.
    across = east - west
    count = max(4, min(detail, math.ceil(across / cell) + 2))
    size = across / (count - 2)
    x0, y0 = west - size, north + size
    x = x0 + (np.arange(count) + 0.5) * size
    y = y0 - (np.arange(count) + 0.5) * size
    past = outside(x[None, :], y[:, None], disc)
    # Past the rim the ground is read at the rim itself, on the same bearing:
    # the browser needs heights just beyond the last cells to end them on it,
    # and the hidden globe's own ground there is not the disc's.
    reach = np.maximum(np.hypot(x[None, :], y[:, None]), 1e-9)
    hold = np.where(past, (float(disc["rim_km"]) - 0.5 * cell) / reach, 1.0)
    ri = np.clip(np.floor((frame.y_max_km - y[:, None] * hold) / cell), 0, frame.h - 1).astype(int)
    ci = np.clip(np.floor((x[None, :] * hold - frame.x_min_km) / cell), 0, frame.w - 1).astype(int)
    fields = {name: np.zeros((count, count), dtype=DTYPES[name]) for name in READ + COLOUR_FIELDS}
    land = np.zeros((count, count), dtype=bool)
    names = list(dict.fromkeys((*READ, *rv.cv.NATURAL_FIELDS, "_natural")))
    per = max(1, int(BAND_ROWS / max(1.0, size / cell)))
    for top in range(0, count, per):
        cut = slice(top, min(count, top + per))
        saved, wr, wc = rv._read(world_dir, rid, level, plan, sf, ri[cut], ci[cut], names)
        rv._derived(saved, names, cell, world_dir, float(frame.radius_km))
        for name in READ:
            fields[name][cut] = saved[name][wr, wc]
        shade = np.clip(np.rint(saved["_natural"][wr, wc]), 0, 255)
        for channel, name in enumerate(COLOUR_FIELDS):
            fields[name][cut] = shade[..., channel]
        land[cut] = saved["land"][wr, wc].astype(bool)
    if not all(np.isfinite(value).all() for value in fields.values()):
        raise ValueError("Non-finite saved voxel field")
    lat_at, lon_at = frame.inverse_km(x[None, :] * hold, y[:, None] * hold)
    fields["realm"] = _realms(world_dir, disc, np.nan_to_num(lat_at), np.nan_to_num(lon_at), land)
    fields["outside"] = past.astype(np.uint8)
    if rv._plan(world_dir, rid, level)[1] is not record \
            or (load_manifest(world_dir) or {}).get("active_revision") != revision:
        raise RuntimeError("The world changed while loading terrain. Try again.")
    return {
        "schema_version": 1, "world_id": Path(world_dir).name, "active_revision": revision,
        "shape": "disc", **({"face": face} if two_sided(disc) else {}),
        "edge": str(disc.get("edge") or "falls"),
        "rim_km": float(disc["rim_km"]), "globe_radius_km": float(disc["globe_radius_km"]),
        "cell_km": size, "x0_km": x0, "y0_km": y0,
        "whole": span is None or (east - west) >= 2.0 * float(disc["rim_km"]),
        "width": count, "height": count, "source_width": frame.w, "source_height": frame.h,
        "window_width": max(count, round(across / cell)), "window_height": max(count, round(across / cell)),
        "requested_detail": detail, "sample_limit": MAX_SAMPLES,
        "fields": {name: np.ascontiguousarray(value.ravel()) for name, value in fields.items()},
        "biomes": [{"id": i, "name": name, "color": BIOME_COLORS[i].tolist()}
                   for i, name in enumerate(BIOME_NAMES) if listed(i)],
        "sampling": SAMPLING,
    }

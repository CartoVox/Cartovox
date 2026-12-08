"""A stroke's change to a region's simulated tile, kept to a window round it.

A small region's simulated steps are one tile or a few. Solved again for a
stroke, a tile's every cell moved: each cell above keeps its mean, and what
the stroke changed of the ground, channels and lakes near it was spread
smoothly over the whole cell above (a world cell of about 100 km holds a
50-mile region). Every finer tile then read ground that moved past its
tolerance, and the whole region was built again
(docs/scientific-evidence/region-yardstick-hold-2026-11-10).

So each simulated tile keeps the archives it was last taken whole from (its
**anchor**: ground, water and surface, with the strokes and reads it was
built from). A tile built again for strokes while everything else it reads
holds is still solved whole (a coarse tile takes a fraction of a second);
then only its change in a **window** is kept (:func:`confine`): every cell
under a cell above that moved (so the cells above keep their means however
little a stroke far off moved them), the cells within the strokes' boxes
that the solve moved by more than a hundredth of the most it moved any
there, and every river, lake, coast or flow direction it turned that
touches them (a river's new course downstream). A border blends the solve into the anchor
past it, and the cells above keep their means: what the border leaves out
of a block's change is laid back on the window's cells in it. Past the
border the tile is its anchor, byte for byte, so the finer tiles there read
the ground they were built from and are kept. Its water and surface are
routed and classified again whole on that ground and kept the same way,
never in a smaller window than the ground's.

What is left out is the smooth spread of each cell's mean past the window:
under a hundredth of the stroke's height, so a cell above near a stroke may
stand that far from the mean of its finer cells past their window. A window
over most of the tile, a tile whose world, yardsticks or rules moved, or one
with no anchor is taken whole and becomes the anchor. Taking every stroke
away solves the anchor again, so undo gives the tile its bytes back.
"""

from __future__ import annotations

import json
import math
import os
import shutil
from typing import Any, Dict, Mapping, Optional, Sequence, Tuple

import numpy as np

#: The folder, under a step's, of its tiles' anchors.
ANCHOR_DIR = "anchor"
#: The window reaches this far past a stroke's box (which already reaches
#: twice its brush past its path), and at least a cell.
MARGIN_KM = 2.0
#: Its border blends the solve into the anchor over this distance, and at
#: least a cell.
BLEND_KM = 5.0
#: Where it looks, the cells the solve moved by more than this share of the
#: most it moved any there are the window's: a stroke's own and the channels
#: and lakes it moved, not the smooth spread of a cell's mean.
SIGNIFICANT_SHARE = 0.01
#: A block whose cells the window reaches over this share of keeps the
#: solve's mean exactly.
HELD_BLOCK_SHARE = 0.25
#: A window (with its border) over more than this share of the tile's
#: stored cells: the tile is taken whole.
MAX_SHARE = 0.6
#: What a window grows along, per pass: the classes whose change carries on
#: away from the stroke (a river's new course, a lake, a coast).
GROW_FIELDS = {
    "ground": ("land", "coast_kind"),
    "water": ("flow_direction", "is_river", "lake", "stream_order"),
    "surface": (),
}
#: What a window carries on downstream of it, per pass: the amounts that
#: change along a river all the way down when a stroke sends it more water
#: or less, though its course holds (a catchment the stroke diverted).
FLOW_FIELDS = {
    "ground": (),
    "water": ("drainage_km2", "discharge_mean_m3s"),
    "surface": (),
}
PASSES = ("ground", "water", "surface")
#: Archive members that place a tile, not what it holds.
_PLACING = ("owned", "window", "detail")


def anchor_path(step_dir: str, kind: str, tile_id: str) -> str:
    from .continent_generation import TILE_SUFFIX
    return os.path.join(step_dir, ANCHOR_DIR, kind, f"{tile_id}{TILE_SUFFIX}")


def _weights_path(step_dir: str, kind: str, tile_id: str) -> str:
    from .continent_generation import TILE_SUFFIX
    return os.path.join(step_dir, ANCHOR_DIR, "weights", kind, f"{tile_id}{TILE_SUFFIX}")


def _meta_path(step_dir: str, tile_id: str) -> str:
    return os.path.join(step_dir, ANCHOR_DIR, f"{tile_id}.json")


def _reads_path(step_dir: str, tile_id: str) -> str:
    from .continent_generation import TILE_SUFFIX
    return os.path.join(step_dir, ANCHOR_DIR, "reads", f"{tile_id}{TILE_SUFFIX}")


def read_meta(step_dir: str, tile_id: str) -> Dict[str, Any]:
    from .manifest import read_json
    meta = read_json(_meta_path(step_dir, tile_id), {}) or {}
    return dict(meta) if isinstance(meta, Mapping) else {}


def _link(source: str, target: str) -> None:
    """``target`` holding ``source``'s bytes: a hard link where the disk
    allows one (archives are replaced, never written in place), else a copy."""
    os.makedirs(os.path.dirname(target), exist_ok=True)
    if os.path.lexists(target):
        os.remove(target)
    try:
        os.link(source, target)
    except OSError:
        shutil.copyfile(source, target)


def _remove(path: str) -> None:
    if os.path.lexists(path):
        os.remove(path)


def edit_marks(edits: Sequence[Mapping[str, Any]]) -> list:
    """The strokes a tile is built with, as comparable text."""
    return [json.dumps(dict(op), sort_keys=True, default=str) for op in edits or ()]


def adopt(step_dir: str, tile_id: str, kind: str, archive: str, digest: Optional[str], *,
          edits: Sequence[Mapping[str, Any]] = (), base_key: Optional[str] = None,
          reads: Optional[str] = None, identity_key: Optional[str] = None) -> None:
    """A tile's ``kind`` archive taken whole: it is the anchor from now on,
    and no window stands on it or the passes after it. The ground's carries
    the strokes it was built with, the key it was built by less them
    (``base_key``) and its reads; the water and surface anchors of an older
    ground go. Water records the source identities it was routed from."""
    from .manifest import atomic_write_json
    meta = read_meta(step_dir, tile_id)
    later = PASSES[PASSES.index(kind):]
    for other in later:
        _remove(_weights_path(step_dir, other, tile_id))
    if kind == "ground":
        meta = {"ground": digest, "edits": edit_marks(edits), "base_key": base_key}
        for other in later[1:]:
            _remove(anchor_path(step_dir, other, tile_id))
        if reads and os.path.isfile(reads):
            _link(reads, _reads_path(step_dir, tile_id))
    else:
        meta[kind] = digest
        if kind == "water":
            meta["water_identity_key"] = identity_key
    _link(archive, anchor_path(step_dir, kind, tile_id))
    atomic_write_json(_meta_path(step_dir, tile_id), meta)


def anchored(step_dir: str, tile_id: str, kind: str, *, identity_key: Optional[str] = None) -> bool:
    """Whether a tile's ``kind`` anchor is there as it was kept."""
    from .continent_generation import file_digest
    meta = read_meta(step_dir, tile_id)
    if identity_key is not None and meta.get("water_identity_key") != identity_key:
        return False
    return bool(meta.get(kind)) and file_digest(anchor_path(step_dir, kind, tile_id)) \
        == meta.get(kind)


def window_weights(step_dir: str, tile_id: str, kinds: Sequence[str]) -> Optional[np.ndarray]:
    """The largest of the windows ``kinds`` of a tile are kept to (each
    cell's weight of the solve), or None when none is."""
    out = None
    for kind in kinds:
        path = _weights_path(step_dir, kind, tile_id)
        if not os.path.isfile(path):
            continue
        with np.load(path, allow_pickle=False) as data:
            w = np.asarray(data["w"], dtype=np.float64)
        out = w if out is None else np.maximum(out, w)
    return out


def _cells(km: float, cell_km: float) -> int:
    return max(1, int(math.ceil(km / max(float(cell_km), 1e-9))))


def seeds(step_dir: str, sf, task: Mapping[str, Any], reads: Mapping[str, Any],
          base_key: str, planet_radius_km: float
          ) -> Optional[Tuple[np.ndarray, np.ndarray, Optional[np.ndarray]]]:
    """Where a tile built again for strokes may change and where it must,
    plus an exact boundary mask for a coast lasso. None means taken whole. It
    may change in the boxes of the strokes it is built with now, or was
    anchored with, that the other is not, and the cells whose reads of the
    step above moved past their tolerance; it must under those cells above
    (the second mask), whose means its cells keep. None without an anchor,
    or when anything else it reads moved: its world, its statistics, its
    yardsticks or rules (``base_key``, its key less the strokes)."""
    from .coast_lasso import is_lasso, mask_on
    from .continent_sculpt import box_on, edit_params
    from .region_generation import CLASS_SHARE, reads_moved
    from .region_sculpt import _cell_centres
    from .region_steps import WATER_MARGIN_BLOCKS, window_bounds
    tile_id = task["tile"]["id"]
    meta = read_meta(step_dir, tile_id)
    if not anchored(step_dir, tile_id, "ground") or meta.get("base_key") != base_key:
        return None
    moved = reads_moved(_reads_path(step_dir, tile_id), reads, same_key=False)
    if moved is None:
        return None
    f = int(task["factor"])
    b = window_bounds(task["tile"], f)
    shape = (b[1] - b[0], b[3] - b[2])
    out = np.zeros(shape, dtype=bool)
    follow = np.zeros(shape, dtype=bool)
    ring = WATER_MARGIN_BLOCKS
    for name, cells in moved.items():
        if not cells.any():
            continue
        if not name.startswith("above/") or task.get("parent") is None:
            if np.asarray(reads["arrays"][name]).dtype.kind not in "fc" \
                    and np.count_nonzero(cells) <= CLASS_SHARE * cells.size:
                # A flat cell's direction flipping (region_generation.CLASS_SHARE).
                continue
            # The world moved under it, not a stroke: built whole.
            return None
        inner = cells[ring:cells.shape[0] - ring, ring:cells.shape[1] - ring]
        follow |= np.repeat(np.repeat(inner, f, axis=0), f, axis=1)[:shape[0], :shape[1]]
    out |= follow
    now = edit_marks(task.get("edits") or [])
    then = set(meta.get("edits") or [])
    changed_edits = [json.loads(mark) for mark in sorted(set(now) ^ then)]
    if changed_edits and all(is_lasso(op) for op in changed_edits):
        lat, lon = _cell_centres(sf.frame, slice(b[0], b[1]), slice(b[2], b[3]))
        exact = mask_on(changed_edits, lat, lon, sf.frame.cell_km, planet_radius_km)
        return exact, follow, exact
    margin = _cells(MARGIN_KM, sf.frame.cell_km)
    for op in changed_edits:
        box = box_on(sf.frame, edit_params(op, planet_radius_km),
                     b[0], b[1], b[2], b[3], pad_cells=margin)
        if box is not None:
            out[box] = True
    return (out, follow, None) if out.any() else None


def _grow(seed: np.ndarray, changed: np.ndarray) -> np.ndarray:
    """``seed`` and every piece of ``changed`` (eight-connected) touching it."""
    import cv2
    if not changed.any() or not seed.any():
        return seed
    _count, labels = cv2.connectedComponents(changed.astype(np.uint8), connectivity=8)
    near = cv2.dilate(seed.astype(np.uint8), np.ones((3, 3), np.uint8)).astype(bool)
    touching = np.unique(labels[near & changed])
    return seed | np.isin(labels, touching[touching > 0])


def _downstream(start: np.ndarray, flows: Sequence[np.ndarray]) -> np.ndarray:
    """``start`` and every cell its water runs on to inside the window, along
    each of ``flows`` (``flow_direction`` codes, continent_hydrology.OFFSETS)."""
    from .continent_hydrology import OFFSETS
    from .edit_influence import _downstream as follow
    rows, cols = start.shape
    out = start.copy()
    for flow in flows:
        flow = np.asarray(flow)
        if flow.shape != start.shape:
            continue
        r, c = np.indices(start.shape)
        receiver = np.full(start.shape, -1, dtype=np.int64)
        for code, (dr, dc) in enumerate(OFFSETS):
            here = flow == code
            rr, cc = r[here] + dr, c[here] + dc
            inside = (rr >= 0) & (rr < rows) & (cc >= 0) & (cc < cols)
            target = np.full(rr.shape, -1, dtype=np.int64)
            target[inside] = rr[inside] * cols + cc[inside]
            receiver[here] = target
        out |= follow(receiver, start)
    return out


def _weights(core: np.ndarray, band: int) -> np.ndarray:
    """1 on ``core``, falling to 0 over ``band`` cells past it."""
    import cv2
    if not core.any():
        return np.zeros(core.shape, dtype=np.float64)
    distance = cv2.distanceTransform((~core).astype(np.uint8), cv2.DIST_L2, 5)
    return np.clip(1.0 - distance / float(band + 1), 0.0, 1.0)


def mean_blocks(sf, window: Sequence[int], grid) -> np.ndarray:
    """Which block each cell of an archive's ``window`` (its stored
    ``[row0, row1, col0, col1, factor]``) keeps its mean over: the world's
    cell on a region's first step, else the cell of the step above."""
    from .continent_sculpt import world_cells
    row0, row1, col0, col1, factor = (int(v) for v in window[:5])
    rows = np.arange(row0, row1)
    cols = np.arange(col0, col1)
    if sf.step == 0:
        frame = sf.frame
        x = frame.x_min_km + (cols + 0.5) * frame.cell_km
        y = frame.y_max_km - (rows + 0.5) * frame.cell_km
        lat, lon = frame.inverse_km(*np.meshgrid(x, y))
        reached = np.isfinite(lat) & np.isfinite(lon)
        cells = world_cells(grid, np.nan_to_num(lat), np.nan_to_num(lon))
        return np.where(reached, cells, -1).astype(np.int64)
    span = 1 << 20
    return ((rows // factor + span // 2)[:, None] * span
            + (cols // factor + span // 2)[None, :]).astype(np.int64)


def confine(step_dir: str, tile_id: str, kind: str, path: str, look: Optional[np.ndarray],
            cell_km: float, blocks: Optional[np.ndarray] = None,
            follow: Optional[np.ndarray] = None,
            exact: Optional[np.ndarray] = None) -> Optional[Dict[str, Any]]:
    """A tile's ``kind`` archive at ``path`` (a whole solve) kept to its
    window and blended into its anchor past it, written in place; its
    weights are kept for the passes after it.

    The window is where the solve moved the heights by more than
    :data:`SIGNIFICANT_SHARE` of the most it moved any within ``look`` (a
    ground's :func:`seeds`; for the water and surface, where the windows of
    the passes before them stand, which they are never kept smaller than),
    or changed a class :data:`GROW_FIELDS` names there; whatever it changed
    downstream of that along the rivers, old and new; and every such changed
    class touching it; and every cell of ``follow`` (a ground's cells under
    the cells above that moved, :func:`seeds`), however little the solve
    moved it beside the rest: a cell above that a stroke far off moved by a
    few metres keeps its mean only if every cell under it follows the
    solve. ``blocks`` (window-shaped ids, the cells
    above or the world's) keep their mean height: what the border leaves
    out of the solve's change of a block is laid back on the window's cells
    in it, by their weight.

    Returns the digest, bytes and the window's cells, or None (nothing
    written) when the solve moved nothing there and no earlier window
    stands, the window and its border cover more than :data:`MAX_SHARE` of
    the tile, or the two archives do not lie on the same cells."""
    from .continent_generation import read_tile
    from .region_generation import HEIGHT_TOLERANCE_M
    new, old = read_tile(path), read_tile(anchor_path(step_dir, kind, tile_id))
    owned = np.asarray(new.get("owned"), dtype=bool)
    floor_w = None if kind == "ground" else window_weights(step_dir, tile_id,
                                                           PASSES[:PASSES.index(kind)])
    if set(new) != set(old) or not np.array_equal(new["window"], old["window"]) \
            or not np.array_equal(new["owned"], old["owned"]) \
            or (floor_w is not None and floor_w.shape != owned.shape):
        return None
    if floor_w is not None:
        look = floor_w > 0.0
    if look is None or look.shape != owned.shape:
        return None
    look = look & owned
    if exact is not None:
        # The lasso has already feathered inside its loop. Keep the anchor
        # outside that footprint before the water and surface solve.
        w = (exact & owned).astype(np.float32)
        out = {name: value if name in _PLACING else np.where(w != 0, value, old[name])
               for name, value in new.items()}
        return _write_window(step_dir, tile_id, kind, path, w, out)
    changed = np.zeros(owned.shape, dtype=bool)
    for name in GROW_FIELDS[kind]:
        if name in new:
            changed |= np.asarray(new[name]) != np.asarray(old[name])
    changed &= owned
    # A river's water moved by more than a hundredth of it.
    carried = np.zeros(owned.shape, dtype=bool)
    for name in FLOW_FIELDS[kind]:
        if name in new:
            now = np.asarray(new[name], dtype=np.float64)
            then = np.asarray(old[name], dtype=np.float64)
            carried |= np.abs(now - then) > SIGNIFICANT_SHARE * np.maximum(np.abs(now),
                                                                            np.abs(then))
    carried &= owned
    core = look & (changed | carried)
    if follow is not None and follow.shape == owned.shape:
        core |= follow & owned
    moved = None
    if "elevation" in new and look.any():
        moved = np.abs(new["elevation"].astype(np.float64) - old["elevation"].astype(np.float64))
        floor = max(HEIGHT_TOLERANCE_M, SIGNIFICANT_SHARE * float(moved[look].max()))
        core |= look & (moved > floor)
    # Downstream of it, along the rivers as they ran and as they run now,
    # whatever the solve changed: a river that left the window on its old
    # course and turned again further down, the channel its new flow cuts,
    # the water a diverted catchment brings to a river on its old course.
    flows = [np.asarray(archive["flow_direction"]) for archive in (new, old)
             if "flow_direction" in archive]
    water = anchor_path(step_dir, "water", tile_id)
    if not flows and os.path.isfile(water):
        flows = [np.asarray(read_tile(water, ["flow_direction"]).get(
            "flow_direction", np.zeros(0)))]
    if flows and core.any():
        below = _downstream(core, flows) & ~core
        core |= below & (changed | carried | (moved > floor if moved is not None else False))
    # A stamp can have a raised flank beyond the brush box. Keep each
    # connected, significant height change reached from the stroke as
    # well as any river, lake or coastline it actually moved.
    if moved is not None:
        changed |= owned & (moved > floor)
    core = _grow(core, changed)
    w = np.where(owned, _weights(core, _cells(BLEND_KM, cell_km)), 0.0)
    if floor_w is not None:
        w = np.maximum(w, np.where(owned, floor_w, 0.0))
    if not w.any() or np.count_nonzero(w > 0.0) > MAX_SHARE * max(int(owned.sum()), 1):
        return None
    taken = w >= 0.5
    out: Dict[str, np.ndarray] = {}
    for name, value in new.items():
        value = np.asarray(value)
        if name in _PLACING:
            out[name] = value
            continue
        before = np.asarray(old[name])
        if value.dtype.kind == "f":
            then = before.astype(np.float64)
            step = value.astype(np.float64) - then
            blended = then + w * step
            if name == "elevation" and blocks is not None:
                blended += _held_means(w, step, blocks, owned)
            # The anchor exactly where the border has run out.
            blended = np.where(w > 0.0, blended, then)
            out[name] = np.where(owned, blended, 0.0).astype(value.dtype)
        else:
            out[name] = np.where(taken, value, before).astype(value.dtype)
    return _write_window(step_dir, tile_id, kind, path, w, out)


def _write_window(step_dir, tile_id, kind, path, w, out):
    from .continent_generation import write_archive

    digest = write_archive(path, out)
    target = _weights_path(step_dir, kind, tile_id)
    os.makedirs(os.path.dirname(target), exist_ok=True)
    np.savez_compressed(target, w=w.astype(np.float32))
    return {"digest": digest, "bytes": os.path.getsize(path),
            "window_cells": int(np.count_nonzero(w > 0.0)), "cells": int(out["owned"].sum())}


def _held_means(w: np.ndarray, step: np.ndarray, blocks: np.ndarray,
                owned: np.ndarray) -> np.ndarray:
    """What the window's cells take of the change its border leaves out of
    each block, so the block's mean is the solve's: in proportion to their
    weight, in each block the window
    reaches over :data:`HELD_BLOCK_SHARE` of its cells (another keeps what
    the border left out)."""
    ids, block = np.unique(np.where(owned, blocks, -1), return_inverse=True)
    block = block.reshape(w.shape)
    share = np.where(owned, w, 0.0)
    left = np.bincount(block.ravel(), weights=np.where(owned, (1.0 - w) * step, 0.0).ravel(),
                       minlength=ids.size)
    takes = np.bincount(block.ravel(), weights=share.ravel(), minlength=ids.size)
    reached = np.bincount(block.ravel(), weights=(owned & (w > 0.0)).ravel().astype(float),
                          minlength=ids.size)
    cells = np.bincount(block.ravel(), weights=owned.ravel().astype(float), minlength=ids.size)
    per = np.where(takes > 0.0, left / np.maximum(takes, 1e-12), 0.0)
    # A block the window holds only a sliver of (a world cell round a small
    # region's first step) keeps what it left out spread over it: laid on
    # the sliver, it would stand as a step of its own.
    per[(ids < 0) | (reached < HELD_BLOCK_SHARE * cells)] = 0.0
    return share * per[block]

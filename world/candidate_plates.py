"""Carry the chosen candidate's plate mosaic through native Shape replay.

Land samples pick their *source* plate, not the one underneath the drop.
Only unowned margins are flooded. Never re-fit the whole planet implicitly.
"""
from __future__ import annotations

from collections import Counter
from copy import copy, deepcopy

import numpy as np

from .candidate_transforms import Conflict
from .island_moves import CRUST_FIELDS
from .progress import checkpoint
from .sphere import jump_flood_distance
from .tectonics import count_four_way_junctions

MAX_PLATES = 200  # n_plates upper bound in world.config
# Require a resolved core and at least one ten-thousandth of the planet
# before splitting off an independent plate for an island or a copy.
CORE_SHARE = .0001


def _fill(owner):
    """Simultaneous four-neighbour front, longitude wrap, lowest ID wins ties."""
    h, w = owner.shape
    missing = np.flatnonzero(owner < 0)
    while missing.size:
        checkpoint()
        y, x = np.divmod(missing, w)
        neighbours = np.array([owner[y, x - 1], owner[y, (x + 1) % w],
                               owner[np.maximum(y - 1, 0), x], owner[np.minimum(y + 1, h - 1), x]])
        neighbours[neighbours < 0] = MAX_PLATES
        nearest = neighbours.min(axis=0)
        reached = nearest < MAX_PLATES
        if not reached.any():
            raise Conflict("plate_refit_required")
        owner.flat[missing[reached]] = nearest[reached]
        missing = missing[~reached]


def _crust(tec, out, land, result):
    source = result.origin
    new = source < 0
    marine = new & ~out.land
    old_sea = ~land & ~new & (result.motion == 0)
    floor = None
    if marine.any() and old_sea.any():
        floor = jump_flood_distance(tec.grid, old_sea)[1][marine]
    for name in CRUST_FIELDS:
        # Boundary type is derived from the new motion and crust below.
        field = getattr(tec, name, None)
        if name == "btype" or not isinstance(field, np.ndarray) or field.shape != source.shape:
            continue
        carried = field.ravel()[source]
        carried[new] = 0
        if floor is not None:
            carried[marine] = field.flat[floor]
        if name == "continental_mask":
            carried[new & out.land] = True
        setattr(out, name, carried)


def _nearest(grid, vector):
    return int(np.argmax(np.einsum("ijk,k->ij", grid.xyz, vector)))


def _metadata(tec, out, rotations):
    """Only unambiguous common motion carries a contact or an unpinned root."""
    out.primary_ridge_anchors = deepcopy(getattr(tec, "primary_ridge_anchors", []))
    for ridge in out.primary_ridge_anchors:
        a, b = ridge["pair"]
        if a in rotations and b in rotations and np.allclose(rotations[a], rotations[b]):
            ridge["xyz"] = rotations[a] @ ridge["xyz"]
    for name, centre, chain in (("hotspots", "root", "chain"), ("cratons", "centre", "lobes")):
        rows = deepcopy(getattr(tec, name, []))
        for row in rows:
            if "intent_id" in row:
                continue
            pid = tec.plate_id.flat[_nearest(tec.grid, row[centre])]
            if pid in rotations:
                matrix = rotations[pid]
                row[centre] = matrix @ row[centre]
                row[chain] = [(matrix @ xyz, age) for xyz, age in row.get(chain, [])]
        setattr(out, name, rows)


def _groups(tec, result):
    """Group occupied and shelf cells by cumulative pose and original plate."""
    cells = np.flatnonzero((result.motion > 0) & (result.origin >= 0))
    if not cells.size:
        return
    # Different operation sequences may carry two pieces together.
    canonical = {}
    tags = np.zeros(len(result.poses), np.int32)
    for tag in np.unique(result.motion.flat[cells]):
        pose = result.poses[tag]
        key = (tuple(pose.rotation.round(12).flat), pose.copy_id)
        tags[tag] = canonical.setdefault(key, int(tag))
    count = len(tec.plates)
    codes = tags[result.motion.flat[cells]] * count + tec.plate_id.flat[result.origin.flat[cells]]
    order = codes.argsort(kind="stable")
    codes, cells = codes[order], cells[order]
    for group in np.split(cells, np.flatnonzero(np.diff(codes)) + 1):
        cell = group[0]
        tag = int(tags[result.motion.flat[cell]])
        parent = int(tec.plate_id.flat[result.origin.flat[cell]])
        yield tag, parent, group


def _carry(tec, out, land, result, budget, report):
    grid, owner = tec.grid, out.plate_id
    guided = tec.plate_guide is not None
    count = int((tec.intent_report or {}).get("plates_pinned", 0))
    pinned = {p.id for p in tec.plates if p.id < count or hasattr(p, "intent")}
    protected = set()
    stationary = land & (result.motion == 0) & (result.origin >= 0)
    anchored = set(np.unique(tec.plate_id[stationary]))
    dry = out.land
    groups = list(_groups(tec, result))
    # Count surviving continental poses, excluding copies and shelf-only samples.
    moves = Counter(pid for tag, pid, cells in groups
                    if not result.poses[tag].copy_id and dry.flat[cells].any())
    rotations = {}
    if not guided:
        owner[result.origin < 0] = -1
    fresh = (result.origin < 0) & dry
    if fresh.any():
        report["decisions"].append(dict(action="fixed" if guided else "flood", reason="new_land",
                                        cells=int(fresh.sum())))
    for tag, pid, cells in groups:
        checkpoint()
        pose = result.poses[tag]
        core = cells[dry.flat[cells]]
        areas = grid.cell_area_km2.flat[core]
        labels, inverse = np.unique(result.index.labels.flat[core], return_inverse=True)
        shares = np.bincount(inverse, weights=areas)
        pieces = {result.index.parts[label - 1]["id"]: float(share)
                  for label, share in zip(labels, shares)}
        area = float(areas.sum())
        decision = dict(parent=pid, core=int(core.size), area_km2=area,
                        shelf=int(cells.size - core.size), copy=pose.copy_id,
                        piece_areas_km2=pieces)
        report["decisions"].append(decision)
        if guided:
            decision.update(action="fixed", reason="guide")
            continue
        if not core.size:
            decision.update(action="receive", reason="no_anchor")
            continue
        reason = None
        if pose.copy_id:
            reason = "copy"
        elif pid in pinned:
            reason = "pin"
        elif pid in anchored or moves[pid] != 1:
            reason = "shared"
        plate = out.plates[pid]
        if reason is None:
            decision.update(action="carry")
            rotations[pid] = pose.rotation
        elif core.size < 4 or area < CORE_SHARE * grid.total_area_km2:
            decision.update(action="receive", reason=reason, fallback="small")
            continue
        elif len(out.plates) >= budget or hasattr(tec, "foundation_plate_group_id"):
            fallback = "budget" if len(out.plates) >= budget else "welded"
            decision.update(action="receive", reason=reason, fallback=fallback)
            continue
        else:
            plate = copy(tec.plates[pid])
            # A child inherits motion, never the author's pin.
            if hasattr(plate, "intent"):
                del plate.intent
            plate.id = len(out.plates)
            out.plates.append(plate)
            decision.update(action="derive", reason=reason)
        plate.euler = pose.rotation @ tec.plates[pid].euler
        plate.seed_xyz = pose.rotation @ tec.plates[pid].seed_xyz
        owner.flat[cells] = plate.id
        decision.update(plate=plate.id)
    if guided:
        report["guide"] = "fixed"
    else:
        for plate in out.plates[:len(tec.plates)]:
            pin = plate.id in pinned
            if not pin and (plate.id in rotations or not moves[plate.id]):
                continue
            cell = _nearest(grid, plate.seed_xyz)
            if tec.plate_id.flat[cell] != plate.id:
                if pin:
                    raise Conflict("plate_pin")
                continue
            protected.add(cell)
            owner.flat[cell] = plate.id
            report["decisions"].append(dict(action="fixed", plate=int(plate.id),
                                            reason="pin" if pin else "shared"))
        if (owner < 0).all():
            owner[:] = tec.plate_id
            report["decisions"].append(dict(action="receive", reason="no_survivors"))
        report["flooded"] = int((owner < 0).sum())
        _fill(owner)
    return rotations, protected


def _seeds(out, report, protected):
    """Preserve the exact rotated seed if owned. Otherwise choose its nearest live cell."""
    grid = out.grid
    counts = np.bincount(out.plate_id.ravel(), minlength=len(out.plates))
    for plate in out.plates:
        checkpoint()
        pid = plate.id
        if not counts[pid]:
            # The drop swallowed the receiver's last cell. Keep its seed
            # locally if possible. Never displace the last cell of another.
            old = _nearest(grid, plate.seed_xyz)
            other = out.plate_id.flat[old]
            if old in protected or counts[other] < 2 or out.plate_guide is not None:
                raise Conflict("plate_refit_required")
            protected.add(old)
            out.plate_id.flat[old] = pid
            counts[pid] += 1
            counts[other] -= 1
            report["decisions"].append(dict(action="restore", plate=int(pid), reason="covered"))
    for plate in out.plates:
        if not np.isfinite(plate.seed_xyz).all():
            raise Conflict("plate_seed")
        dots = np.einsum("ijk,k->ij", grid.xyz, plate.seed_xyz)
        if out.plate_id.flat[np.argmax(dots)] != plate.id:
            if out.plate_guide is not None:
                raise Conflict("plate_guide")
            dots[out.plate_id != plate.id] = -np.inf
            plate.seed_xyz = grid.xyz.reshape(-1, 3)[dots.argmax()].copy()
            report["decisions"].append(dict(action="reseed", plate=int(plate.id)))


def transport(tec, land, result, *, budget=MAX_PLATES):
    """Return an independent edited tectonic state and a replayable decision report."""
    if result.origin is None:
        return tec, None
    if not result.motion.any() and not (result.origin < 0).any():
        # A cancelled move (or relief-only brush) changes no crust.
        out = copy(tec)
        out.elevation, out.land = result.elevation, result.land
        return out, dict(decisions=[], flooded=0, changed=0)
    report = dict(decisions=[], flooded=0)
    out = copy(tec)
    out.plates = deepcopy(tec.plates)
    out.plate_id = tec.plate_id.astype(np.int32, copy=True)
    out.elevation, out.land = result.elevation, result.land
    rotations, protected = _carry(tec, out, land, result, min(MAX_PLATES, budget), report)
    _seeds(out, report, protected)
    _metadata(tec, out, rotations)
    _crust(tec, out, land, result)
    out._boundary_seed = {}
    out.plate_junctions_before = out.plate_junctions_after = count_four_way_junctions(out.plate_id)
    out.plate_junction_cells_reassigned = 0
    checkpoint()
    out._refresh_plate_velocities()
    if not np.isfinite(out.vel_vec).all():
        raise Conflict("plate_motion")
    out.classify_boundaries()
    report["changed"] = int(np.count_nonzero(out.plate_id != tec.plate_id))
    return out, report

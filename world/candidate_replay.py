"""Replay Shape transactions on the native globe, before grading any rivers.

An address in origin is a row-major cell of the original ground. Occupied
cells keep that address even when they move again or acquire a new identity.
This lets plate transport read the actual source mosaic without interpolating
categorical fields. A lifted seabed has no corresponding cell (-1).
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, replace
import hashlib
import math

import numpy as np

from . import island_moves as islands
from .candidate_coast import paint
from .island_families import Family
from .candidate_selection import Selection, selection
from .candidate_transforms import Conflict, Transform, operations
from .progress import checkpoint


@dataclass(frozen=True)
class Pose:
    rotation: np.ndarray
    copy_id: str | None = None


@dataclass
class Result:
    elevation: np.ndarray
    index: Selection
    origin: np.ndarray | None
    reports: list[dict]
    # Parallel to origin. Different copies can sample the same address
    # with different Euler rotations. Zero is the stationary mosaic.
    motion: np.ndarray | None = None
    poses: list[Pose] | None = None
    family: Family | None = None

    @property
    def land(self):
        return self.index.labels > 0


def _id(*tokens):
    return hashlib.sha256(":".join(tokens).encode()).hexdigest()[:32]


def _edge(land):
    """Four neighbours, including the longitude seam only."""
    edge = np.roll(land, 1, 1) | np.roll(land, -1, 1)
    edge[1:] |= land[:-1]
    edge[:-1] |= land[1:]
    return edge


def _weights(grid, mask, land, held):
    weight = mask.astype(np.float32)
    frontier = mask
    steps = islands.shelf_cells(grid)
    # Do not take the shallow cells immediately protecting another coast.
    ocean = ~(land | held | _edge(land & ~mask))
    for k in range(1, steps + 1):
        frontier = islands._grow(frontier) & ocean & (weight == 0)
        t = 1 - k / (steps + 1)
        weight[frontier] = t * t * (3 - 2 * t)
    return weight


@dataclass(frozen=True)
class _Stamp:
    cells: np.ndarray
    weight: np.ndarray
    height: np.ndarray
    origin: np.ndarray
    motion: np.ndarray
    anchor: int
    members: np.ndarray | None = None
    chain: tuple[Transform, ...] = ()

    def carried(self, op, poses, tags):
        # Intern one cumulative rigid rotation per source pose in this
        # transaction. Uniform scaling never changes the angular velocity.
        lookup = np.zeros(len(poses), np.int32)
        for old in np.unique(self.motion):
            if old not in tags:
                prior = poses[old]
                copy_id = op.id if op.kind == "duplicate" else prior.copy_id
                tags[old] = len(poses)
                poses.append(Pose(op.transform.matrix @ prior.rotation, copy_id))
            lookup[old] = tags[old]
        return replace(self, motion=lookup[self.motion], chain=self.chain + (op.transform,))


def _snapshot(grid, state, part, held):
    mask = state.index.labels == part["label"]
    weight = _weights(grid, mask, state.land, held)
    cells = np.flatnonzero(weight)
    x, y = part["anchor"]
    return _Stamp(cells, weight.flat[cells], state.elevation.flat[cells],
                  state.origin.flat[cells], state.motion.flat[cells], y * grid.w + x,
                  state.family.tags.flat[cells] if state.family else None)


def _lift(grid, state, moving, held, field, origin):
    weight = _weights(grid, moving, state.land, held)
    reached = weight > 0
    floor = islands._sea_floor(grid, state.elevation, reached, state.land)
    field[reached] += weight[reached] * (floor - field[reached])
    field[moving] = np.minimum(field[moving], islands.FILL_CEILING_M)
    origin[reached] = -1


def _rays(grid, stamp):
    """A conservative cap around the destination, including edge samples."""
    xyz = grid.xyz.reshape(-1, 3)
    centres = xyz[stamp.cells]
    anchor = int(np.searchsorted(stamp.cells, stamp.anchor))
    margin = math.hypot(math.pi / grid.h, math.tau / grid.w)
    for step in stamp.chain:
        checkpoint()
        if step.scale > 1:
            reach = np.arccos(np.clip(centres @ step.pivot, -1, 1)).max()
            if (reach + margin / 2) * step.scale >= math.pi:
                raise Conflict("antipode")
        centres = step.apply(centres)
        margin *= max(1., step.scale)
    middle = centres[anchor]
    radius = math.acos(np.clip((centres @ middle).min(), -1., 1.))
    cap = min(math.pi, radius + margin * 2)
    return np.flatnonzero(xyz @ middle >= math.cos(cap)), middle, anchor


def _lookup(grid, stamp, table, vectors):
    """Inverse sample from the original stamp, including after repeated moves."""
    for step in reversed(stamp.chain):
        vectors = step.apply(vectors, inverse=True, strict=False)
    valid = np.isfinite(vectors[:, 0])
    vectors[~valid] = (1, 0, 0)
    lat = np.arctan2(vectors[:, 2], np.hypot(vectors[:, 0], vectors[:, 1]))
    lon = np.arctan2(vectors[:, 1], vectors[:, 0])
    # Round only floating-point noise at cell centres and half-cell ties.
    rows = np.round((.5 - lat / math.pi) * grid.h - .5, 10)
    cols = np.round((.5 + lon / math.tau) * grid.w - .5, 10)
    corners, weights = islands._corners_of(table, rows, cols)
    indexes = np.stack([table[cell] for cell in corners])
    weights = np.stack(weights) * (indexes >= 0) * valid
    return indexes, weights


def _sample(grid, stamp, table, cells):
    """Masked bilinear land and shelf samples. A tie goes to the NW sample."""
    indexes, weights = _lookup(grid, stamp, table, grid.xyz.reshape(-1, 3)[cells])
    membership = stamp.weight[indexes]
    dry = weights * (membership == 1)
    fraction = dry.sum(axis=0)
    land = fraction >= 0.5
    # Four quarter-cell samples only along the ambiguous contour. Two
    # votes each leaves the decision with the cell centre.
    edge = np.flatnonzero((fraction > 0) & (fraction < 1))
    if edge.size:
        y, x = np.divmod(cells[edge], grid.w)
        votes = np.zeros(edge.size, dtype=int)
        for dy, dx in ((-.25, -.25), (-.25, .25), (.25, -.25), (.25, .25)):
            a, b = grid.lat[y] - dy * math.pi / grid.h, grid.lon[x] + dx * math.tau / grid.w
            vectors = np.column_stack((np.cos(a) * np.cos(b), np.cos(a) * np.sin(b), np.sin(a)))
            ids, values = _lookup(grid, stamp, table, vectors)
            votes += (values * (stamp.weight[ids] == 1)).sum(axis=0) >= .5
        land[edge] = votes + land[edge] >= 3
    wet = weights * (membership < 1)
    mixed = np.where(land, dry, wet)
    share = np.where(land, 1., (wet * membership).sum(axis=0))
    height = (mixed * stamp.height[indexes]).sum(axis=0) / np.maximum(mixed.sum(axis=0), 1e-15)
    closest = indexes[mixed.argmax(axis=0), np.arange(len(cells))]
    return land, height, share, closest


def _deposit(grid, stamp, label, owners, field, origin, motion, held, report, family):
    near, centre, anchor = _rays(grid, stamp)
    table = np.full(field.shape, -1, np.int32)
    table.flat[stamp.cells] = np.arange(len(stamp.cells))
    destinations = []
    for start in range(0, len(near), 65536):
        checkpoint()
        cells = near[start:start + 65536]
        land, z, blend, source = _sample(grid, stamp, table, cells)
        destinations.append(cells[land])
        shelf = ~land & (blend > 0)
        blocked = held.flat[cells] | (owners.flat[cells] != 0)
        report["clipped_shelf"] += int(np.count_nonzero(shelf & blocked))
        if np.any(land & held.flat[cells]):
            raise Conflict("held")
        # Stationary land wins. Sorted target IDs break ties between movers.
        write = (blend > 0) & ~blocked
        dest = cells[write]
        value = field.flat[dest]
        field.flat[dest] = np.where(land[write], z[write], value + blend[write] * (z[write] - value))
        origin.flat[dest] = stamp.origin[source[write]]
        motion.flat[dest] = stamp.motion[source[write]]
        owners.flat[cells[land & ~blocked]] = label
        if family:
            keep = land & ~blocked
            family.tags.flat[cells[keep]] = stamp.members[source[keep]]
    placed = np.concatenate(destinations) if destinations else np.empty(0, dtype=int)
    xyz = grid.xyz.reshape(-1, 3)
    if not len(placed):
        # A sub-cell island must survive. Never displace an unrelated island.
        cell = int(np.argmax(np.round(xyz @ centre, 14)))
        if held.flat[cell]:
            raise Conflict("held")
        if not owners.flat[cell]:
            field.flat[cell], origin.flat[cell] = stamp.height[anchor], stamp.origin[anchor]
            motion.flat[cell] = stamp.motion[anchor]
            owners.flat[cell] = label
            if family:
                family.tags.flat[cell] = stamp.members[anchor]
        placed = np.array([cell])
        report["subcell"].append(label)
    return placed, int(placed[np.argmax(np.round(xyz[placed] @ centre, 14))])


def _identify(grid, source, owners, names, anchors, footprints, op, report, *, land=None):
    """Reconcile connectivity with logical owners, including full overlap."""
    index = selection(grid, owners > 0 if land is None else land, source)
    parents = defaultdict(set)
    stride = len(index.parts) + 1
    for code in np.unique(owners.astype(np.int64) * stride + index.labels):
        old, new = divmod(int(code), stride)
        if old:
            parents[new].add(names[old])
    for name, cells in footprints.items():
        for new in np.unique(index.labels.flat[cells]):
            parents[int(new)].add(name)
    singles = defaultdict(list)
    joins = defaultdict(int)
    for part in index.parts:
        ids = sorted(parents[part["label"]])
        if not ids:
            part["id"] = _id(op.id, "island", part["id"])
            report["parents"][part["id"]] = []
        elif len(ids) > 1:
            if not op.join:
                raise Conflict("join")
            rank = joins[tuple(ids)]
            joins[tuple(ids)] += 1
            part["id"] = _id(op.id, "join", *ids, str(rank))
            report["parents"][part["id"]] = ids
        else:
            singles[ids[0]].append(part)
    for name, rows in singles.items():
        anchor_label = index.labels.flat[anchors[name]]
        rows.sort(key=lambda p: (p["label"] != anchor_label, -p["area_km2"], p["anchor"][::-1]))
        rows[0]["id"] = name
        if len(rows) > 1:
            report["split"].append(name)
        for rank, row in enumerate(rows[1:], 1):
            row["id"] = _id(op.id, name, "split", str(rank))
            report["parents"][row["id"]] = [name]
    return index


def _identity(chain):
    """A return to the original pose also restores the exact seabed.

    Scales about a transported pivot multiply. For unrelated pivots use
    the general sampler instead of assuming the scale factors cancel.
    """
    matrix = np.eye(3)
    scale = 1.
    pivot = None
    for step in chain:
        if step.scale != 1:
            if pivot is not None and not np.allclose(step.pivot, pivot, atol=1e-12, rtol=0):
                return False
            pivot = step.pivot
            scale *= step.scale
        matrix = step.matrix @ matrix
        if pivot is not None:
            pivot = step.matrix @ pivot
    return abs(scale - 1) < 1e-12 and np.allclose(matrix, np.eye(3), atol=1e-12, rtol=0)


def replay(grid, elevation, initial, source, records, *, held=None, dry=False):
    """Return a new result or reject the transaction without writing inputs.

    Stable IDs address components. A label and an array index are valid only
    for the current operation. Consecutive moves re-use the original lift,
    so intermediate locations leave no trace on the seabed.
    """
    return replay_parsed(grid, elevation, initial, source, operations(records), held=held, dry=dry)


def replay_parsed(grid, elevation, initial, source, parsed, *, held=None, dry=False):
    if not parsed:
        return Result(elevation, initial, None, [])
    shape = (grid.h, grid.w)
    if held is None:
        held = np.zeros(shape, bool)
    if elevation.shape != shape or held.shape != shape or initial.labels.shape != shape:
        raise ValueError("grid")
    origin = np.arange(elevation.size, dtype=np.int32).reshape(shape)
    poses = [Pose(np.eye(3))]
    state = Result(elevation, initial, origin, [], np.zeros(shape, np.int32), poses)
    stamps = {}
    previous = None
    chain = []
    background = None
    for op in parsed:
        checkpoint()
        by_id = {part["id"]: part for part in state.index.parts}
        if any(name not in by_id for name in op.targets):
            raise Conflict("target")
        report = {"id": op.id, "parents": {}, "split": [], "subcell": [], "clipped_shelf": 0}
        if op.brush or op.islands:
            family = state.family.copy() if state.family else None
            if op.islands:
                from .archipelago import apply
                family = family or Family.empty(shape)
                field = state.elevation.copy()
                first = len(family.names)
                apply(grid, field, op.islands, family=family)
                changed = field != state.elevation
                if (held & changed).any():
                    raise Conflict("held")
                # Negative inland depressions may already be dry land.
                land = state.land | (field > 0)
                family.tags[state.land & (family.tags >= first)] = 0
                origin = state.origin.copy()
                origin[land & ~state.land] = -1
                report["group_id"] = op.id
            else:
                field, land, origin = paint(grid, state, op.brush, held, dry, report)
                if family:
                    family.tags[~land] = 0
            names = [""] + list(by_id)
            anchors = {name: p["anchor"][1] * grid.w + p["anchor"][0] for name, p in by_id.items()}
            owners = np.where(land, state.index.labels, 0)
            index = _identify(grid, source, owners, names, anchors, {}, op, report, land=land)
            survivors = set(np.unique(owners))
            report.update(before=len(by_id), after=len(index.parts),
                          removed=[names[i] for i in range(1, len(names))
                                   if i not in survivors])
            motion = np.where(land == state.land, state.motion, 0)
            state = Result(field, index, origin, [*state.reports, report], motion, poses, family)
            # A stroke can touch shelves and open a distant basin. Start
            # a new sampling boundary even if component count is unchanged.
            stamps.clear()
            previous = background = None
            continue
        selected = np.isin(state.index.labels, [by_id[name]["label"] for name in op.targets])
        if op.kind != "duplicate" and np.any(selected & held):
            raise Conflict("held")
        # Take every source from the same revision, before changing any cell.
        moving = {}
        tags = {}
        for name in op.targets if op.transform else ():
            original = stamps.get(name) or _snapshot(grid, state, by_id[name], held)
            target = name
            if op.kind == "duplicate":
                target = _id(op.id, "copy", name)
                report["parents"][target] = [name]
            moving[target] = original.carried(op, poses, tags)

        repeat = op.kind == "move" and previous == op.targets
        chain = [*chain, op.transform] if repeat else [op.transform]
        if op.kind == "move" and _identity(chain):
            base = background[0] if repeat else state
            state = replace(base, reports=[*state.reports, report])
            stamps.update(moving)
            previous = None
            continue
        if repeat:
            base, field, origin = background
            field, origin = field.copy(), origin.copy()
        else:
            base = state
            field, origin = base.elevation.copy(), base.origin.copy()
            if op.kind != "duplicate":
                _lift(grid, base, selected, held, field, origin)
            background = (base, field.copy(), origin.copy()) if op.kind == "move" else None

        motion = base.motion.copy()
        motion[origin < 0] = 0
        names = [""] + [part["id"] for part in base.index.parts]
        anchors = {part["id"]: part["anchor"][1] * grid.w + part["anchor"][0]
                   for part in base.index.parts}
        owners = base.index.labels.copy()
        if op.kind != "duplicate":
            owners[np.isin(owners, [names.index(name) for name in op.targets])] = 0
        footprints = {}
        family = base.family.copy() if base.family else None
        if family and op.kind != "duplicate":
            family.tags[owners == 0] = 0
        for name, stamp in moving.items():
            checkpoint()
            if name not in anchors:
                names.append(name)
            label = names.index(name)
            cells, anchors[name] = _deposit(grid, stamp, label, owners, field, origin, motion, held, report, family)
            footprints[name] = cells
        report["subcell"] = [names[label] for label in report["subcell"]]
        if family and op.kind == "duplicate":
            family.duplicate(owners > len(base.index.parts), op.id)
        index = _identify(grid, source, owners, names, anchors, footprints, op, report)
        state = Result(field, index, origin, [*state.reports, report], motion, poses, family)

        # Joining or splitting changes the source footprint. The next
        # operation on any of the children samples that new coast.
        split_or_joined = set(report["split"])
        split_or_joined.update(item for parents in report["parents"].values()
                               if len(parents) > 1 for item in parents)
        stamps.update(moving)
        if family and op.kind == "duplicate":
            stamps.clear()
        remaining = {part["id"] for part in index.parts} - split_or_joined
        stamps = {name: stamp for name, stamp in stamps.items() if name in remaining}
        previous = op.targets if op.kind == "move" and set(moving) <= remaining else None
    return state

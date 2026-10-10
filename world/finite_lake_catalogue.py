"""Observed finite lake pools on a verified elapsed water cycle.

Pool identities belong to native terrain hierarchy nodes. Merges use their
parent and recession restores children. A dry node receiving runoff is not
painted as a lake. These snapshots do not establish salinity or permanence.
"""
from __future__ import annotations

from dataclasses import dataclass
import json
import math

import numpy as np

from .finite_water_state import _depth
from .water_cycle_replay import recover_water_cycle, RecoveredWaterCycle


@dataclass(frozen=True)
class FiniteLakePool:
    id: int
    level_m: float
    head_spread_m: float
    area_m2: float
    volume_m3: float
    maximum_depth_m: float
    cells: np.ndarray  # flat native wet-cell indices only


@dataclass(frozen=True)
class FiniteLakeSnapshot:
    completed_steps: int
    pool_id: np.ndarray  # 0 means no observed liquid, positive hierarchy id
    pools: tuple[FiniteLakePool, ...]
    depth_m: np.ndarray
    volume_m3: float


@dataclass(frozen=True)
class FiniteLakeCatalogue:
    geometry_sha256: str  # identity namespace, distinct from forcing revision
    recovery: RecoveredWaterCycle
    snapshots: tuple[FiniteLakeSnapshot, ...]  # initial + each elapsed endpoint
    recorded_array_bytes: int
    model_version: int = 1
    scope: str = ('Observed liquid pools on supplied elapsed forcing; no salinity, '
                  'permanence, inferred future seasons or production lake migration.')


def _snapshot(geometry, depth, completed_steps):
    """Canonical active pool identities from observed heads and native strata.

    A parent exists at/above its birth saddle only when the observed depth
    reconstructs the whole connected pool. Otherwise its children keep their
    identities. At an exactly full saddle, shared pools already use the parent,
    consistent with the coupled solver's full-sibling merge. No water is added.
    """
    _depth(geometry, depth)
    hierarchy = geometry.hierarchy
    z = geometry.elevation.ravel(); water = depth.ravel()
    ids = np.zeros(z.size, dtype='<i4'); pools = []
    pending = [node.id for node in reversed(hierarchy.nodes) if node.parent <= 0]
    while pending:
        number = pending.pop(); node = hierarchy.nodes[number - 1]
        members = hierarchy.cells(number)
        wet = members[water[members] > 0]
        if not wet.size:
            continue
        heads = z[wet] + water[wet]
        level = float(heads.min())
        expected = np.maximum(level - z[members], 0.)
        shared = ((not node.children or level >= node.birth_m)
                  and np.allclose(expected, water[members], rtol=1e-12, atol=1e-8))
        if not shared:
            if not node.children:
                raise ValueError('Observed finite lake does not form a level native pool')
            pending.extend(reversed(node.children))
            continue
        wet = np.sort(wet).copy(); wet.setflags(write=False)
        ids[wet] = number
        pools.append(FiniteLakePool(number, level, float(heads.max() - level),
            math.fsum(geometry.areas[wet]), math.fsum(geometry.areas[wet] * water[wet]),
            float(water[wet].max()), wet))
    if not np.array_equal(ids > 0, water > 0):
        raise ValueError('Finite lake catalogue does not account for every observed wet cell')
    ids = ids.reshape(depth.shape); ids.setflags(write=False)
    return FiniteLakeSnapshot(completed_steps, ids, tuple(sorted(pools, key=lambda p: p.id)),
        depth, math.fsum(pool.volume_m3 for pool in pools))


def catalogue_water_cycle(session, state, *, max_events=100000,
                          max_record_bytes=512 * 1024**2):
    """Build lake observations and timed flow evidence from saved progress.

    Missing seasons remain missing in recovery.frames. Hierarchy definitions
    remain available through session.geometry: a referenced spill/runoff node
    need not contain water at either endpoint. Existing production LakeNode's
    annual proxy budget and regime labels are deliberately not reused here.
    """
    recovered = recover_water_cycle(session, state, max_events=max_events,
                                    max_record_bytes=max_record_bytes)
    depths = (recovered.initial_depth_m, *(frame.water.depth_m for frame in recovered.frames))
    # Shared depth/flow arrays are counted by recovery. Snapshot id rasters and
    # wet-cell lists are the only extra retained array allocations here.
    recorded_bytes = recovered.recorded_array_bytes + sum(
        value.size * 4 + int(np.count_nonzero(value)) * 8 for value in depths)
    if recorded_bytes > max_record_bytes:
        raise ValueError('Finite lake catalogue arrays exceed the configured byte budget')
    snapshots = [_snapshot(session.geometry, recovered.initial_depth_m, recovered.start_step)]
    for frame in recovered.frames:
        snapshots.append(_snapshot(session.geometry, frame.water.depth_m, frame.end_step))
    session.validate(state)
    if not np.array_equal(snapshots[-1].depth_m, state.depth_m):
        raise ValueError('Finite lake catalogue no longer matches saved progress')
    # Geometry identity persists across altered forcing/year length on the same
    # terrain; the recovered context separately binds those source/time inputs.
    namespace = json.loads(session._context_json)['geometry_sha256']
    return FiniteLakeCatalogue(namespace, recovered, tuple(snapshots), recorded_bytes)

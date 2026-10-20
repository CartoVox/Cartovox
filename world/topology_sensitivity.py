"""Raster coastline stress checks, separate from measured world geography.

An inset removes one cardinal coastal cell; an outset adds one. Neither is
a physical coastal model or an estimate of finer terrain. We retain the
measured mask unchanged and report whether these perturbations split/join
continent-sized pieces. Longitude wraps; the latitude edges never connect.
"""
from __future__ import annotations

import numpy as np

from .analysis import CONTINENT_MIN_AREA_KM2


def _labels(mask):
    import cv2

    count, labels = cv2.connectedComponents(mask.astype(np.uint8), connectivity=4)
    parent = list(range(count))

    def root(node):
        while parent[node] != node:
            parent[node] = parent[parent[node]]
            node = parent[node]
        return node

    left, right = labels[:, 0], labels[:, -1]
    for a, b in zip(left[(left > 0) & (right > 0)], right[(left > 0) & (right > 0)]):
        a, b = root(int(a)), root(int(b))
        if a != b:
            parent[max(a, b)] = min(a, b)
    lookup = np.asarray([root(i) for i in range(count)], dtype=np.int32)
    return lookup[labels], count


def coastline_sensitivity(grid, land):
    """One-cell sensitivity at the supplied grid, without modifying ``land``.

    Only pieces at least the existing continent threshold are considered.
    ``split_secondary_core_share`` counts surviving inset cores outside the
    largest core of each original component, over *original* land area.
    ``joined_secondary_land_share`` counts original continents outside the
    largest original continent of each outset component, over original land.
    These are deliberately different stress measures, never confidence bounds.
    """
    land = np.asarray(land, dtype=bool)
    if land.shape != (grid.h, grid.w) or not land.size:
        raise ValueError('Coastline sensitivity requires the complete grid mask.')
    area = np.broadcast_to(grid.cell_area_km2, land.shape)
    if not np.isfinite(area).all() or np.any(area <= 0):
        raise ValueError('Coastline sensitivity requires positive finite cell areas.')
    inset = land & np.roll(land, 1, axis=1) & np.roll(land, -1, axis=1)
    outset = land | np.roll(land, 1, axis=1) | np.roll(land, -1, axis=1)
    inset[1:] &= land[:-1]
    inset[:-1] &= land[1:]
    outset[1:] |= land[:-1]
    outset[:-1] |= land[1:]

    labels, count = _labels(land)
    inner, inner_count = _labels(inset)
    outer, outer_count = _labels(outset)
    original_area = np.bincount(labels.ravel(), weights=area.ravel(), minlength=count)
    original_area[0] = 0
    inner_area = np.bincount(inner.ravel(), weights=area.ravel(), minlength=inner_count)
    inner_area[0] = 0
    # An inset core belongs to exactly one original component. An original
    # component belongs to exactly one outset component. Background is ignored.
    core_parent = np.zeros(inner_count, dtype=np.int32)
    np.maximum.at(core_parent, inner.ravel(), labels.ravel())
    core_parent[0] = 0
    outer_parent = np.zeros(count, dtype=np.int32)
    np.maximum.at(outer_parent, labels.ravel(), outer.ravel())
    outer_parent[0] = 0

    def affected(groups, weights, group_count):
        significant = weights >= CONTINENT_MIN_AREA_KM2
        totals = np.bincount(groups[significant], weights=weights[significant],
                             minlength=group_count)
        counts = np.bincount(groups[significant], minlength=group_count)
        largest = np.zeros(group_count)
        np.maximum.at(largest, groups[significant], weights[significant])
        return int(np.count_nonzero(counts >= 2)), float((totals - largest).sum())

    splits, split_area = affected(core_parent, inner_area, count)
    joins, joined_area = affected(outer_parent, original_area, outer_count)
    total = float(original_area.sum())
    effects = []
    if splits:
        effects.append(f'inset splits {splits} large landmass' + ('es' if splits != 1 else ''))
    if joins:
        effects.append(f'outset joins {joins} group' + ('s' if joins != 1 else ''))
    return {
        'schema_version': 1,
        'available': True,
        'basis': 'one_cardinal_cell_coastal_perturbation',
        'resolution': [int(grid.w), int(grid.h)],
        'minimum_piece_area_km2': CONTINENT_MIN_AREA_KM2,
        'split_landmass_count': splits,
        'joined_landmass_group_count': joins,
        'split_secondary_core_share': split_area / max(total, 1.0),
        'joined_secondary_land_share': joined_area / max(total, 1.0),
        'sensitive': bool(splits or joins),
        'note': ('Coast stress check: a one-cell ' + ' and '.join(effects)
                 + '. This diagnostic does not predict finished connections.') if effects else None,
    }

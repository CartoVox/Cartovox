"""Authored islands. A member can own several disconnected patches, never its neighbours."""
from dataclasses import dataclass
import re

import numpy as np


@dataclass
class Family:
    tags: np.ndarray
    names: list[str]

    @classmethod
    def empty(cls, shape):
        return cls(np.zeros(shape, np.int32), [''])

    def copy(self):
        return Family(self.tags.copy(), self.names.copy())

    def register(self, group, count):
        if not isinstance(group, str) or not re.fullmatch(r'[a-zA-Z0-9_-]{1,88}', group):
            raise ValueError('group')
        start = len(self.names)
        if group + ':1' in self.names:
            raise ValueError('duplicate_id')
        self.names.extend(f'{group}:{i+1}' for i in range(count))
        return start

    def duplicate(self, cells, group):
        # A subset can be copied too. Never attach it to the old chain.
        used = np.unique(self.tags[cells])
        used = used[used > 0]
        if len(used):
            offset = self.register(group, len(used))
            mask = cells & (self.tags != 0)
            self.tags[mask] = np.searchsorted(used, self.tags[mask]) + offset

    def groups(self, index):
        """Return component references only for groups safe to lift whole."""
        from .candidate_transforms import MAX_TARGETS
        groups = {}
        totals = np.bincount(self.tags.ravel(), minlength=len(self.names))
        for i, name in enumerate(self.names[1:], 1):
            key = name.split(':')[0]
            groups.setdefault(key, dict(id=key, members=[], parts=[], joined=False))['members'].append(
                dict(id=name, cells=int(totals[i])))
        if not groups:
            return []
        # Also count untagged land in a joined component. No bounding boxes.
        stride = len(self.names)
        owners = {}
        for pair in np.unique(index.labels.astype(np.int64) * stride + self.tags):
            label, tag = divmod(int(pair), stride)
            if label:
                owners.setdefault(label, set()).add(self.names[tag].split(':')[0])
        for label, names in owners.items():
            for group in names - {''}:
                row = groups[group]
                if len(names) != 1 or len(row['parts']) >= MAX_TARGETS:
                    row['joined'] = True
                else:
                    row['parts'].append(index.parts[label-1])
        return list(groups.values())

    def built(self, land, nudges, *, wrap_x=True, wrap_y=False):
        """One row per ordinal, including members with no surviving ground."""
        tags = np.where(land, self.tags, 0)
        groups = [''] + [name.split(':')[0] for name in self.names[1:]]
        joined, touching = set(), set()
        # Detect contacts in either direction, including across the date line.
        for dy, dx in ((0, 1), (1, -1), (1, 0), (1, 1)):
            other = np.roll(tags, (dy, dx), (0, 1))
            contact = land & np.roll(land, (dy, dx), (0, 1)) & (tags != other)
            if dy and not wrap_y:
                contact[0] = False
            if dx and not wrap_x:
                contact[:, 0 if dx > 0 else -1] = False
            for a, b in set(zip(tags[contact].tolist(), other[contact].tolist())):
                touching.update((a, b))
                if groups[a] != groups[b]:
                    joined.update((a, b))
        detached = {s['id'] for op in nudges if op.get('mode') == 'island_move'
                    and (s := op.get('family_selection')) and s.get('detach')}
        runs = [[] for _ in self.names]
        flat = tags.ravel()
        cuts = np.r_[0, np.flatnonzero(flat[1:] != flat[:-1]) + 1, flat.size]
        for start, stop in zip(cuts, cuts[1:]):
            if flat[start]:
                runs[flat[start]].append([int(start), int(stop-start)])
        totals = np.bincount(self.tags.ravel(), minlength=len(self.names))
        return [dict(id=name, group=groups[i], runs=runs[i], touching=i in touching,
                     status=('joined' if i in joined else 'present') if runs[i] else
                     'detached' if name in detached else 'submerged' if totals[i] else 'removed')
                for i, name in enumerate(self.names[1:], 1)]


#: Of a chain drawn before chains were kept, when its islands cannot be told
#: from the ground round them: its cells, for the reader to say why one
#: island moves alone.
UNKNOWN = 'unknown'


def from_strokes(grid, land, nudges, known=()):
    """The islands of archipelagos drawn before chains were kept (15 December
    2026), as rows of :meth:`Family.built`, worked out from their saved
    strokes. A rebuild registers them (world/archipelago.group_of); until
    then the world's file has none.

    The stroke draws the same islands again, so the land inside them is the
    chain's. It no longer is once a move carried one off: then every row is
    ``UNKNOWN``. ``known`` are the chains the file has already."""
    from . import archipelago as ar
    from .crisp_coasts import island_mask
    from .edit_schema import enabled_operations
    from .terrain_protection import polygon_mask
    import math
    operations = enabled_operations(nudges)
    family, unknown = Family.empty(land.shape), set()
    for place, op in enumerate(operations):
        if op.get('mode') != ar.MODE or op.get('group_id'):
            continue
        group = ar.group_of(op)
        if group is None or group in known or f'{group}:1' in family.names:
            continue
        try:
            islands = ar.generate(op, grid.radius_km, cell_km=math.pi * grid.radius_km / grid.h)
        except ValueError:
            continue
        first = family.register(group, len(islands))
        drawn = np.zeros(land.shape, bool)
        for index, island in enumerate(islands):
            inside = island_mask(grid, island)
            drawn |= inside
            family.tags[inside & land & (family.tags == 0)] = first + index
        for later in operations[place + 1:]:
            if later.get('mode') != 'island_move':
                continue
            corners = [(float(p['lat']), float(p['lon'])) for p in later.get('polygon') or []]
            if len(corners) > 2 and (polygon_mask(grid, corners) & drawn).any():
                unknown.add(group)
    if len(family.names) < 2:
        return []
    return [dict(row, status=UNKNOWN) if row['group'] in unknown else row
            for row in family.built(land, operations, wrap_x=getattr(grid, 'wraps', True),
                                    wrap_y=getattr(grid, 'wraps_y', False))]


def of_world(world_dir, saved=None, grid=None, land=None):
    """Every authored island of a world's saved ground: the rows its file
    keeps, and those of older archipelagos (:func:`from_strokes`)."""
    import json
    import os
    from .manifest import read_json
    if saved is None:
        with np.load(os.path.join(world_dir, 'world_data.npz'), allow_pickle=False) as opened:
            return of_world(world_dir, opened, grid, land)
    rows = json.loads(saved['island_families'].tobytes()) if 'island_families' in saved.files else []
    nudges = (read_json(os.path.join(world_dir, 'overrides.json'), {}) or {}).get('elevation_nudges') or []
    known = {row['group'] for row in rows}
    if not any(isinstance(op, dict) and op.get('mode') == 'archipelago' and not op.get('group_id')
               and op.get('id') not in known for op in nudges):
        return rows
    if grid is None:
        from .grid_for import grid_for
        from .manifest import load_manifest
        from .sculpt_preview import _world_radius_km
        height, width = saved['elevation'].shape
        grid = grid_for(world_dir, width, height, _world_radius_km(world_dir, load_manifest(world_dir) or {}))
    if land is None:
        from .island_moves import _land
        land = _land(grid, np.asarray(saved['elevation'], dtype=np.float32))
    return rows + from_strokes(grid, land, nudges, known)


def validate(selection):
    """Check a compact footprint without allocating a caller-sized grid."""
    if not isinstance(selection, dict):
        raise ValueError('Invalid island selection')
    w, h, name, runs = (selection.get(k) for k in ('width', 'height', 'id', 'runs'))
    if (any(type(n) is not int or not 0 < n <= 65536 for n in (w, h))
            or not isinstance(name, str) or not re.fullmatch(r'[a-zA-Z0-9_-]{1,88}(:[1-9][0-9]{0,5})?', name)
            or type(selection.get('detach', False)) is not bool or (selection.get('detach') and ':' not in name)
            or not isinstance(runs, list) or not 0 < len(runs) <= 65536):
        raise ValueError('Invalid island selection')
    end = 0
    for run in runs:
        if (not isinstance(run, list) or len(run) != 2 or any(type(n) is not int for n in run)
                or run[0] < end or run[1] < 1 or sum(run) > w*h):
            raise ValueError('Invalid island selection')
        end = sum(run)


def selected(grid, selection, family=None):
    validate(selection)
    if (grid.w, grid.h) != (selection['width'], selection['height']):
        raise ValueError('Island selection belongs to a different grid')
    mask = np.zeros((grid.h, grid.w), bool)
    for start, count in selection['runs']:
        mask.flat[start:start+count] = True
    if family:
        key = selection['id']
        owned = np.array([s == key or s.startswith(key + ':') for s in family.names])
        mask &= owned[family.tags]
    return mask

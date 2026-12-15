"""Replay Shape in a workshop chart. Coordinates are km internally, metres in history."""
from __future__ import annotations

import math
import numpy as np

from .candidate_transforms import Conflict
from .island_families import Family
from .progress import checkpoint
from .workshop_shape import select


def near(delta, period):
    return (delta + period/2) % period - period/2 if period else delta


def neighbours(base, mask):
    result = np.zeros_like(mask)
    for axis, wrap in enumerate((base.wrap_y, base.wrap_x or base.spec.disc)):
        for side in (-1, 1):
            shifted = np.roll(mask, side, axis)
            if not wrap:
                shifted.swapaxes(0, axis)[0 if side > 0 else -1] = False
            result |= shifted
    return result


def winds(mask, wx, wy):
    """Can the component be lifted to a single copy of the plane?

    Contract connected patches in a cut-open chart. Seam links carry
    integer sheet offsets. A non-zero cycle winds around the tube.
    """
    import cv2
    if not ((wx and mask.any(0).all()) or (wy and mask.any(1).all())):
        return False
    _, part = cv2.connectedComponents(mask.astype('uint8'), connectivity=4)
    joins = {}
    for rows, dx, dy in ((part.T, int(bool(wx)), 0), (part, 0, int(bool(wy)))):
        if not (dx or dy):
            continue
        for a, b in zip(rows[-1], rows[0]):
            if a and b:
                joins.setdefault(a, set()).add((b, dx, dy))
                joins.setdefault(b, set()).add((a, -dx, -dy))
    visited = {}
    for root in joins:
        if root in visited:
            continue
        todo = [(root, 0, 0)]
        while todo:
            node, x, y = todo.pop()
            if node in visited:
                if visited[node] != (x, y):
                    return True
                continue
            visited[node] = (x, y)
            todo.extend((j, x+dx, y+dy) for j, dx, dy in joins[node])
    return False


class Replay:
    def __init__(self, base, history):
        self.base = base
        self.wx = base.width if base.wrap_x else None
        self.wy = base.height if base.wrap_y else None
        self.z = base.z.copy()
        self.land = base.land.copy()
        self.family = Family.empty(self.z.shape)
        self.origin = np.arange(self.z.size, dtype=np.int32).reshape(self.z.shape)
        if base.spec.disc:
            self.motion = np.zeros_like(self.origin)
            self.poses = [None]
        self.turn = np.zeros_like(self.z, dtype=float)
        self.changed = np.zeros_like(self.land)
        self.index = select(base, self.land)
        self.reports = []
        self.seeds = {}
        for op in history:
            checkpoint()
            self.report = dict(id=op['id'])
            old = self.land.copy()
            if op['kind'] == 'archipelago':
                self.chain(op)
            elif 'points' in op:
                self.stroke(op)
            else:
                self.move(op)
            if 'points' in op:
                self.origin[old != self.land] = -1
            self.index = select(base, self.land)
            if 'targets' in op and op['kind'] != 'delete':
                labels = np.unique(self.index.labels[self.arrived])
                self.report['parents'] = {self.index.parts[i-1]['id']: op['targets'] for i in labels if i}
            self.reports.append(self.report)

    def xy(self, pair):
        x, y = np.asarray(pair, float)/1000
        b = self.base
        if abs(x) > b.width/2+.001 or abs(y) > b.height/2+.001:
            raise Conflict('held')
        return x, y

    def metric(self, y, dy):
        """Mean east-west stretch along a meridian on the actual tube."""
        b = self.base
        if 'scale' not in b.frame:
            return 1.
        v = math.tau/b.height
        return b.grid.mean_radius_km(y*v, (y+dy)*v)/b.grid.major_km

    def move(self, op):
        b = self.base
        ids = {part['id']: part['label'] for part in self.index.parts}
        if any(t not in ids for t in op['targets']):
            raise Conflict('target')
        mask = np.isin(self.index.labels, [ids[t] for t in op['targets']])
        if np.any(mask & ~b.mutable):
            raise Conflict('held')
        copying = op['kind'] == 'duplicate'
        remaining = self.land if copying else self.land & ~mask
        if op['kind'] != 'delete':
            a, c = self.xy(op['pivot'])
            u, v = self.xy(op.get('destination', op['pivot']))
            angle = math.radians(op.get('turn_udeg', 0)/1e6)
            scale = op.get('scale_ppm', 1000000)/1e6
            co, si = math.cos(angle), math.sin(angle)
            dx, dy = near(b.x[mask]-a, self.wx), near(b.y[mask]-c, self.wy)
            winding = winds(mask, self.wx, self.wy)
            if winding and (angle or scale != 1):
                raise Conflict('winding')
            # A winding strip translates in phase. A compact island keeps
            # its true width when going from the outer to the inner wall.
            if not winding:
                dx = dx*self.metric(c, dy)
            north = scale*(co*dy-si*dx)
            east = scale*(co*dx+si*dy)/(1. if winding else self.metric(v, north))
            if not winding and ((self.wx and np.any(np.abs(east) >= self.wx/2))
                                or (self.wy and np.any(np.abs(north) >= self.wy/2))):
                raise Conflict('winding')
            x, y = u+east, v+north
            dest, valid = b.sample(x, y)
            if not (valid & b.mutable.ravel()[dest]).all():
                raise Conflict('held')
            dx, dy = near(b.x-u, self.wx), near(b.y-v, self.wy)
            if not winding:
                dx *= self.metric(v, dy)
            north = (co*dy+si*dx)/scale
            east = (co*dx-si*dy)/scale/(1. if winding else self.metric(c, north))
            src, valid = b.sample(a+east, c+north)
            if self.wx:
                valid &= np.abs(east) <= self.wx/2
            if self.wy:
                valid &= np.abs(north) <= self.wy/2
            valid &= b.inside
            arrive = valid & mask.ravel()[src]
            # A sub-cell island must survive a turn, even if a cell centre
            # misses its inverse footprint.
            selected = self.index.labels[mask]
            landed = self.index.labels.ravel()[src[arrive]]
            for label in np.setdiff1d(selected, landed):
                choices = np.flatnonzero((selected == label) & ~arrive.ravel()[dest])
                if not choices.size:
                    raise Conflict('overlap')
                i = choices[0]
                arrive.flat[dest[i]] = True
                src.flat[dest[i]] = np.flatnonzero(mask)[i]
            if np.any(arrive & ~b.mutable):
                raise Conflict('held')
            if not op.get('join') and (remaining & (arrive | neighbours(b, arrive))).any():
                raise Conflict('join')
            self.arrived = arrive
            if not b.spec.disc and not copying and not b.guide:
                # Only move a seed if its entire surviving dry plate moved.
                owner = b.tec.plate_id.ravel()[np.maximum(self.origin, 0)]
                whole = np.setdiff1d(np.unique(owner[mask]), np.unique(owner[remaining]))
                for plate in b.tec.plates:
                    pid = plate['id']
                    if pid in whole:
                        mine = np.flatnonzero(mask & (owner == pid))
                        chosen = int(mine[len(mine)//2])
                        offset = np.searchsorted(np.flatnonzero(mask), chosen)
                        cell = dest[offset]
                        self.seeds[pid] = dict(x_km=round(float(b.x.flat[cell]), 1),
                                               y_km=round(float(b.y.flat[cell]), 1),
                                               heading_deg=round((plate['heading_deg'] -
                                                   math.degrees(self.turn.flat[chosen]+angle)) % 360, 1))
                self.report['whole_plates'] = whole.tolist()
            shelf = neighbours(b, mask) & ~self.land & b.mutable & ~neighbours(b, self.land & ~mask)
            carried = arrive | (valid & shelf.ravel()[src] & b.mutable & ~remaining)
            take = src[carried]
            if b.spec.disc:
                from types import SimpleNamespace
                from .island_moves import rotation
                def point(x, y):
                    address = b.sample(x, y)[0]
                    return b.grid.lat2d_deg.flat[address], b.grid.lon2d_deg.flat[address]
                matrix = rotation(point(a, c), point(u, v), math.degrees(angle))
                prior = self.motion.ravel()[take]
                if not copying:
                    self.motion[mask] = 0
                for tag in np.unique(prior):
                    old = self.poses[tag]
                    transform = matrix @ old.rotation if old else matrix
                    copy_id = op['id'] if copying else (old.copy_id if old else None)
                    self.motion.flat[np.flatnonzero(carried)[prior == tag]] = len(self.poses)
                    self.poses.append(SimpleNamespace(rotation=transform, copy_id=copy_id))
            z, origin, turns, tags = [f.ravel()[take] for f in
                                      (self.z, self.origin, self.turn, self.family.tags)]
        if not copying:
            self.z[mask] = -500
            self.land[mask] = False
            self.origin[mask] = -1
            self.family.tags[mask] = 0
            self.changed |= mask
        if op['kind'] == 'delete':
            return
        self.land[arrive] = True
        self.z[carried] = z
        self.origin[carried] = origin
        self.turn[carried] = turns+angle
        self.family.tags[carried] = tags
        if copying:
            self.family.duplicate(carried, op['id'])
        self.changed |= carried
        self.report.update(carried=int(arrive.sum()), copied=copying)

    def stroke(self, op):
        b = self.base
        points = [self.xy(p) for p in op['points']]
        r = op['radius_m']/1000
        dist = np.full(self.z.shape, np.inf)
        for (x, y), (u, v) in zip(points, points[1:] or points):
            checkpoint()
            dx, dy = near(u-x, self.wx), near(v-y, self.wy)
            # Unwrap relative to the segment midpoint, so even a stroke
            # which ends halfway round a periodic chart has two round caps.
            east = near(b.x-x-dx/2, self.wx)+dx/2
            north = near(b.y-y-dy/2, self.wy)+dy/2
            if 'scale' in b.frame:
                east *= self.metric(y, north)
                dx *= self.metric(y, dy)
            t = np.clip((east*dx+north*dy)/max(dx*dx+dy*dy, 1e-12), 0, 1)
            np.minimum(dist, np.hypot(east-dx*t, north-dy*t), out=dist)
        hard = r*op.get('hardness_ppm', 500000)/1e6
        core = dist <= max(hard, b.cell*.72)
        if (core & ~b.mutable & b.inside).any() or not (core & b.mutable).any():
            raise Conflict('held')
        height = op['height_m']
        mix = np.clip((r-dist)/max(r-hard, 1e-6), 0, 1)
        z = np.where(core, height, self.z+mix*(height-self.z))
        picked = b.mutable & ((z > self.z) if height > 0 else (z < self.z))
        self.z[picked] = z[picked]
        self.land[picked] = z[picked] > 0
        self.family.tags[~self.land] = 0
        self.changed |= picked
        self.report.update(clipped=int(((mix > 0) & ~b.mutable & b.inside).sum()), changed_cells=int(picked.sum()))

    def chain(self, op):
        """Use SC-AR1's seeded layout on an unwrapped local tangent chart."""
        from .archipelago import generate, validate
        b = self.base
        path = []
        for p in op['points']:
            x, y = self.xy(p)
            if path:
                x = path[-1][0]+near(x-path[-1][0], self.wx)
                y = path[-1][1]+near(y-path[-1][1], self.wy)
            path.append((x, y))
        unit = max(10000., np.abs(path).max())
        options = dict(op, mode='archipelago', group_id=op['id'],
                       path=[dict(lon=x/unit, lat=y/unit) for x, y in path])
        params = validate(options)
        islands = generate(options, unit*180/math.pi, b.cell)
        start = self.family.register(op['id'], len(islands))
        for i, island in enumerate(islands):
            checkpoint()
            x, y = island['lon']*unit, island['lat']*unit
            r = island['radius_km']
            east, north = near(b.x-x, self.wx), near(b.y-y, self.wy)
            east *= self.metric(y, north)
            angle = math.radians(island.get('bearing_deg', 0))
            co, si = math.cos(angle), math.sin(angle)
            dist = np.hypot(east*co-north*si, (north*co+east*si)/island.get('aspect', 1))
            if island['shape'] == 'polygon':
                from matplotlib.path import Path
                polygon = [(v['lon']*unit-x, v['lat']*unit-y) for v in island['polygon']]
                inside = Path(polygon).contains_points(np.column_stack([east.ravel(), north.ravel()]))
                core = inside.reshape(dist.shape)
            else:
                core = (dist <= r) & (dist >= island.get('inner_share', 0)*r)
            if (core & ~b.mutable).any() or not (core & b.mutable).any():
                raise Conflict('held')
            self.family.tags[core & ~self.land] = start+i
            self.land[core] = True
            self.z[core] = np.maximum(self.z[core], island['delta_m']*np.maximum(.1, 1-dist[core]/r))
            self.changed |= core
            if params['shelf_amount']:
                shelf = b.mutable & ~self.land & (dist <= r*(1+params['shelf_amount']))
                self.z[shelf] = np.maximum(self.z[shelf], params['shelf_m'])
                self.changed |= shelf

    def publish(self):
        from .flat_tectonics import _boundaries
        b = self.base
        tec = b.tec
        tec.land, tec.elevation = self.land, self.z
        if b.guide:
            return
        for plate in tec.plates:
            plate.update(self.seeds.get(plate['id'], {}))
        carried = self.changed & (self.origin >= 0)
        take = self.origin[carried]
        for field in (tec.plate_id, tec.continental, tec.globe_biomes):
            if field is not None:
                field[carried] = field.ravel()[take]
        tec.continental[self.changed] = self.land[self.changed]
        e, n = tec.vel_e.ravel()[take], tec.vel_n.ravel()[take]
        co, si = np.cos(self.turn[carried]), np.sin(self.turn[carried])
        tec.vel_e[carried], tec.vel_n[carried] = co*e+si*n, co*n-si*e
        local = self.changed | neighbours(b, self.changed)
        boundary = _boundaries(b.grid, tec.plate_id, tec.vel_e, tec.vel_n, tec.continental)[0]
        tec.btype[local] = boundary[local]

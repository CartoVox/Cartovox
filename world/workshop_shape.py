"""Native workshop frames shared by selection, preview and generation.

Unlike a globe candidate a workshop owns a physical chart. Coordinates on
the wire are signed metres from its centre. A disc chart is only a view of
native host samples, never an intermediate terrain raster.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
import hashlib
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace

import numpy as np

from .candidate_build import digest
from .candidate_transforms import Conflict
from .progress import checkpoint

FILE = "workshop_shape.json"


@dataclass
class Workshop:
    kind: str
    cfg: object
    source: str
    disc: dict | None = None
    face: str | None = None
    host: str | None = None
    band: str | None = None
    lighting: dict | None = None

    @property
    def key(self):
        return self.source, self.kind, self.face, self.band


def planar(request):
    from .flat_workshop import candidate_config
    cfg = candidate_config(request)
    kind = {"ring": "ringworld", "torus": "torus"}.get(cfg.flat_edge, "flat")
    source = digest([kind, request['seed'], request['tier'], request['preset'], request['overrides']])
    return Workshop(kind, cfg, source)


def disc_spec(folder, world_id, face):
    from .config import load_saved_config
    from .disc_worlds import two_sided
    from .manifest import load_manifest, read_json
    from .region_worlds import MANIFEST_KEY
    manifest = load_manifest(folder) or {}
    record = manifest.get(MANIFEST_KEY) or {}
    disc = record.get('disc')
    if (not disc or record.get('region') or face not in ('front', 'back')
            or (face == 'back' and not two_sided(disc))):
        raise Conflict('source')
    cfg, _ = load_saved_config(read_json(str(Path(folder)/'world_config.json'), {}))
    if cfg.world_shape != 'disc' or cfg.terrain_heightmap_path or cfg.real_earth or cfg.geologic_foundation_path:
        raise Conflict('source')
    return Workshop('disc', cfg, digest([world_id, manifest.get('active_revision'), face, disc]),
                    disc=disc, face=face, host=folder)


def recipe(card, root):
    from studio_routes.flat_worlds import generate_body
    kind = card['workshop']
    if kind == 'ring_system':
        from .ring_system import validate_system
        from .low_memory import normalize
        return system_band(validate_system(card['system']), card['band'],
                           normalize(card['system'].get('memory_profile')))
    if kind == 'disc':
        from studio_routes.request import resolve_world_directory
        folder, problem = resolve_world_directory(root, str(card['host']))
        if problem:
            raise Conflict('source')
        return disc_spec(folder, card['host'], card['face'])
    if kind not in ('flat', 'ringworld', 'torus') or type(card['seed']) is not int:
        raise ValueError('source')
    return planar(generate_body(dict(card, kind=kind)))


def parse(history, source):
    """Use the common action validator with physical positions, not degrees."""
    from .candidate_shape import _history
    if history is None:
        return []
    if not isinstance(history, dict) or not isinstance(history.get('frame'), dict):
        raise ValueError('frame')
    raw = history['operations']
    if not isinstance(raw, list) or len(raw) > 256:
        raise ValueError('operations')
    normal = []
    for item in raw:
        if not isinstance(item, dict):
            raise ValueError('operation')
        row = dict(item)
        for field in ('points', 'pivot', 'destination'):
            if field not in row:
                continue
            pairs = row[field] if field == 'points' else [row[field]]
            if not isinstance(pairs, list):
                raise ValueError('coordinate')
            for pair in pairs:
                if (not isinstance(pair, list) or len(pair) != 2
                        or any(type(v) is not int or abs(v) > 10**13 for v in pair)):
                    raise ValueError('coordinate')
            row[field] = [[0, 0] for _ in pairs] if field == 'points' else [0, 0]
        normal.append(row)
    checked = _history(dict(history, operations=normal), source)
    items = {item['id']: item for item in raw}
    return [dict(items[op.id], seed=op.islands['seed']) if op.islands else items[op.id] for op in checked]


def accept(history, source, revision):
    if not history or not history['operations']:
        return None
    payload = dict(history, revision=revision)
    if history['source'] != source:
        raise Conflict('source')
    return dict(payload, digest=digest(payload))


def validate(record, source=None):
    from .candidate_shape import MAX_BYTES, _integer
    if not isinstance(record, dict) or len(json.dumps(record, allow_nan=False)) > MAX_BYTES:
        raise ValueError('history')
    history = dict(record)
    signature = history.pop('digest')
    revision = _integer(history.pop('revision'))
    source = source or history['source']
    if history['source'] != source:
        raise Conflict('source')
    parsed = parse(history, source)
    if not parsed or signature != accept(history, source, revision)['digest']:
        raise ValueError('digest')
    return parsed


def install(folder, records):
    from .manifest import atomic_write_json
    for record in records.values():
        validate(record)
    atomic_write_json(str(Path(folder)/FILE), dict(version=1, edits=records))


def read(folder, *, required=False):
    file = Path(folder)/FILE
    if not file.is_file():
        if required:
            raise Conflict("source")
        return {}
    data = json.loads(file.read_bytes())
    if data['version'] != 1 or not data['edits']:
        raise ValueError('history')
    for record in data['edits'].values():
        validate(record)
    return data['edits']


def disc_ground(spec):
    from .override import prepare_terrain, get_world_overrides
    from .progress import FULL_PIPELINE, Progress, active_check
    from .sphere import Grid
    with tempfile.TemporaryDirectory(prefix='cvx-disc-shape-') as folder:
        cfg = replace(spec.cfg, out_dir=folder)
        ctx = SimpleNamespace(cfg=cfg, seed=cfg.seed, grid=Grid(cfg.width, cfg.height, cfg.radius_km),
                              out_dir=folder, previous_summary={}, generation=True,
                              terrain_protection=None, overrides_data=get_world_overrides(spec.host),
                              prog=Progress(FULL_PIPELINE, cancel_check=active_check()),
                              step=lambda *_args, **_kwargs: checkpoint())
        from .override import apply_ground_edits
        return apply_ground_edits(ctx, prepare_terrain(ctx))


class Frame:
    """Physical coordinates and inverse hit testing. Rows run down the view."""
    def __init__(self, spec, point, grid):
        from .build_stamp import GENERATOR_EPOCH
        from .candidate_shape import MAX_CELLS
        self.spec, self.grid, self.tec = spec, grid, point.tec
        cfg = spec.cfg
        self.z = point.elev if spec.disc else point.tec.elevation
        self.land = point.land if spec.disc else point.tec.land
        self.area = grid.cell_area_km2
        self.guide = getattr(point, 'plate_guide', None) is not None
        self.terrain = self.sheet = None
        self.key = spec.key
        self.metric = None
        if self.z.size > MAX_CELLS:
            raise Conflict('memory')
        if spec.disc:
            from .disc_worlds import plane_km
            self.x, self.y = plane_km(spec.disc, grid.lat2d_deg, grid.lon2d_deg)
            self.width = self.height = float(spec.disc['diameter_km'])
            self.inside = grid.lat2d_deg * (-1 if spec.face == 'back' else 1) >= 90-spec.disc['rim_deg']
            if spec.face == 'back':
                self.inside &= grid.lat2d_deg < 0
            self.cols = self.rows = max(3, 2*int(self.inside[:,0].sum())+1)
            self.wrap_x = self.wrap_y = False
            from .disc_shape import hub_arc_deg, RIM_SEA_SHARE
            self.mutable = self.inside & (hub_arc_deg(grid.lat2d, cfg) < spec.disc['rim_deg']*RIM_SEA_SHARE)
        else:
            self.x, self.y = grid.x2d_km, grid.y2d_km
            self.width, self.height = grid.width_km, grid.height_km
            if grid.torus:
                self.height = grid.dy_km*grid.h
                self.y = grid.y2d_km * grid.dy_km/grid.cell_km
            self.cols, self.rows = grid.w, grid.h
            self.wrap_x, self.wrap_y = grid.wraps, grid.wraps_y
            self.inside = grid.inside
            self.mutable = self.inside.copy()
            if grid.edge == 'ring':
                from .ringworld import editable_floor
                self.mutable &= editable_floor(grid, cfg)
            elif not self.wrap_x:
                from .flat_tectonics import edge_distance_km
                self.mutable &= edge_distance_km(grid) >= 1.5 * grid.cell_km
        self.cell = self.height/self.rows
        stamp = hashlib.sha256()
        for a in (self.z, self.land, self.mutable, self.tec.plate_id):
            stamp.update(np.ascontiguousarray(a).tobytes())
        self.frame = dict(geometry=spec.kind, face=spec.face, band=spec.band, seed=cfg.seed,
                          width=self.cols, height=self.rows, span=[self.width, self.height],
                          wrap=[self.wrap_x, self.wrap_y], native=[grid.w, grid.h],
                          epoch=GENERATOR_EPOCH, ground_hash=stamp.hexdigest())
        if not spec.disc and grid.torus:
            self.frame['scale'] = grid.row_scale.tolist()

    def sample(self, x, y):
        """Nearest native cell and in-chart flag. Clipped indices are safe for masked reads."""
        w, h = self.grid.w, self.grid.h
        if self.spec.disc:
            d = np.hypot(x, y)
            arc = 2*np.arcsin(np.minimum(1, d/(2*self.grid.radius_km)))
            col = np.floor((np.arctan2(x, -y)/(2*np.pi)+.5)*w).astype(int) % w
            row = np.minimum(h-1, (arc*h/np.pi).astype(int))
            if self.spec.face == 'back':
                row, col = h-1-row, (-col-1) % w
            valid = d <= self.width/2
        else:
            col = np.floor((x/self.width+.5)*w).astype(int)
            row = np.floor((.5-y/self.height)*h).astype(int)
            valid = ((self.wrap_x | ((col >= 0) & (col < w)))
                     & (self.wrap_y | ((row >= 0) & (row < h))))
            col, row = col % w, row % h
        return row*w+col, valid & self.inside[row, col]

    def display(self, a):
        if not self.spec.disc:
            return a
        if not hasattr(self, 'cells'):
            v = (np.arange(self.cols)+.5)*self.cell-self.width/2
            self.cells, self.visible = self.sample(v[None,:], -v[:,None])
        return np.where(self.visible, a.ravel()[self.cells], np.zeros((), dtype=a.dtype))


def prepare(spec):
    from .candidate_shape import _admit
    from .flat_workshop import prepare_ground
    _admit(spec.cfg)
    if spec.disc:
        point = disc_ground(spec)
        return Frame(spec, point, point.tec.grid)
    point = prepare_ground(spec.cfg)
    return Frame(spec, point, point.grid)


def select(base, land):
    """Four neighbours in native space, with only the actual joins of the frame."""
    import cv2
    from .candidate_selection import Selection

    count, labels = cv2.connectedComponents((base.inside & land).astype('uint8'), connectivity=4)
    parent = np.arange(count)
    def root(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    def join(a, b):
        for i, j in zip(a, b):
            if i and j:
                parent[root(i)] = root(j)

    if base.wrap_x or base.spec.disc:
        join(labels[:, 0], labels[:, -1])
    if base.wrap_y:
        join(labels[0], labels[-1])
    if base.spec.disc:
        pole = labels[-1 if base.spec.face == 'back' else 0]
        join(pole, np.roll(pole, len(pole)//2))
    labels = np.array([root(i) for i in range(count)])[labels]
    sizes = np.bincount(labels.ravel(), minlength=count)
    order = np.argsort(-sizes[1:], kind='stable') + 1
    order = order[sizes[order] > 0]
    remap = np.zeros(count, dtype=np.int32)
    remap[order] = np.arange(1, len(order)+1)
    labels = remap[labels]
    parts = []
    cells = np.flatnonzero(labels)
    cells = cells[np.argsort(labels.ravel()[cells], kind='stable')]
    start = 0
    for number, n in enumerate(sizes[order], 1):
        if number % 256 == 0:
            checkpoint()
        group = cells[start:start+n]
        start += n
        anchor = group[n//2]
        x = (base.x.flat[anchor]/base.width+.5)*base.cols
        y = (.5-base.y.flat[anchor]/base.height)*base.rows
        key = hashlib.sha256(base.spec.source.encode()+group.astype('<u4').tobytes()).hexdigest()[:32]
        parts.append(dict(label=number, id=key, anchor=[int(x), int(y)], cells=int(n),
                          area_km2=float(base.area.ravel()[group].sum())))
    return Selection(labels, parts)


def render(base, history, parsed):
    from PIL import Image
    from .candidate_selection import Selection
    from .candidate_shape import NativeView

    if history and history['frame'] != base.frame:
        raise Conflict('frame')
    from .workshop_replay import Replay
    result = Replay(base, parsed)
    index = result.index
    view = Selection(base.display(index.labels), index.parts)
    height = base.display(result.z)
    rgb = np.stack([np.interp(height, [-4500, -1, 0, 1100, 4600], channel)
                    for channel in ((21, 86, 116, 189, 250), (65, 164, 156, 163, 242),
                                    (104, 187, 94, 109, 230))], axis=-1).astype('uint8')
    rgb[~base.display(base.inside)] = 0
    reading = sunlight(base, result)
    plates = base.tec.plate_id
    if parsed and not base.guide:
        plates = np.where(result.origin >= 0, plates.ravel()[result.origin], plates)
    return NativeView(base.spec.source, base.frame, view, Image.fromarray(rgb), base,
                      reports=result.reports, plates=base.display(plates),
                      reading=SimpleNamespace(summary=reading), groups=result.family.groups(index))


def apply_sheet(cfg, ground, record):
    from .workshop_replay import Replay
    kind = {"ring": "ringworld", "torus": "torus"}.get(cfg.flat_edge, "flat")
    band = None
    if kind == 'ringworld':
        from .ring_system import system_for_ring_dir
        parent = system_for_ring_dir(cfg.out_dir)
        if parent:
            band = parent[2]['id']
    spec = Workshop(kind, cfg, record['source'], band=band)
    base = Frame(spec, ground, ground.grid)
    if record['frame'] != base.frame:
        raise Conflict('frame')
    result = Replay(base, validate(record))
    result.publish()
    return result


def land_hash(base, land):
    # Two edits on a back and a front share a host, never a receipt.
    visible = land & base.inside if base.spec.disc else land
    return hashlib.sha256(visible.astype('u1').tobytes()).hexdigest()


def sunlight(base, result):
    from .flat_sun import sunlight as annual
    from .preview import image_to_base64
    from PIL import Image
    if base.metric is None:
        if base.spec.disc:
            from .disc_shape import climate_lat_deg
            lat = climate_lat_deg(base.grid.lat2d_deg, base.spec.cfg)
            from .disc_faces import globe_mean_insolation
            base.metric = 550*np.interp(np.abs(lat), *globe_mean_insolation())
            base.path = 0.
        else:
            sun = annual(base.grid, base.spec.cfg, ring_system_lighting=base.spec.lighting)
            base.metric = sun.annual
            base.path = float(np.mean(sun.path_km)) if len(sun.path_km) else 0.
    warm = np.clip(base.metric/700 - np.maximum(0, result.z)/8000, 0, 1)
    mask = result.land & base.inside
    bands = np.minimum(2, (warm*3).astype(int))
    area = np.bincount(bands[mask], weights=base.area[mask], minlength=3)
    # Sample the original height correction and target incident light in
    # the browser. In the third channel, 2 = land, 1 = editable.
    code = 2*base.display(mask).astype('uint8') + base.display(base.mutable)
    values = np.stack((base.display(np.clip(base.metric/700, 0, 1)),
                       base.display(warm), code/3), axis=-1)
    texture = Image.fromarray(np.rint(values*255).astype('uint8'))
    texture.thumbnail((720, 360), Image.Resampling.NEAREST)
    return dict(bands=area.tolist(), path=base.path, locked=int((base.inside & ~base.mutable).sum()),
                land_hash=land_hash(base, result.land),
                texture=image_to_base64(texture, 'PNG'))


def validate_hosts(shapes, root, host, disc):
    if not disc or not isinstance(shapes, dict) or not shapes or set(shapes) - {'front', 'back'}:
        raise Conflict('source')
    for face, record in shapes.items():
        spec = recipe(dict(workshop='disc', host=host, face=face), root)
        if spec.disc != disc or record['frame']['face'] != face:
            raise Conflict('source')
        validate(record, spec.source)
    return spec.cfg.seed


def apply_disc(ctx, point, records):
    """Prepare both faces against the original, then carry crust onto the cap."""
    from copy import copy
    from . import candidate_plates
    from .disc_worlds import disc_of
    from .island_families import Family
    from .override import apply_ground_edits
    from .workshop_replay import Replay

    initial = copy(ctx)
    initial.overrides_data = dict(region_briefs=ctx.overrides_data.get('region_briefs', []))
    initial.terrain_protection = initial.coast_lasso_scope = None
    apply_ground_edits(initial, point)
    disc = disc_of(ctx.out_dir)
    if not disc or set(records) - {'front', 'back'}:
        raise Conflict('source')
    changed = np.zeros_like(point.land)
    family = Family.empty(point.land.shape)
    reports = {}
    # Frame hashes include both hemispheres. Verify both before changing either.
    frames = {}
    for face, record in records.items():
        spec = Workshop('disc', ctx.cfg, record['source'], disc, face)
        base = Frame(spec, point, ctx.grid)
        if base.frame != record['frame']:
            raise Conflict('frame')
        frames[face] = base
    for face in sorted(records):
        base = frames[face]
        base.z, base.land, base.tec = point.elev, point.land, point.tec
        replay = Replay(base, validate(records[face]))
        replay.elevation = replay.z
        point.tec, decisions = candidate_plates.transport(point.tec, point.land, replay)
        point.elev, point.land = replay.z, replay.land
        changed |= replay.changed
        members = replay.family.tags > 0
        family.tags[members] = replay.family.tags[members]+len(family.names)-1
        family.names.extend(replay.family.names[1:])
        reports[face] = dict(operations=replay.reports, plate_transport=decisions,
                             accepted_land_hash=land_hash(base, replay.land))
    if len(family.names) > 1:
        point.family = SimpleNamespace(tags=family.tags, names=family.names)
    point.shape = SimpleNamespace(mask=changed, land=point.land, lines=[],
                                  report=dict(digest=digest(records), faces=reports),
                                  consumed={digest(n) for n in point.nudges})


def band_identity(system, band):
    """Sibling orbits affect this floor's light. Their terrain seeds do not."""
    ring = next((row for row in system['rings'] if row['id'] == band), None)
    if not ring:
        raise Conflict('source')
    orbits = [[r[k] for k in ('id', 'plane', 'radius_km', 'width_km')] for r in system['rings']]
    planet = system.get('planet', {})
    return digest([band, ring['seed'], ring['detail'], ring['settings'], orbits,
                   system['star'], system['clock'], system.get('habitat_mode'),
                   [planet.get(k) for k in ('radius_km', 'day_length_hours', 'year_length_days')]])


def system_band(system, band, profile='standard'):
    from . import ring_system as rings
    source = band_identity(system, band)
    ring = rings.resolve_ring(system, band)
    # Use the same on-disk parent context as build_system. In particular a
    # planet + ring shares an orbital year and has its own irradiance model.
    with tempfile.TemporaryDirectory(prefix='cvx-shape-band-') as root:
        rings.save_system(root, system)
        folder = str(Path(root)/rings.RINGS_DIR/ring['id'])
        cfg, _ = rings.build_ring_config(ring, folder, memory_profile=profile)
        lighting = rings.lighting_context_for_ring_dir(folder)
    return Workshop('ringworld', cfg, source, band=band, lighting=lighting)


def validate_bands(system, records):
    if not isinstance(records, dict) or not records or len(records) > len(system['rings']):
        raise Conflict('source')
    for band, record in records.items():
        validate(record, band_identity(system, band))
        if record['frame']['band'] != band:
            raise Conflict('source')


def recipe_setup(folder, manifest, required):
    """Store accepted histories in a seed recipe. No source folder or job IDs."""
    from .region_worlds import MANIFEST_KEY
    records = read(folder, required=required)
    if not records:
        return None
    payload = dict(edits=records)
    home = manifest.get(MANIFEST_KEY) or {}
    if home.get('disc'):
        payload.update(disc=home['disc'], level=home['level'], choices=home.get('choices', {}))
    return dict(payload, digest=digest(payload))


def restore_setup(value, seed, overrides):
    """Recheck the original chart before a recipe may create any world."""
    from .build_stamp import GENERATOR_EPOCH
    from . import disc_worlds as dw, region_worlds as rw
    setup = dict(value)
    signature = setup.pop('digest')
    if digest(setup) != signature:
        raise Conflict('digest')
    records = setup['edits']
    if not isinstance(records, dict) or not records:
        raise Conflict('source')
    extras = {}
    if setup.get('disc'):
        disc = dw.clean_disc(setup['disc'])
        if (set(records) - {'front','back'} or ('back' in records and not dw.two_sided(disc))
                or any(overrides.get(k) != v for k, v in dw.host_overrides(disc).items())):
            raise Conflict('source')
        extras[rw.MANIFEST_KEY] = rw.host_record(dw.region_size(disc), setup['level'],
                                                 '', None, setup.get('choices'), disc=disc)
        kind = 'disc'
    else:
        if records.keys() != {'sheet'} or overrides.get('world_shape') != 'flat':
            raise Conflict('source')
        kind = {'ring':'ringworld', 'torus':'torus'}.get(overrides.get('flat_edge'), 'flat')
    for face, row in records.items():
        validate(row)
        frame = row['frame']
        if (frame['geometry'] != kind or frame['seed'] != seed or frame.get('band') is not None
                or frame['epoch'] != GENERATOR_EPOCH or frame['face'] != (face if kind == 'disc' else None)):
            raise Conflict('frame')
    return records, extras

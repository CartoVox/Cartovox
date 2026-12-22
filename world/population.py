"""A shared agrarian reference population, not a census or a historical claim."""
from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from copy import deepcopy
import os
from types import SimpleNamespace

import numpy as np

LABOUR_YIELD = 1.15
OWNED_OCCUPANCY = .8
UNCLAIMED_OCCUPANCY = .35
MODEL = {
    'version': 1,
    'classification': 'agrarian scenario reference, not measured population',
    'basis': 'Desired residents use 80% of settlement capacity on claimed ground and 35% on unclaimed ground. Local starting residents cannot exceed the same share of the reference crop ceiling. Remaining desired residents can use the normal harvest surplus of their connected realm, following land edges and recorded routes. Unclaimed parcels feed locally. The same labour and crop limits apply at the start and in later years.',
    'limits': 'A conservative reference year, not a maximum population or a forecast. Foreign trade, non-agrarian diets, technology and transport throughput are not modelled. Saved settlements and author writing are retained even where this agrarian reference supports no residents.',
}


def reference_population(ground, *, roads=None):
    """Seed feasible residents; recorded imports can support a non-farming port.

    First establish locally supported residents. Allocate their normal harvest
    surplus to unmet residential demand in the same reachable group. Additional
    residents never reduce production, so this single conservative allocation
    cannot demand more food than the group already produces.
    """
    from .history_food import regions
    edges = set(ground.edge_cells)
    for route in ground.recorded_routes if roads is None else roads:
        parcels = route.get('parcels') or []
        edges.update((min(a, b), max(a, b)) for a, b in zip(parcels, parcels[1:]))
    groups = regions(ground.initial_owner, sorted(edges))
    fill = np.where(ground.initial_owner >= 0, OWNED_OCCUPANCY, UNCLAIMED_OCCUPANCY)
    desired = fill * ground.capacity
    local = np.minimum(desired, fill * ground.food_capacity)
    production = np.minimum(LABOUR_YIELD * local, ground.food_capacity)
    spare = np.bincount(groups, weights=production-local)
    unmet = desired-local
    demand = np.bincount(groups, weights=unmet)
    fraction = np.divide(spare, demand, out=np.zeros_like(spare), where=demand > 0)
    population = local + unmet * np.minimum(fraction[groups], 1.)
    normal_harvest = np.minimum(LABOUR_YIELD * population, ground.food_capacity)
    return population, {
        **MODEL, 'desired_residents': float(desired.sum()),
        'local_starting_residents': float(local.sum()),
        'residents_with_import_support': float(np.maximum(population-normal_harvest, 0.).sum()),
        'reference_residents': float(population.sum()), 'food_regions': int(groups.max()+1),
        'food_basis': ground.evidence['food_capacity']['method'],
    }


#: How a province's residents are read from the parcels' (``provinces`` below).
PROVINCE_BASIS = ("Each history parcel's reference residents spread over its cells as its settlement capacity "
                  "lies, summed over the province's cells.")


def province_residents(world, ground, residents, provinces):
    """Each province's reference residents, by province id.

    The reference counts people per history parcel, and a parcel need not
    keep to one province, so each parcel's residents are spread over its
    cells as its settlement capacity lies (cell area times the density the
    parcel's capacity sums, history_ground.build_ground; by area where the
    parcel has none), then summed over each province's cells. A province's
    lakes and any cell outside a parcel hold no one. ``provinces`` is the
    province raster (an index into ``rows`` per cell, -1 outside) and its
    rows; None where the raster is not on the history grid.
    """
    from .history_ground import PEAK_DENSITY, SUITABILITY_FLOOR, _cell_area_km2
    raster, rows = provinces
    raster = np.asarray(raster)
    labels = ground.labels
    if raster.shape != labels.shape:
        return None
    on = labels >= 0
    parcel = labels[on]
    count = len(residents)
    area = _cell_area_km2(*labels.shape, ground.radius_km)
    arrays = world['arrays']
    suit = np.asarray(arrays['suitability'] if 'suitability' in arrays else arrays['land'], np.float64)
    weight = (area * PEAK_DENSITY * np.clip(suit - SUITABILITY_FLOOR, 0.0, None) ** 1.6)[on]
    cell_area = area[on]
    held = np.bincount(parcel, weights=weight, minlength=count)
    spread = np.bincount(parcel, weights=cell_area, minlength=count)
    share = np.where(held[parcel] > 0, weight / np.where(held[parcel] > 0, held[parcel], 1.0),
                     cell_area / np.maximum(spread[parcel], 1e-12))
    people = np.asarray(residents, np.float64)[parcel] * share
    province = raster[on].astype(np.int64)
    inside = (province >= 0) & (province < len(rows))
    total = np.bincount(province[inside], weights=people[inside], minlength=len(rows))
    return {str(row['id']): float(total[index]) for index, row in enumerate(rows)}


_PUBLISHED = ContextVar("publication_population", default=None)


@contextmanager
def publication_references(held=None):
    """Keep an independent computed answer only for this publication.

    ``held`` is what :func:`held_references` gave, for a check of the same
    publication made in another process.

    Military validation must still reconstruct its inputs from the saved
    world. Never take a previous answer from a summary or a lore record.
    """
    token = _PUBLISHED.set(dict(held or {}))
    try:
        yield
    finally:
        _PUBLISHED.reset(token)


def held_references():
    """The answers this publication has worked out, by their inputs' key."""
    return {key: value for key, value in (_PUBLISHED.get() or {}).items() if key[0] != _PARCELS}


#: The memo's key for the part of an answer no province enters.
_PARCELS = 'parcels'


def parcel_reference(world, fingerprint=None):
    """:func:`world_reference` before the provinces: the answer, and what
    its residents are spread over a province by. Keyed by the ground it is
    of, so one worked out ahead stands only for exactly that ground."""
    from .history_ground import build_ground
    ground = build_ground(world, int(world['seed']))
    residents, evidence = reference_population(ground)
    fingerprint = source_fingerprint(world) if fingerprint is None else fingerprint
    return {'fingerprint': fingerprint, 'labels': ground.labels, 'radius_km': ground.radius_km,
            'residents': residents, 'answer': {
                'version': 1, 'method': 'shared_history_reference', 'units': 'reference residents',
                'source_fingerprint': fingerprint, 'ground_version': ground.evidence['version'],
                'realms': {row['id']: float(residents[ground.initial_owner == row['value']].sum())
                           for row in ground.realms},
                'reference_residents': float(residents.sum()),
                'unclaimed_residents': float(residents[ground.initial_owner < 0].sum()),
                'model': evidence, 'food_evidence': ground.evidence['food_capacity']}}


def adopt_parcels(parcels):
    """Keep a :func:`parcel_reference` another process of this publication
    worked out, for the ground its fingerprint names."""
    memo = _PUBLISHED.get()
    if memo is not None and parcels is not None:
        memo[(_PARCELS, parcels['fingerprint'])] = parcels


def world_reference(world, provinces=None):
    """Realm reference residents from exactly the ground used to start history.

    The fingerprint identifies the population calculation's input snapshot;
    derived army rows and their author overrides never enter it. With
    ``provinces`` (the province raster and its rows) each province's share
    of them is kept too (``province_residents``), which the regiments are
    spread by.
    """
    seed = world.get('seed')
    if seed is None:
        raise ValueError('A population reference requires the saved world seed.')
    land = np.asarray(world['arrays']['land'], bool)
    lake = np.asarray(world['arrays'].get('lake', np.zeros_like(land)), bool)
    if not (land & ~lake).any():
        return {'version': 1, 'method': 'no_inhabitable_ground', 'units': 'reference residents',
                'realms': {}, 'reference_residents': 0., 'model': dict(MODEL),
                'source_fingerprint': source_fingerprint(world)}
    fingerprint = source_fingerprint(world)
    memo = _PUBLISHED.get()
    if memo is not None:
        key = (fingerprint, _provinces_key(provinces))
        if key in memo:
            return deepcopy(memo[key])
    parcels = memo.get((_PARCELS, fingerprint)) if memo is not None else None
    if parcels is None:
        parcels = parcel_reference(world, fingerprint)
    out = deepcopy(parcels['answer'])
    split = province_residents(world, SimpleNamespace(**{key: parcels[key] for key in ('labels', 'radius_km')}),
                               parcels['residents'], provinces) if provinces is not None else None
    if split is not None:
        out['provinces'] = split
        out['province_basis'] = PROVINCE_BASIS
    if memo is not None:
        memo[key] = deepcopy(out)
    return out


def source_fingerprint(world):
    """Hash causal population inputs, excluding names, politics and army output."""
    import hashlib
    import json
    from .history_ground import GROUND_FIELDS, GROUND_SCHEMA_VERSION
    from .history_capacity import VERSION as food_version
    digest = hashlib.sha256()
    for key in GROUND_FIELDS:
        digest.update(key.encode())
        value = world['arrays'].get(key)
        if value is None:
            digest.update(b'missing')
        else:
            value = np.ascontiguousarray(value)
            digest.update(str((value.shape, value.dtype)).encode())
            digest.update(value.tobytes())
    inputs = {'version': 1, 'population_version': MODEL['version'], 'food_version': food_version,
        'ground_version': GROUND_SCHEMA_VERSION, **_read_inputs(world['summary'], world['lore'], world.get('seed')),
        'routes': [{k: row.get(k) for k in ('category', 'segments', 'endpoints')}
                   for row in world.get('routes') or []],
        'growing_season_weights': world.get('growing_season_weights')}
    digest.update(json.dumps(inputs, sort_keys=True, separators=(',', ':'), default=str).encode())
    return digest.hexdigest()[:24]


def _read_inputs(summary, lore, seed):
    """What :func:`source_fingerprint` reads of the summary and the lore."""
    from .history_ground import _settlement_rows, _realm_rows
    return {'seed': seed, 'radius_km': (summary.get('planet') or {}).get('radius_km', 6371.),
            'towns': [{k: row[k] for k in ('id', 'row', 'col', 'tier', 'score', 'port')}
                      for row in _settlement_rows(summary)],
            'owners': [(owner, row['id']) for owner, row in sorted(_realm_rows(lore).items())]}


def prepare_simulation(sim):
    """Keep compact food samples in the story-only rebuild checkpoint: the
    seasons, and the groundwater that finds the oases and springs watering
    fields (decision_maps.groundwater_sources), at the archive's precision."""
    from .climate import seasonal_frames
    frames = {key: value for key, value in seasonal_frames(sim.clim).items()
              if key.endswith(('_temperature', '_precip_raw'))}
    aquifers = getattr(sim, 'aquifers', None) or {}
    if getattr(sim, 'aridity', None) is not None and aquifers.get('depth_to_water_m') is not None:
        frames.update(aridity=np.asarray(sim.aridity, np.float32),
                      depth_to_water_m=np.asarray(aquifers['depth_to_water_m'], np.float32),
                      aquifer_thickness_m=np.asarray(aquifers['saturated_thickness_m'], np.float32))
    sim.clim.population_frames = frames


def simulation_reference(sim, summary, lore, seed, grid, provinces=None):
    """Read the current simulation at archive precision, never an older save.
    ``provinces`` is the realms' division (raster, rows) as it is written."""
    return world_reference(_simulated_world(sim, summary, lore, seed, grid), provinces)


def simulation_ahead(sim, seed, grid, radius_km):
    """What :func:`parcel_reference` reads of a world whose peoples are
    settled and which has no names or lore yet: its realms are numbered by
    the raster that owns their ground, as the lore will number them."""
    owners = np.unique(np.asarray(sim.settle.realm))
    return _simulated_world(
        sim, {'planet': {'radius_km': radius_km}, 'cradles': sim.civ.cradles,
              'secondary_centres': sim.civ.secondary, 'towns': list(getattr(sim.civ, 'towns', None) or [])},
        {'realms': [{'id': f'realm_{owner + 1}', 'provenance': {'realm_owner_id': owner}}
                    for owner in owners[owners >= 0].tolist()]}, seed, grid)


def _simulated_world(sim, summary, lore, seed, grid):
    from .history_ground import GROUND_FIELDS
    from .history_transport import routes_from_settlement
    arrays = {
        'land': sim.land, 'realm': sim.settle.realm,
        'elevation': sim.elev, 'suitability': sim.civ.suitability,
        'precip_annual': sim.clim.precip_annual, 'temp_annual': sim.clim.temp_annual,
        'resource_development_potential': sim.resources.development_potential,
        'soil_fertility': sim.surface.fertility, 'soil_depth_m': sim.surface.soil_depth_m,
        'soil_drainage': sim.surface.drainage, 'soil_rockiness': sim.surface.rockiness,
        'drainage_km2': sim.hyd.drainage_km2, 'lake': sim.hyd.lake,
        'is_river': sim.hyd.is_river, 'groundwater_storage_mm': sim.hyd.groundwater_storage_mm,
        'temp_warmest': sim.clim.temp_warmest, 'biome_id': sim.biome_id,
        # Which rivers water fields (decision_maps.reliable_water), as saved.
        'discharge_min_m3s': sim.hyd.discharge_min_m3s,
        **sim.clim.population_frames,
    }
    for name in ('channel_regime_id', 'lake_regime_id'):
        # Saved as int8: which rivers and lakes water fields (decision_maps.reliable_water).
        if getattr(sim.hyd, name, None) is not None:
            arrays[name] = np.asarray(getattr(sim.hyd, name)).astype(np.int8)
    # Which oases, springs and flooding rivers water fields
    # (decision_maps.irrigation_classes), as saved.
    # (The groundwater that finds the oases is among the population frames.)
    for name in ('salt_pan', 'discharge_peak_m3s'):
        if getattr(sim.hyd, name, None) is not None:
            arrays[name] = getattr(sim.hyd, name)
    arrays = {key: np.asarray(value, np.float32) if np.asarray(value).dtype.kind == 'f' and not key.startswith('season_')
              else np.asarray(value) for key, value in arrays.items() if key in GROUND_FIELDS}
    return {'arrays': arrays, 'summary': summary, 'lore': lore, 'seed': seed,
        'routes': routes_from_settlement(sim.settle, summary.get('names') or {}, grid),
        'growing_season_weights': sim.clim.season_weights.tolist()}


def saved_provinces(world_dir):
    """The realms' division as written beside a world: (raster, rows), or
    None where it was never divided or cannot be read."""
    from pathlib import Path
    from .provinces import RASTER, read
    geometry = read(str(world_dir))
    path = Path(world_dir) / RASTER
    if geometry is None or not path.exists():
        return None
    try:
        with np.load(path, allow_pickle=False) as data:
            raster = np.asarray(data['province'])
    except (OSError, ValueError, KeyError):
        return None
    return raster, list(geometry.get('provinces') or [])


def saved_reference(world_dir, summary, lore):
    """Refresh from saved ground; missing optional archives retain a labelled snapshot."""
    from pathlib import Path
    import numpy as np
    from .history_ground import read_world
    archive = Path(world_dir) / 'world_data.npz'

    def saved_snapshot(reason):
        reference = deepcopy(summary.get('population_reference'))
        if reference:
            reference['verification'] = reason
        return reference

    if not archive.exists():
        return saved_snapshot('saved reference; numerical archive not retained')
    with np.load(archive, allow_pickle=False) as data:
        has_owners = {'land', 'realm'} <= set(data.files)
    if not has_owners:
        # A world saved without realm owners cannot recompute residents;
        # keep its labelled snapshot rather than block a lore or name edit.
        return saved_snapshot('saved reference; archive has no realm owners to recompute from')
    # A lore save changes no ground: the reference residents come out as
    # last time, so the same inputs are not grown from the ground again.
    # The fingerprint covers the ground, towns, owners and routes; the stamps
    # cover what else the ground is read from (the wild realms, the farming
    # cradles), less the three files every lore save writes again.
    from .freshness import input_stamp
    from .history_ground import HISTORY_INPUT_FILES
    beside = tuple(name for name in HISTORY_INPUT_FILES
                   if name not in ('world_summary.json', 'world_lore.json', 'world.json'))
    root = os.path.abspath(str(world_dir))
    stamp = input_stamp(root, beside)
    provinces = saved_provinces(world_dir)
    provinces_key = _provinces_key(provinces)
    # The fingerprint's ground and roads are the archive's and the saved
    # transport's, which the stamps cover; the rest of it is read from the
    # summary and the lore in hand. When those are as a kept reference was
    # made from, it is handed back without reading the ground (read_world)
    # or hashing it (source_fingerprint): a fifth of a lore save.
    quick = None
    if os.path.isfile(os.path.join(root, 'transport_source.json')):
        import json
        from .decision_maps import season_weights_for
        from .manager import saved_world_seed
        seed = saved_world_seed(world_dir)
        if seed is None:
            seed = (summary.get('planet') or {}).get('seed')
        weights = season_weights_for(world_dir)
        quick = (root, stamp, provinces_key, json.dumps(
            [_read_inputs(summary, lore, seed), None if weights is None else weights.tolist()],
            sort_keys=True, separators=(',', ':'), default=str))
        if seed is not None and _QUICK.get(quick) in _REFERENCES:
            return deepcopy(_REFERENCES[_QUICK[quick]])
    # Reapply may begin with a renamed/pristine lore base. These rows carry
    # the same physical owners and provide the identities for this save.
    state = read_world(world_dir, summary=summary, lore=lore)
    if state.get('seed') is None:
        # Old imports may contain fields but no reproducible parcel seed.
        # Do not invent one or prevent an author from editing their lore.
        return None
    key = (root, stamp, source_fingerprint(state), provinces_key)
    if key not in _REFERENCES:
        _REFERENCES[key] = world_reference(state, provinces)
        while len(_REFERENCES) > 4:
            _REFERENCES.pop(next(iter(_REFERENCES)))
    if quick is not None:
        _QUICK.pop(quick, None)
        _QUICK[quick] = key
        while len(_QUICK) > 4:
            _QUICK.pop(next(iter(_QUICK)))
    return deepcopy(_REFERENCES[key])


#: The last few reference residents, by world, ground fingerprint and provinces.
_REFERENCES: dict = {}
#: The key in ``_REFERENCES`` a world's stamps, provinces and the summary
#: and lore inputs of the fingerprint were last found to give.
_QUICK: dict = {}


def _provinces_key(provinces):
    import hashlib
    import json
    if provinces is None:
        return None
    raster, rows = provinces
    digest = hashlib.sha256(np.ascontiguousarray(raster).tobytes())
    digest.update(str((raster.shape, raster.dtype)).encode())
    digest.update(json.dumps(rows, sort_keys=True, default=str).encode())
    return digest.hexdigest()

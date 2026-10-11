"""A shared agrarian reference population, not a census or a historical claim."""
from __future__ import annotations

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


def world_reference(world):
    """Realm reference residents from exactly the ground used to start history.

    The fingerprint identifies the population calculation's input snapshot;
    derived army rows and their author overrides never enter it.
    """
    from .history_ground import build_ground
    seed = world.get('seed')
    if seed is None:
        raise ValueError('A population reference requires the saved world seed.')
    land = np.asarray(world['arrays']['land'], bool)
    lake = np.asarray(world['arrays'].get('lake', np.zeros_like(land)), bool)
    if not (land & ~lake).any():
        return {'version': 1, 'method': 'no_inhabitable_ground', 'units': 'reference residents',
                'realms': {}, 'reference_residents': 0., 'model': dict(MODEL),
                'source_fingerprint': source_fingerprint(world)}
    ground = build_ground(world, int(seed))
    residents, evidence = reference_population(ground)
    return {'version': 1, 'method': 'shared_history_reference', 'units': 'reference residents',
            'source_fingerprint': source_fingerprint(world), 'ground_version': ground.evidence['version'],
            'realms': {row['id']: float(residents[ground.initial_owner == row['value']].sum())
                       for row in ground.realms},
            'reference_residents': float(residents.sum()),
            'unclaimed_residents': float(residents[ground.initial_owner < 0].sum()),
            'model': evidence, 'food_evidence': ground.evidence['food_capacity']}


def source_fingerprint(world):
    """Hash causal population inputs, excluding names, politics and army output."""
    import hashlib
    import json
    from .history_ground import GROUND_FIELDS, GROUND_SCHEMA_VERSION, _settlement_rows, _realm_rows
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
        'ground_version': GROUND_SCHEMA_VERSION, 'seed': world.get('seed'),
        'radius_km': (world['summary'].get('planet') or {}).get('radius_km', 6371.),
        'towns': [{k: row[k] for k in ('id', 'row', 'col', 'tier', 'score', 'port')}
                  for row in _settlement_rows(world['summary'])],
        'owners': [(owner, row['id']) for owner, row in sorted(_realm_rows(world['lore']).items())],
        'routes': [{k: row.get(k) for k in ('category', 'segments', 'endpoints')}
                   for row in world.get('routes') or []],
        'growing_season_weights': world.get('growing_season_weights')}
    digest.update(json.dumps(inputs, sort_keys=True, separators=(',', ':'), default=str).encode())
    return digest.hexdigest()[:24]


def prepare_simulation(sim):
    """Keep compact food samples in the story-only rebuild checkpoint."""
    from .climate import seasonal_frames
    sim.clim.population_frames = {key: value for key, value in seasonal_frames(sim.clim).items()
                                  if key.endswith(('_temperature', '_precip_raw'))}


def simulation_reference(sim, summary, lore, seed, grid):
    """Read the current simulation at archive precision, never an older save."""
    from .history_ground import GROUND_FIELDS
    from .history_transport import routes_from_settlement
    arrays = {
        'land': sim.land, 'realm': sim.settle.realm,
        'elevation': sim.elev, 'suitability': sim.civ.suitability,
        'precip_annual': sim.clim.precip_annual,
        'resource_development_potential': sim.resources.development_potential,
        'soil_fertility': sim.surface.fertility, 'soil_depth_m': sim.surface.soil_depth_m,
        'soil_drainage': sim.surface.drainage, 'soil_rockiness': sim.surface.rockiness,
        'drainage_km2': sim.hyd.drainage_km2, 'lake': sim.hyd.lake,
        'is_river': sim.hyd.is_river, 'groundwater_storage_mm': sim.hyd.groundwater_storage_mm,
        'temp_warmest': sim.clim.temp_warmest, 'biome_id': sim.biome_id,
        **sim.clim.population_frames,
    }
    arrays = {key: np.asarray(value, np.float32) if np.asarray(value).dtype.kind == 'f' and not key.startswith('season_')
              else np.asarray(value) for key, value in arrays.items() if key in GROUND_FIELDS}
    return world_reference({'arrays': arrays, 'summary': summary, 'lore': lore, 'seed': seed,
        'routes': routes_from_settlement(sim.settle, summary.get('names') or {}, grid),
        'growing_season_weights': sim.clim.season_weights.tolist()})


def saved_reference(world_dir, summary, lore):
    """Refresh from saved ground; missing optional archives retain a labelled snapshot."""
    from pathlib import Path
    from copy import deepcopy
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
    state = read_world(world_dir)
    if state.get('seed') is None:
        # Old imports may contain fields but no reproducible parcel seed.
        # Do not invent one or prevent an author from editing their lore.
        return None
    # Reapply may begin with a renamed/pristine lore base. These rows carry
    # the same physical owners and provide the identities for this save.
    state.update(summary=summary, lore=lore)
    return world_reference(state)

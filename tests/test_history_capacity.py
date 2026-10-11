"""Settlement appeal is not local harvest; shared growing evidence limits food."""
import numpy as np
import pytest

from tests.test_history_transport import islands
from world.history_ground import build_ground
from world.history_engine import Engine, RunParams
from world.biomes import BIOME_INDEX
from world.decision_maps import SEASONS


def agrarian_world(*, crossing=None):
    state=islands((50,100), category=crossing)
    data=state['arrays'];shape=data['land'].shape
    for key,value in {'elevation':100.,'precip_annual':900.,'soil_fertility':1.,
        'soil_depth_m':2.,'soil_drainage':.65,'soil_rockiness':0.,
        'groundwater_storage_mm':2500.,'farming_potential':.8,'wild_crop_count':5.}.items():
        data[key]=np.full(shape,value)
    data['is_river']=np.zeros(shape,bool);data['lake']=np.zeros(shape,bool)
    data['temp_warmest']=np.full(shape,20.,np.float32)
    data['biome_id']=np.full(shape,BIOME_INDEX['temperate_forest'],np.int16)
    for season in SEASONS:
        data[f'season_{season}_temperature']=np.full(shape,20.)
        data[f'season_{season}_precip_raw']=np.ones(shape)
    return state


def freeze(data, cols=slice(None)):
    """A year frozen through: every season at -20 °C and its warmest month
    with them, so no month reaches the 10 °C the farming line needs."""
    for season in SEASONS:data[f'season_{season}_temperature'][:,cols]=-20.
    data['temp_warmest'][:,cols]=-14.


def test_frozen_port_cannot_grow_food_but_can_hold_people_and_stored_imports():
    state=agrarian_world()
    freeze(state['arrays'])
    ground=build_ground(state,state['seed'])
    model=Engine(ground,state['seed'],RunParams(span=100))
    assert ground.capacity.sum()>0
    # Explicit starting supplies can sustain residents even where the default
    # agrarian reference cannot seed a self-supporting population.
    model.pop[:] = 100.
    model.food_store[:] = 25.
    model.rain=np.ones(model.P)
    model._food(0,np.ones(model.P))
    assert model.last_food['production'].sum()==0.
    assert model.last_food['consumed'].sum()>0


def test_no_food_grows_where_it_is_too_cold_to_farm():
    """Mild 8 °C seasons scored a crop on ground whose warmest month never
    reaches 10 °C, or that the map draws as tundra, where the settlement kind
    and its market say nothing ripens."""
    from world.history_capacity import food_density
    state=agrarian_world();data=state['arrays']
    for season in SEASONS:data[f'season_{season}_temperature'][:]=9.
    warm,_=food_density(data,3200.)
    land=np.asarray(data['land'],bool)
    assert warm[land].min()>0.
    data['temp_warmest'][:,:50]=9.5
    data['biome_id'][:,75:]=BIOME_INDEX['tundra']
    cold,evidence=food_density(data,3200.)
    assert evidence['method']=='shared_growing_window_ceiling'
    assert (cold[:,:50]==0.).all() and (cold[:,75:]==0.).all()
    np.testing.assert_array_equal(cold[:,50:75],warm[:,50:75])


def test_a_desert_river_feeds_its_valley_and_the_open_desert_nothing():
    """Compact 60613 t343 stood on a river carrying 529 m3/s in its driest
    season, in 78 mm of rain: Living History grew it no crop. Fields within
    reach of a reliable river or fresh lake are watered, as the Agricultural
    calendar reads them, and history feeds the valley; the stream beside it
    and the open desert grow nothing."""
    from world.history_capacity import food_density
    state=agrarian_world();data=state['arrays']
    data['precip_annual'][:]=20.;data['groundwater_storage_mm'][:]=20.
    data['soil_fertility'][:]=.8
    shape=data['land'].shape
    data['discharge_min_m3s']=np.zeros(shape,np.float32)                # driest season, m3/s
    data['is_river'][:,98]=True;data['discharge_min_m3s'][:,98]=529.   # a reliable river
    data['is_river'][:,69]=True;data['discharge_min_m3s'][:,69]=3.     # a stream
    unwatered={k:v for k,v in data.items() if k!='discharge_min_m3s'}
    dry,_=food_density(unwatered,3200.)
    fed,evidence=food_density(data,3200.)
    land=np.asarray(data['land'],bool)
    assert evidence['method']=='shared_growing_window_ceiling'
    assert not dry[land].any()                   # without its dry-season flow no river waters a field
    assert (fed[42:49,98]>0).all() and not fed[42:49,68:71].any()
    assert build_ground(state,state['seed']).food_capacity.sum() \
        > build_ground({**state,'arrays':unwatered},state['seed']).food_capacity.sum()==0.


def test_saved_soil_changes_food_potential_independently_of_settlement_appeal():
    state=agrarian_world();rich=build_ground(state,state['seed'])
    for key in ('soil_fertility','soil_depth_m','soil_drainage'):state['arrays'][key][:]=0.
    state['arrays']['soil_rockiness'][:]=1.
    poor=build_ground(state,state['seed'])
    np.testing.assert_array_equal(rich.capacity,poor.capacity)
    assert poor.food_capacity.sum()<rich.food_capacity.sum()
    assert rich.fingerprint != poor.fingerprint


def test_food_map_and_history_agree_about_available_growing_windows():
    from world.decision_maps import agricultural_calendar_fields
    state=agrarian_world();data=state['arrays']
    freeze(data,slice(None,75))
    ground=build_ground(state,state['seed'])
    calendar=agricultural_calendar_fields(data,radius_km=ground.radius_km)
    supported=calendar['growing_window_count']>0
    for p in range(ground.count):
        mask=ground.labels==p
        if not supported[mask].any():assert ground.food_capacity[p]==0.
        else:assert ground.food_capacity[p]>0.


def test_history_best_score_matches_full_map_constraints_exactly():
    from world.decision_maps import growing_conditions
    data = agrarian_world()['arrays']
    rng = np.random.default_rng(75219)
    for season in SEASONS:
        data[f'season_{season}_temperature'] = rng.uniform(-20, 45, data['land'].shape)
        data[f'season_{season}_precip_raw'] = rng.uniform(0, 5, data['land'].shape)
    kwargs = dict(radius_km=3200., season_weights=[.5, .2, .1, .2])
    full = growing_conditions(data, **kwargs)['scores'].max(axis=0)
    compact = growing_conditions(data, **kwargs, best_only=True)['best']
    np.testing.assert_array_equal(compact, full)


def test_legacy_capacity_fallback_stays_explicit_and_consistent():
    state=islands();ground=build_ground(state,state['seed'])
    np.testing.assert_array_equal(ground.food_capacity,ground.capacity)
    assert ground.evidence['food_capacity']['method']=='legacy_suitability_fallback'
    assert ground.evidence['food_capacity']['missing_fields']


@pytest.mark.parametrize('crossing', [None, 'sea_lanes'])
def test_frozen_port_can_eat_imports_only_over_its_realms_recorded_crossing(crossing):
    from tests.test_history_food import assert_budget
    state = agrarian_world(crossing=crossing)
    data = state['arrays']
    data['realm'][data['land']] = 0
    state['lore']['realms'] = state['lore']['realms'][:1]
    freeze(data, slice(None, 75))
    ground = build_ground(state, state['seed'])
    model = Engine(ground, state['seed'], RunParams(span=100))
    cold = ground.food_capacity == 0
    assert cold.any() and (~cold).any()
    model.pop[:] = np.where(cold, 1., 100.)
    model.food_store[:] = 0.
    model.rain = np.ones(model.P)
    model._food(0, np.ones(model.P))
    assert model.last_food['production'][cold].sum() == 0.
    assert model.last_food['consumed'][cold].sum() == (cold.sum() if crossing else 0.)
    assert_budget(model.last_food)


def test_full_frozen_century_remains_finite_and_conserves_its_initial_stock():
    state = agrarian_world()
    freeze(state['arrays'])
    model = Engine(build_ground(state, state['seed']), state['seed'], RunParams(span=100))
    model.pop[:] = 100.
    model.food_store[:] = 25.
    initial_stock = model.food_store.sum()
    model.run()
    rows = model.stats['food_budget']
    assert len(rows) == 100
    assert all(row['production'] == 0 for row in rows)
    assert sum(row['consumed'] + row['discarded'] for row in rows) + rows[-1]['closing'] == pytest.approx(initial_stock)
    assert np.isfinite(model.pop).all() and (model.pop >= 0).all()


def test_food_uses_native_spherical_area_and_excludes_lakes():
    from world.history_capacity import food_density
    from world.history_ground import _cell_area_km2
    state = agrarian_world()
    state['arrays']['lake'][42, 49] = True
    ground = build_ground(state, state['seed'])
    density, _ = food_density(state['arrays'], ground.radius_km)
    areas = _cell_area_km2(*ground.shape, ground.radius_km)
    assert density[42, 49] == 0
    assert ground.food_capacity.sum() == pytest.approx((areas * density).sum(), rel=1e-12)


def test_ports_ore_and_town_appeal_cannot_change_crop_ceiling():
    state = agrarian_world()
    baseline = build_ground(state, state['seed']).food_capacity.sum()
    state['arrays']['suitability'][:] = .95
    state['arrays']['resource_development_potential'] = state['arrays']['land'] * .99
    for town in state['summary']['cradles']:
        town['port'] = False
        town['suitability'] = .95
    assert build_ground(state, state['seed']).food_capacity.sum() == pytest.approx(baseline)


@pytest.mark.parametrize('damage', ['nan', 'native_shape', 'season_shape', 'partial_corrupt'])
def test_damaged_present_inputs_cannot_silently_use_legacy_capacity(damage):
    from world.history_capacity import food_density
    data = agrarian_world()['arrays']
    if damage == 'nan': data['soil_fertility'][42, 49] = np.nan
    elif damage == 'native_shape': data['soil_fertility'] = data['soil_fertility'][::2, ::2]
    elif damage == 'season_shape': data['season_spring_temperature'] = data['season_spring_temperature'][::2, ::2]
    else:
        del data['soil_fertility']
        data['season_spring_temperature'][0, 0] = np.inf
    with pytest.raises(ValueError, match='History food'):
        food_density(data, 3200.)


def test_saved_eccentric_orbit_matches_map_season_weights_and_invalidates_history(tmp_path):
    import json
    from world.history_ground import read_world, saved_fingerprint, _cell_area_km2
    from world.decision_maps import growing_conditions, season_weights_for
    state = agrarian_world()
    state['arrays']['precip_annual'][:] = 250.
    for i, season in enumerate(SEASONS):
        state['arrays'][f'season_{season}_precip_raw'][:] = [4., 1., .2, 1.][i]
    np.savez_compressed(tmp_path/'world_data.npz', **state['arrays'])
    for name, key in [('world_summary', 'summary'), ('world_lore', 'lore')]:
        (tmp_path/f'{name}.json').write_text(json.dumps(state[key]))
    config = tmp_path/'world_config.json'
    config.write_text(json.dumps({'seed': state['seed'], 'orbital_eccentricity': 0.}))
    baseline = saved_fingerprint(str(tmp_path))
    config.write_text(json.dumps({'seed': state['seed'], 'orbital_eccentricity': .5}))
    saved = read_world(str(tmp_path))
    ground = build_ground(saved, state['seed'])
    assert saved_fingerprint(str(tmp_path)) != baseline
    weights = season_weights_for(str(tmp_path))
    best = growing_conditions(state['arrays'], radius_km=3200., season_weights=weights)['scores'].max(axis=0)
    land = state['arrays']['land']
    expected = np.where(land & (best >= .55), 30 * best**1.6, 0.)
    assert ground.food_capacity.sum() == pytest.approx((expected * _cell_area_km2(*land.shape, 3200.)).sum())
    np.testing.assert_allclose(ground.evidence['food_capacity']['season_weights'], weights)


def test_accepted_crop_basis_survives_a_new_run_on_changed_growing_inputs(tmp_path):
    import json
    from world import living_history
    from world.historical_state import STATE_DIR
    state = agrarian_world()
    for name, key in [('world_summary', 'summary'), ('world_lore', 'lore')]:
        (tmp_path/f'{name}.json').write_text(json.dumps(state[key]))
    archive = tmp_path/'world_data.npz'
    np.savez_compressed(archive, **state['arrays'])
    living_history.run_history(str(tmp_path), {'span': 100}, write_chronicle=False)
    run = json.loads((tmp_path/living_history.RUN_FILE).read_text())
    accepted = living_history.apply_to_chronicle(str(tmp_path))
    snapshot = tmp_path/STATE_DIR/(accepted['state_key']+'.json')
    original = snapshot.read_bytes()
    proof = json.loads(original)
    basis = run['model']['ground']['food_capacity']
    assert basis['method'] == 'shared_growing_window_ceiling'
    assert proof['model']['ground']['food_capacity'] == basis
    freeze(state['arrays'])
    np.savez_compressed(archive, **state['arrays'])
    living_history.run_history(str(tmp_path), {'span': 100}, write_chronicle=False)
    current = json.loads((tmp_path/living_history.RUN_FILE).read_text())
    assert current['fingerprint'] != run['fingerprint']
    assert current['model']['ground']['food_capacity']['total_person_years'] == 0.
    assert snapshot.read_bytes() == original

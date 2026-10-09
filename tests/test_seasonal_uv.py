"""UV must average seasonal reflected light, not a year-end snow depth."""
import numpy as np
import pytest
from pathlib import Path
from world import uv_exposure as uv
from world.snow_reflection import (mean_reflection, seasonal_reflection, saved_reflection,
                                   FIELDS, VERSION_FIELD, ANNUAL_FIELD)


def args(shape=(12, 24), **overrides):
    result = dict(land=np.ones(shape, bool), elevation=np.zeros(shape),
                  precip_annual=np.zeros(shape), obliquity_deg=45.)
    result.update(overrides)
    return result


def test_seasonal_reflection_is_not_replaced_by_end_snow():
    a = args(); shape = a['land'].shape
    cover = np.zeros((4, *shape)); cover[0] = 1.
    bare = uv.uv_index_arrays(**a)['uv_index_open']
    result = uv.uv_index_arrays(**a, seasonal_snow_reflection=cover, snowpack_mm=np.zeros(shape))['uv_index_open']
    assert (result > bare).any()
    stale = uv.uv_index_arrays(**a, seasonal_snow_reflection=cover, snowpack_mm=np.full(shape, 10000.))
    np.testing.assert_array_equal(result, stale['uv_index_open'])


def test_snow_in_sunny_season_has_more_effect_than_dark_season():
    a = args(); shape = a['land'].shape
    winter = np.zeros((4, *shape)); winter[0] = 1.
    summer = np.zeros_like(winter); summer[2] = 1.
    cold = uv.uv_index_arrays(**a, seasonal_snow_reflection=winter)['uv_index_open']
    warm = uv.uv_index_arrays(**a, seasonal_snow_reflection=summer)['uv_index_open']
    assert (warm[:3] > cold[:3]).all()
    assert (cold[-3:] > warm[-3:]).all()


def test_named_analytical_reflection_integrals():
    from world.reference_worlds import seasonal_snow_reflection
    ref = seasonal_snow_reflection(9, 3).fields
    np.testing.assert_allclose(mean_reflection(ref['initial_snow_mm'], ref['potential_change_mm']),
                               ref['expected_reflection_fraction'], atol=1e-12, rtol=0.)


@pytest.mark.parametrize('initial,delta,expected', [
    (0.,0.,0.), (105.,0.,.5), (1000.,0.,1.), (200.,-190.,.5),
    (10.,190.,.5), (0.,380.,275/380), (200.,-380.,95/380),
    (0.,30000.,1.-105./30000.), (30000.,-40000.,(30000.-105.)/40000.),
    (0.,-5000.,0.), (1000.,100.,1.), (1000.,-100.,1.),
    (105.,1e-12,.5), (105.,-1e-12,.5), (200.,1e200,1.), (0.,-1e200,0.),
])
def test_mean_reflection_exact_limits_and_cancellation(initial, delta, expected):
    assert float(mean_reflection(initial,delta)) == pytest.approx(expected, abs=1e-12)


@pytest.mark.parametrize('seed', range(12))
def test_reflection_matches_independent_dense_time_integral(seed):
    from world.snow_reflection import reflection_fraction
    rng=np.random.default_rng(seed)
    initial=rng.uniform(0,500,(3,5)); delta=rng.uniform(-1500,1500,(3,5))
    phases=(np.arange(20000)+.5)/20000
    observed=reflection_fraction(initial[None]+phases[:,None,None]*delta).mean(axis=0)
    actual=mean_reflection(initial,delta)
    np.testing.assert_allclose(actual,observed,atol=2e-8,rtol=0.)
    assert ((actual>=0)&(actual<=1)).all()


def test_seasonal_states_replay_reference_and_do_not_mutate_inputs():
    from world.snow_cycle import minimum_snow_cycle
    snow=np.array([30000.,0.,0.,0.])[:,None,None]; melt=np.array([0.,40000.,0.,0.])[:,None,None]
    original=snow.copy(); cycle=minimum_snow_cycle(snow,melt)
    result=seasonal_reflection(snow,melt,cycle.initial_storage_mm)
    np.testing.assert_allclose(result[:,0,0],[.9965,.747375,0.,0.],atol=1e-12)
    assert not result.flags.writeable
    np.testing.assert_array_equal(snow,original)
    accumulating=seasonal_reflection(np.full((4,1,1),5000.),np.zeros((4,1,1)),np.zeros((1,1)))
    np.testing.assert_allclose(accumulating[:,0,0],[.979,1.,1.,1.],atol=1e-12)


@pytest.mark.parametrize('initial,delta', [(np.nan,0.),(-1.,0.),(0.,np.inf),(1e308,1e308)])
def test_invalid_trajectory_is_rejected(initial,delta):
    with pytest.raises(ValueError): mean_reflection(initial,delta)


@pytest.mark.parametrize('bad', [np.nan,-.01,1.01])
def test_uv_does_not_hide_invalid_reflection(bad):
    a=args(); values=np.zeros((4,*a['land'].shape)); values[1,0,0]=bad
    with pytest.raises(ValueError,match='reflection'):
        uv.uv_index_arrays(**a,seasonal_snow_reflection=values)


def reflection_fields(shape):
    return {VERSION_FIELD:np.array(1,np.int16), **{k:np.zeros(shape,np.float32) for k in FIELDS}}


@pytest.mark.parametrize('damage', ['missing','nan','negative','high','shape','float-version','unknown-version','marker','mixed'])
def test_archive_reader_and_map_catalog_reject_the_same_bad_group(tmp_path,damage):
    from world.scientific_validation import validate_archive_fields
    from world.dynamic_map_controls import seasonal_source_issue, dynamic_map_spec
    from professionalization_world import build_professionalization_world
    world=Path(build_professionalization_world(tmp_path))
    path=world/'world_data.npz'
    with np.load(path) as data: fields=dict(data)
    shape=fields['land'].shape; fields.update(reflection_fields(shape))
    if damage=='missing': del fields[FIELDS[1]]
    elif damage=='marker': del fields[VERSION_FIELD]
    elif damage=='mixed': fields[ANNUAL_FIELD]=np.zeros(shape)
    elif damage=='float-version': fields[VERSION_FIELD]=np.array(1.)
    elif damage=='unknown-version': fields[VERSION_FIELD]=np.array(2,np.int16)
    elif damage=='shape': fields[FIELDS[1]]=np.zeros((2,2))
    else: fields[FIELDS[1]][0,0]={'nan':np.nan,'negative':-.1,'high':1.1}[damage]
    assert not validate_archive_fields(fields)['passed']
    np.savez_compressed(path,**fields)
    with pytest.raises(ValueError,match='snow|reflection'): uv.uv_saved_world(str(world))
    assert seasonal_source_issue(str(world),'uv_exposure')
    assert dynamic_map_spec(str(world),'uv_exposure') is None
    assert dynamic_map_spec(str(world),'temperature')


def test_saved_reader_uses_seasonal_group_and_legacy_stays_explicit(tmp_path):
    from professionalization_world import build_professionalization_world
    world=Path(build_professionalization_world(tmp_path)); path=world/'world_data.npz'
    with np.load(path) as data: fields=dict(data)
    shape=fields['land'].shape
    fields['snowpack_mm']=np.zeros(shape,np.float32)
    np.savez_compressed(path,**fields)
    bare=uv.uv_saved_world(str(world))['uv_index_open'].copy()
    fields.update(reflection_fields(shape)); fields[FIELDS[0]][fields['land']]=1.
    np.savez_compressed(path,**fields)
    result=uv.uv_saved_world(str(world))['uv_index_open']
    assert (result[fields['land']]>bare[fields['land']]).any()
    loaded=saved_reflection(fields,shape); assert not loaded.flags.writeable
    fields[FIELDS[0]][:]=0.
    assert loaded[0].any()
    for name in (*FIELDS,VERSION_FIELD): del fields[name]
    assert saved_reflection(fields,shape) is None
    fields[VERSION_FIELD]=np.array(1,np.int16);fields[ANNUAL_FIELD]=np.full(shape,.5)
    np.testing.assert_array_equal(saved_reflection(fields,shape),np.full((4,*shape),.5))


def test_uv_rain_conversion_agrees_with_shared_unequal_season_rates():
    from unittest.mock import patch
    from world.seasonal_rainfall import precip_rates
    a=args(eccentricity=.6,precession_deg=45.,precip_annual=np.full((12,24),1200.))
    raw=np.broadcast_to(np.array([1.,3.,2.,8.])[:,None,None],(4,12,24))
    angle=2*np.pi*np.arange(4)/4-np.deg2rad(45.)
    distance=(1.-.6**2)/(1.+.6*np.cos(angle)); weights=distance**2;weights/=weights.sum()
    real=uv.cloud_cover; captured=[]
    def capture(values): captured.append(values.copy());return real(values)
    with patch.object(uv,'cloud_cover',capture): uv.uv_index_arrays(**a,seasonal_precip=raw)
    np.testing.assert_allclose(captured[0],precip_rates(raw,a['precip_annual'],weights),atol=1e-10)
    np.testing.assert_allclose(np.tensordot(weights,captured[0],axes=(0,0)),a['precip_annual'],atol=1e-10)


def test_full_ice_and_constant_snow_preserve_existing_gain_and_canopy():
    a=args(canopy=np.full((12,24),.75))
    old=uv.uv_index_arrays(**a,snowpack_mm=np.full((12,24),10000.))
    new=uv.uv_index_arrays(**a,seasonal_snow_reflection=np.ones((4,12,24)))
    for key in old: np.testing.assert_allclose(new[key],old[key],rtol=1e-7,atol=1e-6)
    ice=uv.uv_index_arrays(**a,ice_fraction=np.ones((12,24)),seasonal_snow_reflection=np.zeros((4,12,24)))
    for key in old: np.testing.assert_array_equal(new[key],ice[key])


def test_compressed_rain_keeps_positive_pattern_without_cubic_overshoot(tmp_path):
    from professionalization_world import build_professionalization_world
    world=Path(build_professionalization_world(tmp_path)); path=world/'world_data.npz'
    with np.load(path) as data: fields=dict(data)
    native_shape=fields['land'].shape
    raw=np.full((native_shape[0]//2,native_shape[1]//2),.001,np.float32);raw[1,2]=100.
    for season in uv.SEASONS: fields[f'season_{season}_precip_raw']=raw.copy()
    fields['precip_annual']=np.full(fields['land'].shape,1200.,np.float32)
    np.savez_compressed(path,**fields)
    loaded=uv._load(str(world))['seasonal_precip']
    assert loaded.min() >= .001-1e-7 and loaded.max() <= 100.
    assert np.isfinite(uv.uv_saved_world(str(world))['uv_index_open']).all()


def test_uv_catalog_records_actual_snow_basis_and_sources(tmp_path):
    from professionalization_world import build_professionalization_world
    from world.dynamic_map_controls import dynamic_map_spec
    from world.map_catalog import build_map_catalog
    world=Path(build_professionalization_world(tmp_path)); path=world/'world_data.npz'
    legacy=dynamic_map_spec(str(world),'uv_exposure')
    assert 'older world' in legacy['reading_note']
    with np.load(path) as data: fields=dict(data)
    fields.update(reflection_fields(fields['land'].shape));np.savez_compressed(path,**fields)
    spec=dynamic_map_spec(str(world),'uv_exposure')
    assert spec['recipe']['reading_version']==2 and 'season means' in spec['reading_note']
    view=next(v for v in build_map_catalog('test',str(world))['views'] if v['id']=='uv_exposure')
    assert set(FIELDS) <= set(view['contract']['evidence']['provenance']['source_fields'])
    assert {'canopy','season_midwinter_precip_raw'} <= set(view['contract']['evidence']['provenance']['source_fields'])
    assert 'snowpack_mm' not in view['contract']['evidence']['provenance']['source_fields']
    assert view['contract']['evidence']['provenance']['derivation_version']==2


def test_new_reflection_arrays_and_version_survive_terrain_checkpoint():
    from world.hydrology import Hydrology
    from world.stage_checkpoint import _cut,_restore_stage,TERRAIN_READ
    hyd=Hydrology.__new__(Hydrology)
    hyd.snow_reflection_model_version=1
    hyd.snow_reflection_season_names=uv.SEASONS
    hyd.snow_reflection_seasonal_fraction=np.full((4,3,5),.75)
    state,dropped=_cut(hyd,set(),reads=TERRAIN_READ)
    restored=_restore_stage(Hydrology,dropped);restored.__dict__.update(state)
    assert restored.snow_reflection_model_version==1
    assert restored.snow_reflection_season_names==uv.SEASONS
    np.testing.assert_array_equal(restored.snow_reflection_seasonal_fraction,hyd.snow_reflection_seasonal_fraction)

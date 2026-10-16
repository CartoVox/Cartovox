"""Archive encoding must preserve real rain support, without inventing patterns."""
from types import SimpleNamespace
from pathlib import Path
import numpy as np
import pytest
from world.climate import seasonal_frames
from world.grid_sampling import box_grid, compact_shape, linear_grid
from world.seasonal_rainfall import precip_rates

SEASONS=('midwinter','spring','midsummer','autumn')


def frames(raw):
    return seasonal_frames(SimpleNamespace(seasons={s:{'precip_raw':raw[i]} for i,s in enumerate(SEASONS)}))


@pytest.mark.parametrize('shape',[(4,8),(5,9),(3,7)])
def test_positive_raw_pattern_survives_archive_and_annual_rate_replay(shape):
    raw=np.array([1.,3.,2.,4.],np.float32)[:,None,None]*np.full(shape,1e-12,np.float32)
    result=frames(raw)
    decoded=np.stack([linear_grid(result[f'season_{s}_precip_raw'],shape) for s in SEASONS])
    assert all(a.dtype==np.float32 for a in result.values())
    assert (decoded>0).all()
    rates=precip_rates(decoded,np.full(shape,1500.),[2.,1.,1.,1.])
    np.testing.assert_allclose(rates[:,0,0],[1500/2.2,4500/2.2,3000/2.2,6000/2.2],rtol=1e-7)
    np.testing.assert_allclose(np.tensordot([.4,.2,.2,.2],rates,axes=(0,0)),1500.,rtol=1e-14)


def test_ordinary_frames_remain_exact_float16_and_true_dry_cells_stay_zero():
    raw=np.random.default_rng(294).uniform(.01,1.,(4,6,12)).astype(np.float32)
    raw[:,:2,:2]=0
    result=frames(raw)
    for i,s in enumerate(SEASONS):
        assert result[f'season_{s}_precip_raw'].dtype==np.float16
        np.testing.assert_array_equal(result[f'season_{s}_precip_raw'],box_grid(raw[i],(3,6)).astype(np.float16))
        assert result[f'season_{s}_precip_raw'][0,0]==0


def test_one_tiny_positive_region_preserves_frame_without_raising_the_dry_floor():
    raw=np.ones((4,6,12),np.float32);raw[:,:2,:2]=0;raw[:,2:4,2:4]=1e-12
    result=frames(raw)
    for i,s in enumerate(SEASONS):
        saved=result[f'season_{s}_precip_raw']
        assert saved.dtype==np.float32 and saved[0,0]==0 and saved[1,1]>0
        np.testing.assert_array_equal(saved,box_grid(raw[i],(3,6)))


def test_each_season_promotes_independently_without_replacing_real_zero_seasons():
    raw=np.stack([np.full((4,8),v,np.float32) for v in [1e-12,0.,1.,2.]])
    result=frames(raw)
    assert [result[f'season_{s}_precip_raw'].dtype for s in SEASONS]==[np.float32,np.float16,np.float16,np.float16]
    rates=precip_rates(np.stack(list(result.values())),np.full((2,4),1000.))
    assert (rates[0]>0).all() and not rates[1].any()


def test_finite_raw_above_float16_range_retains_its_actual_pattern():
    raw=np.stack([np.full((4,8),v,np.float32) for v in [1e6,3e6,2e6,4e6]])
    result=frames(raw)
    assert all(a.dtype==np.float32 and np.isfinite(a).all() for a in result.values())
    rates=precip_rates(np.stack(list(result.values())),np.full((2,4),1000.))
    np.testing.assert_allclose(rates[:,0,0],[400.,1200.,800.,1600.])


def test_archived_capture_of_real_import_no_longer_loses_its_four_samples():
    path=Path(__file__).resolve().parents[1]/'docs/scientific-evidence/world-trust-reservoir-events-2026-10-09/imported-rainfall-inputs.npz'
    with np.load(path) as source:
        raw=source['native_raw'];annual=source['precip_annual'];bad=source['unsupported']
        assert bad.sum()==4
        result=frames(raw)
        decoded=np.stack([linear_grid(result[f'season_{s}_precip_raw'],annual.shape) for s in SEASONS])
        rates=precip_rates(decoded,annual)
        assert (decoded[:,bad]>0).all()
        np.testing.assert_allclose(rates.mean(axis=0),annual,rtol=1e-14)


def test_no_source_pattern_is_still_rejected_instead_of_repaired():
    raw=np.zeros((4,4,8),np.float32)
    result=frames(raw)
    with pytest.raises(ValueError,match='no rainfall pattern'):
        precip_rates(np.stack(list(result.values())),np.ones((2,4)))


def test_promoted_saved_samples_read_consistently_in_weather_climate_and_food(tmp_path):
    from tests.test_dynamic_maps import _saved_world
    from world.seasonal_inputs import validate_seasonal_fields,saved_seasonal_issue
    from world.climate_lab import _seasonal_rain_rates
    from world.weather_year import load_year
    from world.history_capacity import food_density
    _saved_world(str(tmp_path))
    path=tmp_path/'world_data.npz'
    with np.load(path) as data:fields=dict(data)
    shape=fields['land'].shape
    raw=np.array([1.,3.,2.,4.],np.float32)[:,None,None]*np.full(shape,1e-12,np.float32)
    result=frames(raw)
    fields.update(result);fields['precip_annual']=np.full(shape,1500.,np.float32)
    for s in SEASONS:fields[f'season_{s}_pressure']=np.zeros((6,12),np.float16)
    np.savez_compressed(path,**fields)
    validate_seasonal_fields(fields,result)
    assert saved_seasonal_issue(str(tmp_path),result) is None
    with np.load(path) as data:
        rates,_,annual=_seasonal_rain_rates(str(tmp_path),data,SEASONS)
    np.testing.assert_allclose(list(rates.values()),np.array([600.,1800.,1200.,2400.])[:,None,None]*np.ones((1,6,12)),rtol=1e-7)
    year=load_year(str(tmp_path))
    weather_rates=precip_rates(np.stack([year.frames[s]['precip_raw'] for s in SEASONS]),np.full(year.shape,1500.))
    np.testing.assert_allclose(weather_rates,np.stack(list(rates.values())),rtol=1e-7)
    expected,_=food_density(fields,6100.)
    ordinary={**fields,**frames(raw*1e12)}
    actual,_=food_density(ordinary,6100.)
    np.testing.assert_allclose(expected,actual,rtol=1e-7)


def test_real_supplied_import_keeps_promoted_rain_and_food_source_on_rebuild(tmp_path,monkeypatch):
    from dataclasses import replace
    from PIL import Image
    from generate import build_world
    from world.config import CONFIG
    from world import manager,publication
    from world.override import resimulate_with_overrides
    from world.manifest import read_json
    from world.population import saved_reference
    monkeypatch.setenv('CARTOVOX_DATA_DIR',str(tmp_path/'application-data'))
    # A supercontinent over three fifths of the planet: its equatorial heart
    # is a desert whose seasonal rain falls below float16's smallest step, so
    # the save promotes those frames. This depends on today's rain: with the
    # 2026-10-16 model (db0b580d) the driest boxes hold about 2e-10 in every
    # season, a hundred times under the floor. A smaller continent (h/3 by
    # w*56/180, the case until then) bottoms out near 7e-8 and promotes
    # nothing; if a rain change lifts this one too, find a drier world.
    y,x=np.indices((90,180));land=((y-45)/38)**2+((x-90)/85)**2<1
    source=tmp_path/'source.png'
    Image.fromarray(np.where(land,190+50*np.sin(x/6)**2,35).astype(np.uint8)).save(source)
    root=Path(manager.worlds_dir())/'world_precise_rain'
    cfg=replace(CONFIG,seed=60613,width=180,height=90,out_dir=str(root),moisture_iterations=20,current_iterations=40,
        terrain_heightmap_path=str(source),terrain_image_mode='heightfield',terrain_sea_level_fraction=.5,
        terrain_sea_level_auto=False,terrain_ground='as_supplied',erosion_passes=3)
    build_world(cfg,atlas_enabled=False,prepare_deferred_atlas=False)
    with np.load(root/'world_data.npz') as data:before=dict(data)
    promoted=[before[f'season_{s}_precip_raw'] for s in SEASONS
              if before[f'season_{s}_precip_raw'].dtype==np.float32]
    assert promoted
    # Real rain that float16 would have saved as none.
    assert all(((saved>0)&(saved.astype(np.float16)==0)).any() for saved in promoted)
    assert publication.verify(root)['verified']
    assert not before['drainage_terrain_delta_m'].any()
    assert before['drainage_terrain_protected'][before['land']].all()
    summary=read_json(root/'world_summary.json');lore=read_json(root/'world_lore.json')
    assert summary['population_reference']==saved_reference(str(root),summary,lore)
    resimulate_with_overrides(root.name,60613,'balanced',{},name_continuity=True)
    with np.load(root/'world_data.npz') as data:
        assert set(data.files)==set(before)
        for key in before:
            assert data[key].dtype==before[key].dtype
            np.testing.assert_array_equal(data[key],before[key],err_msg=key)
    summary=read_json(root/'world_summary.json');lore=read_json(root/'world_lore.json')
    assert summary['population_reference']==saved_reference(str(root),summary,lore)
    assert publication.verify(root)['verified']


def test_rain_shadow_reference_keeps_full_extent_and_western_sample_gradient():
    from world.reference_worlds import rain_shadow_transect
    reference=rain_shadow_transect(65,33)
    source=reference.fields['moisture_source'].astype(np.float32)*1e-12
    raw=np.stack([source*m for m in [1.,3.,2.,4.]])
    result=frames(raw)
    for i,s in enumerate(SEASONS):
        saved=result[f'season_{s}_precip_raw']
        assert saved.dtype==np.float32
        np.testing.assert_array_equal(saved,box_grid(raw[i],compact_shape(source.shape)))
        assert saved[:,0].mean()>saved[:,-1].mean()
    decoded=np.stack([linear_grid(result[f'season_{s}_precip_raw'],source.shape) for s in SEASONS])
    annual=np.where(decoded.max(axis=0)>0,500.,0.)
    rates=precip_rates(decoded,annual)
    np.testing.assert_allclose(rates.mean(axis=0),annual,rtol=1e-14)

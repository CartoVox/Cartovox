"""Analytical geometry and opt-in stationary climate forcing."""
from dataclasses import replace
import numpy as np
import pytest
from world.config import PlanetConfig, clamp_field, load_saved_config
from world.climate import Climate
from world.orbit import fixed_stellar_insolation, daily_mean_insolation, stellar_flux_wm2
from world.sphere import Grid

@pytest.mark.parametrize('lat,lon', [(0,0),(35,179),(90,0),(-90,120)])
def test_projected_beam_global_energy(lat,lon):
    g=Grid(360,180,6100.)
    q=fixed_stellar_insolation(g.lat2d,g.lon2d,lat,lon,1395.)
    assert np.average(q,weights=g.cell_area_km2)==pytest.approx(1395/4,abs=.04)
    assert np.min(q)==0
    assert np.isfinite(q).all()

def test_star_point_antipode_terminator_and_seam():
    q=fixed_stellar_insolation(np.zeros(5),np.deg2rad([0,180,90,-180,360]),0,0,1000)
    np.testing.assert_allclose(q,[1000,0,0,0,1000],atol=1e-12)
    shifted=fixed_stellar_insolation(0,np.deg2rad([30,210]),0,30,1000)
    np.testing.assert_allclose(shifted,[1000,0],atol=1e-12)

def test_default_legacy_flux_and_saved_config():
    cfg,_=load_saved_config({'seed':42})
    assert cfg.illumination_mode=='rotating'
    g=Grid(72,36,cfg.radius_km); land=np.zeros((36,72),bool)
    c=Climate(g,cfg,np.full(land.shape,-3000.),land)
    np.testing.assert_array_equal(c.insolation(c.declination(.25),.25),daily_mean_insolation(g.lat2d,c.declination(.25),float(stellar_flux_wm2(c.orbit,.25))))
    with pytest.raises(ValueError): clamp_field('illumination_mode','typo')

def test_description_proposes_fixed_light_without_applying_or_losing_negation():
    from world.brief import read_thesis, starter_brief
    import copy
    brief=starter_brief('balanced'); before=copy.deepcopy(brief)
    for phrase in ['tidally locked', 'a permanent dark side', 'a permanent light side', 'the sun never moves']:
        result=read_thesis(phrase, brief)
        assert any(cue['value']=={'illumination_mode':'fixed'} for cue in result['cues'])
        assert not any("can't build a tidally locked" in note for note in result['unsupported'])
    negative=read_thesis('not tidally locked', brief, {'illumination_mode':'fixed'})
    assert any(cue['value']=={'illumination_mode':'rotating'} for cue in negative['cues'])
    assert brief==before

def test_fixed_temperature_tracks_longitude_and_stays_stationary():
    g=Grid(144,72,6100.); land=np.zeros((72,144),bool)
    cfg=replace(PlanetConfig(),illumination_mode='fixed')
    c=Climate(g,cfg,np.full(land.shape,-3000.),land); c._precompute_annual()
    day=c.insolation(c.declination(0),0)>0
    t=c.base_temperature(c.declination(0),0)
    assert t[day].mean()-t[~day].mean()>15
    np.testing.assert_allclose(t,c.base_temperature(c.declination(.5),.5),atol=1e-12)
    moved=Climate(g,replace(cfg,substellar_lon_deg=180),c.elev,land)
    moved._precompute_annual()
    np.testing.assert_allclose(np.roll(c.q_annual,72,axis=1),moved.q_annual,atol=1e-10)

def test_ground_readers_do_not_invent_daily_cycle_for_saved_fixed_world(tmp_path):
    from test_ground_forcing import build_world
    from world.cell_inspector import inspect_world_cell
    from world.desert_ground import annotate_journey
    from world.ground_forcing import ground_status
    fields=build_world(tmp_path)
    fields.update(illumination_fixed=np.array([1],dtype=np.uint8),
                  substellar_lat_deg=np.array([0.],dtype=np.float32),substellar_lon_deg=np.array([0.],dtype=np.float32))
    np.savez_compressed(tmp_path/'world_data.npz',**fields)
    climate=inspect_world_cell(str(tmp_path),11.25,11.25)['climate']
    ground=climate['ground']
    assert climate['ground_status']==ground_status('available')
    assert ground['mode']=='fixed' and 'summer' not in ground and 'winter' not in ground
    assert ground['warmest']['daily_range_c']==0.0
    # Sunlit black sand runs hotter than the air, and cloud brings it closer.
    assert ground['warmest']['clear_c']>ground['warmest']['overcast_c']>32
    assert climate['fixed_light']['band']=='day'
    timeline=[{'lat':11.25,'lon':11.25,'at_sea':False,'day_of_year':40,'temperature_c':32}]
    summary=annotate_journey(str(tmp_path),timeline,lambda day:.25)
    assert 'ground_midday_c' not in timeline[0] and 'ground_predawn_c' not in timeline[0]
    assert timeline[0]['ground_light']=='day' and summary['ground_light']=='fixed'
    # The same air under this day's flux, never above the orbit's warmest.
    assert timeline[0]['ground_stellar_flux_wm2']<=ground['warmest']['stellar_flux_wm2']
    assert 32<timeline[0]['ground_c']<=ground['warmest']['clear_c']+.5

def test_saved_fixed_config_reaches_candidate_climate_and_moves_star_point():
    from world.card_climate import solve
    cfg,_=load_saved_config({'illumination_mode':'fixed','substellar_lon_deg':90})
    g=Grid(72,36,cfg.radius_km)
    land=np.zeros((36,72),bool); elev=np.full(land.shape,-3000.)
    card=solve(cfg,g,elev,land)
    day=fixed_stellar_insolation(g.lat2d,g.lon2d,0,90,1)>0
    assert card.illumination_mode=='fixed'
    assert card.substellar_lon_deg==90
    assert card.temp_annual[day].mean()-card.temp_annual[~day].mean()>15

def test_fixed_moonless_tides_do_not_claim_periodic_stellar_range():
    from world.tides import Tides
    cfg=replace(PlanetConfig(),illumination_mode='fixed',moon_mass_lunar=0.)
    g=Grid(72,36,cfg.radius_km)
    land=np.abs(g.lon2d_deg)<45; elev=np.where(land,100.,-100.)
    t=Tides(g,cfg,elev,land).run()
    assert t.stats['semidiurnal_period_hours'] is None
    assert t.stats['stellar_equilibrium_range_m']==0
    assert t.stats['static_stellar_equivalent_range_m']>0
    assert np.max(t.intertidal_fraction)==0


def test_axial_tilt_preview_is_no_change_under_fixed_illumination():
    from world.setting_preview import preview
    result=preview('axial_tilt_deg',80,cfg=replace(PlanetConfig(),illumination_mode='fixed'))
    assert 'does not change' in result['title']
    assert result['series'][0]['y']==result['series'][1]['y']


def test_deep_time_runs_fixed_thermal_history_and_labels_cached_mode():
    from world.geologic_history import CycleConfig, GeologicCycle, _config_dict
    from studio_routes.geologic_history import post_history_run,history_response
    cfg=replace(CycleConfig(),width=96,height=48,illumination_mode='fixed',
                substellar_lon_deg=90.).validate()
    cycle=GeologicCycle(cfg)
    g=cycle.grid
    temperature,_=cycle._climate(0.0,np.full((48,96),-3000.))
    beam=fixed_stellar_insolation(g.lat2d,g.lon2d,0,90,1)
    # Warmest under the star, the whole night side at the cold end.
    hottest=np.unravel_index(np.argmax(temperature),temperature.shape)
    assert beam[hottest]>.99
    assert temperature[beam>0].mean()-temperature[beam==0].mean()>20
    assert np.ptp(temperature[beam==0])<1e-6
    assert _config_dict(cfg)['substellar_lon_deg']==90.
    assert 'substellar_lon_deg' not in _config_dict(CycleConfig())
    with pytest.raises(ValueError,match='rotating or fixed'):
        replace(CycleConfig(),illumination_mode='sideways').validate()
    response=post_history_run('/tmp',{}, {},{'illumination_mode':'sideways'})
    assert response.status==400
    assert 'Permanent day/night' in response.body['error']
    old=history_response('cached',{'config':{},'snapshots':[]})
    assert old['climate_forcing']['illumination_mode']=='rotating'
    assert old['climate_forcing']['fixed_illumination_supported'] is False

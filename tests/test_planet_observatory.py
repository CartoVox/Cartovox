"""Geometry references, bounded scenario storage and honest saved-field diagnostics."""
import base64
import dataclasses
import hashlib
import io
import json
import math
import shutil

import numpy as np
from PIL import Image
import pytest

from world import sky_observatory as sky, weather_year as year
from world.config import CONFIG
from test_weather_year import build_world
from test_world_reproduction import original  # noqa: F401


@pytest.fixture
def world(tmp_path):
    build_world(str(tmp_path))
    with np.load(tmp_path/'world_data.npz') as saved:
        fields={k:saved[k] for k in saved.files}
    shape=fields['land'].shape
    fields.update(ice_fraction=np.where(fields['temp_annual']<0,.5,0),
                  sst_anomaly=np.full(shape,-2.),is_river=np.zeros(shape),lake=np.zeros(shape),
                  discharge_mean_m3s=np.zeros(shape))
    fields['is_river'][25,20:50]=1
    fields['lake'][25,40]=1
    np.savez_compressed(tmp_path/'world_data.npz',**fields)
    return tmp_path


@pytest.mark.parametrize('e,p',[(0,0),(.3,80),(.8,200)])
def test_kepler_inverse_matches_the_existing_calendar(e,p):
    from world.calendar import day_for_solar_longitude
    for longitude in range(0,360,13):
        day=day_for_solar_longitude(longitude,402,e,p)
        actual=math.degrees(sky.solar_longitude(day,402,e,p))
        assert abs((actual-longitude+180)%360-180)<1e-6


def test_illumination_geometry_and_polar_night_are_not_a_latitude_rule(world):
    eq=sky.view(str(world),day=0,hour=12,lat=0,lon=0)
    midnight=sky.view(str(world),day=0,hour=0,lat=0,lon=0)
    assert eq['local_sun_altitude_deg']>89
    assert midnight['local_sun_altitude_deg']<-89
    summer=sky.view(str(world),day=402/4,lat=85)
    winter=sky.view(str(world),day=402*3/4,lat=85)
    assert summer['local_daylight_hours']==24 and winter['local_daylight_hours']==0
    assert len(eq['catalogue'])==480
    assert eq['catalogue']==midnight['catalogue']
    assert eq['stars']!=midnight['stars']


def test_fixed_light_uses_saved_provenance_and_remains_fixed(world):
    with np.load(world/'world_data.npz') as archive:fields={k:archive[k] for k in archive.files}
    fields.update(illumination_fixed=np.array(1),substellar_lat_deg=np.array(0.),substellar_lon_deg=np.array(30.))
    np.savez_compressed(world/'world_data.npz',**fields)
    for hour in (0,12,24):
        x=sky.view(str(world),hour=hour,lat=0,lon=30)
        assert x['local_sun_altitude_deg']==90 and x['local_daylight_hours']==24
    assert 'circulation' not in {r['id'] for r in year.year_index(str(world))['layers']}


def test_eclipse_rays_distinguish_total_annular_partial_and_night():
    observer=np.array([1.,0,0]);sun=np.array([1000.,0,0])
    assert sky.eclipse_class(observer,sun,10,np.array([10.,0,0]),1)==3
    assert sky.eclipse_class(observer,sun,10,np.array([10.,0,0]),.01)==2
    assert sky.eclipse_class(observer,sun,10,np.array([10.,.1,0]),.06)==1
    assert sky.eclipse_class(-observer,sun,10,np.array([10.,0,0]),1)==0


def test_moonless_world_and_bad_orbits_are_explicit(world):
    cfg=json.loads((world/'world_config.json').read_text());cfg['moon_mass_lunar']=0
    (world/'world_config.json').write_text(json.dumps(cfg))
    assert sky.view(str(world))['moons']==[]
    setup=sky.clean({'moons':[{'name':'Close moon','distance_km':7000}]})
    sky.save(str(world),{'revision':sky.revision(str(world)),'setup':setup})
    result=sky.view(str(world))
    assert 'Roche' in ' '.join(result['screen']['warnings'])
    assert result['screen']['stability_verified'] is False
    assert result['moons'][0]['name']=='Close moon'


@pytest.mark.parametrize('change',[{'activity':float('nan')},{'moons':[{}]*9},{'host_moons':[{}]*9},{'planets':[{}]*17},{'schema_version':99},{'star_seed':-1},{'solstice_eclipse':[]},{'constellation_names':['a']*13}])
def test_invalid_setup_never_writes(world,change):
    before=set(world.iterdir())
    with pytest.raises(ValueError):sky.save(str(world),{'revision':sky.revision(str(world)),'setup':change})
    assert set(world.iterdir())==before


def test_stale_saves_cannot_overwrite_the_other_author(world):
    rev=sky.revision(str(world))
    sky.save(str(world),{'revision':rev,'setup':{'constellation_names':['The River Treaty']}})
    before=(world/sky.FILE).read_bytes()
    with pytest.raises(ValueError,match='changed'):sky.save(str(world),{'revision':rev,'setup':{}})
    assert (world/sky.FILE).read_bytes()==before


def test_observatory_rereads_a_layer_when_setup_is_saved_mid_draw(world, monkeypatch):
    from studio_routes.observatory import get_observatory

    saved_sky = sky._saved_sky

    def read_then_save(folder):
        result = saved_sky(folder)
        monkeypatch.setattr(sky, '_saved_sky', saved_sky)
        sky.save(folder, {'revision': sky.revision(folder),
                          'setup': {'constellation_names': ['The River Treaty']}})
        return result

    monkeypatch.setattr(sky, '_saved_sky', read_then_save)
    answer = get_observatory('w', str(world), {'layer': ['eclipse']}, {})
    assert answer.status == 200
    assert answer.body['revision'] == sky.revision(str(world))
    assert answer.body['setup']['constellation_names'] == ['The River Treaty']


def test_the_save_route_answers_a_stale_save_with_a_conflict(world):
    from studio_routes.observatory import patch_observatory
    rev=sky.revision(str(world))
    assert patch_observatory('w',str(world),{'revision':rev,'setup':{}},{}).status==200
    before=(world/sky.FILE).read_bytes()
    stale=patch_observatory('w',str(world),{'revision':rev,'setup':{'constellation_names':['Late']}},{})
    assert stale.status==409 and 'changed' in stale.body['error']
    assert (world/sky.FILE).read_bytes()==before


def test_all_available_diagnostics_render_and_keep_saved_data(world):
    before={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in world.iterdir() if p.is_file()}
    index=year.year_index(str(world))
    for spec in index['layers']:
        if spec['available']:
            image=Image.open(io.BytesIO(year.frame_png(str(world),spec['id'],6,12)))
            # The 60 x 30 seasonal grid, drawn up to the radar (weather_year.display_factor).
            assert image.size==(60*year.display_factor((30,60)),30*year.display_factor((30,60)))
    for layer in ('daylight','polar','aurora','eclipse','stars','impacts','craters'):
        result=sky.view(str(world),layer=layer)
        assert Image.open(io.BytesIO(base64.b64decode(result['image'].split(',')[1]))).size==(360,180)
    assert before=={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in world.iterdir() if p.is_file()}


def test_waterways_show_lakes_before_rivers_and_no_names(world):
    data=year.load_year(str(world))
    values=year.scalar_field(data,'hydrography',0,12)
    assert np.all(values[~data.land]==3)
    assert np.any(values==2) and np.any(values==1)
    rgb=year.paint_frame(data,'hydrography',0,12)
    assert np.all(rgb[values==0]==[229,231,232])


def test_ice_drift_is_nansen_wind_drift_plus_the_current(world):
    result=year.vectors(str(world),'ice_drift')
    assert result['units']=='m/s' and 'Nansen' in result['basis']
    sea=np.array(result['sea'],dtype=bool)
    assert sea.any()
    # 2% of the (4, -1) m/s wind, turned, plus 0.4 m/s per unit of the
    # (0.3, -0.1) relative current: the sum's speed lies between their
    # difference and their sum, whatever the turn.
    speed=np.hypot(result['u'],result['v'])[sea]
    wind,current=.02*math.hypot(4,-1),.4*math.hypot(.3,-.1)
    assert np.all(speed<=wind+current+.002) and np.all(speed>=abs(current-wind)-.002)
    assert 'cloud' in year.vectors(str(world),'wind')


def test_real_edited_world_sky_survives_archive_restore_reproduction_and_regeneration(original,tmp_path,monkeypatch):
    from world import world_collection as cards,world_reproduction as reproduction,terrain_snapshot
    from world.manifest import ensure_manifest, atomic_write_json, manifest_path, record_revision
    from world.override import resimulate_with_overrides
    source,cfg=original
    root=tmp_path/'library';target=root/'worlds'/'sky-world';target.parent.mkdir(parents=True)
    shutil.copytree(source,target)
    monkeypatch.setenv('CARTOVOX_DATA_DIR',str(root))
    ensure_manifest(str(target),world_id=target.name,seed=991,name='Sky treaty',project_status='completed')
    manifest=ensure_manifest(str(target));manifest['id']=target.name
    atomic_write_json(manifest_path(str(target)),manifest)
    record_revision(str(target),kind='generation',label='Edited sky fixture')
    setup=sky.clean({'constellation_names':['The Silver Treaty'],'moons':[{'name':'Treaty moon'}],'impacts':[{'name':'Old scar','lat':10,'lon':20,'radius_km':30}]})
    sky.save(str(target),{'revision':sky.revision(str(target)),'setup':setup})
    protected={name:(target/name).read_bytes() for name in (sky.FILE,'world_data.npz','lore_overrides.json')}
    card=cards.ensure(target);cards.archive(card['id']);cards.restore(card['id'])
    assert all((target/n).read_bytes()==b for n,b in protected.items())
    bundle=reproduction.pack(str(target));imported=root/'worlds'/'copied';imported.mkdir()
    restored=reproduction.restore(str(imported),bundle,terrain_filename='source.npz')
    assert (imported/sky.FILE).read_bytes()==protected[sky.FILE]
    terrain_snapshot.install(str(target),terrain_snapshot.capture(str(target)),hold=True)
    resimulate_with_overrides(target.name,991,'balanced',{},output_dir=str(target),register=False,reuse_checkpoint=False,log_callback=lambda *_:None)
    assert all((target/n).read_bytes()==b for n,b in protected.items())


def test_fixed_star_bloom_and_surface_belts_cannot_suggest_a_rotating_sun(world):
    from world.year_diagnostics import field
    data=year.load_year(str(world))
    data.orbit.update(illumination_mode='fixed',substellar_lat_deg=0.,substellar_lon_deg=0.)
    with pytest.raises(LookupError):field(data,'circulation',0.)
    bloom=field(data,'bloom',0.)
    night=np.cos(np.deg2rad(-180+(np.arange(data.shape[1])+.5)*360/data.shape[1]))<0
    assert np.nanmax(bloom[:,night])==0


def test_eccentric_sky_radius_uses_the_same_anomaly_as_its_calendar():
    cfg=dataclasses.replace(CONFIG,orbital_eccentricity=.5,longitude_of_periapsis_deg=160)
    from world.calendar import day_for_solar_longitude
    from world.orbit import AU_KM
    # 70 degrees after northern midwinter: solar longitude 340, as the climate has it.
    periapsis=day_for_solar_longitude(340,cfg.year_length_days,.5,70)
    apoapsis=day_for_solar_longitude(160,cfg.year_length_days,.5,70)
    assert sky.bodies(cfg,sky.clean({}),periapsis)[1]==pytest.approx(cfg.orbital_distance_au*AU_KM*.5)
    assert sky.bodies(cfg,sky.clean({}),apoapsis)[1]==pytest.approx(cfg.orbital_distance_au*AU_KM*1.5)


def test_central_eclipse_track_survives_a_narrow_raster_footprint(world):
    cfg=json.loads((world/'world_config.json').read_text())
    cfg.update(moon_inclination_deg=0,moon_orbital_period_days=28,moon_distance_km=384400)
    (world/'world_config.json').write_text(json.dumps(cfg))
    # Align the moon and star at the observer's noon (time=0.5 local days).
    solar_angle=math.degrees(sky.solar_longitude(.5,402))
    setup={'primary_phase_deg':(solar_angle-.5/28*360)%360}
    sky.save(str(world),{'revision':sky.revision(str(world)),'setup':setup})
    result=sky.view(str(world),hour=12,layer='eclipse')
    central=[p for p in result['eclipse_tracks'] if p['offset_local_days']==0]
    assert central and abs(central[0]['lon'])<1
    assert result['moons'][0]['local_solar_eclipse'] in ('total','annular')


def test_the_eclipse_overview_draws_every_path_of_the_year_at_once(world, monkeypatch):
    # Two of the year's central eclipses, wherever the moment shown is.
    paths=[{'kind':'solar_total','track':[{'lat':40,'lon':lon} for lon in range(-100,-59,4)]},
           {'kind':'solar_annular','track':[{'lat':-30,'lon':lon} for lon in range(20,61,4)]},
           {'kind':'lunar_total','track':[]}]
    monkeypatch.setattr(sky,'eclipse_calendar',lambda world_dir:{'events':paths})
    result=sky.view(str(world),layer='eclipse')
    image=np.asarray(Image.open(io.BytesIO(base64.b64decode(result['image'].split(',',1)[1]))).convert('RGB'))
    h,w=image.shape[:2]
    faint=np.all(image==(201,163,90),axis=-1)
    north=faint[int((90-40)/180*h)-1:int((90-40)/180*h)+2,int(80/360*w):int(120/360*w)]
    south=faint[int((90+30)/180*h)-1:int((90+30)/180*h)+2,int(200/360*w):int(240/360*w)]
    assert north.any() and south.any()
    # Another layer draws none of them.
    plain=sky.view(str(world),layer='daylight')
    other=np.asarray(Image.open(io.BytesIO(base64.b64decode(plain['image'].split(',',1)[1]))).convert('RGB'))
    assert not np.all(other==(201,163,90),axis=-1).any()


def test_intersecting_bodies_do_not_produce_nan_or_crash_the_explorer(world):
    cfg=json.loads((world/'world_config.json').read_text());cfg['moon_mass_lunar']=0
    (world/'world_config.json').write_text(json.dumps(cfg))
    sky.save(str(world),{'revision':sky.revision(str(world)), 'setup':{'moons':[{'name':'Inside the planet','distance_km':100}]}})
    result=sky.view(str(world),layer='eclipse')
    assert result['moons'][0]['geometry_available'] is False
    assert result['eclipse_tracks']==[]
    json.dumps(result,allow_nan=False)


def test_subpixel_impact_centres_remain_visible_and_impossible_stars_warn(world):
    setup={'star_radius_solar':1000,'impacts':[{'name':'Tiny scar','lat':10,'lon':20,'radius_km':1}]}
    sky.save(str(world),{'revision':sky.revision(str(world)), 'setup':setup})
    result=sky.view(str(world),layer='impacts')
    image=np.asarray(Image.open(io.BytesIO(base64.b64decode(result['image'].split(',')[1]))))
    np.testing.assert_array_equal(image[80,200],[255,228,172])
    assert any('Star intersects' in text for text in result['screen']['warnings'])
    json.dumps(result,allow_nan=False)


def test_day_and_night_lights_the_worlds_own_ground(world):
    """The lit side shows the Satellite look's land and sea, falling through
    twilight to the overview's night."""
    from world import sky_observatory as sky
    assert sky.daylight_share(-12.0) == 0 and sky.daylight_share(24.0) == 1
    with np.load(world / 'world_data.npz') as saved:
        land = saved['land']
    shape = (land.shape[0] // 2, land.shape[1] // 2)
    noon = sky._lit_ground(str(world), np.full(shape, 60.0), shape)
    night = sky._lit_ground(str(world), np.full(shape, -40.0), shape)
    assert np.allclose(night, sky.NIGHT_RGB)
    from world.grid_sampling import box_grid
    share = box_grid(land.astype(float), shape)
    if (share > .99).any() and (share < .01).any():
        # Land and sea are told apart by colour, not only by brightness.
        assert np.abs(noon[share > .99].mean(0) - noon[share < .01].mean(0)).max() > 20


def test_maximum_sky_setup_persists_through_reports_maps_and_charts(world):
    from pypdf import PdfReader
    from studio_routes.observatory import get_orrery, get_star_chart
    from world.body_maps import body_list

    planets = [{'name': f'Marker planet {i + 1}', 'distance_au': 1.8 + .25 * i}
               for i in range(16)]
    moons = [{'name': f'Marker moon {i + 1}', 'distance_km': 50000 + 22000 * i,
              'mass_lunar': .0001, 'radius_km': 20} for i in range(8)]
    setup = {'planets': planets, 'moons': moons,
             'host_moons': [{**row, 'distance_km': row['distance_km'] * 10} for row in moons],
             'belt_inner_au': 2.8, 'belt_outer_au': 3.1}
    sky.save(str(world), {'revision': sky.revision(world), 'setup': setup})
    saved = sky.load(world)
    assert [len(saved[key]) for key in ('planets', 'moons', 'host_moons')] == [16, 8, 8]
    reading = sky.view(str(world), layer='stars')
    assert reading['planets'][-1]['name'] == 'Marker planet 16'
    assert reading['moons'][-1]['name'] == 'Marker moon 8'
    assert {'planet-16', 'moon-8'} <= {row['id'] for row in body_list(world)['bodies']}

    moving = get_orrery('w', str(world), {}, {})
    assert moving.status == 200
    assert len(moving.body['apparent']['bodies']) == 16
    assert moving.body['belt']['outer_au'] == 3.1
    svg = get_orrery('w', str(world), {'format': ['svg'], 'size': ['a4']}, {})
    assert svg.status == 200
    assert b'Marker planet 16' in svg.body and b'Marker moon 8' in svg.body
    assert b'<image' not in svg.body
    (world / 'orrery.svg').write_bytes(svg.body)
    pdf = get_orrery('w', str(world), {'format': ['pdf'], 'size': ['poster-36']}, {})
    assert pdf.status == 200
    page, = PdfReader(io.BytesIO(pdf.body)).pages
    assert float(page.mediabox.width) == pytest.approx(36 * 72)
    assert float(page.mediabox.height) == pytest.approx(24 * 72)
    assert 'Marker planet 16' in page.extract_text() and 'Marker moon 8' in page.extract_text()
    assert get_orrery('w', str(world), {'format': ['png']}, {}).status == 400
    assert get_star_chart('w', str(world), {'kind': ['tonight']}, {}).status == 200


@pytest.mark.parametrize('hemisphere, longitude', [('north', 90), ('south', 270)])
def test_authored_solstice_eclipse_uses_the_saved_season_without_rewriting_tracks(
        world, hemisphere, longitude):
    from world.calendar import day_for_solar_longitude
    from world.orbit import precessed_periapsis_phase_deg

    before = sky.eclipse_calendar(world)
    sky.save(str(world), {'revision': sky.revision(world), 'setup': {'solstice_eclipse': hemisphere}})
    cfg, setup = sky.saved_sky(world)
    expected_day = math.floor(day_for_solar_longitude(
        longitude, cfg.year_length_days, cfg.orbital_eccentricity,
        precessed_periapsis_phase_deg(cfg)))
    assert setup['solstice_eclipse'] == hemisphere
    calendar = sky.eclipse_calendar(world)
    assert calendar['events'] == before['events']
    assert calendar['authored_eclipse'] == {'hemisphere': hemisphere, 'day': expected_day}
    assert sky.view(str(world))['authored_eclipse'] == calendar['authored_eclipse']
    assert sky._authored_eclipse(dataclasses.replace(cfg, illumination_mode='fixed'), setup) is None


def test_daylight_exposes_the_prime_meridian_clock_for_closer_maps(world):
    from world.config import CONFIG, rotation_sign
    from world.sky_observatory import view

    day = 3
    result = view(str(world), day=day, hour=0, lat=0, lon=90)
    assert result["day"] == day
    fraction = -rotation_sign(CONFIG) / 4
    assert result["prime_day"] == day + math.floor(fraction)
    assert result["prime_hour"] == pytest.approx((fraction % 1) * result["day_length_hours"])

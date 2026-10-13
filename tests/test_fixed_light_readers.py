"""Fixed stellar geometry stays consistent in celestial facts and scene readers."""
import json

import numpy as np
import pytest

from test_gazetteer import build_world
from world.celestial import describe
from world.manuscript.links import _sky_issues
from world.manuscript.scene_context import fixed_daylight, scene_context


@pytest.mark.parametrize('lon,regime', [(20, 'lit'), (200, 'dark'), (110, 'twilight'), (113, 'twilight')])
def test_fixed_light_uses_longitude_and_stationary_horizon(lon, regime):
    config = {'illumination_mode': 'fixed', 'substellar_lat_deg': 0, 'substellar_lon_deg': 20}
    light = fixed_daylight(config, 0, lon, 24)
    assert light['regime'] == regime
    assert light['sunrise'] is None and light['sunset'] is None
    assert light['hour_word'].startswith('permanent')
    assert fixed_daylight({'illumination_mode': 'rotating'}, 0, lon, 24) is None


@pytest.mark.parametrize('lon,word,conflict', [(0, 'Sunlight', False), (180, 'Sunlight', True),
                                           (0, 'sunset', True), (90, 'sunrise', True),
                                           (0, 'starlight', True)])
def test_fixed_sky_checks_do_not_invent_daily_transitions(lon, word, conflict):
    issues = _sky_issues({'id': 'one', 'day': 40, 'hour': 23}, 'Opening', word,
                        {'name': 'Port', 'lat': 0, 'lon': lon}, {}, 365, 23.4, 24, True,
                        {'illumination_mode': 'fixed'})
    assert bool(issues) == conflict
    assert all(issue['kind'] == 'daylight' for issue in issues)


def test_scene_reader_prefers_saved_forcing_and_never_assigns_daily_clock_light(tmp_path):
    world = build_world(tmp_path)
    original = scene_context(str(world), 'cities:C1', day=40, hour=7)
    lat, lon = original['entry']['lat'], original['entry']['lon']
    data_path = world / 'world_data.npz'
    with np.load(data_path, allow_pickle=False) as source:
        fields = {name: source[name] for name in source.files}
    fields.update(illumination_fixed=np.uint8(1), substellar_lat_deg=np.float32(lat),
                  substellar_lon_deg=np.float32(lon))
    np.savez_compressed(data_path, **fields)
    # Author settings now disagree; the generated field remains authoritative.
    config_path = world / 'world_config.json'
    config = json.loads(config_path.read_text())
    config.update(illumination_mode='rotating', substellar_lon_deg=lon + 180)
    config_path.write_text(json.dumps(config))
    before = data_path.read_bytes()
    first = scene_context(str(world), 'cities:C1', day=1, hour=1)
    last = scene_context(str(world), 'cities:C1', day=180, hour=23)
    assert first['daylight'] == last['daylight']
    assert scene_context(str(world), 'cities:C1')['daylight'] == first['daylight']
    assert first['daylight']['regime'] == 'lit'
    assert first['daylight']['sunrise'] is None and first['daylight']['sunset'] is None
    assert data_path.read_bytes() == before
    assert any('no daily sunrise or sunset' in line for line in first['prose'])
    assert not any('The sun rises at' in line for line in first['prose'])


def test_celestial_fixed_light_distinguishes_illumination_from_spin_and_tides():
    facts = describe({'illumination_mode': 'fixed', 'rotation_direction': 'retrograde',
                      'substellar_lat_deg': 12, 'substellar_lon_deg': 45})
    assert facts['illumination']['daily_sunrise_sunset'] is False
    assert facts['illumination']['substellar_lon_deg'] == 45
    assert 'sun rises in the west' not in facts['rotation']['effect']
    assert 'does not prove synchronous rotation' in facts['rotation']['effect']
    assert 'not a solved tidally locked orbit' in facts['satellite']['effect']


def test_fixed_moonless_celestial_has_no_twice_daily_solar_tide():
    facts = describe({'illumination_mode': 'fixed', 'moon_mass_lunar': 0, 'tides_enabled': True})
    tide = facts['satellite']
    assert tide['semidiurnal_period_hours'] is None
    assert tide['stellar_equilibrium_range_m'] == 0
    assert tide['combined_equilibrium_range_m'] == 0
    assert tide['static_stellar_equilibrium_scale_m'] > 0
    assert 'not a twice-daily solar tide' in tide['effect']


@pytest.mark.parametrize('place', ['cities:C1', 'cities:t1'])
def test_fixed_scene_calendar_phase_is_not_a_physical_local_season(tmp_path, place):
    world = build_world(tmp_path)
    old = scene_context(str(world), place, day=1)
    path = world / 'world_config.json'
    config = json.loads(path.read_text())
    config['illumination_mode'] = 'fixed'
    path.write_text(json.dumps(config))
    fixed = scene_context(str(world), place, day=1)
    assert fixed['date']['season'] == old['date']['season']
    assert fixed['date']['local_season'] is None
    assert not any(line.startswith('It is winter') or line.startswith('It is summer') for line in fixed['prose'])
    assert any('The calendar calls this phase' in line for line in fixed['prose'])


def test_fixed_climate_checks_keep_saved_numbers_without_farm_season_inference(tmp_path, monkeypatch):
    from world.manuscript.links import scene_checks
    from world.manuscript.scenes import scene_rows
    world = build_world(tmp_path)
    path = world / 'world_config.json'
    config = json.loads(path.read_text())
    config['illumination_mode'] = 'fixed'
    path.write_text(json.dumps(config))
    from world.manuscript import prose_claims
    def forbidden_season_inference(*args):
        raise AssertionError('Fixed illumination must not infer physical farm seasons')
    monkeypatch.setattr(prose_claims, 'season_issues', forbidden_season_inference)
    # The current saved phase has low rainfall, independently of its calendar name.
    from world import gazetteer as gz
    from world.calendar import date_for_day
    season = date_for_day(gz._World(str(world)).calendar, 199)['season']
    key = {'summer': 'midsummer', 'winter': 'midwinter'}.get(season, season)
    data_path = world / 'world_data.npz'
    with np.load(data_path, allow_pickle=False) as data:
        fields = {name: data[name] for name in data.files}
    fields[f'season_{key}_precip_raw'] = np.full_like(fields[f'season_{key}_precip_raw'], 0.001)
    np.savez_compressed(data_path, **fields)
    markdown = 'They were harvesting wheat. Snow lay on the roofs in a monsoon.\n'
    metadata = [{'id': 'open', 'location_id': 'cities:C1', 'day': 200, 'hour': None, 'year': None,
                 'title': '', 'pov': '', 'location': '', 'when': '', 'summary': ''}]
    issues = scene_checks(str(world), markdown, scene_rows(markdown, metadata), family='climate')
    assert not any(issue['kind'] == 'season' for issue in issues)
    climate = [issue for issue in issues if issue['kind'] == 'climate']
    assert climate and any('snow' in issue['message'].lower() for issue in climate)
    assert any('monsoon' in issue['message'].lower() for issue in climate)
    assert all('saved climate phase' in issue['message'] for issue in climate)
    assert all(' in summer' not in issue['message'] and ' in winter' not in issue['message'] for issue in climate)

"""Route, storm and campaign readings agree on their saved climate and settings."""
import json
import math

import pytest

from world import weather_route as wr, weather_year as wy, weather_sheet as ws
from world import weather_events as we
from world.config import PlanetConfig
from world.campaign import _normalise_weather
from test_weather_route import build_world, EASTBOUND
from test_weather_year_freshness import replace_fields, replace_config


@pytest.fixture
def world(tmp_path):
    build_world(str(tmp_path))
    return tmp_path


def read(world, **kwargs):
    return wr.route_weather(str(world), EASTBOUND, 8, sweep=4, **kwargs)


def test_missing_config_defaults_agree_across_sheet_year_storms_and_route(world):
    config = world / 'world_config.json'
    data = json.loads(config.read_text())
    data.pop('radius_km')
    data.pop('seed')
    config.write_text(json.dumps(data))
    year = wy.load_year(str(world))
    sheet = ws.load_weather_sheet(str(world))
    storms = we.weather_events(str(world), frequency=0)
    result = wr.route_weather(str(world), [[0, 0], [90, 0]], 8, frequency=0, sweep=4)
    assert year.radius_km == result['radius_km'] == PlanetConfig().radius_km
    assert result['route_km'] == round(math.pi * PlanetConfig().radius_km / 2)
    assert year.world_seed == sheet['seed'] == storms['seed'] == result['seed'] == PlanetConfig().seed
    assert storms['climate_revision'] == result['climate_revision'] == year.source_revision


def test_non_earth_distance_uses_same_config_as_climate(world):
    replace_config(world, radius_km=3200)
    result = wr.route_weather(str(world), [[0, 0], [90, 0]], 8, frequency=0, sweep=4)
    assert result['route_km'] == round(math.pi * 3200 / 2)
    assert result['radius_km'] == wy.load_year(str(world)).radius_km == 3200


def test_route_pins_storms_to_the_calendar_epoch(world, monkeypatch):
    original = wr.weather_events
    def mutate(*args, **kwargs):
        replace_config(world, year_length_days=600)
        return original(*args, **kwargs)
    with monkeypatch.context() as patch:
        patch.setattr(wr, 'weather_events', mutate)
        with pytest.raises(ValueError, match='Saved weather inputs changed'):
            read(world)
    assert read(world)['year_days'] == 600


@pytest.mark.parametrize('changed', ['archive', 'sheet', 'forcing'])
def test_changes_during_route_annotation_reject_the_whole_result(world, monkeypatch, changed):
    from world import desert_ground
    original = desert_ground.annotate_journey
    def mutate(*args, **kwargs):
        result = original(*args, **kwargs)
        if changed == 'archive':
            replace_fields(world, season_midwinter_wind_u=14)
        elif changed == 'sheet':
            ws.save_weather_sheet(str(world), {'seed': 123})
        else:
            (world / 'orbital_forcing.json').write_text('{"orbital_state": {"obliquity_deg": 40}}')
        return result
    with monkeypatch.context() as patch:
        patch.setattr(desert_ground, 'annotate_journey', mutate)
        with pytest.raises(ValueError, match='Saved weather inputs changed'):
            read(world)
    assert read(world)['available']


def test_route_options_and_revision_survive_campaign_normalisation(world):
    ws.save_weather_sheet(str(world), {'seed': 123, 'frequency': 1.5, 'intensity': 2, 'variability': 0.75})
    result = read(world, intensity=0.5)
    assert result['options'] == {'frequency': 1.5, 'intensity': 0.5, 'variability': 0.75}
    record = _normalise_weather({**result['chosen']['summary'], **{key: result[key] for key in (
        'seed', 'mode', 'climate_revision', 'reading_version', 'radius_km', 'steps', 'options')}})
    for key in ('climate_revision', 'reading_version', 'radius_km', 'steps', 'options'):
        assert record[key] == result[key]
    assert _normalise_weather(record) == record
    replace_config(world, seed=7654)
    assert _normalise_weather(record) == record  # A saved plan is not silently re-simulated.


def test_legacy_or_invalid_campaign_evidence_is_not_fabricated():
    optional = {'climate_revision', 'reading_version', 'radius_km', 'steps', 'options'}
    assert not optional.intersection(_normalise_weather({'seed': 42}))
    invalid = {'climate_revision': 'not a source', 'reading_version': True,
               'radius_km': float('nan'), 'steps': 1,
               'options': {'frequency': 1, 'intensity': float('inf'), 'variability': 0.5}}
    assert not optional.intersection(_normalise_weather(invalid))


def test_route_action_reports_mid_read_change_as_error(world, monkeypatch):
    from studio_routes.world_actions import post_weather_route
    original = wr.weather_events
    def mutate(*args, **kwargs):
        replace_config(world, radius_km=3200)
        return original(*args, **kwargs)
    monkeypatch.setattr(wr, 'weather_events', mutate)
    response = post_weather_route('test', str(world), {
        'route': {'coordinates': EASTBOUND}, 'travel_days': 8, 'sweep': 4}, {})
    assert response.status == 400
    assert 'Saved weather inputs changed' in response.body['error']

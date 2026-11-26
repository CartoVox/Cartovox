"""The tabletop's ambience: layers chosen from the place, the map and the
weather (web/tabletop-ambience.js), the message the desk sends the players
(world/tabletop.py ambience) and the sound graph each device builds."""
import json
from pathlib import Path

import pytest

from node_helpers import run_commonjs
from world import scene_projects as scenes, tabletop as table, tabletop_ambience

MODULE = Path(__file__).resolve().parents[1] / 'web' / 'tabletop-ambience.js'


def choose(reading, choice=None):
    return run_commonjs(MODULE, f'return api.chooseLayers({json.dumps(reading)}, {json.dumps(choice or {})});')


def place(**values):
    return {'biome': 'Temperate broadleaf forest', 'family': 'forest', 'canopy': .7, 'coastal': False,
            'river': False, 'lake': False, 'wetland': False, 'settlement': '', **values}


def test_a_stormy_wooded_coast_by_day_has_wind_rain_surf_and_few_birds():
    calm = choose({'scene': {}, 'place': place(coastal=True), 'weather': {'condition': 'clear', 'wind_ms': 3, 'rain': .1, 'temperature_c': 14}})
    storm = choose({'scene': {}, 'place': place(coastal=True), 'weather': {'condition': 'storm', 'wind_ms': 19, 'rain': .9, 'temperature_c': 14}})
    assert storm['rain'] == 'storm' and storm['layers']['rain'] > .7
    assert storm['layers']['wind'] > calm['layers']['wind'] * 2
    assert calm['layers']['surf'] > 0 and storm['layers']['surf'] > calm['layers']['surf']
    assert calm['layers']['birds'] > .4 and storm['layers']['birds'] < .1
    assert calm['layers']['night'] == 0 and calm['rain'] == 'none'


def test_night_brings_crickets_and_owls_instead_of_birds():
    reading = {'scene': {'night': True}, 'place': place(family='grass', canopy=.1), 'weather': None}
    night = choose(reading)
    assert night['night'] and night['layers']['night'] > 0 and night['layers']['birds'] == 0
    day = choose(reading, {'time': 'day'})
    assert day['layers']['birds'] > 0 and day['layers']['night'] == 0


def test_a_cave_drips_and_hears_no_rain_or_birds():
    result = choose({'scene': {'cave': True}, 'place': place(), 'weather': {'condition': 'rain', 'wind_ms': 10, 'rain': .9, 'temperature_c': 10}})
    assert result['layers']['cave'] > 0 and result['layers']['rain'] == 0 and result['rain'] == 'none'
    assert result['layers']['birds'] == 0 and result['layers']['wind'] < .15
    assert choose({'scene': {'below': True}, 'place': None, 'weather': None})['layers']['cave'] > 0


def test_a_tavern_in_town_crackles_and_murmurs_and_rain_drums_on_its_roof():
    inside = {'scene': {'doors': 2, 'fire': 1}, 'place': place(settlement='city'), 'weather': {'condition': 'rain', 'wind_ms': 6, 'rain': .5, 'temperature_c': 9}}
    result = choose(inside)
    assert result['indoor'] and result['layers']['fire'] >= .5 and result['layers']['city'] > 0
    outside = choose({**inside, 'scene': {'fire': 1}})
    assert 0 < result['layers']['rain'] < outside['layers']['rain']
    assert result['layers']['birds'] == 0


def test_a_scene_linked_to_no_place_sounds_from_its_map_alone():
    result = choose({'scene': {'fire': 2, 'water': True}, 'place': None, 'weather': None})
    assert result['layers']['fire'] > .5 and result['layers']['river'] > 0 and result['layers']['surf'] == 0
    assert result['rain'] == 'none' and result['layers']['wind'] > 0


def test_chosen_weather_overrides_the_day_and_snow_falls_quietly():
    reading = {'scene': {}, 'place': place(family='tundra'), 'weather': {'condition': 'clear', 'wind_ms': 2, 'rain': 0, 'temperature_c': 5}}
    assert choose(reading, {'weather': 'heavy'})['rain'] == 'heavy'
    snow = choose(reading, {'weather': 'snow'})
    assert snow['rain'] == 'none' and snow['layers']['rain'] == 0
    assert snow['layers']['wind'] > choose(reading)['layers']['wind']


def test_manual_settings_lay_over_the_chosen_levels():
    result = run_commonjs(MODULE, '''
      const chosen = api.chooseLayers({scene: {fire: 1}, place: null, weather: null});
      return {
        off: api.mix(chosen, {fire: 'off'}),
        loud: api.mix(chosen, {surf: 'high', rain: 'medium'}),
        shower: api.mix(chosen, {rain: 'low'}),
        auto: api.mix(chosen, {fire: 'auto', wind: 'nonsense'}),
        chosen,
      };
    ''')
    assert result['off']['layers']['fire'] == 0
    assert result['loud']['layers']['surf'] == .9 and result['loud']['rain'] == 'heavy'
    assert result['shower']['rain'] == 'light'
    assert result['auto']['layers'] == result['chosen']['layers']


def test_the_message_the_desk_sends_is_what_the_table_accepts():
    result = run_commonjs(MODULE, '''
      const chosen = api.chooseLayers({scene: {fire: 1}, place: null, weather: null});
      return {
        good: api.message({on: true, volume: .654321, ...api.mix(chosen, {})}),
        missing: api.message({on: true, volume: .5, rain: 'none', layers: {wind: .2}}),
        rain: api.message({on: true, volume: .5, rain: 'hail', layers: chosen.layers}),
        layers: api.LAYERS,
      };
    ''')
    good = result['good']
    assert set(good) == {'on', 'volume', 'layers', 'rain'} and good['volume'] == .654
    assert list(good['layers']) == result['layers'] == list(table.AMBIENCE_LAYERS)
    assert result['missing'] is None and result['rain'] is None
    assert table.ambience(good) == good
    for bad in ({**good, 'volume': 2}, {**good, 'rain': 'hail'}, {**good, 'extra': 1},
                {**good, 'layers': {**good['layers'], 'thunder': 1}}, {**good, 'on': 1}):
        with pytest.raises(ValueError):
            table.ambience(bad)


@pytest.fixture
def library(tmp_path, monkeypatch):
    monkeypatch.setattr(scenes, 'data_root', lambda: str(tmp_path))
    return tmp_path


def test_the_players_get_the_ambience_but_it_is_never_written(library):
    identifier = scenes.create('Camp')['id']
    folder = scenes.resolve(identifier)
    sent = {'on': True, 'volume': .5, 'rain': 'light',
            'layers': {name: (.4 if name in ('rain', 'fire') else 0) for name in table.AMBIENCE_LAYERS}}
    before = table.changes
    answer = table.save(identifier, {'action': 'ambience', 'document': 'composition', 'ambience': sent})
    assert answer['display']['ambience'] == sent and table.changes == before + 1
    assert table.read(identifier, player=True)['display']['ambience'] == sent
    assert table.read(identifier)['revision'] == 0
    assert not (folder / table.DISPLAY_FILENAME).exists()
    with pytest.raises(ValueError):
        table.save(identifier, {'action': 'ambience', 'document': 'composition', 'ambience': {**sent, 'volume': -1}})


def test_an_unlinked_scene_reads_its_map(library):
    identifier = scenes.create('Room')['id']
    reading = tabletop_ambience.read(identifier)
    assert reading['place'] is None and reading['weather'] is None
    assert reading['scene'] == {'cave': False, 'city': False, 'below': False, 'fire': 0, 'town': 0,
                                'doors': 0, 'water': False, 'night': False}
    lit = tabletop_ambience._map_reading({'objects': [], 'lighting': {'enabled': True, 'darkness': .8}})
    assert lit['night'] and not tabletop_ambience._map_reading({'objects': [], 'lighting': {'enabled': False, 'darkness': .9}})['night']


FAKE_AUDIO = '''
  function param(value = 0) {
    const calls = [];
    return {value, calls, setValueAtTime(v, t) {calls.push(['set', v, t]);}, setTargetAtTime(v, t, c) {calls.push(['target', v, t, c]);},
      linearRampToValueAtTime(v, t) {calls.push(['linear', v, t]);}, exponentialRampToValueAtTime(v, t) {
        if (!(v > 0)) throw Error('exponential ramp to ' + v); calls.push(['exp', v, t]);},
      cancelScheduledValues() {}};
  }
  const made = {};
  function node(kind, extra = {}) {
    made[kind] = (made[kind] || 0) + 1;
    const out = [];
    return {kind, out, connect(target) {if (!target) throw Error(kind + ' connected to nothing'); out.push(target); return target;},
      disconnect() {}, ...extra};
  }
  const context = {
    sampleRate: 8000, currentTime: 0, state: 'running', destination: node('destination'),
    createGain: () => node('gain', {gain: param(1)}),
    createBiquadFilter: () => node('filter', {type: 'lowpass', frequency: param(350), Q: param(1), gain: param(0)}),
    createDynamicsCompressor: () => node('compressor', {threshold: param(), knee: param(), ratio: param(), attack: param(), release: param()}),
    createDelay: () => node('delay', {delayTime: param()}),
    createOscillator: () => node('oscillator', {type: 'sine', frequency: param(440), start() {}, stop() {}}),
    createBufferSource: () => node('source', {buffer: null, loop: false, start() {}, stop() {}}),
    createBuffer: (channels, length) => {const data = new Float32Array(length); return {getChannelData: () => data};},
    resume() {this.state = 'running';}, suspend() {this.state = 'suspended';}, close() {this.closed = true;},
  };
  const timers = {intervals: 0, setInterval() {this.intervals += 1; return 1;}, clearInterval() {this.intervals -= 1;},
    setTimeout() {return 2;}, clearTimeout() {}};
'''


def test_the_sound_graph_builds_and_plays_on_a_stand_in_audio_context():
    result = run_commonjs(MODULE, FAKE_AUDIO + '''
      let seed = 7;
      const random = () => (seed = (seed * 16807) % 2147483647) / 2147483647;
      const engine = api.createEngine(context, {random, timers});
      const built = engine.graph();
      const before = {...made};
      const everything = Object.fromEntries(api.LAYERS.map(name => [name, .8]));
      engine.apply({on: true, volume: 1, rain: 'storm', layers: everything});
      for (let i = 0; i < 400; i += 1) {context.currentTime += .2; engine.tick();}
      const playing = engine.graph();
      engine.apply(null);
      const stopped = engine.graph();
      engine.close();
      return {built, playing, stopped, before, after: made, timers: timers.intervals, closed: Boolean(context.closed),
              state: engine.state(), wrong: engine.apply({on: 'yes'})};
    ''')
    assert result['built']['layers'] == list(table.AMBIENCE_LAYERS)
    assert result['built']['nodes'] > 60 and not result['built']['running']
    assert result['before']['compressor'] == 2  # a compressor and a limiter on the master
    assert result['playing']['running'] and not result['stopped']['running'] and result['timers'] == 0
    # Eighty seconds of every layer: birds, crickets, owls, drips, bells, waves and thunder.
    assert result['after']['oscillator'] - result['before']['oscillator'] > 100
    assert result['after']['source'] - result['before']['source'] > 50
    assert result['closed'] and result['state']['on'] is False and result['wrong'] is False


def test_a_village_murmurs_softer_than_a_capital_and_keeps_its_birds():
    village = choose({'scene': {}, 'place': place(settlement='village'), 'weather': None})
    capital = choose({'scene': {}, 'place': place(settlement='capital'), 'weather': None})
    assert 0 < village['layers']['city'] < capital['layers']['city']
    assert village['layers']['birds'] > capital['layers']['birds']

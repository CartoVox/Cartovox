"""Behavior contracts for the journey-weather half of the Travel domain."""

from functools import partial
from node_helpers import run_commonjs
import json
import shutil
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
NODE = shutil.which("node")


_run = partial(run_commonjs, WEB / "travel.js", binding='travel')


FAKE_DOM = """
  const listeners = [];
  const nodes = new Map();
  const control = id => ({
    id, value: '', innerHTML: '', textContent: '', disabled: true, max: '364',
    classList: { hidden: true, contains(n) { return n === 'hidden' ? this.hidden : false; },
      add(n) { if (n === 'hidden') this.hidden = true; }, remove(n) { if (n === 'hidden') this.hidden = false; },
      toggle() {} },
    inserted: [],
    insertAdjacentHTML(where, html) { this.inserted.push(html); },
    addEventListener(type, handler) { listeners.push({ id, type, handler }); },
    removeEventListener(type, handler) {
      const at = listeners.findIndex(row => row.id === id && row.type === type && row.handler === handler);
      if (at >= 0) listeners.splice(at, 1);
    },
  });
  ['travel-weather', 'travel-departure-day', 'travel-departure-date', 'travel-weather-seed',
   'btn-travel-weather-randomize', 'travel-weather-summary', 'travel-weather-sweep',
   'travel-weather-tides', 'travel-weather-timeline', 'travel-weather-note',
   'travel-route-overlay', 'travel-results'].forEach(id => nodes.set(id, control(id)));
  nodes.get('travel-departure-day').value = '0';
  const removed = [];
  const doc = { getElementById: id => nodes.get(id) || null,
    querySelector: selector => (selector.includes('travel-weather-marks') ? { remove() { removed.push(selector); } } : null),
    querySelectorAll: () => [] };
  const requests = [];
  const payload = {
    available: true, seed: 777, mode: 'ship', year_days: 402,
    chosen: {
      summary: { departure_day: 100, departure_date: 'Day 101', arrival_day: 131, arrival_date: 'Day 132',
        adjusted_days: 31.1, wind_effect_pct: -11.9, headwind_share: 0.9, ice_days: 0, wet_share: 0.4,
        storm_index_mean: 0.8, cyclones: 1, fronts: 0, worst_category: 'category 3', risk: 0.6, verdict: 'dangerous' },
      timeline: [
        { day: 0, date: 'Day 101', at_sea: true, wind_ms: 9, wind_toward: 'W', alignment: -0.7, temperature_c: 30, rain: 0.2, ice: false, storms: [] },
        { day: 1, date: 'Day 102', at_sea: true, wind_ms: 12, wind_toward: 'W', alignment: 0.5, temperature_c: 29, rain: 0.6, ice: false,
          storms: [{ id: 'cyclone-1', name: 'Aster', kind: 'cyclone', category: 'category 3', distance_km: 210 }] },
        { day: 2, date: 'Day 103', at_sea: true, wind_ms: 6, wind_toward: 'N', alignment: 0.1, temperature_c: -3, rain: 0.1, ice: true, storms: [] },
      ],
      encounters: [{ id: 'cyclone-1', name: 'Aster', kind: 'cyclone', category: 'category 3', distance_km: 210, day: 1, lat: 20, lon: -70 }],
    },
    sweep: [0, 1, 2, 3].map(i => ({ index: i, departure_day: i * 100.5, departure_date: `Day ${i * 100 + 1}`,
      risk: [0.6, 0.1, 0.3, 0.5][i], verdict: ['dangerous', 'fair', 'unsettled', 'dangerous'][i], adjusted_days: 30, cyclones: i, fronts: 0 })),
    best_departures: [{ departure_day: 100.5, departure_date: 'Day 101', verdict: 'fair', risk: 0.1 }],
    worst_departure: { departure_day: 0, risk: 0.6 },
    tides: [{ name: 'Northhaven', state: 'spring tide', expected_range_m: 6, typical_range_m: 6, days_to_next_spring_tide: 0 },
            { name: 'Southreach', state: 'neap tide', expected_range_m: 1.4, typical_range_m: 2, days_to_next_spring_tide: 7.1 }],
    note: 'weather seed 777, never a forecast',
  };
  const fetchImpl = async (url, options) => { requests.push({ url, body: JSON.parse(options.body) }); return { ok: true, json: async () => payload }; };
  const state = { activeWorldId: 'w1', travelResult: { mode: 'ship', travel_days: 27.4,
    route: { coordinates: [[-76.9, 20.6], [-31.1, 7.9]] }, start: { name: 'Zhargundbar' }, end: { name: 'Sirilabrith' } } };
  const fire = (id, type, event = {}) => listeners.filter(row => row.id === id && row.type === type).forEach(row => row.handler(event));
  const timers = [];
  const win = { setTimeout: (fn, ms) => { timers.push({ fn, ms }); return timers.length; }, clearTimeout: () => {} };
  const controller = travel.create({ document: doc, state, fetch: fetchImpl, window: win, displayUnit: v => String(v) });
"""


@pytest.mark.skipif(not NODE, reason="node is required")
def test_failed_ground_estimate_keeps_weather_visible_with_an_explicit_reason():
    result = _run(FAKE_DOM + """
      payload.chosen.summary.ground_status = {status:'unavailable',reason:'nonconverged',
        note:'The daily heat cycle did not settle <script>unsafe</script>.'};
      controller.init();
      return controller.loadWeather().then(() => ({html:nodes.get('travel-weather-summary').innerHTML,
        timeline:nodes.get('travel-weather-timeline').innerHTML}));
    """)
    assert 'Estimate unavailable' in result['html']
    assert 'daily heat cycle did not settle' in result['html']
    assert '<script>' not in result['html']
    assert 'Verdict' in result['html'] and 'Aster' in result['timeline']


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
@pytest.mark.parametrize("flat", ["null", "{ edge: 'sea' }"])
def test_loading_weather_posts_the_solved_route_and_renders_every_part(flat):
    # A flat world's journey is asked about like a globe's.
    result = _run(FAKE_DOM + f"state.activeWorldData = {{ flat_world: {flat} }};" + """
      controller.init();
      return controller.loadWeather().then(() => ({
        body: requests[0].body, url: requests[0].url,
        shown: !nodes.get('travel-weather').classList.hidden,
        enabled: [nodes.get('travel-departure-day').disabled, nodes.get('travel-weather-seed').disabled],
        seed: nodes.get('travel-weather-seed').value,
        max: nodes.get('travel-departure-day').max,
        date: nodes.get('travel-departure-date').textContent,
        summary: nodes.get('travel-weather-summary').innerHTML,
        sweep: nodes.get('travel-weather-sweep').innerHTML,
        tides: nodes.get('travel-weather-tides').innerHTML,
        timeline: nodes.get('travel-weather-timeline').innerHTML,
        marks: nodes.get('travel-route-overlay').inserted,
        note: nodes.get('travel-weather-note').textContent,
      }));
    """)
    assert result["url"].endswith("/api/worlds/w1/weather-year/route")
    assert result["body"]["route"]["coordinates"] == [[-76.9, 20.6], [-31.1, 7.9]]
    assert result["body"]["travel_days"] == 27.4 and result["body"]["mode"] == "ship"
    assert result["body"]["departure_day"] == 0 and result["body"]["seed"] == ""
    assert result["body"]["start_name"] == "Zhargundbar"
    assert result["shown"] is True and result["enabled"] == [False, False]
    assert result["seed"] == "777" and result["max"] == "401"
    assert "Leaves Day 101" in result["date"] and "arrives Day 132" in result["date"]
    assert "is-dangerous" in result["summary"] and "31.1 days" in result["summary"]
    assert "category 3" in result["summary"] and "-11.9%" in result["summary"]
    assert result["sweep"].count("<rect") == 4 and "is-chosen" in result["sweep"]
    assert 'data-travel-departure="100.5"' in result["sweep"] and "is-fair" in result["sweep"]
    assert "Northhaven" in result["tides"] and "neap tide" in result["tides"]
    assert result["timeline"].count("<li") == 3
    assert "Aster" in result["timeline"] and "sea ice" in result["timeline"] and "headwind" in result["timeline"]
    assert len(result["marks"]) == 1 and "travel-weather-mark" in result["marks"][0]
    # The seed is in its own field; the note speaks only for a failure.
    assert result["note"] == ""


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_slider_is_debounced_and_a_chosen_departure_reloads_at_once():
    result = _run(FAKE_DOM + """
      controller.init();
      return controller.loadWeather().then(async () => {
        nodes.get('travel-departure-day').value = '150';
        fire('travel-departure-day', 'input');
        fire('travel-departure-day', 'input');
        const pending = timers.length;
        const interim = nodes.get('travel-departure-date').textContent;
        timers[timers.length - 1].fn();
        await Promise.resolve(); await Promise.resolve(); await Promise.resolve();
        const scrubbed = requests[requests.length - 1].body.departure_day;
        controller.chooseDeparture('301.5');
        await Promise.resolve(); await Promise.resolve(); await Promise.resolve();
        const chosen = requests[requests.length - 1].body.departure_day;
        const seedBefore = nodes.get('travel-weather-seed').value;
        controller.randomizeWeather();
        await Promise.resolve(); await Promise.resolve(); await Promise.resolve();
        const randomized = requests[requests.length - 1].body.seed;
        return { pending, interim, scrubbed, chosen, slider: nodes.get('travel-departure-day').value,
          randomized, changed: randomized !== seedBefore, calls: requests.length };
      });
    """)
    assert result["pending"] == 2, "each input schedules, the last one wins"
    assert "Day 151" in result["interim"] and "reading" in result["interim"]
    assert result["scrubbed"] == 150
    assert result["chosen"] == 302 and result["slider"] == "302"
    assert result["changed"] is True and result["randomized"].isdigit()
    assert result["calls"] == 4


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_reset_hides_the_weather_and_dispose_releases_its_listeners():
    result = _run(FAKE_DOM + """
      controller.init();
      const bound = listeners.filter(row => row.id.includes('weather') || row.id.includes('departure')).length;
      return controller.loadWeather().then(() => {
        controller.reset();
        const afterReset = {
          hidden: nodes.get('travel-weather').classList.hidden,
          disabled: nodes.get('travel-departure-day').disabled,
          seed: nodes.get('travel-weather-seed').value,
          summary: nodes.get('travel-weather-summary').innerHTML,
          marksRemoved: removed.length > 0,
          weather: state.travelWeather,
        };
        controller.dispose();
        return { bound, afterReset, remaining: listeners.length };
      });
    """)
    assert result["bound"] == 4
    assert result["afterReset"] == {"hidden": True, "disabled": True, "seed": "",
                                    "summary": "", "marksRemoved": True, "weather": None}
    assert result["remaining"] == 0


def test_the_travel_tab_carries_the_weather_section_disabled_until_a_route_exists():
    index = (WEB / "index.html").read_text(encoding="utf-8")
    assert 'id="travel-weather"' in index
    for control in ("travel-departure-day", "travel-weather-seed", "btn-travel-weather-randomize"):
        assert f'id="{control}" disabled' in index
    assert 'data-no-hints' in index[index.index('id="travel-weather"') - 80:index.index('id="travel-weather"') + 80]


@pytest.mark.skipif(not NODE, reason="node required")
def test_pending_and_failed_weather_cannot_be_saved_as_the_previous_departure():
    fixture = FAKE_DOM.replace("const fetchImpl = async (url, options) => {", "let fail = false; const fetchImpl = async (url, options) => { if (fail) throw Error('offline');")
    result = _run(fixture + """
      controller.init();
      return (async () => {
        await controller.loadWeather();
        const matched = state.travelWeatherRoute === state.travelResult;
        nodes.get('travel-departure-day').value = '200';
        fire('travel-departure-day', 'input');
        const pending = state.travelWeather;
        fail = true;
        await controller.loadWeather();
        return { matched, pending, failed: state.travelWeather, route: state.travelWeatherRoute,
          summary: nodes.get('travel-weather-summary').innerHTML };
      })();
    """)
    assert result == dict(matched=True, pending=None, failed=None, route=None, summary="")


@pytest.mark.skipif(not NODE, reason="node required")
def test_late_weather_does_not_attach_to_a_replaced_route():
    fixture = FAKE_DOM.replace("const fetchImpl = async (url, options) => {", "let release; const fetchImpl = async (url, options) => { await new Promise(resolve => release = resolve);")
    result = _run(fixture + """
      controller.init();
      return (async () => {
        const request = controller.loadWeather();
        state.travelResult = { ...state.travelResult, travel_days: 80 };
        release(); await request;
        return { weather: state.travelWeather, route: state.travelWeatherRoute };
      })();
    """)
    assert result == dict(weather=None, route=None)


@pytest.mark.skipif(not NODE, reason="node is required")
def test_a_journey_too_long_for_the_weather_keeps_no_arrival_of_the_last_one():
    result = _run(FAKE_DOM + """
      controller.init();
      return controller.loadWeather().then(() => {
        const before = nodes.get('travel-departure-date').textContent;
        Object.assign(payload, { available: false, note: 'too long' });
        return controller.loadWeather().then(() => ({ before,
          after: nodes.get('travel-departure-date').textContent, note: nodes.get('travel-weather-note').textContent }));
      });
    """)
    assert "arrives" in result["before"]
    assert (result["after"], result["note"]) == ("", "too long")

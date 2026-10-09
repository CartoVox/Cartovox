"""Behavior contracts for the journey-weather half of the Campaign domain."""

import json
import shutil
import subprocess
import textwrap
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
NODE = shutil.which("node")


def _run(script):
    module = (WEB / "campaign.js").as_posix()
    source = textwrap.dedent(f"""
        const campaign = require({json.dumps(module)});
        const result = (() => {{ {script} }})();
        Promise.resolve(result).then(value =>
          process.stdout.write(JSON.stringify(value)));
    """)
    result = subprocess.run(
        [NODE, "-e", source], capture_output=True, text=True, timeout=60,
    )
    if result.returncode != 0:
        raise AssertionError(result.stderr.strip() or "node failed")
    return json.loads(result.stdout)


ROUTE_WEATHER = """
  const routeWeather = {
    available: true, seed: 4242, mode: 'ship', sheet_saved: true, note: 'never a forecast',
    chosen: {
      summary: { departure_day: 100, departure_date: 'Day 101', arrival_date: 'Day 132', adjusted_days: 31.1,
        wind_effect_pct: -11.9, risk: 0.6, verdict: 'dangerous', cyclones: 1, fronts: 0, ice_days: 0 },
      timeline: [
        { day: 0, date: 'Day 101', at_sea: true, wind_ms: 9, wind_toward: 'W', alignment: -0.7, temperature_c: 30, rain: 0.2, ice: false, storms: [] },
        { day: 1, date: 'Day 102', at_sea: true, wind_ms: 12, wind_toward: 'W', alignment: 0.5, temperature_c: 29, rain: 0.6, ice: false,
          storms: [{ name: 'Aster', kind: 'cyclone', category: 'category 3', distance_km: 210 }] },
        { day: 2, date: 'Day 103', at_sea: false, wind_ms: 6, wind_toward: 'N', alignment: 0.1, temperature_c: -3, rain: 0.1, ice: false, storms: [] },
      ],
      encounters: [{ id: 'cyclone-1', name: 'Aster', kind: 'cyclone', category: 'category 3', distance_km: 210, day: 1, lat: 20, lon: -70 }],
    },
    tides: [{ name: 'Northhaven', state: 'spring tide', typical_range_m: 6, expected_range_m: 6, days_to_next_spring_tide: 0 }],
  };
"""


@pytest.mark.skipif(not NODE, reason="node is required")
def test_unavailable_ground_reason_survives_the_adapter_and_markdown():
    result = _run(ROUTE_WEATHER + """
      routeWeather.chosen.summary.ground_status={status:'unavailable',reason:'nonconverged',
        note:'Ground temperature is unavailable because the daily heat cycle did not settle within the solver limit.'};
      const record=campaign.trackWeatherFromRoute(routeWeather);
      routeWeather.chosen.summary.ground_status.note='Changed';
      return {record,markdown:campaign.weatherTimelineMarkdown({title:'Journey',weather:record},'World')};
    """)
    assert 'did not settle' in result['record']['ground_status']['note']
    assert 'did not settle' in result['markdown']
    assert 'Hottest ground:' not in result['markdown']


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_route_weather_is_compacted_into_a_track_record():
    result = _run(ROUTE_WEATHER + """
      return { record: campaign.trackWeatherFromRoute(routeWeather), none: campaign.trackWeatherFromRoute(null),
        unavailable: campaign.trackWeatherFromRoute({ available: false }) };
    """)
    record = result["record"]
    assert result["none"] is None and result["unavailable"] is None
    assert record["seed"] == 4242 and record["verdict"] == "dangerous" and record["sheet_saved"] is True
    assert record["departure_date"] == "Day 101" and record["adjusted_days"] == 31.1
    assert [row["flags"] for row in record["timeline"]] == [["headwind"], ["Aster · category 3 · 210 km", "rain"], []]
    assert "storms" not in record["timeline"][0] and "alignment" not in record["timeline"][0]
    assert record["encounters"] == [{"name": "Aster", "kind": "cyclone", "category": "category 3", "day": 1, "distance_km": 210}]
    assert record["tides"][0]["name"] == "Northhaven"


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_markdown_timeline_reads_as_a_handout():
    result = _run(ROUTE_WEATHER + """
      const track = { title: 'The Salt Road', weather: campaign.trackWeatherFromRoute(routeWeather) };
      return { text: campaign.weatherTimelineMarkdown(track, 'Anoren'), empty: campaign.weatherTimelineMarkdown({ title: 'x' }) };
    """)
    text = result["text"]
    assert result["empty"] == ""
    assert text.startswith("# The Salt Road — weather timeline")
    assert "World: Anoren" in text and "Leaves Day 101 · arrives Day 132" in text
    assert "Verdict: dangerous (risk 60 of 100) · 31.1 days · wind -11.9% along the course" in text
    assert "Weather seed 4242 (saved sheet)" in text
    assert "## Tides at the ports" in text and "- Northhaven: spring tide, 6 m range" in text
    assert "## Storms within reach" in text and "- Day 1: Aster (category 3), 210 km off" in text
    assert "| 1 | Day 102 | at sea | 12 m/s toward W | 29 °C | Aster · category 3 · 210 km; rain |" in text
    assert "| 2 | Day 103 | ashore |" in text
    assert text.rstrip().endswith("_never a forecast_")


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_saving_a_journey_carries_its_weather_and_the_list_offers_the_download():
    result = _run(ROUTE_WEATHER + """
      const commands = [];
      const clicks = [];
      const links = [];
      const nodes = new Map();
      const node = id => { if (!nodes.has(id)) nodes.set(id, { id, innerHTML: '', textContent: '', value: '', disabled: false,
        classList: { toggle() {}, add() {}, remove() {}, contains() { return false; } }, dataset: {},
        removeAttribute() {}, setAttribute() {}, querySelectorAll() { return []; },
        addEventListener() {}, removeEventListener() {} }); return nodes.get(id); };
      const doc = { getElementById: node, querySelectorAll: () => [],
        createElement: () => { const link = { click() { clicks.push(this.download); } }; links.push(link); return link; } };
      const state = { activeWorldId: 'w1', activeWorldData: { name: 'Anoren' },
        travelResult: { route: { coordinates: [[0, 0], [1, 0]] }, start: { name: 'A' }, end: { name: 'B' },
          mode_label: 'Sailing ship', season_label: 'Typical year', profile_label: 'Balanced', distance_km: 1200, travel_days: 7 },
        travelWeather: routeWeather,
        campaignData: { campaigns: [{ id: 'c1', name: 'Table', tracks: [], regions: [], revealed_feature_ids: [], visible_map_views: [] }], active_id: 'c1', worldId: 'w1' } };
      state.travelWeatherRoute = state.travelResult;
      const blobs = [];
      const domain = campaign.create({ document: doc, state,
        fetch: async (url, options) => { const body = JSON.parse(options.body); commands.push(body);
          if (body.action === 'save_track') state.campaignData.campaigns[0].tracks.push(body.track);
          return { ok: true, json: async () => state.campaignData }; },
        requestTextInput: async () => 'The Salt Road', switchTab: () => {}, escapeHtml: v => String(v ?? ''),
        annotations: { lengthKm: () => 1200, pathMarkup: () => '', handleMarkup: () => '', COLOUR_VARIABLES: {} },
        Blob: class { constructor(parts, options) { blobs.push({ text: parts.join(''), type: options.type }); } },
        URL: { createObjectURL: () => 'blob:1', revokeObjectURL: () => {} } });
      return domain.saveTravelRoute().then(() => {
        const track = state.campaignData.campaigns[0].tracks[0];
        const markup = domain.trackWeatherMarkup(track);
        const downloaded = domain.downloadTrackWeather(track);
        return { command: commands.find(c => c.action === 'save_track'), markup, downloaded, clicks, blob: blobs[0] };
      });
    """)
    track = result["command"]["track"]
    assert track["weather"]["verdict"] == "dangerous" and len(track["weather"]["timeline"]) == 3
    assert "Leaves Day 101; dangerous weather, about 31.1 days." in track["notes"]
    assert "campaign-track-verdict is-dangerous" in result["markup"]
    assert "leaves Day 101 · 31.1 days · 1 cyclone, 0 fronts within reach" in result["markup"]
    assert result["markup"].count("<li>") == 4, "three days and one port"
    assert 'data-campaign-download-weather="' in result["markup"]
    assert result["downloaded"] is True and result["clicks"] == ["the-salt-road-weather.md"]
    assert result["blob"]["type"] == "text/markdown" and "World: Anoren" in result["blob"]["text"]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_campaign_preserves_scenario_context_and_exports_actual_storm_settings():
    result = _run(ROUTE_WEATHER + """
      routeWeather.climate_revision = 'a'.repeat(64);
      routeWeather.reading_version = 2;
      routeWeather.radius_km = 3200;
      routeWeather.steps = 24;
      routeWeather.options = { frequency: 1.5, intensity: 0.5, variability: 0.75 };
      const record = campaign.trackWeatherFromRoute(routeWeather);
      routeWeather.options.intensity = 3;
      return { record, text: campaign.weatherTimelineMarkdown({ title: 'Sailing', weather: record }) };
    """)
    record = result['record']
    assert record['climate_revision'] == 'a' * 64
    assert record['reading_version'] == 2 and record['radius_km'] == 3200
    assert record['steps'] == 24
    assert record['options'] == {'frequency': 1.5, 'intensity': 0.5, 'variability': 0.75}
    assert 'frequency 1.5, intensity 0.5, variability 0.75' in result['text']
    assert 'not recalculated when the world changes' in result['text']


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_recorded_ground_and_route_are_independent_of_later_map_edits():
    result = _run(ROUTE_WEATHER + """
      routeWeather.original_route = [[180, -20], [181.123456789, -21]];
      Object.assign(routeWeather.chosen.summary, { ground_reading_version: 2, ground_days: 1,
        scorching_ground_days: 0, hottest_ground_c: 0, hottest_ground: 'Basalt',
        ground_forcing: { reading_version: 2, sources: { stellar_flux: 'saved climate archive' },
          annual_flux_wm2: 900, obliquity_deg: 60 } });
      Object.assign(routeWeather.chosen.timeline[2], { ground_midday_c: 0, ground_predawn_c: -12,
        ground: 'Basalt', ground_stellar_flux_wm2: 612.372435695, ground_declination_deg: -23.123456789,
        lat: -20, lon: -180 });
      const record = campaign.trackWeatherFromRoute(routeWeather);
      const track = { title: 'Ashore', coordinates: [[-180, -20], [-178.876543, -21]], weather: record };
      const same = campaign.weatherRouteStatus(track);
      const original = JSON.stringify(record);
      track.coordinates[1][1] = -22;
      const changed = campaign.weatherRouteStatus(track);
      const domain = campaign.create();
      const markup = domain.trackWeatherMarkup(track);
      const text = campaign.weatherTimelineMarkdown(track);
      track.coordinates[1][1] = -21;
      const restored = campaign.weatherRouteStatus(track);
      routeWeather.original_route[0][0] = 30;
      routeWeather.chosen.summary.ground_forcing.sources.stellar_flux = 'changed';
      return { record, same, changed, restored, text, markup, detached: original === JSON.stringify(record),
        unknown: campaign.weatherRouteStatus({coordinates: [[0,0],[1,0]], weather:{}}) };
    """)
    assert result['same'] == result['restored'] == 'same'
    assert result['changed'] == 'changed' and result['unknown'] == 'unknown'
    assert result['detached']
    assert result['record']['timeline'][2]['ground_midday_c'] == 0
    assert result['record']['timeline'][2]['ground_predawn_c'] == -12
    assert 'ground_midday_c' not in result['record']['timeline'][0]
    for output in ('text', 'markup'):
        assert 'Journey path changed' in result[output]
        assert 'midday ground 0 °C' in result[output]
        assert 'predawn ground -12 °C' in result[output]
    assert 'Original planned route' in result['text']
    assert 'sunlight 612.372435695 W/m2' in result['text']
    assert 'declination -23.123456789°' in result['text']
    assert 'saved climate archive' in result['text']
    assert 'Hottest ground: 0 °C' in result['text']


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_campaign_copies_pressure_context_and_exports_local_pressure():
    result = _run(ROUTE_WEATHER + """
      routeWeather.chosen.summary.ground_forcing = {reading_version:3,
        atmosphere:{model:'dry-air grey column',surface_pressure_bar:.05,gravity_ms2:20}};
      routeWeather.chosen.timeline[2].ground_pressure_bar = .04;
      routeWeather.chosen.timeline[2].ground_energy_residual_wm2 = -.07;
      routeWeather.chosen.timeline[2].ground_spinup_days = 9;
      const record = campaign.trackWeatherFromRoute(routeWeather);
      routeWeather.chosen.summary.ground_forcing.atmosphere.surface_pressure_bar = 20;
      return {record,text:campaign.weatherTimelineMarkdown({weather:record})};
    """)
    assert result['record']['ground_forcing']['atmosphere']['surface_pressure_bar'] == .05
    assert result['record']['timeline'][2]['ground_energy_residual_wm2'] == -.07
    assert result['record']['timeline'][2]['ground_spinup_days'] == 9
    assert 'local pressure 0.04 bar' in result['text']

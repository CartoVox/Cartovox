"""Behaviour contracts for the Cataclysm Lab frontend module (web/cataclysm-lab.js)."""

import json
from pathlib import Path
import shutil
import subprocess
import textwrap

import pytest


ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
NODE = shutil.which("node")

pytestmark = pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")


def _run(script):
    lab = (WEB / "cataclysm-lab.js").as_posix()
    exports = (WEB / "animation-exports.js").as_posix()
    source = textwrap.dedent(f"""
        globalThis.AtlasAnimationExports = require({json.dumps(exports)});
        const cataclysm = require({json.dumps(lab)});
        const result = (async () => {{ {script} }})();
        Promise.resolve(result).then(value =>
          process.stdout.write(JSON.stringify(value)));
    """)
    result = subprocess.run([NODE, "-e", source], capture_output=True, text=True, timeout=60)
    if result.returncode:
        raise AssertionError(result.stderr.strip() or "node failed")
    return json.loads(result.stdout)


#: A document of plain objects: each element keeps its listeners and
#: attributes, and createElement makes more of the same.
HARNESS = """
  const calls = [], added = [];
  function element(id) {
    const node = {id, value:'', innerHTML:'', textContent:'', hidden:false, checked:false,
      dataset:{}, style:{}, attributes:{}, complete:true,
      classList:{set:new Set(), contains(name){ return this.set.has(name); },
        add(name){ this.set.add(name); }, remove(name){ this.set.delete(name); },
        toggle(name, on){ if (on === undefined ? !this.set.has(name) : on) this.set.add(name); else this.set.delete(name); }},
      setAttribute(name, value){ this.attributes[name] = String(value); },
      getAttribute(name){ return this.attributes[name] ?? null; },
      appendChild(child){ return child; },
      closest(){ return element('holder'); },
      querySelector(){ return null; },
      addEventListener(type, handler){ this.handlers ??= {}; this.handlers[type] = handler; },
      removeEventListener(){}};
    return node;
  }
  const ids = ['cataclysm-lab-panel', 'btn-cataclysm-lab', 'btn-close-cataclysm-lab', 'cataclysm-kinds',
    'cataclysm-controls', 'cataclysm-place', 'btn-cataclysm-pick', 'cataclysm-lat', 'cataclysm-lon',
    'btn-cataclysm-run', 'cataclysm-result', 'cataclysm-layer', 'btn-cataclysm-play', 'cataclysm-frame',
    'cataclysm-time', 'cataclysm-facts', 'cataclysm-winter', 'cataclysm-places', 'cataclysm-title',
    'cataclysm-year', 'cataclysm-terrain-row', 'cataclysm-keep-terrain', 'btn-cataclysm-keep',
    'cataclysm-status', 'map-viewport', 'map-container', 'active-map-img', 'editor-toolbar'];
  const nodes = Object.fromEntries(ids.map(id => [id, element(id)]));
  nodes['cataclysm-lab-panel'].classList.add('hidden');
  nodes['editor-toolbar'].open = true;
  const doc = {getElementById: id => nodes[id] || null, createElement: tag => {
      const made = element(`made-${tag}`); nodes[`made-${tag}`] = made; return made; },
    addEventListener(){}, removeEventListener(){}, activeElement: null};
  const reading = {event: {kind: 'impact', lat: 10, lon: 20, diameter_m: 1000, velocity_kms: 20,
      angle_deg: 45, impactor: 'rock'}, kind: 'impact', unit: 'minutes', frames: 24,
    times: Array.from({length: 24}, (_, i) => i), layers: ['event'],
    facts: {energy_mt: 75086, crater_km: 15.7, ejecta_reach_km: 533, magnitude: 7.9, at_sea: false},
    tsunami: null, winter: null,
    places: [{name: 'Highfold', lat: 10, lon: 20, ash_m: 0.02}],
    terrain: {mode: 'stroke', tool: 'crater', crater_kind: 'impact', radius_km: 12.6, keep_lake: true, lat: 10, lon: 20}};
  const fetch = async (url, options = {}) => {
    calls.push([url, options.method || 'GET', options.body ? JSON.parse(options.body) : null]);
    const body = url.includes('/chronicle') ? {era_id: 'era_1', era_title: 'Cataclysms', year: 412}
      : reading;
    return {ok: true, json: async () => body};
  };
  const win = {mapEditor: {addTerrainOperation: (lat, lon, rest) => added.push({lat, lon, ...rest})},
    setInterval: () => 1, clearInterval: () => {}, sessionStorage: null};
  const state = {activeWorldId: 'world one'};
  const lab = cataclysm.create({document: doc, window: win, state, fetch,
    setInterval: () => 1, clearInterval: () => {}});
  lab.init();
"""


def test_the_time_a_frame_shows_is_said_in_its_own_unit():
    result = _run("""
      return [cataclysm.timeLabel('hours', 3.5), cataclysm.timeLabel('hours', 0.05),
              cataclysm.timeLabel('days', 4.25), cataclysm.timeLabel('minutes', 6.4),
              cataclysm.timeLabel('metres', 30)];
    """)
    assert result == ["3 h 30 min after", "0 h 03 min after", "Day 4.3",
                      "6 min after the impact", "The sea 30 m higher"]


def test_log_sliders_span_orders_of_magnitude_and_round_like_an_author():
    result = _run("""
      const volume = cataclysm.KINDS[0].controls[0];
      return [cataclysm.fromSlider(volume, 0),
              Math.round(cataclysm.fromSlider(volume, cataclysm.SLIDER_STEPS)),
              cataclysm.toSlider(volume, 1000), cataclysm.toSlider(volume, 5000),
              cataclysm.roundValue(volume, 1187.4), cataclysm.roundValue(volume, 3.14),
              cataclysm.roundValue(volume, 0.01234)];
    """)
    # From a lava fountain's thousandth of a cubic kilometre to a
    # supervolcano's five thousand, with four thousand slider steps and
    # three significant figures.
    assert result[0] == pytest.approx(0.001)
    assert result[1] == 5000
    assert 0 < result[2] < 4000 and result[3] == 4000
    assert result[4:] == [1190, 3.14, 0.0123]


def test_a_typed_value_is_read_in_the_shown_unit_and_clamped():
    result = _run("""
      const volume = cataclysm.KINDS[0].controls[0];
      const speed = cataclysm.KINDS[1].controls[1];
      const angle = cataclysm.KINDS[1].controls[2];
      return {
        metric: cataclysm.clampControlValue(volume, cataclysm.valueFromShown(volume, '2500', 'metric')),
        imperial: cataclysm.clampControlValue(volume, cataclysm.valueFromShown(volume, '100', 'imperial')),
        high: cataclysm.clampControlValue(volume, cataclysm.valueFromShown(volume, '99999', 'metric')),
        low: cataclysm.clampControlValue(volume, cataclysm.valueFromShown(volume, '0', 'metric')),
        speed: cataclysm.clampControlValue(speed, cataclysm.valueFromShown(speed, '12.4', 'imperial')),
        angleHigh: cataclysm.clampControlValue(angle, cataclysm.valueFromShown(angle, '100', 'metric')),
        angleLow: cataclysm.clampControlValue(angle, cataclysm.valueFromShown(angle, '5', 'metric')),
        bad: cataclysm.valueFromShown(volume, 'not a number', 'metric'),
      };
    """)
    assert result["metric"] == 2500
    assert result["imperial"] == 417                 # 100 mi³ in canonical km³, three figures
    assert result["high"] == 5000 and result["low"] == pytest.approx(0.001)
    assert result["speed"] == 20.0                   # 12.4 mi/s, one decimal
    assert result["angleHigh"] == 90 and result["angleLow"] == 15
    assert result["bad"] is None


def test_the_ranges_match_what_the_server_accepts():
    from world.cataclysm import CONTROLS
    result = _run("""
      return cataclysm.KINDS.map(kind => [kind.id, kind.controls.map(row => [row.id, row.min, row.max])]);
    """)
    for kind, controls in result:
        for control, low, high in controls:
            assert CONTROLS[kind][control][:2] == (low, high), (kind, control)


def test_playing_reads_the_event_and_keeping_writes_the_chronicle_and_the_crater():
    result = _run(HARNESS + """
      nodes['btn-cataclysm-lab'].handlers.click();
      lab.setKind('impact');
      lab.setPlace(10, 20);
      await lab.run();
      const read = calls.find(call => call[0].includes('/cataclysm?'))[0];
      nodes['cataclysm-year'].value = '412';
      await lab.keep();
      return {read, frame: nodes['made-img'].attributes.src, facts: nodes['cataclysm-facts'].innerHTML,
              title: nodes['cataclysm-title'].value, terrainHidden: nodes['cataclysm-terrain-row'].hidden,
              kept: calls.find(call => call[0].includes('/chronicle')), added, status: nodes['cataclysm-status'].textContent,
              open: !nodes['cataclysm-lab-panel'].classList.contains('hidden')};
    """)
    assert result["open"]
    assert result["read"].startswith("/api/worlds/world%20one/cataclysm?kind=impact&lat=10&lon=20")
    assert "impactor=rock" in result["read"]
    assert result["frame"].startswith("/api/worlds/world%20one/cataclysm/frame?")
    assert "frame=0" in result["frame"] and "layer=event" in result["frame"]
    assert "megatons of TNT" in result["facts"]
    assert result["title"] == "The skyfall near Highfold"
    assert result["terrainHidden"] is False
    url, method, body = result["kept"]
    assert url == "/api/worlds/world%20one/cataclysm/chronicle" and method == "POST"
    assert body["year"] == "412" and body["title"] == "The skyfall near Highfold"
    assert body["event"]["kind"] == "impact" and body["era_title"] == "Cataclysms"
    assert body["evidence"] and all(set(row) == {"label", "value"} for row in body["evidence"])
    assert result["added"] == [{"lat": 10, "lon": 20, "mode": "stroke", "tool": "crater",
                                "crater_kind": "impact", "radius_km": 12.6, "keep_lake": True,
                                "label": "impact crater"}]
    assert "Kept in the Chronicle" in result["status"] and "Sculpt terrain" in result["status"]


def test_a_rising_sea_needs_no_place_and_an_impact_waits_for_one():
    result = _run(HARNESS + """
      nodes['btn-cataclysm-lab'].handlers.click();
      lab.setKind('impact');
      const waiting = nodes['btn-cataclysm-run'].disabled;
      lab.setKind('flood');
      const ready = nodes['btn-cataclysm-run'].disabled;
      return {waiting, ready, placeHidden: nodes['cataclysm-place'].hidden, event: lab.eventQuery()};
    """)
    assert result["waiting"] is True and result["ready"] is False
    assert result["placeHidden"] is True
    assert result["event"] == {"kind": "flood", "rise_m": 60}


def test_with_reduced_motion_the_frames_wait_on_the_outcome_and_the_scrubber_says_the_time():
    result = _run(HARNESS + """
      nodes['cataclysm-frame'].setAttribute = function (name, value) { this.attributes[name] = String(value); };
      doc.documentElement = {getAttribute: name => (name === 'data-motion' ? 'reduced' : null)};
      nodes['btn-cataclysm-lab'].handlers.click();
      lab.setKind('impact');
      lab.setPlace(10, 20);
      await lab.run();
      return {frame: nodes['cataclysm-frame'].value, pressed: nodes['btn-cataclysm-play'].attributes['aria-pressed'] ?? null,
              said: nodes['cataclysm-frame'].attributes['aria-valuetext'],
              live: nodes['cataclysm-time'].attributes['aria-live'] ?? null};
    """)
    # The last frame, the outcome; nothing plays by itself.
    assert result["frame"] == "23"
    assert result["pressed"] in (None, "false")
    assert result["said"] == "23 min after the impact"
    assert result["live"] is None


def _scene(script):
    path = (WEB / "cataclysm-scene.js").as_posix()
    source = f"const scene = require({json.dumps(path)}); process.stdout.write(JSON.stringify((() => {{ {script} }})()));"
    result = subprocess.run([NODE, "-e", source], capture_output=True, text=True, timeout=60)
    if result.returncode:
        raise AssertionError(result.stderr.strip() or "node failed")
    return json.loads(result.stdout)


def test_a_towns_name_and_fate_sit_beside_its_ring_clear_of_the_others():
    boxes = _scene("""
      const view = {width: 400, height: 300};
      const taken = [{left: 195, right: 205, top: 95, bottom: 105}];
      const first = scene.placeLabel(200, 100, 120, 17, taken, view);
      taken.push(first);
      // A second town just below the first: its label may not cover the
      // first's, so it goes to another side.
      taken.push({left: 205, right: 215, top: 103, bottom: 113});
      const second = scene.placeLabel(210, 108, 120, 17, taken, view);
      // A town at the right edge puts its name on the left.
      const edge = scene.placeLabel(390, 200, 120, 17, [], view);
      return {first, second, edge};
    """)
    first, second, edge = boxes["first"], boxes["second"], boxes["edge"]
    assert first["left"] == 210 and first["top"] == 91.5          # right of the ring
    overlap = not (second["right"] <= first["left"] or second["left"] >= first["right"]
                   or second["bottom"] <= first["top"] or second["top"] >= first["bottom"])
    assert not overlap
    assert edge["right"] <= 380


def test_lava_cools_from_white_hot_to_a_dark_crust():
    colours = _scene("return [0, 1.5, 8, 30, 400].map(scene.lavaColour);")
    assert colours[0][0] == 255 and colours[0][2] > 150                  # white-yellow
    assert all(a[0] + a[1] >= b[0] + b[1] for a, b in zip(colours, colours[1:]))  # ever dimmer
    assert max(colours[-1]) < 60                                         # a dark crust


def test_the_umbrella_spreads_as_the_two_thirds_power_of_time_and_stops_at_its_reach():
    radii = _scene("""
      const meta = {umbrella_km: 800, spread_h: 30};
      return [0, 3.75, 30, 90].map(hours => scene.umbrellaKm(meta, hours));
    """)
    assert radii[0] == pytest.approx(0.04 * 800)                         # the column's own top
    assert radii[1] == pytest.approx(800 * (3.75 / 30) ** (2 / 3))       # a quarter of the reach
    assert radii[2] == radii[3] == pytest.approx(800)


def test_isopachs_are_drawn_where_the_ash_crosses_each_depth():
    segments = _scene("""
      // A cone of ash, deepest in the middle of a 9 x 9 square.
      const n = 9, values = [];
      for (let y = 0; y < n; y += 1) for (let x = 0; x < n; x += 1)
        values.push(Math.max(0, 1 - Math.hypot(x - 4, y - 4) / 4));
      return {half: scene.contourSegments(values, n, 0.5), none: scene.contourSegments(values, n, 2).length};
    """)
    assert segments["none"] == 0
    points = [(x, y) for x0, y0, x1, y1 in segments["half"] for x, y in ((x0, y0), (x1, y1))]
    # Each point of the line lies about two cells from the peak (at 4.5).
    assert points and all(abs(((x - 4.5) ** 2 + (y - 4.5) ** 2) ** 0.5 - 2.0) < 0.35 for x, y in points)


def test_the_way_ash_is_sent_is_the_steady_heading_from_the_volcano():
    result = _run("""
      const heading = cataclysm.headingTo;
      return [heading({lat: 0, lon: 0}, {lat: 10, lon: 0}), heading({lat: 0, lon: 0}, {lat: 0, lon: 10}),
              heading({lat: 0, lon: 175}, {lat: 0, lon: -175}), heading({lat: 0, lon: -175}, {lat: 0, lon: 175}),
              heading({lat: 5, lon: 5}, {lat: 5, lon: 5}),
              cataclysm.headingWord(350), cataclysm.headingWord(225), cataclysm.headingWord(95)];
    """)
    # The short way round the globe, across its seam too.
    assert result == [0, 90, 90, 270, None, "north", "south-west", "east"]


def test_the_season_carries_the_ash_unless_the_author_points_it():
    result = _run(HARNESS + """
      lab.setKind('eruption');
      lab.setPlace(10, 20);
      const before = lab.eventQuery();
      const change = nodes['cataclysm-controls'].handlers;
      const set = (choice, value) => change.change({type: 'change', target: {value, dataset: {cataclysmChoice: choice}}});
      set('ash', 'sent');
      set('ash-toward', '-45');
      const sent = lab.eventQuery();
      const drawn = nodes['cataclysm-controls'].innerHTML;
      set('ash', 'wind');
      return {before, sent, drawn: drawn.includes('btn-cataclysm-ash'), after: lab.eventQuery(),
        impact: (set('ash', 'sent'), lab.setKind('impact'), lab.eventQuery())};
    """)
    assert "ash_toward" not in result["before"] and result["after"] == result["before"]
    assert result["sent"]["ash_toward"] == 315 and result["drawn"] is True
    assert "ash_toward" not in result["impact"]

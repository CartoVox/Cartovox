"""Behavior contracts for the weather year frontend domain."""

from app_composition_probe import run_app_sections, run_workspace_boot_probe


import json
from pathlib import Path
import shutil
import subprocess
import textwrap

import pytest


ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
NODE = shutil.which("node")


def _run(script):
    module = (WEB / "weather-year.js").as_posix()
    source = textwrap.dedent(f"""
        globalThis.AtlasInterfaceLanguage = require({json.dumps((WEB / "interface-language.js").as_posix())});
        const weatherYear = require({json.dumps(module)});
        const result = (() => {{ {script} }})();
        Promise.resolve(result).then(value =>
          process.stdout.write(JSON.stringify(value)));
    """)
    result = subprocess.run(
        [NODE, "-e", source], capture_output=True, text=True, timeout=60,
    )
    if result.returncode:
        raise AssertionError(result.stderr.strip() or "node failed")
    return json.loads(result.stdout)


FAKE_DOM = """
  const listeners = [];
  const nodes = new Map();
  const control = (id, extra = {}) => ({
    id, value: extra.value ?? '', innerHTML: '', textContent: '', checked: extra.checked ?? false,
    disabled: false, max: '11', width: 720, height: 360,
    classList: {
      hidden: extra.hidden ?? true,
      contains(name) { return name === 'hidden' ? this.hidden : false; },
      add(name) { if (name === 'hidden') this.hidden = true; },
      remove(name) { if (name === 'hidden') this.hidden = false; },
      toggle(name, force) { if (name === 'hidden') this.hidden = force ?? !this.hidden; },
    },
    attributes: {},
    setAttribute(name, value) { this.attributes[name] = String(value); },
    getAttribute(name) { return this.attributes[name] ?? null; },
    getContext() { return { clearRect() {}, drawImage() { this.drawn = (this.drawn || 0) + 1; },
      fillRect() {}, beginPath() {}, moveTo() {}, lineTo() {}, stroke() {}, arc() {}, fill() {} }; },
    addEventListener(type, handler) { listeners.push({ id, type, handler }); },
    removeEventListener(type, handler) {
      const at = listeners.findIndex(row => row.id === id && row.type === type && row.handler === handler);
      if (at >= 0) listeners.splice(at, 1);
    },
  });
  const ids = ['weather-year-panel', 'btn-weather-year', 'btn-close-weather-year',
    'weather-year-layer', 'weather-year-steps', 'weather-year-wind', 'weather-year-currents',
    'weather-year-ice', 'weather-year-canvas', 'weather-year-particles', 'weather-year-reading',
    'btn-weather-year-play', 'weather-year-step', 'weather-year-speed', 'weather-year-date',
    'weather-year-legend', 'weather-year-note', 'weather-year-storms', 'weather-year-seed',
    'btn-weather-year-randomize', 'weather-year-frequency', 'weather-year-intensity',
    'weather-year-variability', 'weather-year-storms-toggle', 'weather-year-summary', 'weather-year-log',
    'btn-weather-year-save', 'btn-weather-year-forget', 'weather-year-sheet-status'];
  ids.forEach(id => nodes.set(id, control(id, {
    value: ({ 'weather-year-steps': '12', 'weather-year-speed': '800', 'weather-year-step': '0',
      'weather-year-frequency': '1', 'weather-year-intensity': '1', 'weather-year-variability': '0.5' })[id] ?? '',
    checked: id === 'weather-year-wind' || id === 'weather-year-ice' || id === 'weather-year-storms-toggle',
  })));
  const doc = { getElementById: id => nodes.get(id) || null };
  const requests = [];
  const index = {
    available: true, steps: 12, shape: [30, 60], solved_seasons: ['midwinter', 'spring', 'midsummer', 'autumn'],
    dates: Array.from({ length: 12 }, (_, i) => ({ index: i, label: `Day ${i * 33 + 1}`, moon_phase: i / 12,
      northern_season: 'spring', southern_season: 'autumn', solved: i % 3 === 0,
      solved_seasons: ['spring', 'midsummer'] })),
    layers: [
      { id: 'rain', label: 'Rainfall', unit: 'rel', min: 0, max: 9.5, stops: ['#000', '#fff'], moves: true, note: 'rain note' },
      { id: 'tide', label: 'Tidal range', unit: 'm', min: 0, max: 12, stops: ['#000', '#fff'], moves: false, note: 'tide note', available: true },
    ],
    overlays: [{ id: 'wind', available: true }, { id: 'current', available: false }, { id: 'ice', available: true }],
    note: 'nothing here is a forecast',
    calendar: { year_days: 396 },
  };
  index.dates = index.dates.map((row, i) => ({ ...row, day_of_year: i * 33 }));
  const events = {
    available: true, seed: 4242, world_seed: 4242, steps: 12,
    summary: { cyclones: 2, frontal: 1, landfalls: 1, strongest: { id: 'cyclone-1', name: 'Aster', peak_wind: 60, category: 'category 4' } },
    character: { sea_offset_c: 0.7 },
    events: [
      { id: 'cyclone-1', kind: 'cyclone', name: 'Aster', category: 'category 4', date: 'Day 40', start_day: 40, days: 10, peak_wind: 60,
        steps: [1, 2], genesis: { lat: 12, lon: 30 }, landfalls: [{ day: 47, lat: 20, lon: 25, wind: 50, tide_range_m: 3.5 }],
        track: Array.from({ length: 10 }, (_, i) => ({ day: 40 + i, lat: 12 + i, lon: 30 - i, wind: 18 + i * 5, land: i >= 7 })) },
      { id: 'cyclone-2', kind: 'cyclone', name: 'Brine', category: 'tropical storm', date: 'Day 390', start_day: 390, days: 9, peak_wind: 25,
        steps: [11, 0], genesis: { lat: -12, lon: 100 }, landfalls: [],
        track: Array.from({ length: 9 }, (_, i) => ({ day: (390 + i) % 396, lat: -12 - i, lon: 100 + i, wind: 20, land: false })) },
      { id: 'frontal-3', kind: 'frontal', name: null, category: 'gale', date: 'Day 41', start_day: 41, days: 4, peak_wind: 28,
        steps: [1], genesis: { lat: 50, lon: -150 }, landfalls: [],
        track: Array.from({ length: 4 }, (_, i) => ({ day: 41 + i, lat: 50, lon: -150 + 5 * i, wind: 28, land: false })) },
    ],
    note: 'seed 4242, never a forecast',
  };
  const vectors = { rows: 2, cols: 4, speed_reference: 10,
    u: [[1, 1, 1, 1], [1, 1, 1, 1]], v: [[0, 0, 0, 0], [0, 0, 0, 0]] };
  let sheet = { saved: false, seed: 4242, world_seed: 4242, frequency: 1, intensity: 1, variability: 0.5, steps: 12, label: '' };
  const patches = [];
  const fetchImpl = async (url, options) => {
    requests.push(url);
    if (url.includes('/sheet') && options?.method === 'PATCH') {
      const body = JSON.parse(options.body);
      patches.push(body);
      sheet = body.clear
        ? { ...sheet, saved: false, seed: 4242, frequency: 1, intensity: 1, variability: 0.5, label: '' }
        : { ...sheet, saved: true, seed: Number(body.seed || 4242), frequency: Number(body.frequency),
            intensity: Number(body.intensity), variability: Number(body.variability), steps: Number(body.steps), label: body.label || '' };
      return { ok: true, json: async () => sheet };
    }
    const body = url.includes('/vectors') ? vectors : (url.includes('/events') ? events : (url.includes('/sheet') ? sheet : index));
    return { ok: true, json: async () => body };
  };
  const images = [];
  const createImage = () => { const image = { set src(value) { this.url = value; images.push(this); } }; return image; };
  const state = { activeWorldId: 'w1' };
  const fire = (id, type, event = {}) => listeners.filter(row => row.id === id && row.type === type)
    .forEach(row => row.handler(event));
"""


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_opening_loads_the_year_fills_the_layers_and_preloads_every_frame():
    result = _run(FAKE_DOM + """
      const domain = weatherYear.create({ document: doc, state, fetch: fetchImpl, createImage,
        escapeHtml: value => String(value ?? ''), window: {} });
      domain.init();
      fire('btn-weather-year', 'click');
      return new Promise(resolve => setTimeout(() => resolve({
        panelHidden: nodes.get('weather-year-panel').classList.hidden,
        pressed: nodes.get('btn-weather-year').getAttribute('aria-pressed'),
        layerOptions: (nodes.get('weather-year-layer').innerHTML.match(/<option/g) || []).length,
        currentsDisabled: nodes.get('weather-year-currents').disabled,
        sliderMax: nodes.get('weather-year-step').max,
        date: nodes.get('weather-year-date').innerHTML,
        legend: nodes.get('weather-year-legend').innerHTML,
        note: nodes.get('weather-year-note').textContent,
        frames: images.length,
        frameUrls: images.slice(0, 2).map(image => image.url),
        requests,
      }), 20));
    """)
    assert result["panelHidden"] is False
    assert result["pressed"] == "true"
    assert result["layerOptions"] == 2
    assert result["currentsDisabled"] is True, "no saved currents means no toggle"
    assert result["sliderMax"] == "11"
    assert "Day 1" in result["date"] and "southern autumn" in result["date"]
    assert "new moon" in result["date"]
    # The date says the season in plain words, not the solver's.
    assert "the weather of spring" in result["date"] and "solved" not in result["date"]
    assert "linear-gradient" in result["legend"] and "rain note" in result["legend"]
    assert result["note"] == "seed 4242, never a forecast", "the storms note replaces the year note"
    assert result["frames"] == 12, "every step of a moving layer is preloaded"
    assert "/api/worlds/w1/weather-year/frame?layer=rain&step=0&steps=12&ice=1" in result["frameUrls"][0]
    assert any(url.endswith("/weather-year?steps=12") for url in result["requests"])
    assert any("/vectors?kind=wind&step=0" in url for url in result["requests"])
    assert not any("kind=current" in url for url in result["requests"])


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_picture_has_the_worlds_own_proportions_and_a_discs_map_plays_its_year():
    """A ringworld six times longer than it is wide was drawn two by one, and
    a disc's panel showed the whole of the hidden globe."""
    script = FAKE_DOM + """
      nodes.set('weather-year-stage', { ...control('weather-year-stage'), style: {} });
      SHEET
      const domain = weatherYear.create({ document: doc, state, fetch: fetchImpl, createImage,
        escapeHtml: value => String(value ?? ''), window: WINDOW });
      domain.init();
      fire('btn-weather-year', 'click');
      return new Promise(resolve => setTimeout(() => {
        const canvas = nodes.get('weather-year-canvas'), stage = nodes.get('weather-year-stage');
        resolve([canvas.width, canvas.height, stage.style.aspectRatio, stage.hidden]);
      }, 20));
    """
    assert _run(script.replace("SHEET", "index.sheet_km = [12000, 2000];").replace("WINDOW", "{}")) == [720, 120, "720 / 120", False]
    assert _run(script.replace("SHEET", "").replace("WINDOW", "{}")) == [720, 360, "720 / 360", False]
    disc = f"{{ AtlasContinentMaps: require({json.dumps((WEB / 'continent-maps.js').as_posix())}) }}"
    assert _run(script.replace("SHEET", DISC).replace("WINDOW", disc)) == [720, 720, "720 / 720", True]


#: The open world as a disc of one face, its rim 70 degrees from the hub.
DISC = """state.activeWorldData = { id: state.activeWorldId, region_world: { built: true,
  disc: { rim_km: 1500, globe_radius_km: 1307.585, rim_deg: 70 } } };"""


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_discs_season_map_is_its_own_face_and_counts_what_passes_over_it():
    """It was a strip of the whole hidden globe, with the storms of the
    ground past the rim among its own."""
    result = _run(FAKE_DOM + DISC + """
      const track = lat => [{ lat, lon: 0, wind: 20 }, { lat: lat + 4, lon: 10, wind: 60 }];
      events.events = [
        { id: 'a', kind: 'cyclone', name: 'Seen', peak_wind: 60, start_day: 1, days: 2, track: track(50),
          landfalls: [{ lat: 52, lon: 4 }, { lat: -60, lon: 4 }] },
        { id: 'b', kind: 'cyclone', name: 'Hidden', peak_wind: 80, start_day: 1, days: 2, track: track(-60), landfalls: [] }];
      const drawn = [], words = [], arcs = [];
      const ctx = new Proxy({}, { get: (own, name) => own[name] ?? (name === 'measureText' ? () => ({ width: 10 })
        : (...args) => { if (name === 'drawImage') drawn.push(args.slice(1)); if (name === 'fillText') words.push(args[0]);
          if (name === 'arc') arcs.push(args.slice(0, 3)); }) });
      const canvas = { getContext: () => ctx, toBlob: done => done(null) };
      const make = doc.createElement;
      doc.createElement = name => name === 'canvas' ? canvas : make?.(name);
      nodes.set('btn-weather-year-season-map', control('btn-weather-year-season-map'));
      const domain = weatherYear.create({ document: doc, state, fetch: fetchImpl, createImage,
        escapeHtml: value => String(value ?? ''),
        window: { setTimeout, clearTimeout, AtlasContinentMaps: require(CONTINENT) } });
      domain.init();
      fire('btn-weather-year', 'click');
      return new Promise(resolve => setTimeout(() => {
        const before = images.length;
        fire('btn-weather-year-season-map', 'click');
        images.at(-1).onload();
        setTimeout(() => resolve({ before, url: images.at(-1).url, size: [canvas.width, canvas.height], drawn, words,
          rim: arcs[0], summary: nodes.get('weather-year-summary').innerHTML }), 5);
      }, 20));
    """.replace("CONTINENT", json.dumps((WEB / "continent-maps.js").as_posix())))
    assert result["before"] == 0, "the map plays the year; no frame is drawn for the hidden panel"
    assert "&disc=front" in result["url"]
    assert result["size"] == [1440, 1512] and result["drawn"] == [[0, 0, 1440, 1440]]
    assert result["rim"] == pytest.approx([720, 720, 720 / 1.06])
    assert "Seen" in result["words"] and "Hidden" not in result["words"]
    assert any("1 cyclone ·" in word and "1 landfall" in word for word in result["words"])
    assert "1 cyclone" in result["summary"] and "Seen" in result["summary"]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_scrubbing_and_playing_step_through_the_year_and_wrap():
    result = _run(FAKE_DOM + """
      const domain = weatherYear.create({ document: doc, state, fetch: fetchImpl, createImage,
        escapeHtml: value => String(value ?? ''), window: { setTimeout, clearTimeout } });
      domain.init();
      domain.open();
      return new Promise(resolve => setTimeout(async () => {
        nodes.get('weather-year-step').value = '11';
        fire('weather-year-step', 'input', { target: { value: '11' } });
        const scrubbed = domain.step();
        nodes.get('weather-year-speed').value = '5';
        fire('btn-weather-year-play', 'click');
        const playingLabel = nodes.get('btn-weather-year-play').textContent;
        await new Promise(done => setTimeout(done, 40));
        const advanced = domain.step();
        const wrapped = advanced < 11;
        fire('btn-weather-year-play', 'click');
        const stopped = !domain.isPlaying();
        resolve({ scrubbed, playingLabel, wrapped, stopped,
          pressed: nodes.get('btn-weather-year-play').getAttribute('aria-pressed'),
          date: nodes.get('weather-year-date').innerHTML });
      }, 20));
    """)
    assert result["scrubbed"] == 11
    assert result["playingLabel"] == "Pause"
    assert result["wrapped"] is True, "playback wraps from the last step to the first"
    assert result["stopped"] is True
    assert result["pressed"] == "false"
    assert "Day" in result["date"]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_still_layer_preloads_one_frame_and_closing_stops_playback():
    result = _run(FAKE_DOM + """
      const domain = weatherYear.create({ document: doc, state, fetch: fetchImpl, createImage,
        escapeHtml: value => String(value ?? ''), window: { setTimeout, clearTimeout } });
      domain.init();
      domain.open();
      return new Promise(resolve => setTimeout(() => {
        const before = images.length;
        nodes.get('weather-year-layer').value = 'tide';
        fire('weather-year-layer', 'change');
        const tideFrames = images.length - before;
        domain.play();
        fire('btn-close-weather-year', 'click');
        resolve({ tideFrames, playing: domain.isPlaying(),
          hidden: nodes.get('weather-year-panel').classList.hidden,
          pressed: nodes.get('btn-weather-year').getAttribute('aria-pressed'),
          layer: domain.layer() });
      }, 20));
    """)
    assert result["tideFrames"] == 1
    assert result["playing"] is False
    assert result["hidden"] is True
    assert result["pressed"] == "false"
    assert result["layer"] == "tide"


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_world_without_a_year_disables_the_transport_and_says_why():
    result = _run(FAKE_DOM + """
      const unavailable = async url => ({ ok: true, json: async () => ({ available: false, note: 'Re-simulate it to watch its year.' }) });
      const domain = weatherYear.create({ document: doc, state, fetch: unavailable, createImage,
        escapeHtml: value => String(value ?? ''), window: {} });
      domain.init();
      domain.open();
      return new Promise(resolve => setTimeout(() => resolve({
        date: nodes.get('weather-year-date').textContent,
        playDisabled: nodes.get('btn-weather-year-play').disabled,
        sliderDisabled: nodes.get('weather-year-step').disabled,
        hasYear: domain.hasYear(),
      }), 20));
    """)
    assert result["date"] == "Re-simulate it to watch its year."
    assert result["playDisabled"] is True and result["sliderDisabled"] is True
    assert result["hasYear"] is False


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_dispose_releases_every_listener_and_helpers_are_pure():
    result = _run(FAKE_DOM + """
      const domain = weatherYear.create({ document: doc, state, fetch: fetchImpl, createImage,
        escapeHtml: value => String(value ?? ''), window: {} });
      domain.init();
      const bound = listeners.length;
      domain.dispose();
      return {
        bound, remaining: listeners.length,
        sample: weatherYear.sampleField([[0, 10], [20, 30]], 2, 2, 0.5, 0.5),
        wrap: weatherYear.sampleField([[0, 10], [20, 30]], 2, 2, 1.5, 0),
        moon: [0, 0.25, 0.5, 0.75].map(weatherYear.moonPhaseName),
        compass: [weatherYear.compassFrom(0, 1), weatherYear.compassFrom(1, 0), weatherYear.compassFrom(0, -1)],
        next: [weatherYear.nextStep(11, 12), weatherYear.nextStep(3, 12)],
      };
    """)
    assert result["bound"] >= 11
    assert result["remaining"] == 0
    assert result["sample"] == 15
    assert result["wrap"] == 5, "longitude wraps round the seam"
    assert result["moon"] == ["new moon", "half moon, growing", "full moon", "half moon, shrinking"]
    assert result["compass"] == ["N", "E", "S"]
    assert result["next"] == [0, 4]


def test_the_module_loads_before_the_app_and_is_registered_everywhere():
    index = (WEB / 'index.html').read_text(encoding='utf-8')
    assert index.index('src="weather-year.js"') < index.index('src="app.js"')
    assert 'id="btn-weather-year"' in index and 'id="weather-year-panel"' in index
    result = run_app_sections({'labs': 'labs', 'world': 'world'}, """
      const calls=[];let config;window.AtlasWeatherYear={create:options=>{config=options;return {close:()=>calls.push('close')};}};
      actions.requestConfirmation=options=>{calls.push(options);return false;};
      services.weatherYearDomain=labs.composeWeatherYearDomain();
      document.body={dataset:{}};document.getElementById=()=>null;
      elements.activeWorldTitle={};elements.activeWorldBadge={};
      services.voxelViewer={close(){}};services.depositsDomain={reset(){}};
      actions.setMapMeasureEnabled=()=>{};actions.discardWorldMapFocus=()=>{};actions.cancelCandidatePreview=()=>{};
      world.setWorldUIState('empty');const confirmed=await config.requestConfirmation({title:'Forget sheet?'});
      return {calls,confirmed,state:config.state===state};
    """)
    assert result == {'calls': ['close', {'title': 'Forget sheet?'}], 'confirmed': False, 'state': True}
    boot = run_workspace_boot_probe('await boot();return calls;')
    assert ['init', 'weatherYearDomain'] in boot
    manager = (WEB / 'world-panel-manager.js').read_text(encoding='utf-8')
    assert "'weather-year-panel': 'btn-weather-year'" in manager
    shell = (WEB / 'dashboard-shell.js').read_text(encoding='utf-8')
    assert "'btn-weather-year': 'weather-year-panel'" in shell
    palette = (WEB / 'atlas-command.js').read_text(encoding='utf-8')
    assert "['btn-weather-year', 'Weather year', 'y']" in palette


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_opening_draws_this_years_storms_and_the_log_follows_the_step():
    result = _run(FAKE_DOM + """
      const domain = weatherYear.create({ document: doc, state, fetch: fetchImpl, createImage,
        escapeHtml: value => String(value ?? ''), window: {} });
      domain.init();
      domain.open();
      return new Promise(resolve => setTimeout(() => {
        const eventsUrl = requests.find(url => url.includes('/events'));
        const summary = nodes.get('weather-year-summary').innerHTML;
        const seed = nodes.get('weather-year-seed').value;
        const step0 = nodes.get('weather-year-log').innerHTML;
        domain.setStep(1);
        const step1 = nodes.get('weather-year-log').innerHTML;
        domain.setStep(5);
        const quiet = nodes.get('weather-year-log').innerHTML;
        const active = domain.activeEvents().map(e => e.id);
        domain.jumpToEvent('cyclone-1');
        resolve({ eventsUrl, summary, seed, step0, step1, quiet, active, jumped: domain.step(),
          note: nodes.get('weather-year-note').textContent });
      }, 20));
    """)
    assert "/weather-year/events?steps=12&seed=&frequency=1&intensity=1&variability=0.5" in result["eventsUrl"]
    assert "Seed 4242" in result["summary"] and "2 cyclones" in result["summary"]
    assert "1 front" in result["summary"] and "1 fronts" not in result["summary"]
    assert "1 landfall" in result["summary"] and "1 landfalls" not in result["summary"]
    assert "Aster" in result["summary"] and "+0.7" in result["summary"]
    assert result["seed"] == "4242", "the world seed is shown once the server answers"
    assert "Brine" in result["step0"] and "Aster" not in result["step0"], "a storm that wraps the year end lives in step 0"
    assert "Aster" in result["step1"] and "1 landfall on a 3.5 m tide" in result["step1"]
    assert "winter front" in result["step1"]
    assert "quiet stretch" in result["quiet"]
    assert result["active"] == []
    assert result["jumped"] == 1
    assert result["note"] == "seed 4242, never a forecast"


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_randomize_and_the_dials_redraw_with_their_own_query():
    result = _run(FAKE_DOM + """
      const domain = weatherYear.create({ document: doc, state, fetch: fetchImpl, createImage,
        escapeHtml: value => String(value ?? ''), window: {} });
      domain.init();
      domain.open();
      return new Promise(resolve => setTimeout(async () => {
        const before = requests.length;
        fire('btn-weather-year-randomize', 'click');
        const seed = nodes.get('weather-year-seed').value;
        nodes.get('weather-year-frequency').value = '2';
        nodes.get('weather-year-intensity').value = '1.5';
        nodes.get('weather-year-variability').value = '0';
        fire('weather-year-frequency', 'change');
        await new Promise(done => setTimeout(done, 10));
        const urls = requests.slice(before).filter(url => url.includes('/events'));
        resolve({ seed, urls });
      }, 20));
    """)
    assert result["seed"] != "" and result["seed"] != "4242"
    assert len(result["urls"]) == 2
    assert f"seed={result['seed']}" in result["urls"][0]
    assert "frequency=2&intensity=1.5&variability=0" in result["urls"][1]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_storm_helpers_are_pure():
    result = _run("""
      const event = { start_day: 390, days: 9, track: new Array(9) };
      return {
        wrapped: weatherYear.elapsedInWindow(event, 0, 33, 396),
        before: weatherYear.elapsedInWindow(event, 330, 363, 396),
        born: weatherYear.elapsedInWindow(event, 363, 0, 396),
        colours: [weatherYear.stormColour({ category: 'category 5' }), weatherYear.stormColour({ category: 'gale' }),
          weatherYear.stormColour({ category: 'unknown' })],
        active: weatherYear.activeEvents([event], 0, [{ day_of_year: 0 }, { day_of_year: 33 }], 396).length,
      };
    """)
    assert result["wrapped"] == 9, "a storm born before the window has run its full course by day 33"
    assert result["before"] is None
    assert result["born"] == 6, "six of nine days elapsed by the end of the year"
    assert result["colours"][0] == "#e0409a" and result["colours"][1].startswith("rgba")
    assert result["colours"][2] == "#9ad0ff"
    assert result["active"] == 1


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_saved_sheet_prefills_the_controls_and_forget_returns_them():
    result = _run(FAKE_DOM + """
      sheet = { saved: true, seed: 9001, world_seed: 4242, frequency: 1.5, intensity: 0.5, variability: 0, steps: 24, label: 'Year of gales' };
      const answers = [false, true];
      const domain = weatherYear.create({ document: doc, state, fetch: fetchImpl, createImage,
        escapeHtml: value => String(value ?? ''), window: {},
        requestConfirmation: async () => answers.shift() });
      domain.init();
      domain.open();
      return new Promise(resolve => setTimeout(async () => {
        const prefilled = {
          seed: nodes.get('weather-year-seed').value,
          frequency: nodes.get('weather-year-frequency').value,
          intensity: nodes.get('weather-year-intensity').value,
          variability: nodes.get('weather-year-variability').value,
          steps: nodes.get('weather-year-steps').value,
          status: nodes.get('weather-year-sheet-status').textContent,
          forgetDisabled: nodes.get('btn-weather-year-forget').disabled,
          indexUrl: requests.find(url => url.includes('/weather-year?')),
          eventsUrl: requests.find(url => url.includes('/events')),
        };
        // Declined first: nothing is sent and the sheet stays saved.
        fire('btn-weather-year-forget', 'click');
        await new Promise(done => setTimeout(done, 10));
        const declined = { patches: patches.length, status: nodes.get('weather-year-sheet-status').textContent };
        fire('btn-weather-year-forget', 'click');
        await new Promise(done => setTimeout(done, 10));
        resolve({ prefilled, declined, patch: patches[0],
          after: { seed: nodes.get('weather-year-seed').value, status: nodes.get('weather-year-sheet-status').textContent,
            forgetDisabled: nodes.get('btn-weather-year-forget').disabled,
            eventCalls: requests.filter(url => url.includes('/events')).length } });
      }, 20));
    """)
    assert result["prefilled"]["seed"] == "9001"
    assert result["prefilled"]["frequency"] == "1.5" and result["prefilled"]["intensity"] == "0.5"
    assert result["prefilled"]["variability"] == "0" and result["prefilled"]["steps"] == "24"
    assert "Saved sheet: seed 9001" in result["prefilled"]["status"] and "Year of gales" in result["prefilled"]["status"]
    assert result["prefilled"]["forgetDisabled"] is False
    assert "steps=24" in result["prefilled"]["indexUrl"], "the saved step count drives the year"
    assert "seed=9001" in result["prefilled"]["eventsUrl"] and "frequency=1.5" in result["prefilled"]["eventsUrl"]
    assert result["declined"]["patches"] == 0, "a declined dialog forgets nothing"
    assert "Saved sheet" in result["declined"]["status"]
    assert result["patch"] == {"clear": True}
    assert result["after"]["seed"] == "4242", "after forgetting, the box shows the world's own seed"
    assert "Not saved" in result["after"]["status"] and result["after"]["forgetDisabled"] is True
    assert result["after"]["eventCalls"] == 2, "forgetting redraws the storms from the world's own seed"


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_saving_patches_the_current_seed_and_dials():
    result = _run(FAKE_DOM + """
      const domain = weatherYear.create({ document: doc, state, fetch: fetchImpl, createImage,
        escapeHtml: value => String(value ?? ''), window: {} });
      domain.init();
      domain.open();
      return new Promise(resolve => setTimeout(async () => {
        const unsaved = nodes.get('weather-year-sheet-status').textContent;
        nodes.get('weather-year-seed').value = '77';
        nodes.get('weather-year-frequency').value = '2';
        fire('btn-weather-year-save', 'click');
        await new Promise(done => setTimeout(done, 10));
        resolve({ unsaved, patch: patches[0], status: nodes.get('weather-year-sheet-status').textContent,
          sheet: domain.sheet(), forgetDisabled: nodes.get('btn-weather-year-forget').disabled });
      }, 20));
    """)
    assert "Not saved" in result["unsaved"]
    assert result["patch"] == {"seed": "77", "frequency": "2", "intensity": "1", "variability": "0.5", "steps": "12"}
    assert "Saved sheet: seed 77" in result["status"]
    assert result["sheet"]["saved"] is True and result["forgetDisabled"] is False


@pytest.mark.skipif(not NODE, reason="node required")
def test_changing_steps_keeps_session_choices_instead_of_reloading_the_saved_sheet():
    result = _run(FAKE_DOM + """
      sheet = { ...sheet, saved: true, seed: 777 };
      const controller = weatherYear.create({ document: doc, state, fetch: fetchImpl, createImage,
        escapeHtml: value => String(value ?? ''), window: {} });
      controller.init();
      return (async () => {
        await controller.load();
        nodes.get('weather-year-steps').value = '48';
        nodes.get('weather-year-seed').value = '888';
        nodes.get('weather-year-frequency').value = '3';
        await controller.load();
        return { steps: nodes.get('weather-year-steps').value,
          seed: nodes.get('weather-year-seed').value,
          frequency: nodes.get('weather-year-frequency').value,
          sheets: requests.filter(url => url.endsWith('/sheet')).length };
      })();
    """)
    assert result == dict(steps="48", seed="888", frequency="3", sheets=1)


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_hover_keeps_wind_velocity_distinct_from_relative_current_strength():
    result = _run(FAKE_DOM + """
      const domain = weatherYear.create({ document: doc, state, fetch: fetchImpl, createImage,
        escapeHtml: value => String(value ?? ''), window: {} });
      nodes.get('weather-year-canvas').getBoundingClientRect = () =>
        ({ left: 0, top: 0, width: 720, height: 360 });
      index.overlays.find(row => row.id === 'current').available = true;
      nodes.get('weather-year-currents').checked = true;
      domain.init();
      domain.open();
      return new Promise(resolve => setTimeout(() => {
        fire('weather-year-canvas', 'mousemove', { clientX: 300, clientY: 180 });
        const text = nodes.get('weather-year-reading').textContent;
        domain.dispose();
        resolve({ text });
      }, 30));
    """)
    assert 'wind 1.0 m/s toward E' in result['text']
    assert 'current strength 1.00 relative toward E' in result['text']
    assert 'current 1.00 m/s' not in result['text']


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_reopening_refreshes_revision_and_ignores_old_images():
    result = _run(FAKE_DOM + """
      return (async () => {
        index.source_revision = 'epoch-one';
        const painted = [];
        nodes.get('weather-year-canvas').getContext = () => ({
          clearRect() {}, drawImage(image) { painted.push(image.url); }
        });
        const domain = weatherYear.create({ document: doc, state, fetch: fetchImpl,
          createImage, escapeHtml: String, window: {} });
        domain.init(); domain.open();
        const settle = () => new Promise(resolve => setTimeout(resolve, 0));
        await settle();
        const oldImage = images[0];
        domain.close();
        index.source_revision = 'epoch-two';
        domain.open(); await settle();
        oldImage.onload();
        const stalePaints = painted.length;
        images.find(image => image.url.includes('revision=epoch-two')).onload();
        return { requests, imageUrls: images.map(image => image.url), stalePaints,
          painted, enabled: !nodes.get('btn-weather-year-play').disabled };
      })();
    """)
    assert result['stalePaints'] == 0
    assert result['enabled']
    assert len(result['painted']) == 1
    for revision in ('epoch-one', 'epoch-two'):
        assert any('revision=' + revision in url for url in result['imageUrls'])
        for suffix in ('vectors?', 'events?'):
            assert any(suffix in url and 'revision=' + revision in url for url in result['requests'])
    assert sum('/weather-year?steps=' in url for url in result['requests']) == 2


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_failed_frame_clears_overlays_and_blocks_late_callbacks_until_reopen():
    result = _run(FAKE_DOM + """
      return (async () => {
        const painted = [];
        const cleared = [];
        ['weather-year-canvas', 'weather-year-particles', 'weather-year-storms'].forEach(id => {
          const context = nodes.get(id).getContext();
          context.clearRect = () => cleared.push(id);
          context.drawImage = image => painted.push(image.url);
          nodes.get(id).getContext = () => context;
        });
        const domain = weatherYear.create({ document: doc, state, fetch: fetchImpl,
          createImage, escapeHtml: String, window: {} });
        domain.init(); domain.open();
        const settle = () => new Promise(resolve => setTimeout(resolve, 0));
        await settle(); images[0].onload();
        painted.length = 0; cleared.length = 0;
        images[1].onerror();
        images[0].onload();
        const failed = { painted: painted.length, cleared: [...cleared],
          disabled: nodes.get('btn-weather-year-play').disabled,
          log: nodes.get('weather-year-log').innerHTML,
          note: nodes.get('weather-year-note').textContent };
        domain.close(); domain.open(); await settle();
        return { failed, recovered: !nodes.get('btn-weather-year-play').disabled };
      })();
    """)
    assert result['failed']['painted'] == 0
    assert set(result['failed']['cleared']) == {
        'weather-year-canvas', 'weather-year-particles', 'weather-year-storms'}
    assert result['failed']['disabled']
    assert not result['failed']['log']
    assert 'Reopen Weather Year' in result['failed']['note']
    assert result['recovered']


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_refresh_cannot_accept_old_storm_response_while_new_index_is_pending():
    result = _run(FAKE_DOM + """
      return (async () => {
        let releaseEvents, releaseIndex, refreshing = false;
        const fetchDelayed = url => {
          if (url.includes('/events?')) return new Promise(resolve => { releaseEvents = resolve; });
          if (refreshing && url.includes('/weather-year?')) return new Promise(resolve => { releaseIndex = resolve; });
          return fetchImpl(url);
        };
        const domain = weatherYear.create({ document: doc, state, fetch: fetchDelayed,
          createImage, escapeHtml: String, window: {} });
        domain.init(); await domain.load();
        refreshing = true;
        const refresh = domain.load();
        releaseEvents({ ok: true, json: async () => events });
        await new Promise(resolve => setTimeout(resolve, 0));
        const during = { events: domain.events(), hasYear: domain.hasYear() };
        releaseIndex({ ok: true, json: async () => index });
        await refresh;
        domain.dispose();
        return during;
      })();
    """)
    assert result == {'events': None, 'hasYear': False}


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_heatwaves_cold_snaps_and_the_polar_vortex_join_the_log_on_their_dates():
    result = _run(FAKE_DOM + """
      events.extremes = {
        summary: { heatwaves: 2, cold_snaps: 1, weakenings: 1, hottest: { id: 'heatwave-1', peak_c: 43.5, days: 5 },
          coldest: { id: 'cold-snap-2', low_c: -31.2, days: 6 } },
        events: [
          { id: 'heatwave-1', kind: 'heatwave', start_day: 34, days: 5, lat: 30, lon: 10, radius_km: 800,
            radius_deg: 7.2, peak_c: 43.5, date: 'Day 35', steps: [1] },
          { id: 'cold-snap-2', kind: 'cold_snap', start_day: 0, days: 6, lat: 55, lon: 60, radius_km: 1000,
            radius_deg: 9, low_c: -31.2, date: 'Day 1', steps: [0] },
        ],
        weakenings: [{ id: 'vortex-1', hemisphere: 'north', major: true, start_day: 360, days: 30,
          date: 'Day 361', steps: [10, 11, 0] }],
        vortex: Array.from({ length: 12 }, (_, i) => ({ index: i,
          north: { strength_ms: i === 0 ? -4 : 38, state: i === 0 ? 'reversed' : 'strong' },
          south: { strength_ms: 0, state: 'none' } })),
        grid: { rows: 2, cols: 2, heatwave_days: [[9, null], [7, 8]], heatwave_peak_c: [[41, null], [35, 36]],
          gust_1yr_ms: [[28, 30], [31, 33]], gust_10yr_ms: [[36, 39], [40, 44]] },
      };
      events.events[0].peak_gust = 71.2;
      index.layers.push({ id: 'gust_10yr', label: 'Once-a-decade gust', unit: 'm/s', min: 20, max: 75,
        stops: ['#000', '#fff'], moves: false, note: 'gust note', available: true });
      const domain = weatherYear.create({ document: doc, state, fetch: fetchImpl, createImage,
        escapeHtml: value => String(value ?? ''), window: {} });
      nodes.get('weather-year-canvas').getBoundingClientRect = () =>
        ({ left: 0, top: 0, width: 720, height: 360 });
      domain.init();
      domain.open();
      return new Promise(resolve => setTimeout(() => {
        const summary = nodes.get('weather-year-summary').innerHTML;
        const step0 = nodes.get('weather-year-log').innerHTML;
        const spells0 = domain.snapshot().spells;
        domain.setStep(1);
        const step1 = nodes.get('weather-year-log').innerHTML;
        domain.jumpToEvent('cold-snap-2');
        nodes.get('weather-year-layer').value = 'gust_10yr';
        fire('weather-year-layer', 'change');
        fire('weather-year-canvas', 'mousemove', { clientX: 600, clientY: 300 });
        resolve({ summary, step0, step1, spells0, jumped: domain.step(),
          reading: nodes.get('weather-year-reading').textContent,
          line: weatherYear.vortexLine({ north: { strength_ms: 38, state: 'weak' }, south: { strength_ms: 0, state: 'none' } }) });
      }, 20));
    """)
    assert "2 heatwaves, hottest 43.5 °C" in result["summary"]
    assert "1 cold snap, coldest -31.2 °C" in result["summary"]
    assert "Cold snap" in result["step0"] and "down to -31.2 °C" in result["step0"]
    assert "Polar vortex breaks down" in result["step0"] and "north -4 m/s, reversed" in result["step0"]
    assert "Heatwave" not in result["step0"]
    assert "1 heatwave, up to 43.5 °C" in result["step1"] and "gusts 71.2 m/s" in result["step1"]
    assert result["spells0"] == [{"kind": "cold_snap", "colour": "#8fe3ff", "lat": 55, "lon": 60, "radius_deg": 9}]
    assert result["jumped"] == 0
    assert "gusts 33 m/s a year, 44 m/s a decade" in result["reading"]
    assert result["line"] == "Polar vortex: north 38 m/s, weak"


def test_the_whole_year_draws_every_track_coloured_by_its_wind():
    result = _run("""
      const events = [
        { kind: 'cyclone', name: 'Ama', category: 'category 3', peak_wind: 60,
          track: [{lat: 12, lon: 40, wind: 20}, {lat: 15, lon: 38, wind: 45}, {lat: 18, lon: 35, wind: 60}],
          landfalls: [{lat: 18, lon: 35}] },
        { kind: 'frontal', name: '', category: 'gale', peak_wind: 30,
          track: [{lat: 50, lon: -20, wind: 30}, {lat: 52, lon: -10, wind: 28}] },
        { kind: 'cyclone', name: 'Empty', track: [] },
      ];
      const marks = weatherYear.seasonTracks(events);
      return {
        kinds: marks.map(mark => mark.kind),
        peak: marks[1].peak.wind,
        season: marks.every(mark => mark.season && mark.head === null),
        bands: [10, 33, 45, 57.9, 69, 90].map(weatherYear.categoryForWind),
      };
    """)
    # Fronts underneath, the cyclone over them; a storm without a track is left out.
    assert result["kinds"] == ["frontal", "cyclone"]
    assert result["peak"] == 60 and result["season"] is True
    # The same bands as world/weather_events.py category_for.
    from world.weather_events import category_for
    assert result["bands"] == [category_for(w) for w in (10, 33, 45, 57.9, 69, 90)]


def test_the_live_loop_films_into_the_first_video_the_window_offers():
    result = _run("""
      const only = types => ({ isTypeSupported: type => types.includes(type) });
      return [
        weatherYear.recordingType(only(['video/webm', 'video/mp4'])),
        weatherYear.recordingType(only(['video/mp4'])),
        weatherYear.recordingType(only([])),
        weatherYear.recordingType(undefined),
      ];
    """)
    assert result == ["video/webm", "video/mp4", None, None]


DESKTOP_ENGINE_FILMS = r'''
import json, sys
from pathlib import Path
from playwright.sync_api import sync_playwright
web = Path(sys.argv[1])
with sync_playwright() as runtime:
    engine = getattr(runtime, sys.argv[2])
    if not Path(engine.executable_path).is_file():
        sys.exit(77)
    browser = engine.launch()
    page = browser.new_page()
    page.set_content('<html><body><canvas id="out" width="320" height="180"></canvas></body></html>')
    for name in ('shared-helpers.js', 'weather-year.js'):
        page.add_script_tag(content=(web / name).read_text(encoding='utf-8'))
    print(json.dumps(page.evaluate("""async () => {
      const type = AtlasWeatherYear.recordingType(window.MediaRecorder);
      const canvas = document.getElementById('out'), ctx = canvas.getContext('2d');
      if (!type || typeof canvas.captureStream !== 'function') return { type, bytes: 0 };
      // As recordLoop films it: the canvas's stream at 30 a second, 8 Mbit/s, 1 s slices.
      const recorder = new MediaRecorder(canvas.captureStream(30), { mimeType: type, videoBitsPerSecond: 8000000 });
      const chunks = [];
      recorder.ondataavailable = event => { if (event.data?.size) chunks.push(event.data); };
      const stopped = new Promise(resolve => { recorder.onstop = resolve; });
      recorder.start(1000);
      const start = performance.now();
      await new Promise(resolve => { const paint = () => {
        ctx.fillStyle = `hsl(${(performance.now() - start) / 4 % 360}, 70%, 50%)`;
        ctx.fillRect(0, 0, 320, 180);
        if (performance.now() - start > 1500) resolve(); else requestAnimationFrame(paint); };
        requestAnimationFrame(paint); });
      recorder.stop();
      await stopped;
      return { type, bytes: chunks.reduce((sum, chunk) => sum + chunk.size, 0) };
    }""")))
    browser.close()
'''


def test_the_live_loop_films_in_the_desktop_browser_engine():
    """Exercise the recorder in the engine used by this platform's window."""
    pytest.importorskip("playwright.sync_api")
    import sys
    engine = "webkit" if sys.platform == "darwin" else "chromium"
    result = subprocess.run([sys.executable, "-c", DESKTOP_ENGINE_FILMS, str(WEB), engine],
                            capture_output=True, text=True, timeout=120)
    if result.returncode == 77:
        pytest.skip(f"Playwright's {engine} is not installed")
    assert result.returncode == 0, result.stderr
    filmed = json.loads(result.stdout.strip().splitlines()[-1])
    assert filmed["type"] in ("video/webm;codecs=vp9", "video/webm;codecs=vp8", "video/webm", "video/mp4")
    assert filmed["bytes"] > 0

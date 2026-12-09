"""Behaviour contracts for the Coast Lab frontend module (web/coast-lab.js)."""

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
    module = (WEB / "coast-lab.js").as_posix()
    source = textwrap.dedent(f"""
        const coastLab = require({json.dumps(module)});
        const result = (async () => {{ {script} }})();
        Promise.resolve(result).then(value =>
          process.stdout.write(JSON.stringify(value)));
    """)
    result = subprocess.run([NODE, "-e", source], capture_output=True, text=True, timeout=60)
    if result.returncode:
        raise AssertionError(result.stderr.strip() or "node failed")
    return json.loads(result.stdout)


#: A document of plain objects: every element records its listeners, and
#: createElement makes more of the same.
HARNESS = """
  const calls = [], confirmations = [], jobs = [], changes = [];
  function element(id) {
    const node = {id, value:'', innerHTML:'', textContent:'', src:'', hidden:true,
      dataset:{}, style:{}, children:[], options:[], clientWidth:360,
      classList:{set:new Set(['hidden']),
        contains(name){ return this.set.has(name); },
        add(name){ this.set.add(name); }, remove(name){ this.set.delete(name); },
        toggle(name, on){ if (on) this.set.add(name); else this.set.delete(name); }},
      setAttribute(name, value){ this[name] = value; },
      append(...nodes){ this.children.push(...nodes); },
      appendChild(child){ this.children.push(child); return child; },
      addEventListener(type, handler){ changes.push(['add', id, type]);
        this.handlers ??= {}; this.handlers[type] = handler; },
      removeEventListener(type, handler){ changes.push(['remove', id, type,
        this.handlers?.[type] === handler]); },
      getBoundingClientRect(){ return {left:0, top:0, width:360, height:180}; }};
    return node;
  }
  const ids = ['coast-lab-panel', 'btn-coast-lab', 'btn-close-coast-lab', 'coast-lab-body',
    'coast-lab-depth', 'coast-lab-marker', 'coast-lab-overlay', 'coast-lab-sea-level',
    'coast-lab-sea-level-value', 'coast-lab-controls', 'coast-lab-divisor', 'btn-coast-lab-try',
    'btn-coast-lab-apply', 'coast-lab-status', 'coast-lab-sources', 'coast-lab-legend',
    'coast-lab-scale', 'coast-lab-counts', 'coast-lab-counts-note', 'coast-lab-change',
    'coast-lab-section', 'coast-lab-try'];
  const controls = Object.fromEntries(ids.map(id => [id, element(id)]));
  const counts = {shoreline_km:430030, box_dimension:1.1838, capes:807, bays:1587, islets:184,
    fjord_cells:9, land_share:0.30169};
  const summary = {exact:false, held:'none', default_divisor:1, divisors:[1, 2, 4],
    sources:[{id:'wear', state:'missing'}, {id:'fjords', state:'missing'}, {id:'deposits', state:'missing'}],
    resolution:{km_per_cell:53.2, columns:720, rows:360, divisor:1},
    counts:{before:{...counts, capes:925, fjord_cells:0}, after:counts,
      change:{cells_cut:699, land_taken_km2:1388504, cliff_cells:51, tallest_cliff_m:74.9,
        fjord_cells:9, deepest_fjord_m:377.9}},
    landforms:[{id:'platform', rgb:[232, 150, 86], cells:686}, {id:'ria', rgb:[1, 2, 3], cells:0}],
    inks:{remove:[232, 118, 74], add:[96, 156, 214]},
    controls:[{id:'wear', field:'coastal_erosion', min:0, max:2, step:0.05, value:0.6, preview:true},
      {id:'fjord_depth', field:'glacial_fjord_depth_m', min:0, max:1300, step:50, unit:'m',
        value:600, preview:false, unavailable:'none'}]};
  const controller = coastLab.create({
    document:{getElementById:id => controls[id], querySelectorAll:() => [],
      querySelector:() => null, createElement:tag => element(tag)},
    window:{devicePixelRatio:1, setTimeout:fn => fn(), clearTimeout(){}},
    state:{activeWorldId:'w1'}, escapeHtml:String,
    displayUnit:(kind, value) => `${value} ${kind}`,
    async requestConfirmation(options) { confirmations.push(options); return CONFIRM; },
    startJob(worldId, options) { jobs.push([worldId, options]); return true; },
    async fetch(url, options={}) {
      const body = options.body ? JSON.parse(options.body) : null;
      calls.push([url, body]);
      if (url.endsWith('/coast-lab')) return {ok:true, async json(){ return summary; }};
      if (url.endsWith('/try')) return {ok:true, async json(){ return {
        settings:{wear:1.2, fjord_depth:600}, world_settings:{wear:0.6, fjord_depth:600},
        resolution:{divisor:2, columns:360, rows:180}, report:{wear:{passes:3}},
        counts:{after:{...counts, capes:692}, change:summary.counts.change}, landforms:[]}; }};
      if (url.includes('/section?')) return {ok:true, async json(){ return {
        shore:{lat:59.75, lon:-1.75}, bearing_deg:63, toward:'north-east', sea_level_m:0,
        tidal_range_m:1.1, distance_km:[-10, 0, 10], before_m:[50, 20, -5],
        after_m:[50, -20, -25], marks:[{kind:'platform', from_km:0, to_km:10}],
        shore_moved_km:13.3}; }};
      return {ok:true, async json(){ return {label:'Coast: wave wear 0.6 → 1.2', changed:{},
        estimate:{text:'About 2–4 min on this machine, from its own rebuilds.'}}; }};
    },
  });
  controller.init();
"""


def test_the_window_and_the_picture_agree_on_where_a_click_falls():
    result = _run("""
      const world = coastLab.windowFor(1);
      const polar = coastLab.windowFor(4, {lat:80, lon:170});
      const point = coastLab.pointAt(polar, 0.25, 0.5);
      const back = coastLab.placeIn(polar, point.lat, point.lon);
      return {world, polar, point, back, outside:coastLab.placeIn(polar, -60, 0)};
    """)
    assert result["world"] == {"west": -180, "south": -90, "span_lon": 360, "span_lat": 180}
    # A window near the pole stays inside it, and wraps the date line.
    assert result["polar"]["south"] == 45 and result["polar"]["span_lon"] == 90
    assert result["polar"]["west"] == 125
    assert abs(result["back"]["fx"] - 0.25) < 1e-9 and abs(result["back"]["fy"] - 0.5) < 1e-9
    assert result["outside"] is None


def test_on_a_disc_the_window_is_a_square_of_its_plane_round_the_hub():
    result = _run("""
      const disc = {globe_radius_km: 871.723, rim_km: 1000};
      const whole = coastLab.windowFor(1, {lat: 0, lon: 0}, disc);
      const near = coastLab.windowFor(4, {lat: 70, lon: 90}, disc);
      const point = coastLab.pointAt(near, 0.3, 0.6);
      const back = coastLab.placeIn(near, point.lat, point.lon);
      const hub = coastLab.pointAt(whole, 0.5, 0.5);
      return {whole: {x: whole.x_km, y: whole.y_km, span: whole.span_km},
              near: {x: near.x_km, y: near.y_km, span: near.span_km}, back, hub};
    """)
    # The whole disc and a little past its rim, centred on the hub.
    assert result["whole"] == {"x": 0, "y": 0, "span": pytest.approx(2120)}
    assert result["hub"]["lat"] == pytest.approx(90)
    # Closer in, round the place asked for: 70° on the globe, a quarter turn
    # round, lies right of the hub on the map.
    assert result["near"]["span"] == pytest.approx(530)
    assert result["near"]["x"] > 250 and abs(result["near"]["y"]) < 1e-6
    assert result["back"]["fx"] == pytest.approx(0.3) and result["back"]["fy"] == pytest.approx(0.6)


def test_the_cross_section_draws_before_dashed_after_solid_and_the_sea():
    result = _run("""
      return coastLab.sectionSvg({distance_km:[-10, 0, 10], before_m:[50, 20, -5],
        after_m:[50, -20, -25], sea_level_m:0, tidal_range_m:2,
        marks:[{kind:'cliff', from_km:-10, to_km:0}]},
        {escapeHtml:String, displayUnit:(kind, value) => `${value} m`});
    """)
    for part in ("coast-section-before", "coast-section-after", "coast-section-sea",
                 "coast-section-tide", "coast-section-mark-cliff", "<title>Cliff</title>",
                 ">Inland<", ">Sea<"):
        assert part in result, part


def test_the_lab_owns_each_listener_once_and_disposes():
    result = _run("const CONFIRM = false;" + HARNESS + """
      controller.init();
      const added = changes.filter(row => row[0] === 'add').length;
      controller.dispose(); controller.dispose();
      const removed = changes.filter(row => row[0] === 'remove');
      return {added, removed:removed.length, same:removed.every(row => row[3]),
        initialized:controller.isInitialized()};
    """)
    assert result["added"] == result["removed"] > 10
    assert result["same"] is True and result["initialized"] is False


def test_what_happened_reads_the_world_and_says_what_it_was_built_before():
    result = _run("const CONFIRM = false;" + HARNESS + """
      await controller.load();
      return {calls, scale:controls['coast-lab-scale'].textContent,
        sources:controls['coast-lab-sources'].textContent,
        counts:controls['coast-lab-counts'].innerHTML,
        change:controls['coast-lab-change'].textContent,
        src:controls['coast-lab-depth'].src,
        legend:controls['coast-lab-legend'].children.map(item => item.children[1].textContent),
        fjord:controls['coast-lab-controls'].children[1].children[1].disabled};
    """)
    assert result["calls"][0][0] == "/api/worlds/w1/coast-lab"
    assert result["scale"] == ("At 53.2 distance-km per cell, single fjords and cays "
                               "are drawn in closer maps.")
    assert result["sources"].count("This world was built before") == 1
    assert "wave wear, fjord depths, and coastal deposition" in result["sources"]
    assert "<td>925</td><td>807</td>" in result["counts"]
    assert "699 shore cells" in result["change"] and "9 fjord cells" in result["change"]
    assert result["src"].startswith("/api/worlds/w1/coast-lab/image?mode=saved&sea_level=0")
    assert "overlay=change" in result["src"] and "span_lon=360" in result["src"]
    assert result["legend"][2] == "Ground the sea took"
    # No outlet glacier reached the sea: the fjord depth cannot be tried.
    assert result["fjord"] is True


def test_a_tried_coast_is_confirmed_with_its_estimate_then_rebuilt():
    result = _run("const CONFIRM = true;" + HARNESS + """
      await controller.load();
      controls['coast-lab-controls'].handlers.input({target:{closest:() => (
        {dataset:{coastControl:'wear'}, value:'1.2'})}});
      await controller.try();
      const shown = !controls['btn-coast-lab-apply'].classList.contains('hidden');
      const table = controls['coast-lab-counts'].innerHTML;
      const note = controls['coast-lab-counts-note'].textContent;
      await controller.apply();
      return {calls, confirmations, jobs, shown, counts:table, note,
        status:controls['coast-lab-status'].textContent,
        hiddenAfter:controls['btn-coast-lab-apply'].classList.contains('hidden')};
    """)
    posted = [call for call in result["calls"] if call[1] is not None]
    assert posted[0] == ["/api/worlds/w1/coast-lab/try",
                         {"settings": {"wear": 1.2, "fjord_depth": 600}, "divisor": 1}]
    assert result["shown"] is True and "Tried" in result["counts"]
    assert "approximate" in result["note"] and "2 times coarser" in result["note"]
    # Only what differs from the world is applied: previewed, then started.
    assert [call[1] for call in posted[1:]] == [
        {"settings": {"wear": 1.2}, "preview": True}, {"settings": {"wear": 1.2}}]
    [asked] = result["confirmations"]
    assert asked["confirmLabel"] == "Apply and rebuild"
    assert "About 2–4 min" in asked["description"] and "restore point" in asked["description"]
    [[world, options]] = result["jobs"]
    assert world == "w1" and options["kind"] == "coast"
    assert result["hiddenAfter"] is True
    assert result["status"] == "Rebuilding: Coast: wave wear 0.6 → 1.2."


def test_a_declined_apply_never_starts_a_rebuild_and_a_click_asks_for_a_section():
    result = _run("const CONFIRM = false;" + HARNESS + """
      await controller.load();
      controls['coast-lab-controls'].handlers.input({target:{closest:() => (
        {dataset:{coastControl:'wear'}, value:'1.2'})}});
      await controller.try();
      await controller.apply();
      const afterDecline = calls.length;
      controls['coast-lab-depth'].handlers.click({clientX:180, clientY:45});
      await new Promise(resolve => setTimeout(resolve, 0));
      await new Promise(resolve => setTimeout(resolve, 0));
      return {afterDecline, jobs, section:calls[calls.length - 1][0],
        drawn:controls['coast-lab-section'].innerHTML};
    """)
    assert result["jobs"] == []
    assert "/coast-lab/section?mode=try" in result["section"]
    assert "lat=45" in result["section"] and "lon=0" in result["section"]
    assert "coast-section-after" in result["drawn"]
    assert "toward the north-east" in result["drawn"]
    assert "moved 13.3 distance-km inland" in result["drawn"]


def test_editing_or_leaving_a_running_try_cannot_publish_the_old_coast():
    result = _run("const CONFIRM = true;" + HARNESS + """
      await controller.load();
      const input = value => controls['coast-lab-controls'].handlers.input({
        target:{closest:() => ({dataset:{coastControl:'wear'}, value})}});
      input('1.2');
      const pending = controller.try();
      input('1.5');
      await pending;
      await controller.apply();
      const stale = controller.state().tried;
      const another = controller.try();
      controller.setMode('saved');
      await another;
      return {stale, mode:controller.state().mode, jobs, confirmations};
    """)
    assert result == {"stale": False, "mode": "saved", "jobs": [], "confirmations": []}


def test_zoom_and_sections_read_the_displayed_try_until_new_settings_are_tried():
    result = _run("const CONFIRM = true;" + HARNESS + """
      await controller.load();
      const input = value => controls['coast-lab-controls'].handlers.input({
        target:{closest:() => ({dataset:{coastControl:'wear'}, value})}});
      controls['coast-lab-divisor'].handlers.change({target:{value:'2'}});
      input('1.2');
      await controller.try();
      input('1.7');
      controls['coast-lab-divisor'].handlers.change({target:{value:'4'}});
      await controller.section(12, 20);
      await controller.apply();
      return {section:calls.find(([url]) => url.includes('/section?'))[0], jobs, confirmations};
    """)
    assert "wear=1.2" in result["section"] and "divisor=2" in result["section"]
    assert result["jobs"] == [] and result["confirmations"] == []


def test_a_flat_world_explains_the_unavailable_read_without_requesting_a_picture_or_try():
    result = _run("const CONFIRM = true;" + HARNESS + """
      for (const key of Object.keys(summary)) delete summary[key];
      Object.assign(summary, {available:false, flat_world:true, reason:'Not on flat worlds yet'});
      await controller.load();
      await controller.try();
      return {status:controls['coast-lab-status'].textContent,
        picture:controls['coast-lab-depth'].src, calls:calls.map(([url]) => url)};
    """)
    assert result == {"status": "Not on flat worlds yet", "picture": "",
                      "calls": ["/api/worlds/w1/coast-lab"]}

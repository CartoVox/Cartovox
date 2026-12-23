"""Living History in the browser: the political map of any year from keyframes, drawn without the server."""

import json
import shutil
import subprocess
import textwrap
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
NODE = shutil.which("node")

pytestmark = pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")

#: Four parcels in a row; two realms; the second takes the third parcel in
#: year 12 and loses it to a newcomer (realm 2) in year 60.
ERAS = {
    "key": "k", "start_year": 0, "end_year": 99,
    "geometry": {"shape": [2, 4], "parcels": [
        [[[-180, 90], [-90, 90], [-90, 0], [-180, 0]]],
        [[[-90, 90], [0, 90], [0, 0], [-90, 0]]],
        [[[0, 90], [90, 90], [90, 0], [0, 0]]],
        [[[90, 90], [180, 90], [180, 0], [90, 0]]],
    ], "edges": [[0, 1, [[[-90, 90], [-90, 0]]]], [1, 2, [[[0, 90], [0, 0]]]], [2, 3, [[[90, 90], [90, 0]]]]]},
    "centres": [[-135, 45, 100], [-45, 45, 100], [45, 45, 100], [135, 45, 100]],
    "realms": [{"name": "West", "colour": "#aa3344"}, {"name": "East", "colour": "#3344aa"},
               {"name": "Kesh <new>", "colour": "#33aa44"}],
    "owners": {"initial": [0, 0, 1, 1],
               "keyframes": [{"year": 0, "owner": [0, 0, 1, 1]}, {"year": 50, "owner": [0, 1, 1, 1]}],
               "changes": [[12, 1, 1], [60, 2, 2]]},
    "capitals": [[0, 0, 0], [0, 1, 3], [60, 2, 2]],
    "towns": [{"id": "t1", "name": "Aghdum", "names": [[None, "Aghdum"], [30, "Maraone"]], "lon": 10, "lat": 40,
               "founded": None, "ended": 80, "history": [[30, "renamed", "Maraone"]]}],
    "roads": [{"name": "The West Road", "year": 20, "line": [[-135, 45], [-45, 45]]}],
}


def _run(script):
    module = (WEB / "chronicle-history.js").as_posix()
    source = textwrap.dedent(f"""
        const history = require({json.dumps(module)});
        const eras = {json.dumps(ERAS)};
        const result = (() => {{ {script} }})();
        Promise.resolve(result).then(value => process.stdout.write(JSON.stringify(value)));
    """)
    done = subprocess.run([NODE, "-e", source], capture_output=True, text=True, timeout=60, cwd=ROOT)
    if done.returncode != 0:
        raise AssertionError(done.stderr.strip() or "node failed")
    return json.loads(done.stdout)


def test_the_owners_of_any_year_come_from_the_keyframe_before_it_and_the_changes_since():
    result = _run("""
        return [0, 11, 12, 49, 50, 59, 60, 99].map(year => history.ownersAt(eras.owners, year));
    """)
    assert result == [[0, 0, 1, 1], [0, 0, 1, 1], [0, 1, 1, 1], [0, 1, 1, 1], [0, 1, 1, 1],
                      [0, 1, 1, 1], [0, 1, 2, 1], [0, 1, 2, 1]]


def test_towns_keep_the_name_and_the_fate_they_had_that_year():
    result = _run("""
        return [10, 30, 80].map(year => history.townsAt(eras.towns, year)[0]);
    """)
    assert [row["name"] for row in result] == ["Aghdum", "Maraone", "Maraone"]
    assert [row["ended"] for row in result] == [False, False, True]


def test_the_political_map_of_a_year_fills_realms_and_draws_only_borders_between_them():
    result = _run("""
        const annotations = require('./web/map-annotations.js');
        const at = year => history.politicalMarkup(eras, year, {annotations});
        return {before: at(5), after: at(70), outside: at(150),
                capitals: [...history.capitalsAt(eras.capitals, 70).entries()]};
    """)
    before, after = result["before"], result["after"]
    assert before.count('fill="#') == 2 and after.count('fill="#') == 3
    assert 'data-year="70"' in after and "Kesh &lt;new&gt;" in after
    assert "The West Road" in after and "The West Road" not in before
    assert result["outside"] == ""
    # Year 5: West|West|East|East -> one border, at lon 0 (x = 500 of 1000).
    border = before.split('class="history-borders" d="')[1].split('"')[0]
    assert border.startswith("M500.0,0.0")
    assert result["capitals"] == [[0, 0], [1, 3], [2, 2]]


def test_the_controller_loads_a_run_and_asks_the_tracer_with_the_scrubbed_year():
    result = _run("""
        const asked = [];
        const answers = {
          '/api/worlds/w/history': {has_run: true, pins: [], pin_kinds: [], realms: [], settlements: [],
                                    params: {span: 100, tempo: 'steady', start_year: 0}, stale: []},
          '/api/worlds/w/history/eras': eras,
        };
        const fetch = async url => {
          asked.push(url);
          const key = url.split('?')[0];
          const body = answers[key] || {found: true, year: 70, border: {a: {name: 'West'}, b: {name: 'East'}},
                                        steps: [], origin: 'At the start', geography: {text: 'The line itself'},
                                        edge: [[[-90, 90], [-90, 0]]]};
          return {ok: true, status: 200, json: async () => body};
        };
        const state = {activeWorldId: 'w'};
        let loaded = 0;
        const controller = history.create({document: {}, state, fetch,
          annotations: require('./web/map-annotations.js'), onLoad: () => { loaded += 1; }});
        return controller.load().then(async () => {
          const range = controller.range();
          const drawn = controller.markup(70);
          await controller.trace(10.5, 20.25, 70);
          const traced = controller.markup(70);
          return {asked, range, active: controller.active(70), outside: controller.active(120),
                  drawn: drawn.includes('history-political'), edge: traced.includes('history-why-edge'), loaded};
        });
    """)
    assert result["asked"][:2] == ["/api/worlds/w/history", "/api/worlds/w/history/eras"]
    assert result["asked"][2] == "/api/worlds/w/history/why?lon=10.500&lat=20.250&year=70"
    assert result["range"] == {"min": 0, "max": 99}
    assert result["active"] is True and result["outside"] is False
    assert result["drawn"] and result["edge"] and result["loaded"] == 1


def test_the_chronicle_loads_the_history_module_before_itself():
    index = (WEB / "index.html").read_text(encoding="utf-8")
    assert index.index('src="chronicle-history.js"') < index.index('src="chronicle.js"')


@pytest.mark.parametrize("outcome", ["completed", "cancelled", "failed"])
def test_run_keeps_its_world_active_through_the_completed_readbacks(outcome):
    result = _run("""
      return (async () => {
        const world = {activeWorldId: 'one'};
        const timers = [], steps = [];
        let finishHistory, finishChronicle;
        const blockedHistory = new Promise(resolve => { finishHistory = resolve; });
        const blockedChronicle = new Promise(resolve => { finishChronicle = resolve; });
        const answer = value => ({ok: true, json: async () => value});
        const controller = history.create({
          state: world,
          document: {getElementById: () => null},
          setTimeout: callback => timers.push(callback),
          fetch: async (url) => {
            if (url.startsWith('/api/generate/status')) {
              return answer({kind: 'living_history', status: OUTCOME});
            }
            if (url.endsWith('/history/run')) return answer({status:'started'});
            if (url.endsWith('/history/eras')) return answer(eras);
            if (url.endsWith('/history')) {
              steps.push(['started history read', controller.running()]);
              await blockedHistory;
              return answer({has_run: true});
            }
            throw new Error(url);
          },
          onRun: async () => {
            steps.push(['started chronicle read', controller.running()]);
            await blockedChronicle;
            steps.push(['finished chronicle read', controller.running()]);
          },
          redraw: () => steps.push(['redraw', controller.running()]),
        });
        await controller.run();
        steps.push(['queued', controller.running()]);
        world.activeWorldId = 'another';
        steps.push(['other world', controller.running()]);
        world.activeWorldId = 'one';
        const finishing = timers.shift()();
        finishHistory();
        finishChronicle();
        await finishing;
        steps.push(['settled', controller.running()]);
        return steps;
      })();
    """.replace("OUTCOME", json.dumps(outcome)))
    assert result[:2] == [["queued", True], ["other world", False]]
    if outcome == "completed":
        assert result[2:-2] == [
            ["started history read", True], ["redraw", True],
            ["started chronicle read", True], ["finished chronicle read", True],
        ]
    else:
        assert result[2:-2] == []
    assert result[-2:] == [["redraw", False], ["settled", False]]


@pytest.mark.parametrize("waiting_for_status", [False, True])
def test_disposed_poll_cannot_clear_a_new_worlds_run(waiting_for_status):
    result = _run("""
      return (async () => {
        const world = {activeWorldId: 'before'};
        const timers = [];
        let releaseStatus;
        let statusRequests = 0;
        const blockedStatus = new Promise(resolve => { releaseStatus = resolve; });
        const answer = value => ({ok: true, json: async () => value});
        const controller = history.create({
          state: world,
          document: {getElementById: () => null},
          setTimeout: callback => timers.push(callback),
          fetch: async url => {
            if (url.endsWith('/history/run')) return answer({status:'started'});
            if (url.startsWith('/api/generate/status')) {
              statusRequests++;
              await blockedStatus;
              return answer({kind:'living_history', status:'cancelled'});
            }
            throw new Error(url);
          },
        });
        await controller.run();
        const oldPoll = timers.shift();
        const oldAnswer = WAITING ? oldPoll() : null;
        controller.dispose();
        const disposed = controller.running();
        world.activeWorldId = 'after';
        await controller.run();
        releaseStatus();
        await (oldAnswer || oldPoll());
        return {disposed, newRun:controller.running(), queued:timers.length, statusRequests};
      })();
    """.replace("WAITING", json.dumps(waiting_for_status)))
    assert result == {"disposed": False, "newRun": True, "queued": 1,
                      "statusRequests": int(waiting_for_status)}


def test_realm_names_do_not_lie_over_one_another():
    """Two capitals side by side: the larger realm keeps the spot, the next goes a line up or down."""
    result = _run("""
        const close = {...eras, centres: eras.centres.map(([, , area], at) => [at * 2, 45, area - at])};
        const markup = history.politicalMarkup(close, 70, {annotations: require('./web/map-annotations.js')});
        return [...markup.matchAll(/history-realm-label" x="([\\d.]+)" y="([\\d.]+)">([^<]*)/g)]
          .map(match => ({x: Number(match[1]), y: Number(match[2]), half: match[3].length * 2.8}));
    """)
    assert len(result) == 3
    for i, one in enumerate(result):
        for other in result[i + 1:]:
            assert abs(one["x"] - other["x"]) >= one["half"] + other["half"] or abs(one["y"] - other["y"]) >= 12


def test_reading_a_history_older_than_its_world_says_so():
    """A place renamed since the run keeps its old name in the run's events: Read tells why."""
    result = _run("""
        const nodes = {};
        const node = id => nodes[id] ??= {textContent: '', hidden: null,
          classList: {toggle(name, on) { if (name === 'hidden') nodes[id].hidden = on; }, contains() { return false; }}};
        const wanted = ['chronicle-stale-note', 'chronicle-stale-text'];
        const document = {getElementById: id => (wanted.includes(id) ? node(id) : null), activeElement: null};
        const read = async stale => {
          const fetch = async url => ({ok: true, status: 200, json: async () => (url.includes('/eras') ? eras
            : {has_run: true, pins: [], pin_kinds: [], realms: [], settlements: [], stale,
               params: {span: 100, tempo: 'steady', start_year: 0}})});
          await history.create({document, state: {activeWorldId: 'w'}, fetch,
            annotations: require('./web/map-annotations.js')}).load();
          return [node('chronicle-stale-note').hidden, node('chronicle-stale-text').textContent];
        };
        return read([]).then(async fresh => ({fresh, old: await read(['world'])}));
    """)
    assert result["fresh"] == [True, ""]
    assert result["old"] == [False, "Out of date: the world changed since this run. Run it again to update."]

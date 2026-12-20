"""The app's reopen of the last world at launch is quiet (owner, 1.0.1).

It still opens in the background for speed, but says nothing -- no "Still
opening" notice, no bar, no failure -- while the author is in Create, Write,
the title screen or the Library. Choosing that world while it opens shows
its loading state there; one that finished meanwhile opens at once; choosing
another world leaves the background one silent; a failure waits until the
author chooses that world.
"""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
STATES = ROOT / "web" / "interaction-state.js"
LIBRARY = ROOT / "web" / "app-library.js"
NODE = shutil.which("node")

pytestmark = pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")

HARNESS = """
const shown = [];
function makeNode() {
  const values = new Set();
  return {attrs: {}, children: [], style: {removeProperty() {}}, dataset: {},
    classList: {add: v => values.add(v), remove: v => values.delete(v),
                toggle(v, f) { f ? values.add(v) : values.delete(v); }, contains: v => values.has(v)},
    setAttribute(name, value) { this.attrs[name] = value; },
    appendChild(child) { this.children.push(child); },
    querySelector() { return null; },
    remove() { if (shown.includes(this)) shown.splice(shown.indexOf(this), 1); },
    set innerHTML(html) { this.html = html; shown.push(this); }};
}
const doc = {body: makeNode(), createElement: makeNode, getElementById: () => null,
             querySelectorAll: () => [], addEventListener() {}};
globalThis.window = globalThis;
globalThis.document = doc;
globalThis.localStorage = {setItem() {}, getItem: () => null, removeItem() {}};
const states = require(%(states)s);
globalThis.AtlasInteractionState = states;
const library = require(%(library)s);
require(%(opening)s);

const realNow = Date.now;
let offset = 0;
Date.now = () => realNow() + offset;
const wait = ms => new Promise(resolve => setTimeout(resolve, ms));
const notices = () => shown.map(row => (row.html.match(/<strong[^>]*>([^<]*)</) || [])[1]);
const barUp = () => doc.body.classList.contains('app-is-working');
// Jump the clock past the notice's wait and let one tick see it.
const later = async () => { offset += 7000; await wait(1150); };

// Every call answers nothing and accepts anything; never a thenable.
function anything() {
  const fn = function () { return undefined; };
  return new Proxy(fn, {get: (target, key) => (key === 'then' ? undefined : anything()),
                        apply: () => undefined});
}
function stubs(own) {
  return new Proxy(own, {get: (target, key) => (key in target ? target[key] : key === 'then' ? undefined : anything())});
}

// Each request waits until the test answers it; an aborted one rejects.
const requests = [];
globalThis.fetch = (url, init = {}) => new Promise((resolve, reject) => {
  const request = {url: String(url), resolve, reject};
  requests.push(request);
  init.signal?.addEventListener('abort', () => reject(new DOMException('aborted', 'AbortError')));
});
const answer = (prefix, ok, body) => {
  for (const request of requests.filter(row => row.url.startsWith(prefix) && !row.done)) {
    request.done = true;
    request.resolve({ok, json: async () => body});
  }
};

function makeApp() {
  const announced = [];
  const tabs = [];
  const state = {savedWorlds: [{id: 'w1', name: 'World One'}, {id: 'w2', name: 'World Two'}],
                 activeWorldId: null, primaryNavigationRevision: 0};
  const actions = stubs({
    trackWork: (task, options) => states.track(doc, task, options),
    announceInteraction: (kind, title) => { announced.push(title); },
    switchTab: tab => { tabs.push(tab); },
  });
  const elements = stubs({worldDashboard: null});
  for (const key of ['activeWorldTitle', 'headerSeedInput', 'activeWorldBadge']) elements[key] = makeNode();
  const app = library.create({Formatting: {}, actions, elements, services: stubs({}), state});
  return {app, state, announced, tabs};
}
const head = (id, name) => ({id, name, seed: 1, ready: true});
"""

SCENARIOS = {
    # Quiet while loading; choosing it mid-load shows its bar and notice.
    "join": """
const {app, announced} = makeApp();
const open = app.loadWorldIntoStudio('w1', {restoreTab: false, fresh: true, quiet: true});
await wait(700);
await later();
const quiet = {notices: notices(), bar: barUp()};
const chosen = app.loadWorldIntoStudio('w1', {fresh: true});
await wait(700);
const barAfter = barUp();
await later();
const revealed = notices();
answer('/api/worlds/w1', false, {error: 'Broken world'});
await Promise.all([open, chosen]);
return {quiet, barAfter, revealed, announced};
""",
    # Choosing another world: the background one never shows anything.
    "other": """
const {app, announced, tabs} = makeApp();
const open = app.loadWorldIntoStudio('w1', {restoreTab: false, fresh: true, quiet: true});
await wait(50);
const other = app.loadWorldIntoStudio('w2', {fresh: true});
await later();
const during = notices();
answer('/api/worlds/w2', false, {error: 'Also broken'});
// The superseded open waits for the one that took over.
await Promise.all([open, other]);
app.revealQuietOpen();
return {during, announced, tabs};
""",
    # A failure out of sight is said only when the author chooses that world.
    "failure_deferred": """
const {app, announced} = makeApp();
const open = app.loadWorldIntoStudio('w1', {restoreTab: false, fresh: true, quiet: true});
await wait(20);
answer('/api/worlds/w1', false, {error: 'Broken world'});
await open;
const before = announced.slice();
const said = app.revealQuietOpen();
const saidAgain = app.revealQuietOpen();
return {before, said, saidAgain, announced, notices: notices()};
""",
    # A quiet failure is old news once another world is asked for.
    "failure_superseded": """
const {app, announced} = makeApp();
const open = app.loadWorldIntoStudio('w1', {restoreTab: false, fresh: true, quiet: true});
await wait(20);
answer('/api/worlds/w1', false, {error: 'Broken world'});
await open;
const other = app.loadWorldIntoStudio('w2', {fresh: true});
await wait(20);
const said = app.revealQuietOpen();
answer('/api/worlds/w2', true, head('w2', 'World Two'));
answer('/api/worlds/w2/maps', true, {});
await other;
return {said, announced};
""",
    # Finished meanwhile: choosing it opens at once, without reading it again.
    "ready": """
const {app, announced, tabs, state} = makeApp();
const open = app.loadWorldIntoStudio('w1', {restoreTab: false, fresh: true, quiet: true});
await wait(20);
answer('/api/worlds/w1', true, head('w1', 'World One'));
answer('/api/worlds/w1/maps', true, {});
await open;
const quietWhileHidden = state.quietWorldId;
const asked = requests.length;
const tabsBefore = tabs.slice();
await app.loadWorldIntoStudio('w1', {fresh: true});
return {active: state.activeWorldId, asked, after: requests.length, tabsBefore, tabs,
        announced, notices: notices(), bar: barUp(), quietWhileHidden, quietAfter: state.quietWorldId};
""",
    # The fetch wrapper's bar: a quiet request raises it only once revealed.
    "requests": """
const controller = new AbortController();
const handle = states.quietWork({signal: controller.signal, paths: ['/api/worlds/w1']});
const covers = {
  bySignal: states.quietRequest(new URL('http://x/api/other'), {signal: controller.signal}) === handle,
  byPath: states.quietRequest(new URL('http://x/api/worlds/w1/maps'), {}) === handle,
  exact: states.quietRequest(new URL('http://x/api/worlds/w1'), {}) === handle,
  notSibling: states.quietRequest(new URL('http://x/api/worlds/w12/maps'), {}) === null,
  notOther: states.quietRequest(new URL('http://x/api/settings'), {}) === null,
};
const end = states.activity(doc, {quiet: handle});
await wait(700);
const quietBar = barUp();
handle.reveal();
await wait(700);
const revealedBar = barUp();
end();
const afterEnd = barUp();
const gone = states.quietRequest(new URL('http://x/api/worlds/w1'), {}) === null;
return {covers, quietBar, revealedBar, afterEnd, gone};
""",
}


def _run(name):
    script = HARNESS % {"states": json.dumps(str(STATES)), "library": json.dumps(str(LIBRARY)),
                        "opening": json.dumps(str(ROOT / "web" / "world-opening.js"))}
    script += "(async () => {\n" + SCENARIOS[name] + "\n})().then(found => {"
    script += " process.stdout.write(JSON.stringify(found)); process.exit(0); })"
    script += ".catch(error => { process.stderr.write(String(error.stack)); process.exit(1); });"
    result = subprocess.run([NODE, "-e", script], capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def test_the_launch_reopen_shows_nothing_until_that_world_is_chosen():
    found = _run("join")
    assert found["quiet"] == {"notices": [], "bar": False}
    # Chosen mid-load: its bar and its own "Still opening" notice appear.
    assert found["barAfter"] is True
    assert found["revealed"] == ["Still opening World One"]
    # Once chosen, its failure is said as any open's would be.
    assert found["announced"] == ["Could not open World One"]


def test_choosing_another_world_leaves_the_background_one_silent():
    found = _run("other")
    assert "Still opening World One" not in found["during"]
    assert found["during"] == ["Still opening World Two"]
    assert found["announced"] == ["Could not open World Two"]
    assert found["tabs"] == []


def test_a_failed_background_open_waits_for_the_author_to_choose_it():
    found = _run("failure_deferred")
    assert found["before"] == []
    assert found["said"] is True and found["saidAgain"] is False
    assert found["announced"] == ["Could not open World One"]


def test_a_background_failure_is_dropped_when_another_world_is_opened():
    found = _run("failure_superseded")
    assert found["said"] is False
    assert found["announced"] == []


def test_a_background_open_that_finished_opens_at_once():
    found = _run("ready")
    assert found["active"] == "w1"
    assert found["tabsBefore"] == []
    assert found["tabs"] == ["studio"]
    # No second read of the world.
    assert found["after"] == found["asked"]
    assert found["announced"] == [] and found["notices"] == [] and found["bar"] is False
    # The world chip leaves the world unnamed until it is chosen (atlas-command.js).
    assert found["quietWhileHidden"] == "w1"
    assert found["quietAfter"] is None


def test_quiet_requests_raise_the_bar_only_once_revealed():
    found = _run("requests")
    assert all(found["covers"].values()), found["covers"]
    assert found["quietBar"] is False
    assert found["revealedBar"] is True
    assert found["afterEnd"] is False
    assert found["gone"] is True

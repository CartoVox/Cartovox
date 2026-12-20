"""Behavior-preserving persistent generation-job domain extraction."""

import json
import shutil
import subprocess
import textwrap
from pathlib import Path

import pytest

from app_composition_probe import run_app_section


ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
NODE = shutil.which("node")


def _run_module(script):
    module = (WEB / "generation-jobs.js").as_posix()
    source = textwrap.dedent(f"""
        const jobs = require({json.dumps(module)});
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


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_generation_job_lifecycle_registers_once_and_disposes_every_listener():
    result = _run_module("""
        const changes = [];
        const controls = {};
        for (const id of ['btn-dock-details', 'btn-dock-open',
                          'btn-dock-dismiss', 'btn-work-elsewhere']) {
          controls[id] = {
            addEventListener(type) { changes.push(['add', id, type]); },
            removeEventListener(type) { changes.push(['remove', id, type]); },
          };
        }
        const controller = jobs.create({
          document: {getElementById: id => controls[id] || null},
          state: {}, fetch: async () => ({ok: false}),
        });
        const first = controller.init();
        const second = controller.init();
        controller.dispose();
        controller.dispose();
        return {
          same: first === controller && second === controller,
          lifecycle: ['init', 'render', 'dispose'].every(
            name => typeof controller[name] === 'function'),
          changes,
        };
    """)
    assert result == {
        "same": True,
        "lifecycle": True,
        "changes": [
            ["add", "btn-dock-details", "click"],
            ["add", "btn-dock-open", "click"],
            ["add", "btn-dock-dismiss", "click"],
            ["add", "btn-work-elsewhere", "click"],
            ["remove", "btn-dock-details", "click"],
            ["remove", "btn-dock-open", "click"],
            ["remove", "btn-dock-dismiss", "click"],
            ["remove", "btn-work-elsewhere", "click"],
        ],
    }


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_running_job_render_preserves_progress_copy_and_narrow_conflicts():
    result = _run_module("""
        function classes() {
          const values = new Set(['hidden']);
          return {
            add: value => values.add(value),
            remove: value => values.delete(value),
            toggle(value, force) { force ? values.add(value) : values.delete(value); },
            values: () => [...values].sort(),
          };
        }
        function node() {
          return {classList: classes(), dataset: {}, style: {}, textContent: ''};
        }
        const ids = {};
        for (const id of ['generation-dock', 'dock-title', 'dock-step',
                          'dock-clock', 'dock-progress-bar', 'dock-spinner',
                          'btn-dock-open', 'btn-dock-details',
                          'btn-dock-dismiss', 'dock-reassurance',
                          'btn-generate-full',
                          'btn-quick-preview']) ids[id] = node();
        const body = node();
        const disabled = [];
        const views = [];
        const controller = jobs.create({
          document: {getElementById: id => ids[id] || null}, body,
          state: {}, fetch: async () => ({ok: false}),
          interactionState: {
            estimateConfidence: () => 'medium',
            setDisabled: (control, value) => disabled.push(value),
          },
          onRender: view => views.push(view),
        });
        controller.render({
          world_id: 'world_test', status: 'running', progress: 42,
          current_step: 'Hydrology', elapsed: 125, eta: 60,
        });
        return {
          title: ids['dock-title'].textContent,
          step: ids['dock-step'].textContent,
          clock: ids['dock-clock'].textContent,
          width: ids['dock-progress-bar'].style.width,
          state: ids['generation-dock'].dataset.interactionState,
          body: body.classList.values(),
          conflicts: [...disabled],
          view: (controller.hide(), views),
        };
    """)
    view = result.pop("view")
    assert result == {
        "title": "Building your world",
        "step": "Hydrology",
        "clock": "42% · 2m 05s · about 1m 00s left · a fair guess",
        "width": "42%",
        "state": "loading",
        "body": ["has-generation-dock", "hidden"],
        "conflicts": [True, True],
    }
    # The same view, for Create's Build sheet; hiding the dock clears it.
    assert view == [{
        "state": "loading", "title": "Building your world", "step": "Hydrology",
        "clock": "42% · 2m 05s · about 1m 00s left · a fair guess",
        "percent": 42, "canOpen": False, "openLabel": view[0]["openLabel"],
        # No picture yet: the build has not reached a stage that draws one.
        "preview": None,
    }, None]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_finished_job_does_not_repeat_its_title_as_its_last_step():
    result = _run_module("""
        function node() {
          const values = new Set();
          return {classList: {add: v => values.add(v), remove: v => values.delete(v),
                              toggle(v, f) { f ? values.add(v) : values.delete(v); }},
                  dataset: {}, style: {}, textContent: ''};
        }
        const ids = {};
        for (const id of ['generation-dock', 'dock-title', 'dock-step', 'dock-clock',
                          'dock-progress-bar', 'dock-spinner', 'btn-dock-open',
                          'btn-dock-details', 'btn-dock-dismiss', 'dock-reassurance']) ids[id] = node();
        const controller = jobs.create({
          document: {getElementById: id => ids[id] || null}, body: node(),
          state: {}, fetch: async () => ({ok: false}),
        });
        const steps = [];
        for (const current_step of ['The continent map is ready', 'Kept 3 tiles at 13.3 km cells']) {
          controller.render({world_id: 'w', kind: 'continent_map', status: 'completed',
                             progress: 100, current_step, elapsed: 19});
          steps.push([ids['dock-title'].textContent, ids['dock-step'].textContent]);
        }
        return steps;
    """)
    assert result == [["Continent map ready", ""],
                      ["Continent map ready", "Kept 3 tiles at 13.3 km cells"]]


def test_generation_job_composition_forwards_callbacks_and_dock_commands():
    result = run_app_section("create-generation", """
      let context;window.AtlasGenerationJobs={create:next=>{context=next;return {};}};
      global.sessionStorage={};document.body={};
      const calls=[];services.generationRunnerDomain={presentJob:job=>calls.push(['present',job]),
        poll:(...args)=>calls.push(['reattach',...args])};
      services.createGenerationControlsDomain={renderRun:view=>calls.push(['view',view])};
      actions.pollGenerationLogs=(...args)=>calls.push(['reattach',...args]);
      section.composeGenerationJobsDomain();
      context.reattach('world-a',{kind:'update'});context.presentJob({id:'job'});context.onRender({percent:42});
      const forwarded=[];services.generationJobsDomain=new Proxy({}, {get:(_target,name)=>(...args)=>{
        forwarded.push([name,...args]);return name;
      }});
      for(const [name,args] of [['dockElements',[]],['hideDock',[]],['showDock',[{id:'job'}]],
        ['updateGenerationConflicts',[true]],['restoreGenerationState',[]],['setupGenerationDock',[]]]){
        await section[name](...args);
      }
      return {sameState:context.state===state,calls,forwarded};
    """)
    assert result["sameState"]
    assert result["calls"] == [
        ["reattach", "world-a", {"kind": "update"}],
        ["present", {"id": "job"}], ["view", {"percent": 42}],
    ]
    assert result["forwarded"] == [
        ["elements"], ["hide"], ["render", {"id": "job"}],
        ["updateConflicts", True], ["restore"], ["init"],
    ]


def test_generation_job_module_owns_reattachment_and_exact_conflicts():
    source = (WEB / "generation-jobs.js").read_text(encoding="utf-8")
    assert "request('/api/generate/active')" in source
    assert "context.reattach(running.world_id, { reattached: true, kind: running.kind })" in source
    block = source.split("const CONFLICTING_CONTROLS", 1)[1].split("]", 1)[0]
    for allowed in (
        "btn-generate-full", "btn-quick-preview",
    ):
        assert allowed in block
    for forbidden in ("btn-export", "btn-open-world", "btn-atlas"):
        assert forbidden not in block


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_dismissed_finished_notice_stays_dismissed_across_a_reload():
    result = _run_module("""
        function classes() {
          const values = new Set(['hidden']);
          return {
            add: value => values.add(value), remove: value => values.delete(value),
            toggle(value, force) { force ? values.add(value) : values.delete(value); },
            contains: value => values.has(value),
          };
        }
        const listeners = {};
        function node(id) {
          return {classList: classes(), dataset: {}, style: {}, textContent: '',
            addEventListener(type, handler) { listeners[id] = handler; },
            removeEventListener() {}};
        }
        const ids = {};
        for (const id of ['generation-dock', 'dock-title', 'dock-step', 'dock-clock',
                          'dock-progress-bar', 'dock-spinner', 'btn-dock-open',
                          'btn-dock-details', 'btn-dock-dismiss', 'dock-reassurance',
                          'btn-generate-full', 'btn-quick-preview']) ids[id] = node(id);
        const memory = new Map([['cartovox.lastJob', 'world_test']]);
        const sessionStorage = {getItem: key => memory.get(key) ?? null,
          setItem: (key, value) => memory.set(key, value), removeItem: key => memory.delete(key)};
        const finished = {world_id: 'world_test', status: 'completed', elapsed: 596.2};
        const controller = jobs.create({
          document: {getElementById: id => ids[id] || null}, body: node('body'),
          state: {}, sessionStorage,
          fetch: async () => ({ok: true, json: async () => ({running: [], finished: [finished]})}),
          interactionState: {estimateConfidence: () => 'medium', setDisabled() {}},
          switchTab() {}, openWorld() {},
        });
        controller.init();
        return (async () => {
          await controller.restore();
          const shownAfterReload = !ids['generation-dock'].classList.contains('hidden');
          const title = ids['dock-title'].textContent;
          listeners['btn-dock-dismiss']();
          const remembered = memory.get('cartovox.lastJob') ?? null;
          await controller.restore();
          const shownAgain = !ids['generation-dock'].classList.contains('hidden');
          return {shownAfterReload, remembered, shownAgain, title};
        })();
    """)
    assert result == {"shownAfterReload": True, "remembered": None, "shownAgain": False, "title": "Map saved"}


@pytest.mark.skipif(not NODE, reason="node is required")
def test_draft_job_restores_through_its_review_panel_not_a_missing_library_world():
    result = _run_module("""
      let attached = false;
      let dockReads = 0;
      const controller = jobs.create({
        document: {getElementById: () => {dockReads += 1; return null;}}, state: {},
        sessionStorage: {getItem: () => 'history_finished'},
        fetch: async () => ({ok: true, json: async () => ({running: [
          {world_id: 'world_draft', status: 'running', kind: 'rebuild_draft'},
          {world_id: 'world_names', status: 'running', kind: 'rebuild_accept'},
          {world_id: 'animation_test', status: 'running', kind: 'animation_export'},
          {world_id: 'history_test', status: 'running', kind: 'geologic_history'}
        ], finished: [
          {world_id: 'history_finished', status: 'completed', kind: 'geologic_history'}
        ]})}),
        reattach() {attached = true;}
      });
      return (async () => {await controller.restore(); return {attached, dockReads};})();
    """)
    assert result == {"attached": False, "dockReads": 0}


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_dock_says_when_a_run_has_gone_quiet_or_is_short_of_memory():
    result = _run_module("""
        function classes() {
          const values = new Set(['hidden']);
          return {add: v => values.add(v), remove: v => values.delete(v),
                  toggle(v, force) { force ? values.add(v) : values.delete(v); },
                  contains: v => values.has(v)};
        }
        const node = () => ({classList: classes(), dataset: {}, style: {}, textContent: ''});
        const ids = {};
        for (const id of ['generation-dock', 'dock-title', 'dock-step', 'dock-clock',
                          'dock-progress-bar', 'dock-spinner', 'btn-dock-open',
                          'btn-dock-details', 'btn-dock-dismiss', 'dock-reassurance']) ids[id] = node();
        const controller = jobs.create({document: {getElementById: id => ids[id] || null},
          body: node(), state: {}, fetch: async () => ({ok: false})});
        const line = ids['dock-reassurance'];
        const read = () => ({text: line.textContent, warning: line.classList.contains('is-warning')});
        const job = worker => ({world_id: 'w', status: 'running', progress: 40,
                                current_step: 'Climate', elapsed: 900, worker});
        controller.render(job({idle_seconds: 4, available_bytes: 20e9, total_bytes: 34e9}));
        const healthy = read();
        controller.render(job({idle_seconds: 600, available_bytes: 20e9, total_bytes: 34e9}));
        const quiet = read();
        controller.render(job({idle_seconds: 4, available_bytes: 0.3e9, total_bytes: 16e9}));
        const paging = read();
        controller.render(job({idle_seconds: 4, available_bytes: 20e9, total_bytes: 34e9}));
        return {healthy, quiet, paging, recovered: read()};
    """)
    assert result["healthy"]["warning"] is False
    assert result["healthy"]["text"].startswith("Keeps running while you work elsewhere")
    assert result["quiet"]["warning"] is True
    assert "Nothing has been reported for a while" in result["quiet"]["text"]
    assert "from Details" in result["quiet"]["text"]
    assert result["paging"]["warning"] is True and "paging" in result["paging"]["text"]
    assert result["recovered"] == result["healthy"]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_finished_large_map_is_downloaded_from_the_dock_not_opened_as_a_world():
    """Owner, Delta V16, on a disc: the export built the map and showed it
    in the app, with no way to download it. The dock said "Saved. Open it
    now, or later from the Library." beside Open the map."""
    result = _run_module("""
        function classes() {
          const values = new Set(['hidden']);
          return {add: v => values.add(v), remove: v => values.delete(v),
                  toggle(v, force) { force ? values.add(v) : values.delete(v); },
                  contains: v => values.has(v)};
        }
        const handlers = {};
        const node = id => ({classList: classes(), dataset: {}, style: {}, textContent: '',
          addEventListener: (type, fn) => { handlers[id] = fn; }, removeEventListener() {}});
        const ids = {};
        for (const id of ['generation-dock', 'dock-title', 'dock-step', 'dock-clock',
                          'dock-progress-bar', 'dock-spinner', 'btn-dock-open',
                          'btn-dock-details', 'btn-dock-dismiss', 'dock-reassurance']) ids[id] = node(id);
        const clicked = [];
        const opened = [];
        const doc = {getElementById: id => ids[id] || null, body: {appendChild() {}},
          createElement: () => ({click() { clicked.push({href: this.href, download: this.download}); },
                                 remove() {}})};
        const controller = jobs.create({document: doc, body: node('body'), state: {},
          fetch: async () => ({ok: false}), openWorld: id => opened.push(id),
          switchTab: tab => opened.push(tab)});
        controller.init();
        const file = {url: '/api/worlds/w/large-map/download?id=lm_0123456789abcdef',
                      name: 'w - Disc - Physical relief 4096 px.png'};
        controller.render({world_id: 'w', kind: 'large_map_export', status: 'completed',
                           progress: 100, elapsed: 30, outputs: {large_map: file}});
        const label = ids['btn-dock-open'].textContent;
        const tips = ['open','details','dismiss'].map(key => ids['btn-dock-' + key].dataset.tip);
        const says = ids['dock-reassurance'].textContent;
        handlers['btn-dock-open']();
        return {label, tips, says, clicked, opened,
                shown: !ids['generation-dock'].classList.contains('hidden')};
    """)
    assert result["label"] == "Download"
    assert result["tips"] == ["Save a local copy of the linked file.",
                              "Show the build steps, elapsed time and any warnings.",
                              "Hide this message without deleting any saved work."]
    assert result["says"] == "Download it here, or again from Export › Large map on the same map."
    assert result["clicked"] == [{"href": "/api/worlds/w/large-map/download?id=lm_0123456789abcdef",
                                  "download": "w - Disc - Physical relief 4096 px.png"}]
    # Nothing is opened, and the notice stays to download again.
    assert result["opened"] == [] and result["shown"] is True


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_dock_folds_to_one_line_and_remembers_it_for_the_session():
    """A twenty-minute build held the foot of the World map: the dock folds,
    the fold lasts the session, and the page keeps the dock's real height."""
    result = _run_module("""
        const handlers = {};
        const classes = new Set(['hidden']);
        const attrs = {};
        const root = {
          classList: {add: n => classes.add(n), remove: n => classes.delete(n),
            contains: n => classes.has(n),
            toggle(n, on) { on ? classes.add(n) : classes.delete(n); }},
          getBoundingClientRect: () => ({height: classes.has('is-collapsed') ? 40 : 118}),
        };
        const collapse = {
          setAttribute(name, value) { attrs[name] = value; },
          addEventListener(type, fn) { handlers[type] = fn; },
          removeEventListener() {},
        };
        const props = {};
        const body = {classList: {add() {}, remove() {}},
          style: {setProperty: (k, v) => { props[k] = v; }, removeProperty: k => { delete props[k]; }}};
        const store = new Map();
        const sessionStorage = {getItem: k => store.get(k) ?? null, setItem: (k, v) => store.set(k, v)};
        const controller = jobs.create({
          document: {getElementById: id => ({'generation-dock': root, 'btn-dock-collapse': collapse})[id] || null},
          body, state: {}, sessionStorage, fetch: async () => ({ok: false}),
        });
        controller.init();
        classes.delete('hidden');
        handlers.click();
        const folded = {collapsed: classes.has('is-collapsed'), expanded: attrs['aria-expanded'],
          stored: store.get('cartovox.jobDockCollapsed'), height: props['--generation-dock-h']};
        handlers.click();
        return {folded, unfolded: {collapsed: classes.has('is-collapsed'),
          expanded: attrs['aria-expanded'], height: props['--generation-dock-h']}};
    """)
    assert result == {
        "folded": {"collapsed": True, "expanded": "false",
                   "stored": "true", "height": "40px"},
        "unfolded": {"collapsed": False, "expanded": "true", "height": "118px"},
    }


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_queued_build_names_what_it_waits_behind_and_links_to_it():
    """The audit: a waiting build showed only an opaque job id with "elapsed
    0s". It names the work, its phase and its own wait, and links to it."""
    result = _run_module("""
        function classes() {
          const values = new Set(['hidden']);
          return {add: v => values.add(v), remove: v => values.delete(v),
                  toggle(v, force) { force ? values.add(v) : values.delete(v); },
                  contains: v => values.has(v)};
        }
        const listeners = {};
        const node = id => ({classList: classes(), dataset: {}, style: {}, textContent: '',
          addEventListener(type, handler) { listeners[id] = handler; }, removeEventListener() {}});
        const ids = {};
        for (const id of ['generation-dock', 'dock-title', 'dock-step', 'dock-clock',
                          'dock-progress-bar', 'dock-spinner', 'btn-dock-open',
                          'btn-dock-details', 'btn-dock-dismiss', 'dock-reassurance',
                          'btn-generation-queue-show']) ids[id] = node(id);
        const modal = node('modal'); modal.classList.remove('hidden');
        const tabs = [];
        const controller = jobs.create({document: {getElementById: id => ids[id] || null},
          body: node('body'), state: {}, fetch: async () => ({ok: false}),
          generationModal: modal, switchTab: tab => tabs.push(tab)});
        controller.init();
        controller.render({world_id: 'w', status: 'queued', progress: 0, elapsed: 0,
          current_step: 'Waiting for other work to finish',
          queue: {waited: 65, behind: {kind: 'candidate_search', id: '9f1c', completed: 482, budget: 512}}});
        const searchStep = ids['dock-step'].textContent, searchClock = ids['dock-clock'].textContent;
        const queuedTitle = ids['dock-title'].textContent;
        controller.render({world_id: 'w', status: 'queued', progress: 0, elapsed: 0,
          queue: {waited: 5, behind: {kind: 'generation', id: 'x', name: 'Vynatalan',
                                      step: 'Climate', progress: 30}}});
        const buildStep = ids['dock-step'].textContent;
        ids['btn-generation-queue-show'].dataset.queueShow = 'candidates';
        listeners['btn-generation-queue-show']({currentTarget: ids['btn-generation-queue-show']});
        return {searchStep, searchClock, buildStep, queuedTitle, tabs, modalHidden: modal.classList.contains('hidden')};
    """)
    # Queued, a build has not begun simulating: it is waiting to build.
    assert result["queuedTitle"] == "Waiting to build"
    assert result["searchStep"] == "Queued behind: the candidate search · 482 of 512 seeds checked"
    assert result["searchClock"].startswith("waiting 1m 05s")
    assert "9f1c" not in result["searchStep"] and "elapsed" not in result["searchClock"]
    assert result["buildStep"] == "Queued behind: Building your world (Vynatalan) · Climate · 30%"
    assert result["tabs"] == ["explorer"] and result["modalHidden"] is True


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_finished_continent_or_region_map_points_to_continents_and_regions():
    """A region map is kept with its world, not in the Library (Delta V16);
    a disc's map is a world of its own and keeps the Library line."""
    module = (WEB / "job-presentation.js").as_posix()
    script = (f"const p = require({json.dumps(module)});\n"
              "process.stdout.write(JSON.stringify([\n"
              "  p.describe({kind: 'region_map', status: 'completed'}),\n"
              "  p.describe({kind: 'continent_map', status: 'completed'}),\n"
              "  p.describe({kind: 'region_map', status: 'completed', subject: 'disc'})]));")
    region, continent, disc = json.loads(subprocess.run(
        [NODE, "-e", script], capture_output=True, text=True, check=True).stdout)
    for copy in (region, continent):
        assert copy["closer"] is True
        assert "Tools › Continents & regions" in copy["completed"]
    assert disc["closer"] is False
    generation = (WEB / "generation-jobs.js").read_text(encoding="utf-8")
    assert "copy.sheets || copy.closer || copy.file ? copy.completed" in generation


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_provisional_picture_reaches_the_dock_and_the_world_being_rebuilt():
    """world/live_preview.py frames: the dock shows each one, captioned as
    provisional; the World map shows it only over the world being rebuilt;
    a frame polled again is not asked for again; a finished build drops it."""
    presentation = json.dumps((WEB / "job-presentation.js").as_posix())
    result = _run_module("""
        globalThis.AtlasJobPresentation = require(%s);
        function classes() {
          const values = new Set(['hidden']);
          return {
            add: value => values.add(value),
            remove: value => values.delete(value),
            toggle(value, force) { force ? values.add(value) : values.delete(value); },
            contains: value => values.has(value),
          };
        }
        function node() {
          return {classList: classes(), dataset: {}, style: {}, textContent: '',
                  setAttribute() {}, addEventListener() {}};
        }
        function figure() {
          const parts = {img: {src: '', alt: '', getAttribute() { return this.src; }},
                         '[data-picture-label]': {textContent: ''},
                         '[data-picture-tag]': {textContent: ''},
                         '[data-picture-note]': {textContent: ''}};
          return {...node(), parts, querySelector: selector => parts[selector] || null};
        }
        const ids = {};
        for (const id of ['generation-dock', 'dock-title', 'dock-step',
                          'dock-clock', 'dock-progress-bar', 'dock-spinner',
                          'btn-dock-open', 'btn-dock-details',
                          'btn-dock-dismiss', 'dock-reassurance']) ids[id] = node();
        ids['dock-preview'] = figure();
        ids['map-build-preview'] = figure();
        const state = {activeWorldId: 'world_open'};
        const views = [];
        const controller = jobs.create({
          document: {getElementById: id => ids[id] || null}, body: node(),
          state, fetch: async () => ({ok: false}), onRender: view => views.push(view),
        });
        const frame = {stage: 'climate', file: 'previews/live-climate.png',
                       label: 'Rain and warmth', note: 'The first climate on the raw land.',
                       provisional: true, index: 2, count: 4};
        const job = {world_id: 'world_open', kind: 'resimulate', status: 'running',
                     progress: 30, live_preview: frame};
        controller.render(job);
        const dock = ids['dock-preview'];
        const map = ids['map-build-preview'];
        const first = dock.parts.img.src;
        const shown = {dock: !dock.classList.contains('hidden'),
                       map: !map.classList.contains('hidden'),
                       tag: dock.parts['[data-picture-tag]'].textContent,
                       label: map.parts['[data-picture-label]'].textContent,
                       alt: dock.parts.img.alt, view: views[0].preview.src === first};
        controller.render({...job, progress: 31});
        // The last stage keeps the picture before it under its own caption:
        // the same file, not asked for again (a rebuild removes its pictures
        // just before the job reads as completed).
        const now = Date.now;
        Date.now = () => now() + 1000;
        controller.render({...job, progress: 99, live_preview: {...frame, stage: 'map',
                           label: 'Towns, roads and names', index: 4}});
        const again = dock.parts.img.src === first
          && dock.parts['[data-picture-label]'].textContent === 'Towns, roads and names';
        Date.now = now;
        controller.render({...job, progress: 31});
        state.activeWorldId = 'another_world';
        controller.render({...job, progress: 32});
        const elsewhere = map.classList.contains('hidden') && !dock.classList.contains('hidden');
        controller.render({...job, status: 'completed', progress: 100});
        return {first, shown, again, elsewhere,
                done: dock.classList.contains('hidden') && map.classList.contains('hidden')};
    """ % presentation)
    assert result["first"].startswith("/api/worlds/world_open/file/previews/live-climate.png?frame=")
    assert result["shown"] == {
        "dock": True, "map": True, "tag": "Still taking shape",
        "label": "Rain and warmth", "alt": "Rain and warmth, drawn while the world builds",
        "view": True,
    }
    assert result["again"] and result["elsewhere"] and result["done"]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_background_atlas_drawing_is_one_quiet_line_with_details_on_demand():
    """Board item 45: the atlas drawn after a world opens held the foot of
    every workspace with two lines of engine talk. It is one plain line --
    "Drawing the atlas plates · 7 of 24" and how long -- the plate and its
    stage only behind it; a build keeps its full notice."""
    result = _run_module("""
        function node() {
          const values = new Set(['hidden']);
          return {classList: {add: v => values.add(v), remove: v => values.delete(v),
                              contains: v => values.has(v),
                              toggle(v, f) { f ? values.add(v) : values.delete(v); }},
                  dataset: {}, style: {}, textContent: ''};
        }
        const ids = {};
        for (const id of ['generation-dock', 'dock-title', 'dock-step', 'dock-clock',
                          'dock-progress-bar', 'dock-spinner', 'btn-dock-open',
                          'btn-dock-details', 'btn-dock-dismiss', 'dock-reassurance']) ids[id] = node();
        const text = {title: ''};
        ids['dock-title'].parentElement = text;
        const controller = jobs.create({
          document: {getElementById: id => ids[id] || null}, body: node(),
          state: {}, fetch: async () => ({ok: false}),
        });
        const read = () => ({title: ids['dock-title'].textContent, clock: ids['dock-clock'].textContent,
          quiet: ids['generation-dock'].classList.contains('is-quiet'),
          reassured: !ids['dock-reassurance'].classList.contains('hidden'), tip: text.title});
        controller.render({world_id: 'w', kind: 'atlas_deferred', status: 'running', progress: 29,
          current_step: 'Drawing the atlas plates · 7 of 24 — Aopara — stamping mountains, forests and towns',
          elapsed: 42, eta: 61, eta_confidence: 'medium'});
        const atlas = read();
        controller.render({world_id: 'w', kind: 'generation', status: 'running', progress: 42,
          current_step: 'Hydrology', elapsed: 125, eta: 60});
        const build = read();
        return {atlas, build};
    """)
    assert result["atlas"] == {
        "title": "Drawing the atlas plates · 7 of 24",
        "clock": "29% · about 1m 01s left",
        "quiet": True, "reassured": False,
        "tip": "Drawing the atlas plates · 7 of 24 — Aopara — stamping mountains, forests and towns",
    }
    assert result["build"]["title"] == "w · Calculating"
    assert result["build"]["quiet"] is False and result["build"]["reassured"] is True
    assert result["build"]["tip"] == ""


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_finished_background_atlas_says_so_briefly_then_clears_itself():
    """Board item 54 (re-audit #10): "Atlas ready" stayed at the foot of every
    workspace until dismissed. The quiet line says "Atlas plates ready", fades
    and goes by itself; a failed atlas stays. Background plates never hold
    Build back: the build starts and the plates pause for it."""
    result = _run_module("""
        function node() {
          const values = new Set(['hidden']);
          return {classList: {add: v => values.add(v), remove: v => values.delete(v),
                              contains: v => values.has(v),
                              toggle(v, f) { f ? values.add(v) : values.delete(v); }},
                  dataset: {}, style: {}, textContent: ''};
        }
        const ids = {};
        for (const id of ['generation-dock', 'dock-title', 'dock-step', 'dock-clock',
                          'dock-progress-bar', 'dock-spinner', 'btn-dock-open',
                          'btn-dock-details', 'btn-dock-dismiss', 'dock-reassurance',
                          'btn-generate-full', 'btn-quick-preview']) ids[id] = node();
        const timers = [];
        const blocked = [];
        const controller = jobs.create({
          document: {getElementById: id => ids[id] || null}, body: node(),
          state: {}, fetch: async () => ({ok: false}),
          setTimeout: (callback, delay) => { timers.push({callback, delay}); return timers.length; },
          clearTimeout: () => {},
          interactionState: {setDisabled: (control, value) => blocked.push(Boolean(value))},
        });
        const hidden = () => ids['generation-dock'].classList.contains('hidden');
        controller.render({world_id: 'w', kind: 'atlas_variants', status: 'running', progress: 40,
          current_step: 'Drawing the atlas plates · 3 of 12 — Aopara'});
        const runningBlocks = blocked.slice();
        controller.render({world_id: 'w', kind: 'atlas_variants', status: 'completed', progress: 100,
          outputs: {atlas_render: {}}});
        const done = {title: ids['dock-title'].textContent, hidden: hidden(), timers: timers.length,
                      first: timers[0] && timers[0].delay};
        timers.shift().callback();
        const fading = ids['generation-dock'].classList.contains('is-fading');
        timers.shift().callback();
        const gone = hidden();
        controller.render({world_id: 'w2', kind: 'atlas_variants', status: 'failed', progress: 10,
          error: 'out of memory'});
        const failedTimers = timers.length;
        controller.render({world_id: 'w3', kind: 'generation', status: 'running', progress: 5});
        return {runningBlocks, done, fading, gone, failedTimers, buildBlocks: blocked.slice(-2)};
    """)
    assert result["runningBlocks"] == [False, False]
    assert result["done"] == {"title": "Atlas plates ready", "hidden": False, "timers": 1, "first": 6000}
    assert result["fading"] is True and result["gone"] is True
    assert result["failedTimers"] == 0
    assert result["buildBlocks"] == [True, True]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
@pytest.mark.parametrize("kind", ["region_map", "continent_map"])
def test_a_completed_region_notice_clears_when_leaving_the_map_or_after_its_hold(kind):
    # A finished continent map left standing in Create › Deep Time opened the
    # old world's continent from "Open the map" (YouTube stream, 54:11).
    result = _run_module("""
        function node() {
          const values = new Set(['hidden']);
          return {classList: {add: v => values.add(v), remove: v => values.delete(v),
                              contains: v => values.has(v),
                              toggle(v, f) { f ? values.add(v) : values.delete(v); }},
                  dataset: {}, style: {}, textContent: ''};
        }
        const ids = Object.fromEntries([
          'generation-dock', 'dock-title', 'dock-step', 'dock-clock', 'dock-progress-bar',
          'dock-spinner', 'btn-dock-open', 'btn-dock-details', 'btn-dock-dismiss',
          'dock-reassurance', 'btn-generate-full', 'btn-quick-preview',
        ].map(id => [id, node()]));
        const timers = new Map();
        const storage = new Map([['cartovox.lastJob', 'world_region']]);
        let nextTimer = 0;
        const controller = jobs.create({
          document: {getElementById: id => ids[id] || null}, body: node(),
          state: {}, fetch: async () => ({ok: false}),
          sessionStorage: {getItem: key => storage.get(key), removeItem: key => storage.delete(key)},
          setTimeout(callback, delay) {
            timers.set(++nextTimer, {callback, delay});
            return nextTimer;
          },
          clearTimeout: id => timers.delete(id),
        });
        const hidden = () => ids['generation-dock'].classList.contains('hidden');
        const region = {world_id: 'world_region', kind: '__KIND__', status: 'completed'};
        const running = {...region, status: 'running'};
        const tick = () => {
          const [id, timer] = timers.entries().next().value;
          timers.delete(id);
          timer.callback();
        };

        controller.tabShown('studio');
        controller.render(region);
        const shownOnMap = !hidden();
        controller.tabShown('manuscript');
        controller.render(region);
        const goneOnWrite = hidden() && timers.size === 0 && !storage.has('cartovox.lastJob');

        controller.render(running);
        const workingOnWrite = !hidden();
        controller.render(region);
        const finishedOnWrite = hidden() && timers.size === 0;

        controller.tabShown('studio');
        controller.render(running);
        controller.render(region);
        const hold = timers.values().next().value?.delay;
        tick();
        const fades = ids['generation-dock'].classList.contains('is-fading');
        tick();
        const goneAfterHold = hidden();

        controller.render(running);
        controller.render(region);
        const anotherRunShows = !hidden();
        controller.render({...region, world_id: 'world_disc', subject: 'disc'});
        controller.tabShown('manuscript');
        const discStays = !hidden() && timers.size === 0;
        return {shownOnMap, goneOnWrite, workingOnWrite, finishedOnWrite, hold,
                fades, goneAfterHold, anotherRunShows, discStays};
    """.replace("__KIND__", kind))
    assert result == {
        "shownOnMap": True,
        "goneOnWrite": True,
        "workingOnWrite": True,
        "finishedOnWrite": True,
        "hold": 12000,
        "fades": True,
        "goneAfterHold": True,
        "anotherRunShows": True,
        "discStays": True,
    }


def test_the_dock_open_button_is_keyed_by_the_label_it_shows():
    """#btn-dock-open was keyed "Open generated world" while the dock wrote
    "Open the map" into it (job-presentation.js openLabel); the tutorial
    named the old label too (QA116S turn 2)."""
    import re
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    html = (root / "web" / "index.html").read_text(encoding="utf-8")
    button = re.search(r'<button[^>]*id="btn-dock-open"[^>]*data-i18n="([^"]+)">([^<]+)</button>', html)
    assert button and button.group(1) == button.group(2) == "Open the map"
    presentation = (root / "web" / "job-presentation.js").read_text(encoding="utf-8")
    assert "'Open the map'" in presentation
    assert "Open generated world" not in (root / "web" / "guided-tutorial.js").read_text(encoding="utf-8")


@pytest.mark.skipif(not NODE, reason="requires Node")
def test_modal_and_dock_share_the_generation_phase_and_identity():
    result = _run_module("""
        const presentation = require('./web/job-presentation.js');
        const job = {kind: 'generation', world_id: 'world-3', world_name: 'Salt Road'};
        return ['queued', 'running', 'running', 'completed', 'cancelled', 'failed'].map(
          (status, index) => presentation.describe({...job, status,
            current_step: index === 2 ? 'Drawing data maps' : 'Climate'}).identity);
    """)
    assert result == [f"Salt Road · {name}" for name in
                      ("Queued", "Calculating", "Drawing", "Complete", "Interrupted", "Interrupted")]

"""Behavior-preserving frontend Library domain extraction."""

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


def _run_library(script):
    module = (WEB / "library.js").as_posix()
    source = textwrap.dedent(f"""
        const library = require({json.dumps(module)});
        const result = (() => {{ {script} }})();
        process.stdout.write(JSON.stringify(result));
    """)
    result = subprocess.run(
        [NODE, "-e", source], capture_output=True, text=True, timeout=60,
    )
    if result.returncode != 0:
        raise AssertionError(result.stderr.strip() or "node failed")
    return json.loads(result.stdout)


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_library_lifecycle_is_idempotent_and_disposable():
    result = _run_library("""
        const changes = [];
        function control(id) {
          return {
            id,
            addEventListener(type, handler) { changes.push(['add', id, type]); },
            removeEventListener(type, handler) { changes.push(['remove', id, type]); },
          };
        }
        const controls = {
          'trash-list': control('list'),
          'btn-trash-empty': control('empty'),
          'btn-trash-refresh': control('refresh'),
          'library-shelf-tools': control('browse'),
          'btn-library-reset-view': control('reset-view'),
          'btn-open-project-trash': control('recovery'),
        };
        const controller = library.create({
          document: {getElementById: id => controls[id] || null},
          state: {}, elements: {}, fetch: () => {},
        });
        const first = controller.init();
        const second = controller.init();
        controller.dispose();
        controller.dispose();
        return {
          sameController: first === controller && second === controller,
          methods: ['init', 'render', 'dispose'].every(
            name => typeof controller[name] === 'function'),
          changes,
        };
    """)
    assert result == {
        "sameController": True,
        "methods": True,
        "changes": [
            ["add", "refresh", "click"],
            ["add", "empty", "click"],
            ["add", "list", "click"],
            ["add", "browse", "input"],
            ["add", "browse", "click"],
            ["add", "reset-view", "click"],
            ["add", "recovery", "click"],
            ["remove", "refresh", "click"],
            ["remove", "empty", "click"],
            ["remove", "list", "click"],
            ["remove", "browse", "input"],
            ["remove", "browse", "click"],
            ["remove", "reset-view", "click"],
            ["remove", "recovery", "click"],
        ],
    }


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_library_render_keeps_identity_status_and_unknown_seed_contracts():
    result = _run_library("""
        const archiveGrid = {
          innerHTML: '', querySelectorAll() { return []; },
        };
        const count = {textContent: ''};
        const quickstart = {hidden: false};
        const controller = library.create({
          document: {getElementById: id => id === 'quickstart-card'
            ? quickstart : null},
          state: {}, elements: {archiveGrid, archiveCount: count},
          figure: (label, value) => `<i>${label}:${value}</i>`,
          value: value => value == null ? '—' : String(value),
          displayUnit: (_kind, value) => `${value} M km²`,
        });
        controller.render([{
          id: 'world_safe', name: '<Safe & Sound>', seed: null,
          project_status: 'committed', active_revision: 'r0001',
          revision_count: 1, stats: {continent_count: 2, total_land_mkm2: 12},
        }]);
        return {
          count: count.textContent,
          quickstartHidden: quickstart.hidden,
          html: archiveGrid.innerHTML,
        };
    """)
    assert result["count"] == 1
    assert result["quickstartHidden"] is True
    assert "&lt;Safe &amp; Sound&gt;" in result["html"]
    assert 'card-status">Saved<' in result["html"]
    assert "Revision:" not in result["html"]
    assert "r0001" not in result["html"]
    assert 'card-sub' not in result["html"]
    # The measured figures are the card's small print, and an unknown seed
    # leaves no bare hash behind.
    assert 'class="card-details"' in result["html"]
    assert "2 continents" in result["html"] and "12 M km²" in result["html"]
    assert 'title="Seed"' not in result["html"]


def test_library_composition_passes_dependencies_and_forwards_commands():
    result = run_app_section("library", """
      let context;window.AtlasLibrary={create:next=>{context=next;return {owner:'library'};}};
      const calls=[];global.localStorage={removeItem:key=>calls.push(['remove',key])};
      actions.setWorldUIState=mode=>calls.push(['state',mode]);
      actions.resetTravelLab=()=>calls.push(['travel']);
      actions.clearMapCatalog=text=>calls.push(['maps',text]);
      actions.renderActiveCodexView=()=>calls.push(['codex']);
      state.activeWorldId='world-a';state.activeWorldData={id:'world-a'};
      actions.requestConfirmation=()=>true;actions.announceInteraction=()=>{};
      section.composeLibraryDomain();context.clearActiveWorld();
      const forwarded=[];services.libraryDomain=new Proxy({}, {get:(_target,name)=>(...args)=>{
        forwarded.push([name,...args]);return name;
      }});
      const replies=[];
      for(const [name,args] of [['loadArchive',[]],['loadTrash',[]],
        ['renderArchiveGrid',[['world-a']]],
        ['toggleFavorite',['world-a',true]],['deleteArchivedWorld',['world-b']]]){
        replies.push(await section[name](...args));
      }
      return {sameState:context.state===state,sameGrid:context.elements.archiveGrid===elements.archiveGrid,
        cleared:state.activeWorldId===null&&state.activeWorldData===null,calls,forwarded,replies};
    """)
    assert result["sameState"] and result["sameGrid"]
    assert result["cleared"]
    assert result["calls"] == [["remove", "fantasymap.activeWorldId"], ["state", "empty"],
                               ["travel"], ["maps", "No world open"], ["codex"]]
    assert result["forwarded"] == [
        ["loadArchive"], ["loadTrash"], ["renderArchiveGrid", ["world-a"]],
        ["toggleFavorite", "world-a", True],
        ["deleteArchivedWorld", "world-b"],
    ]
    assert result["replies"] == [row[0] for row in result["forwarded"]]


def _run_library_async(script):
    module = (WEB / "library.js").as_posix()
    source = textwrap.dedent(f"""
        const library = require({json.dumps(module)});
        (async () => {{ {script} }})().then(result => process.stdout.write(JSON.stringify(result)));
    """)
    result = subprocess.run([NODE, "-e", source], capture_output=True, text=True, timeout=60)
    if result.returncode != 0:
        raise AssertionError(result.stderr.strip() or "node failed")
    return json.loads(result.stdout)


@pytest.mark.parametrize("outcome", ["completed", "cancelled", "failed"])
def test_library_rebuild_tracks_recovery_without_promising_a_previous_copy(outcome):
    result = _run_library_async("""
        const requests = [], confirmations = [], announcements = [];
        let progressCard = '';
        const strip = {innerHTML:'', hidden:true};
        const grid = {innerHTML:'', querySelectorAll:()=>[]};
        const world = {id:'world_recover',name:'Recover Me',project_status:'incomplete',
          stats:{},rebuild_recovery:{available:true,configuration_note:'Saved settings are current.'}};
        const controller = library.create({
          document:{getElementById:id => id === 'library-version-updates' ? strip : null},
          state:{savedWorlds:[world]},elements:{archiveGrid:grid},value:String,displayUnit:()=>'',
          requestConfirmation:async value=>{confirmations.push(value);return true;},
          announce:(...args)=>announcements.push(args),
          fetch:async (url, options={})=>{
            requests.push({url,body:options.body});
            if (url.includes('/generate/status')) progressCard = grid.innerHTML;
            return {ok:true,json:async()=> url.includes('/generate/status')
              ? {status:OUTCOME,progress:100,error:OUTCOME==='failed'?'bad archive':null}
              : url === '/api/worlds' ? {worlds:[world]} : {running:[],entries:[]}};
          },
        });
        controller.render([world]);
        const card = grid.innerHTML;
        await controller.rebuildWorld(world.id);
        return {requests,confirmations,announcements,card,progressCard,strip:strip.innerHTML};
    """.replace("OUTCOME", json.dumps(outcome)))
    assert 'data-ui-action="rebuild-world"' in result["card"]
    assert "could not be verified" in result["card"]
    assert "Rebuilding saved world" in result["progressCard"]
    assert "Updating to" not in result["progressCard"]
    assert "Your writing and notes are kept" in result["confirmations"][0]["description"]
    mutations = [row for row in result["requests"] if row.get("body")]
    assert len(mutations) == 1 and mutations[0]["url"].endswith("/resimulate")
    assert json.loads(mutations[0]["body"]) == {"recovery": True, "overrides": {}, "override_strategy": "append"}
    assert "previous version" not in result["strip"]
    assert {"completed": "Rebuilt Recover Me", "cancelled": "still needs rebuilding", "failed": "did not rebuild"}[outcome] in result["strip"]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_shelf_is_busy_while_listing_and_says_when_listing_failed():
    result = _run_library_async("""
        const attributes = {}, busySeen = [];
        let retry = null;
        const grid = {
          innerHTML: '',
          setAttribute(name, value) { attributes[name] = value; },
          removeAttribute(name) { delete attributes[name]; },
          querySelector: selector => selector === '[data-library-retry]'
            ? { addEventListener: (type, handler) => { retry = handler; } } : null,
          querySelectorAll: () => [],
        };
        let answers = [
          () => { busySeen.push(attributes['aria-busy']); throw new Error('connection refused'); },
          () => ({ ok: true, json: async () => ({ worlds: [] }) }),
          () => ({ ok: false, status: 500, json: async () => ({ error: 'disk unreadable' }) }),
        ];
        const controller = library.create({
          document: { getElementById: () => null, dispatchEvent() {} },
          state: {}, elements: { archiveGrid: grid },
          fetch: async url => url === '/api/worlds' ? answers.shift()() : { ok: true, json: async () => ({}) },
        });
        await controller.loadArchive();
        const failed = grid.innerHTML;
        const busyAfter = 'aria-busy' in attributes;
        await retry();
        const listed = grid.innerHTML;
        await controller.loadArchive();
        return { busySeen, busyAfter, failed, listed, kept: grid.innerHTML === listed };
    """)
    assert result["busySeen"] == ["true"] and result["busyAfter"] is False
    assert "could not be listed just now: connection refused" in result["failed"]
    assert 'role="alert"' in result["failed"] and "data-library-retry" in result["failed"]
    assert "No worlds yet." in result["listed"]
    assert result["kept"], "a failed refresh keeps the shelf that was already read"


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_example_picture_belongs_only_to_an_empty_library():
    result = _run_library("""
      const shelf = {addEventListener(type, handler) {this[type] = handler;}};
      const trash = {addEventListener() {}};
      const grid = {innerHTML: '', addEventListener() {}};
      const world = {id: 'eofordal', name: 'Eofordal', ready: true, stats: {}};
      const state = {savedWorlds: [world]};
      const nodes = {'library-shelf-tools': shelf, 'trash-list': trash};
      const document = {getElementById: id => nodes[id] || null};
      const controller = library.create({document, state, elements: {archiveGrid: grid}});
      controller.renderArchiveGrid([]);
      const empty = grid.innerHTML;
      controller.init();
      shelf.input({target: {id: 'library-search', value: 'no such world'}});
      return {empty, filtered: grid.innerHTML};
    """)
    assert 'src="help/world.webp"' in result["empty"]
    assert 'data-open-workspace="discover"' in result["empty"]
    assert 'data-example-world-action' not in result["empty"]
    assert 'No worlds match this view.' in result["filtered"]
    assert 'help/world.webp' not in result["filtered"]
    assert 'data-example-world-action' not in result["filtered"]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_failed_project_card_says_what_went_wrong_escaped():
    result = _run_library_async("""
        const grid = { innerHTML: '', setAttribute() {}, removeAttribute() {}, querySelector: () => null, querySelectorAll: () => [] };
        const controller = library.create({
          document: { getElementById: () => null, dispatchEvent() {} },
          state: {}, elements: { archiveGrid: grid },
          value: (value, unit) => `${value}${unit || ''}`, figure: value => String(value), displayUnit: (unit, value) => String(value),
          fetch: async url => ({ ok: true, json: async () => (url === '/api/worlds' ? { worlds: [{
            id: 'w1', name: 'Lost', project_status: 'failed', stats: {}, tags: [],
            last_failure: { stage: 'Simulating climate…', error: 'solve <b>diverged</b>', advice: 'Review the transcript.' },
          }] } : {}) }),
        });
        await controller.loadArchive();
        return grid.innerHTML;
    """)
    assert "It stopped during “Simulating climate”: solve &lt;b&gt;diverged&lt;/b&gt; Review the transcript." in result
    assert "<b>diverged</b>" not in result


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_continue_leads_with_the_world_last_open_or_last_saved():
    """A returning author meets their work first (design audit, October
    2026): the world they last had open, else the one saved most recently;
    a run still generating has nothing to resume."""
    result = _run_library("""
        function section() {
          return {
            innerHTML: '', hidden: true, props: {},
            classList: {add() {}, remove() {}},
            style: {setProperty(k, v) { this.v = v; }, removeProperty() {}},
            querySelectorAll() { return []; },
          };
        }
        const worlds = [
          {id: 'old', name: 'Old', ready: true, updated_at: 1700000100, stats: {}},
          {id: 'new', name: 'New <one>', ready: true, updated_at: 1700000300, stats: {}},
          {id: 'busy', name: 'Busy', project_status: 'generating', updated_at: 1700000900, stats: {}},
        ];
        const run = state => {
          const node = section();
          const controller = library.create({
            document: {getElementById: id => id === 'library-continue' ? node : null},
            state, elements: {}, value: String, displayUnit: () => '',
          });
          controller.render(worlds);
          return node;
        };
        const latest = run({});
        const open = run({activeWorldId: 'old'});
        // The launch's quiet reopen: open underneath, not yet chosen.
        const quiet = run({activeWorldId: 'old', quietWorldId: 'old'});
        const empty = section();
        library.create({
          document: {getElementById: id => id === 'library-continue' ? empty : null},
          state: {}, elements: {},
        }).render([]);
        return {latest: latest.innerHTML, latestHidden: latest.hidden,
                desk: latest.style.v, open: open.innerHTML, quiet: quiet.innerHTML,
                emptyHidden: empty.hidden};
    """)
    assert result["latestHidden"] is False
    assert "New &lt;one&gt;" in result["latest"] and "Busy" not in result["latest"]
    assert 'data-ui-action="open-world" data-world-id="new">Resume</button>' in result["latest"]
    assert "Last saved" in result["latest"] and "Open now" not in result["latest"]
    # No map drifts behind the greeting any more (user, 2026-10-02).
    assert not result.get("desk")
    assert 'data-world-id="old">Resume' in result["open"] and "Open now" in result["open"]
    # The world chip says "Choose a world" until the author picks the quietly
    # reopened world, so Continue must not call it open either.
    assert 'data-world-id="old">Resume' in result["quiet"] and "Open now" not in result["quiet"]
    assert result["emptyHidden"] is True


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_continue_shows_figures_and_record_but_not_the_design_brief():
    """The drawer keeps figures and facts together. Search still reads the brief."""
    result = _run_library("""
        const panel = {dataset:{},querySelectorAll:()=>[],querySelector:()=>null};
        const hero = { innerHTML: '', hidden: true, querySelectorAll: () => [] };
        const world = { id: 'w', name: 'W', ready: true, updated_at: 5, seed: 7,
          brief: { thesis: 'Rival sea ports guard the strait' },
          stats: { total_land_mkm2: 148.3, land_fraction_pct: 29.4, continent_count: 3, highest_peak_m: 6120 } };
        const controller = library.create({
          document: { getElementById: id => (id === 'library-continue' ? hero : id === 'library-details' ? panel : null), dispatchEvent() {} },
          state: {}, elements: {}, value: String, displayUnit: (kind, value) => `${value} ${kind}`,
        });
        controller.render([world]);
        controller.showDetails('w');
        return { html: panel.innerHTML,
                 found: library.selectWorlds([world], { query: 'rival sea' }).map(row => row.id) };
    """)
    html = result["html"]
    assert "Rival sea ports" not in html and "Design brief" not in html
    figures = html[html.index('class="library-continue-figures"'):html.index('class="library-continue-facts"')]
    assert ("<dt>Land</dt><dd>148.3 million-area-km2<small class=\"library-continue-figure-note\">"
            "29% of the surface</small></dd>") in figures
    assert "<dt>Continents</dt><dd>3</dd>" in figures
    assert "<dt>Highest peak</dt><dd>6120 length-m</dd>" in figures
    record = html[html.index('class="library-continue-facts"'):]
    assert "<dt>Seed</dt><dd>#7</dd>" in record and "<dt>Folder</dt><dd>w</dd>" in record
    assert "Land" not in record
    assert result["found"] == ["w"]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_first_answer_reveals_the_library_and_a_later_failure_keeps_it():
    result = _run_library_async("""
        function tab() {
          const node = { dataset: { libraryState: 'loading' }, attrs: { 'aria-busy': 'true' },
                         removeAttribute(name) { delete this.attrs[name]; } };
          return node;
        }
        const grid = { innerHTML: '', setAttribute() {}, removeAttribute() {},
                       querySelector: () => null, querySelectorAll: () => [] };
        const run = async answers => {
          const node = tab();
          const seen = [];
          const controller = library.create({
            document: { getElementById: id => id === 'tab-archive' ? node : null, dispatchEvent() {} },
            state: {}, elements: { archiveGrid: grid }, value: String, displayUnit: () => '',
            fetch: async url => {
              if (url !== '/api/worlds') return { ok: true, json: async () => ({}) };
              return answers.shift()();
            },
          });
          for (let i = 0; i < 2; i += 1) {
            await controller.loadArchive();
            seen.push([node.dataset.libraryState, 'aria-busy' in node.attrs]);
          }
          return seen;
        };
        const ok = () => ({ ok: true, json: async () => ({ worlds: [] }) });
        const down = () => { throw new Error('connection refused'); };
        return { listed: await run([ok, down]), failed: await run([down, ok]) };
    """)
    # Listed, then a refresh that fails: the shelf already read stays shown.
    assert result["listed"] == [["ready", False], ["ready", False]]
    # A first read that fails shows the page with its alert; a retry that
    # succeeds settles it as ready.
    assert result["failed"] == [["failed", False], ["ready", False]]

@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_world_an_older_build_made_offers_update_and_a_kept_copy_does_not():
    """Update to this version (world/version_update.py) on the shelf: a card
    names the build and offers Update; a kept previous version says so and
    offers nothing; the Library action offers Update all only for two or more,
    without an automatic banner."""
    result = _run_library("""
        const archiveGrid = {innerHTML: '', querySelectorAll() { return []; },
                             parentElement: {insertBefore() {}}};
        const strip = {innerHTML: '', hidden: true, setAttribute() {}};
        const batchButton = {hidden: true, disabled: false};
        const controller = library.create({
          document: {getElementById: id => id === 'library-version-updates' ? strip
            : id === 'btn-update-all-worlds' ? batchButton : null},
          state: {}, elements: {archiveGrid, archiveCount: {textContent: ''}},
          value: value => String(value), displayUnit: (_kind, value) => `${value} M km²`,
        });
        const offer = {made_with: 'Delta V4', running: 'Delta V6', available: true, reason: ''};
        const base = {project_status: 'completed', active_revision: 'r0001', stats: {}};
        controller.render([
          {...base, id: 'world_old', name: 'Old', version_update: offer},
          {...base, id: 'world_kept', name: 'Old (Delta V4)', version_update: null,
           kept_version: {world_id: 'world_old', name: 'Old', updated_to: 'Delta V6'}},
          {...base, id: 'world_now', name: 'Now', version_update: null},
        ]);
        const one = {html: archiveGrid.innerHTML, strip: strip.innerHTML, hidden: strip.hidden,
                     batchHidden: batchButton.hidden};
        controller.render([
          {...base, id: 'world_old', name: 'Old', version_update: offer},
          {...base, id: 'world_other', name: 'Other', version_update: offer},
        ]);
        return {one, two: {strip: strip.innerHTML, hidden: strip.hidden,
                          batchHidden: batchButton.hidden, batchDisabled: batchButton.disabled},
                text: library.versionUpdateText({estimate: {text: 'About 8 minutes'},
                  changes: [{release: 'Delta V5', text: 'Basins keep their shape.'}],
                  keep: {name: 'Old (Delta V4)'}})};
    """)
    html = result["one"]["html"]
    assert html.count('data-ui-action="update-world-version"') == 1
    # In the card's More menu it wears an icon like every other item.
    assert ('data-world-id="world_old"><svg class="icon" aria-hidden="true"><use href="#i-rotate"/></svg>'
            '<span>Review update</span></button>') in html
    assert "Made with Delta V4" in html and "Previous version" in html
    assert result["one"]["hidden"] is True
    assert result["one"]["batchHidden"] is True
    assert result["two"]["hidden"] is True
    assert result["two"]["strip"] == ""
    assert result["two"]["batchHidden"] is False
    assert result["two"]["batchDisabled"] is False
    text = result["text"].split("\n")
    assert text[0] == "About 8 minutes."
    assert text[2:4] == ["Delta V5", "· Basins keep their shape."]
    assert text[-1] == "The world as it is now stays in your Library as “Old (Delta V4)”."


def _change_rows(*counts):
    """``counts[i]`` changes of release ``Delta V<i+1>``, oldest first."""
    return [{"release": f"Delta V{index + 1}", "text": f"Change {index + 1}.{number}"}
            for index, count in enumerate(counts) for number in range(1, count + 1)]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_update_list_names_each_release_once_and_counts_what_it_does_not_show():
    rows = {"few": _change_rows(0, 0, 2, 3), "nine": _change_rows(9),
            "many": _change_rows(3, 4, 5)}
    result = _run_library(f"""
        const rows = {json.dumps(rows)};
        const text = changes => library.versionUpdateText({{estimate: {{text: 'About 8 minutes'}},
          changes}}).split('\\n');
        return {{few: text(rows.few), nine: text(rows.nine), many: text(rows.many)}};
    """)
    # Newest first, the release once over its own changes, nothing counted.
    assert result["few"][1:8] == [
        "Continents, coasts, rivers and lakes may move.",
        "Delta V4", "· Change 4.3", "· Change 4.2", "· Change 4.1",
        "Delta V3", "· Change 3.2"]
    assert result["few"][8] == "· Change 3.1"
    assert not any("more change" in line for line in result["few"])
    # Eight shown, the oldest counted in the singular.
    nine = result["nine"]
    assert sum(line.startswith("· ") for line in nine) == 8
    assert "· Change 1.9" in nine and "· Change 1.1" not in nine
    assert "…and 1 more change (see Settings › Release notes)" in nine
    # Several releases behind: the newest eight, each heading once, the
    # older rest counted.
    many = result["many"]
    shown = many[2:many.index("…and 4 more changes (see Settings › Release notes)")]
    assert shown == ["Delta V3", "· Change 3.5", "· Change 3.4", "· Change 3.3",
                     "· Change 3.2", "· Change 3.1",
                     "Delta V2", "· Change 2.4", "· Change 2.3", "· Change 2.2"]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_update_dialog_shows_releases_as_headings_over_real_lists():
    """In the app the confirmation is structure, not typed bullets: the lead
    line is the description, the rest a block the dialog reads out with it.
    Without a document it is the plain text."""
    rows = _change_rows(0, 2, 7)
    result = _run_library(f"""
        const node = tag => ({{tag, className: '', id: '', textContent: '', children: [],
          append(...items) {{ this.children.push(...items); }}}});
        const doc = {{createElement: node}};
        const plan = {{estimate: {{text: 'About 8 minutes'}}, changes: {json.dumps(rows)},
                      keep: {{name: 'Old (Delta V1)'}}}};
        const shape = item => [item.tag, item.className, item.textContent,
                               item.children.map(shape)];
        const dialog = library.versionUpdateDialog(plan, null, doc);
        return {{description: dialog.description, wide: dialog.wide, id: dialog.content.id,
                 block: shape(dialog.content),
                 plain: library.versionUpdateDialog(plan, null, {{}})}};
    """)
    assert result["description"] == "About 8 minutes."
    assert result["wide"] is True and result["id"] == "version-update-notes"
    tag, cls, _text, children = result["block"]
    assert (tag, cls) == ("div", "version-update-notes")
    assert children[0][2] == "What may change"
    assert children[1][:3] == ["p", "version-update-intro",
                               "Continents, coasts, rivers and lakes may move."]
    assert children[2][2] == "What stays safe"
    assert children[-1][0] == "details"
    notes = children[-1][3]
    assert notes[0][2] == "Technical changes"
    sections = [child for child in notes if child[0] == "section"]
    assert [section[3][0][2] for section in sections] == ["Delta V3", "Delta V2"]
    assert [section[3][0][0] for section in sections] == ["h3", "h3"]
    lists = [section[3][1] for section in sections]
    assert [item[0] for item in lists] == ["ul", "ul"]
    assert [[li[2] for li in item[3]] for item in lists] == [
        [f"Change 3.{n}" for n in range(7, 0, -1)], ["Change 2.2"]]
    assert notes[3][:3] == ["p", "version-update-more",
                               "…and 1 more change (see Settings › Release notes)"]
    assert [child[2] for child in children[3:-1]] == [
        "Your edits are replayed, and names and notes follow their places; any whose place is gone wait for your review.",
        "The world as it is now stays in your Library as “Old (Delta V1)”."]
    # No document: the whole plain text, typed bullets and all.
    assert "content" not in result["plain"]
    assert "\nDelta V2\n· Change 2.2\n" in result["plain"]["description"]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_update_all_lists_every_change_the_oldest_world_lacks():
    """Each world's plan lists the changes since its own build; the batch's
    confirmation lists the oldest world's, every change of a release kept."""
    plans = {"world_a": _change_rows(0, 2, 3)[2:], "world_b": _change_rows(0, 2, 3)}
    result = _run_library_async(f"""
        const plans = {json.dumps(plans)}, confirmations = [];
        const offer = {{made_with: 'Delta V1', running: 'Delta V3', available: true, reason: ''}};
        const base = {{project_status: 'completed', active_revision: 'r0001', stats: {{}},
                      version_update: offer}};
        const worlds = [{{...base, id: 'world_a', name: 'A'}}, {{...base, id: 'world_b', name: 'B'}}];
        const controller = library.create({{
          document: {{getElementById: () => null}}, state: {{savedWorlds: worlds}},
          elements: {{archiveGrid: {{innerHTML: '', querySelectorAll: () => []}}}},
          value: String, displayUnit: () => '',
          requestConfirmation: async value => {{ confirmations.push(value); return false; }},
          fetch: async url => ({{ok: true, json: async () => {{
            const id = decodeURIComponent(url.split('/')[3]);
            return {{available: true, running: 'Delta V3', changes: plans[id],
                     estimate: {{seconds: 60}}}};
          }}}}),
        }});
        await controller.updateAllWorlds();
        return confirmations.map(row => row.description.split('\\n'));
    """)
    assert len(result) == 1
    lines = result[0]
    assert lines[2:9] == ["Delta V3", "· Change 3.3", "· Change 3.2", "· Change 3.1",
                          "Delta V2", "· Change 2.2", "· Change 2.1"]


def test_workspace_boot_starts_the_library_before_create_requests():
    calls = run_app_section("startup", """
      const listeners={},calls=[];
      document.addEventListener=(name,callback)=>listeners[name]=callback;
      document.getElementById=()=>null;window.dispatchEvent=()=>{};
      global.localStorage={getItem:()=>null};global.location={search:'',pathname:'/',hash:''};
      state.savedWorlds=[];state.candidateWorlds=[];
      Object.setPrototypeOf(actions,new Proxy({}, {get:(_target,name)=>(..._args)=>{
        calls.push(name);return Promise.resolve();
      }}));
      Object.setPrototypeOf(services,new Proxy({}, {get:()=>({init(){}})}));
      // Create's sheet registers to load once the Library has painted.
      const registered=[];let sheetLoaded=false;
      window.requestAnimationFrame=callback=>callback();window.setTimeout=callback=>callback();
      services.workspaceAssets={register:(group,boot)=>group==='brief'&&registered.push(boot),
        ready:async()=>{},isLoaded:group=>group==='brief'&&sheetLoaded,
        ensure:async group=>{if(group!=='brief'||sheetLoaded)return;
          for(const boot of registered)await boot();sheetLoaded=true;}};
      section.installWorkspaceBoot();await listeners.DOMContentLoaded();return calls;
    """)
    # The Library's list is asked for before any of Create's sheet is set up.
    assert calls.index("loadArchive") < calls.index("setupBriefComposer")
    assert calls.index("loadArchive") < calls.index("loadPresets")
    assert calls.index("loadPresets") < calls.index("loadBriefStarters")
    assert "loadSettingsSchema" in calls


def _joined_resume(region_world):
    return run_app_section('library', """
      const calls=[];let release;
      const held=new Promise(resolve=>release=resolve);
      state.savedWorlds=[{id:'saved',name:'Saved'}];state.primaryNavigationRevision=1;
      state.activeWorldId=null;
      document.getElementById=()=>null;
      elements.headerSeedInput={};elements.activeWorldTitle={};
      elements.worldDashboard={busy:false};
      services.workspaceAssets={ensure:async()=>{}};
      Object.setPrototypeOf(services,new Proxy({}, {get:()=>new Proxy({}, {get:()=>()=>{}})}));
      Object.setPrototypeOf(actions,new Proxy({}, {get:(_target,name)=>(...args)=>{calls.push([name]);return Promise.resolve();}}));
      // One panel's read is still out: the app's own reopen has not finished.
      actions.loadTravelLab=()=>{calls.push(['loadTravelLab']);return held;};
      actions.trackWork=async(work,{region}={})=>{
        if (region) region.busy=true;
        try { return await (typeof work==='function'?work():work); }
        finally { if (region) region.busy=false; }
      };
      actions.renderWorldDashboard=world=>calls.push(['dashboard',world.id,Boolean(world.lore)]);
      actions.switchTab=tab=>calls.push(['tab',tab]);
      global.localStorage={setItem(){}};
      global.fetch=async url=>{const head=url.endsWith('?part=head');
        return {ok:true,text:async()=>'{}',json:async()=>({id:'saved',name:'Saved',seed:8,ready:true,
          region_world:REGION,...(head?{record_part:'head'}:{lore:{realms:[]}})})};};
      // The app reopens the last world as it starts, without the World tab.
      let settled=false;
      const startup=section.loadWorldIntoStudio('saved',{restoreTab:false,fresh:true})
        .then(()=>{settled=true;});
      // The author presses Resume on the Library hero meanwhile.
      const resume=section.loadWorldIntoStudio('saved',{fresh:true});
      for(let turn=0;turn<50&&!calls.some(call=>call[0]==='loadTravelLab');turn++)await new Promise(r=>setTimeout(r,0));
      for(let turn=0;turn<5;turn++)await new Promise(r=>setTimeout(r,0));
      const beforePanels=calls.some(call=>call[0]==='tab');
      const overviewBeforePanels={busy:elements.worldDashboard.busy,settled,
        rendered:calls.find(call=>call[0]==='dashboard')};
      release();await startup;await resume;
      return {beforePanels,overviewBeforePanels,tabs:calls.filter(call=>call[0]==='tab').length};
    """.replace('REGION', 'true' if region_world else 'null'))


def test_resume_joining_the_startup_open_shows_the_map_before_the_panels():
    """Resume while the app's own reopen is still filling panels goes to the
    map as soon as that open has chosen it (re-audit 2: it stayed on the
    Library for over 5 s); a region world still waits for its region."""
    planet = _joined_resume(False)
    assert planet['beforePanels'] is True
    region = _joined_resume(True)
    assert region['beforePanels'] is False
    for opening in (planet, region):
        assert opening['overviewBeforePanels'] == {
            'busy': False, 'settled': False, 'rendered': ['dashboard', 'saved', True]}
    assert region['tabs'] >= 1


def test_a_saved_region_opens_before_the_host_catalogue_and_travel_reads():
    result = run_app_section('library', """
      const timeline = [];
      let release, reachedHome;
      const ground = new Promise(resolve => release = resolve);
      const home = new Promise(resolve => reachedHome = resolve);
      const region = {region: 'r0123456789', level: 'high', built: true};
      const look = {home_view: 'biomes', map_style: 'watercolour', appearance_revision: 'kept'};
      state.savedWorlds = [{id: 'saved', name: 'Saved', region_world: region}];
      elements.headerSeedInput = {};
      elements.activeWorldTitle = {};
      document.getElementById = id => id === 'tab-studio'
        ? {classList: {contains: () => true}} : null;
      global.localStorage = {setItem(){}};
      window.AtlasContinentMaps = {instance: {openHome: async (world, options) => {
        timeline.push(['home', world.id, options.waitForGround, options.view,
          state.mapPresentation.appearance_revision]);
        reachedHome();
        await ground;
        return true;
      }}};
      Object.setPrototypeOf(services, new Proxy({}, {get: () => new Proxy({}, {get: () => () => {}})}));
      services.workspaceAssets = {ensure: async () => {}};
      Object.setPrototypeOf(actions, new Proxy({}, {get: () => () => Promise.resolve()}));
      actions.trackWork = work => work();
      actions.loadMapCatalog = async () => timeline.push(['catalogue']);
      actions.loadTravelLab = async () => timeline.push(['travel']);
      global.fetch = async url => {
        timeline.push(['read', url]);
        const record = {id:'saved', name:'Saved', seed:4, ready:true, region_world:region};
        return {ok:true, json:async () => url.endsWith('?part=head&maps=opening')
          ? {...record, record_part:'head', region_opening_presentation:look} : record};
      };
      const opening = section.loadWorldIntoStudio('saved', {fresh: true});
      await home;
      const first = [...timeline];
      release();
      await opening;
      return {first, timeline};
    """)
    assert result['first'] == [
        ['read', '/api/worlds/saved?part=head&maps=opening'],
        ['home', 'saved', True, 'biomes', 'kept'],
    ]
    assert result['timeline'][2:] == [['catalogue'], ['read', '/api/worlds/saved'], ['travel']]


def test_a_later_open_stops_the_one_it_supersedes():
    """A Library card pressed while the app reopens the last world: the
    reopen asks the server for nothing more once its head lands (its panel
    reads held every connection the new world's head needed)."""
    result = run_app_section('library', """
      const calls=[];let releaseOld;
      const oldHead=new Promise(resolve=>releaseOld=resolve);
      state.savedWorlds=[{id:'old',name:'Old'},{id:'new',name:'New'}];state.primaryNavigationRevision=1;
      state.activeWorldId=null;
      document.getElementById=()=>null;
      elements.headerSeedInput={};elements.activeWorldTitle={};
      services.workspaceAssets={ensure:async()=>{}};
      Object.setPrototypeOf(services,new Proxy({}, {get:()=>new Proxy({}, {get:()=>()=>{}})}));
      Object.setPrototypeOf(actions,new Proxy({}, {get:(_target,name)=>(...args)=>{calls.push([name,state.activeWorldId]);return Promise.resolve();}}));
      actions.trackWork=work=>work();actions.switchTab=tab=>calls.push(['tab',tab]);
      actions.announceInteraction=(...args)=>calls.push(['announceInteraction',...args]);
      global.localStorage={setItem(){}};
      const record=id=>({ok:true,json:async()=>({id,name:id,seed:8,ready:true})});
      global.fetch=async url=>{calls.push(['fetch',url]);
        if(url==='/api/worlds/old?part=head'){await oldHead;return record('old');}
        return record(url.includes('/new')?'new':'old');};
      const startup=section.loadWorldIntoStudio('old',{restoreTab:false,fresh:true});
      const card=section.loadWorldIntoStudio('new',{fresh:true});
      await card;releaseOld();await startup;
      return {calls,id:state.activeWorldId};
    """)
    assert result['id'] == 'new'
    # The old world's head and catalogue were already asked for; nothing after.
    old_reads = [call[1] for call in result['calls'] if call[0] == 'fetch' and '/old' in call[1]]
    assert old_reads == ['/api/worlds/old?part=head', '/api/worlds/old/maps']
    assert all(call[1] != 'old' for call in result['calls'] if call[0] != 'fetch')
    assert ['tab', 'studio'] in result['calls']
    assert not any(call[0] == 'announceInteraction' for call in result['calls'])


def test_switching_worlds_aborts_the_startup_panels_before_the_next_head():
    result = run_app_section('library', """
      const cancelled = [], opens = [], renders = [], errors = [];
      let panelsStarted;
      const allPanels = new Promise(resolve => panelsStarted = resolve);
      state.savedWorlds = [{id:'old', name:'Old'}, {id:'new', name:'New'}];
      state.primaryNavigationRevision = 1;
      // Chronicle only reads eagerly when it is the restored workspace.
      document.getElementById = id => id === 'tab-chronicle'
        ? {classList: {contains: () => true}} : null;
      elements.headerSeedInput = {};
      elements.activeWorldTitle = {};
      services.workspaceAssets = {ensure: async () => {}};
      services.depositsDomain = {reset: () => renders.push(['deposits', state.activeWorldId])};
      Object.setPrototypeOf(services, new Proxy({}, {get: () => new Proxy({}, {get: () => () => {}})}));
      Object.setPrototypeOf(actions, new Proxy({}, {get: () => () => Promise.resolve()}));
      actions.trackWork = work => work();
      actions.switchTab = tab => renders.push(['tab', tab]);
      actions.renderWorldDashboard = world => renders.push(['dashboard', world.id]);
      actions.announceInteraction = error => errors.push(error);
      for (const panel of ['TravelLab', 'WorldExploration', 'RegionalProjects', 'HistoricalMap']) {
        actions['load' + panel] = ({signal}) => {
          if (state.activeWorldId !== 'old') return Promise.resolve();
          opens.push(panel);
          if (opens.length === 4) panelsStarted();
          // Exploration may already have its body when cancellation happens.
          // Its completion still must not reset deposits or fetch Campaigns.
          return new Promise((resolve, reject) => {
            signal?.addEventListener('abort', () => {
              if (signal.reason?.name !== 'AbortError' || signal.reason.message !== 'World open superseded') {
                reject(new Error('The superseded open needs its own abort reason'));
                return;
              }
              cancelled.push([panel, state.activeWorldId]);
              if (panel === 'WorldExploration') resolve();
              else reject(signal.reason);
            }, {once: true});
          });
        };
      }
      actions.loadCampaigns = () => renders.push(['campaigns', state.activeWorldId]);
      global.localStorage = {setItem(){}};
      global.fetch = async url => {
        const id = url.split('/')[3].split('?')[0];
        if (id === 'new' && url.endsWith('?part=head')) renders.push(['new head', cancelled.length]);
        return {ok:true, json:async () => ({id, name:id, seed:8, ready:true})};
      };
      const startup = section.loadWorldIntoStudio('old', {restoreTab:false, fresh:true});
      await allPanels;
      const card = section.loadWorldIntoStudio('new', {fresh:true});
      await Promise.all([startup, card]);
      return {cancelled, renders, errors, id:state.activeWorldId};
    """)
    assert result['id'] == 'new'
    assert sorted(result['cancelled']) == [
        ['HistoricalMap', 'old'], ['RegionalProjects', 'old'],
        ['TravelLab', 'old'], ['WorldExploration', 'old'],
    ]
    assert ['new head', 4] in result['renders']
    new_head = result['renders'].index(['new head', 4])
    assert result['renders'][:new_head] == [['dashboard', 'old']]
    assert all(operation[1] != 'old' for operation in result['renders'][new_head:])
    assert ['dashboard', 'new'] in result['renders']
    assert result['errors'] == []


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_open_abort_observer_reports_only_the_superseded_signal():
    from e2e.conftest import OPEN_READ_HEADER, WATCH_OPEN_ABORTS

    result = _run_library("""
        global.location = new URL('http://127.0.0.1:8300/');
        const sent = [], reported = [];
        global.window = {
          fetch: (_url, init) => sent.push(new Headers(init.headers).get(__HEADER__)),
          __cvxReportOpenAbort: (...args) => { reported.push(args); return Promise.resolve(); },
        };
        (__WATCH__)();
        const old = new AbortController(), current = new AbortController();
        window.fetch('/api/config', { method:'POST', signal:old.signal });
        window.fetch('/api/config', { method:'POST', signal:current.signal });
        window.fetch('/api/worlds/world_a/campaigns', { method:'POST', signal:old.signal });
        window.fetch('/api/worlds/world_a/map-tile?x=1', { signal:old.signal });
        old.abort(new DOMException('World open superseded', 'AbortError'));
        current.abort();
        return { sent, reported };
    """.replace("__WATCH__", WATCH_OPEN_ABORTS).replace("__HEADER__", json.dumps(OPEN_READ_HEADER)))
    old, current, mutation, tile = result["sent"]
    assert old and current and old != current
    assert mutation is tile is None
    assert result["reported"] == [[old, "POST", "http://127.0.0.1:8300/api/config"]]


def test_the_browser_collector_only_exempts_a_proven_superseded_read():
    from e2e.conftest import BrowserFailures

    failures = BrowserFailures()
    lore = "http://127.0.0.1:8300/api/worlds/world_old/lore-map"
    schema = "http://127.0.0.1:8300/api/config"
    mutation = "http://127.0.0.1:8300/api/worlds/world_old/campaigns"
    aborted = "net::ERR_ABORTED"
    failures.tagged_aborts.extend([
        ("old-lore", "GET", lore, aborted),
        ("current-lore", "GET", lore, aborted),
        ("old-config", "POST", schema, aborted),
        ("current-config", "POST", schema, aborted),
        ("mutation", "POST", mutation, aborted),
    ])
    failures.request_failures.append(f"GET {lore}: net::ERR_CONNECTION_RESET")
    # The observer can arrive after the network event.
    failures.report_superseded_read("old-lore", "GET", lore)
    failures.report_superseded_read("old-config", "POST", schema)
    failures.report_superseded_read("mutation", "POST", mutation)
    expected = [
        f"request: GET {lore}: net::ERR_CONNECTION_RESET",
        f"request: GET {lore}: {aborted}",
        f"request: POST {schema}: {aborted}",
        f"request: POST {mutation}: {aborted}",
    ]
    assert failures.messages() == expected
    assert failures.messages() == expected


def test_world_open_waits_for_assets_and_respects_navigation_during_loading():
    result=run_app_section('library', """
      const calls=[];let ready;
      state.savedWorlds=[{id:'saved',name:'Saved'}];state.primaryNavigationRevision=1;
      state.activeWorldId=null;
      services.worldPanelDomain={closeAllWorldTools:()=>calls.push(['closeTools'])};
      document.getElementById=()=>null;
      elements.headerSeedInput={};elements.activeWorldTitle={};
      services.workspaceAssets={ensure:group=>{calls.push(['assets',group]);return new Promise(resolve=>ready=resolve);}};
      Object.setPrototypeOf(services,new Proxy({}, {get:()=>new Proxy({}, {get:()=>()=>{}})}));
      Object.setPrototypeOf(actions,new Proxy({}, {get:(_target,name)=>(...args)=>{calls.push([name]);return Promise.resolve();}}));
      actions.trackWork=work=>work();actions.switchTab=tab=>calls.push(['tab',tab]);
      actions.announceInteraction=(...args)=>calls.push(['announceInteraction',...args]);
      global.localStorage={setItem(){}};
      window.mapEditor={activateWorld:id=>calls.push(['editor',id])};
      global.fetch=async url=>{calls.push(['fetch',url]);const head=url.endsWith('?part=head');
        return {ok:true,json:async()=>({id:'saved',name:'Saved',seed:8,ready:true,
          ...(head?{record_part:'head'}:{lore:{realms:[]}})})};};
      const pending=section.loadWorldIntoStudio('saved');
      const before={calls:[...calls],id:state.activeWorldId};
      state.primaryNavigationRevision++;ready();await pending;
      return {before,calls,id:state.activeWorldId,whole:Boolean(state.activeWorldData?.lore)};
    """)
    # The head of the world's record and its map catalogue are asked for
    # while its workspace scripts load (66bfdc768, item 55); nothing of them
    # is applied until they have.
    assert result['before'] == {'calls':[['fetch','/api/worlds/saved?part=head'],
                                         ['fetch','/api/worlds/saved/maps'],['assets','world']],'id':None}
    assert result['id'] == 'saved'
    # The whole record once the map picture is shown, and the open world's
    # data becomes it.
    fetches = [call for call in result['calls'] if call[0] == 'fetch']
    assert fetches == [['fetch','/api/worlds/saved?part=head'],['fetch','/api/worlds/saved/maps'],
                       ['fetch','/api/worlds/saved']]
    assert result['calls'].index(['fetch','/api/worlds/saved']) > result['calls'].index(['loadMapCatalog'])
    # Create's sheet is reset after the map is chosen, not before: its schema
    # read was one more server answer in a row ahead of the picture.
    assert result['calls'].index(['loadSettingsSchema']) > result['calls'].index(['loadMapCatalog'])
    assert result['calls'].count(['closeTools']) == 1
    assert result['calls'].index(['closeTools']) < result['calls'].index(['loadMapCatalog'])
    assert result['whole']
    assert ['editor','saved'] in result['calls']
    assert not any(call[0] == 'tab' for call in result['calls'])
    assert [call for call in result['calls'] if call[0] == 'announceInteraction'] == []


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_library_views_search_filter_and_sort_without_changing_the_source():
    result = _run_library("""
        const worlds = [
          {id:'c',name:'Zulu',seed:42,updated_at:200,created_at:10,is_favorite:true,
           brief:{thesis:'Rival sea ports'},ready:true},
          {id:'a',name:'Élan',seed:84,updated_at:100,created_at:30,
           brief:{thesis:'Frozen north'},version_update:{available:false}},
          {id:'b',name:'Ash',seed:96,updated_at:300,created_at:20,
           project_status:'failed',is_favorite:true},
        ];
        const original = JSON.stringify(worlds);
        const ids = options => library.selectWorlds(worlds,options).map(w=>w.id);
        return {recent:ids({}),created:ids({order:'created'}),names:ids({order:'name'}),
          accent:ids({query:'elan frozen'}),seed:ids({query:'#42'}),
          favourites:ids({filter:'favourites'}),unfinished:ids({filter:'unfinished'}),
          updates:ids({filter:'updates'}),combined:ids({filter:'favourites',query:'sea'}),
          noMatch:ids({filter:'favourites',query:'north'}),unchanged:original===JSON.stringify(worlds),
          size:library.selectWorlds(worlds.map((w,i)=>({...w,disk_bytes:[5,900,40][i]})),{order:'size'}).map(w=>w.id)};
    """)
    assert result == {'recent': ['b', 'c', 'a'], 'created': ['a', 'b', 'c'],
                      'names': ['b', 'a', 'c'], 'accent': ['a'], 'seed': ['c'],
                      'favourites': ['b', 'c'], 'unfinished': ['b'], 'updates': ['a'],
                      'combined': ['c'], 'noMatch': [], 'unchanged': True,
                      'size': ['a', 'b', 'c']}


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_deleting_the_newest_world_does_not_stamp_an_older_one_new():
    result = _run_library("""
        const older = {id:'older',name:'Older',ready:true,created_at:100,updated_at:100,stats:{}};
        const newer = {id:'newer',name:'Newer',ready:true,created_at:200,updated_at:200,stats:{}};
        const grid = { innerHTML: '', setAttribute() {}, removeAttribute() {}, querySelector: () => null, querySelectorAll: () => [] };
        const controller = library.create({
          document: { getElementById: () => null, dispatchEvent() {} },
          state: {}, elements: { archiveGrid: grid },
          value: String, figure: String, displayUnit: (unit, value) => String(value),
        });
        const stamped = () => (grid.innerHTML.match(/card-new/g) || []).length;
        controller.render([older, newer]);
        const both = stamped() === 1 && /Newer <span class="card-new">/.test(grid.innerHTML);
        controller.render([older]);
        const afterDelete = stamped();
        const brandNew = {id:'brand',name:'Brand',ready:true,created_at:300,updated_at:300,stats:{}};
        controller.render([older, brandNew]);
        return {both, afterDelete, again: /Brand <span class="card-new">/.test(grid.innerHTML)};
    """)
    assert result == {'both': True, 'afterDelete': 0, 'again': True}


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_an_archived_world_is_only_on_the_archived_shelf_and_offers_restore():
    result = _run_library("""
        const worlds = [
          {id:'kept',name:'Kept',ready:true,updated_at:300,is_favorite:true,archived:true,stats:{}},
          {id:'live',name:'Live',ready:true,updated_at:100,stats:{}},
        ];
        const ids = options => library.selectWorlds(worlds,options).map(w=>w.id);
        const grid = { innerHTML: '', setAttribute() {}, removeAttribute() {}, querySelector: () => null, querySelectorAll: () => [] };
        const hero = { innerHTML: '', hidden: true, querySelectorAll: () => [] };
        const controller = library.create({
          document: { getElementById: id => (id === 'library-continue' ? hero : null), dispatchEvent() {} },
          state: {}, elements: { archiveGrid: grid },
          value: String, figure: String, displayUnit: (unit, value) => String(value),
        });
        controller.render(worlds);
        const main = grid.innerHTML;
        return {all:ids({}),favourites:ids({filter:'favourites'}),archived:ids({filter:'archived'}),
          resumes:hero.innerHTML.includes('Live') && !hero.innerHTML.includes('Kept'),
          duplicate:main.includes('data-ui-action="duplicate-world" data-world-id="live"'),
          archive:main.includes('data-ui-action="archive-world" data-world-id="live" data-archived="true"')};
    """)
    assert result == {'all': ['live'], 'favourites': [], 'archived': ['kept'],
                      'resumes': True, 'duplicate': True, 'archive': True}


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_card_and_its_details_say_how_long_the_last_builds_took():
    """The world's own record (world.json ``builds``, newest first): the card
    says the last build's kind, wall time and tier; the details add a short
    history. A world from before the record says nothing, not a guess."""
    result = _run_library("""
        const grid = { innerHTML: '', setAttribute() {}, removeAttribute() {}, querySelector: () => null, querySelectorAll: () => [] };
        const panel = {dataset:{},querySelectorAll:()=>[],querySelector:()=>null};
        const hero = { innerHTML: '', hidden: true, querySelectorAll: () => [] };
        const controller = library.create({
          document: { getElementById: id => (id === 'library-continue' ? hero : id === 'library-details' ? panel : null), dispatchEvent() {} },
          state: {}, elements: { archiveGrid: grid },
          value: String, figure: String, displayUnit: (unit, value) => String(value),
        });
        controller.render([
          { id: 'timed', name: 'Timed', ready: true, updated_at: 300, stats: {}, builds: [
            { kind: 'local_rebuild', tier: 'full', seconds: 190.4, finished_at: 300 },
            { kind: 'whole_rebuild', tier: 'full', seconds: 724, finished_at: 200 },
            { kind: 'new', tier: 'quick', seconds: 75, finished_at: 100 },
            { kind: 'a guess', tier: 'full', seconds: 1, finished_at: 50 }] },
          { id: 'older', name: 'Older', ready: true, updated_at: 100, stats: {} },
        ]);
        const cards = grid.innerHTML.split('<article').slice(1);
        controller.showDetails('timed');
        return { timed: cards.find(card => card.includes('Timed')),
                 older: cards.find(card => card.includes('Older')), details: panel.innerHTML };
    """)
    assert 'data-world-details="timed"' in result["timed"]
    assert 'data-world-details="older"' in result["older"]
    assert "<dt>Created with</dt><dd>Not recorded</dd>" in result["details"]
    assert "<summary>Build history and storage</summary>" in result["details"]
    assert "<dt>Last build</dt><dd>Rebuilt locally in 3m 10s · Full</dd>" in result["details"]
    assert "<dt>Earlier builds</dt><dd>Rebuilt in 12m 04s\nBuilt in 1m 15s</dd>" in result["details"]
    assert "a guess" not in result["details"]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_world_still_being_built_says_its_figures_are_not_solved_yet():
    """The audit's unfinished card read "0 continents · 0 M km²", which looks
    like a solved, empty world. A first build has measured nothing yet."""
    result = _run_library("""
        const grid = { innerHTML: '', setAttribute() {}, removeAttribute() {}, querySelector: () => null, querySelectorAll: () => [] };
        const controller = library.create({
          document: { getElementById: () => null, dispatchEvent() {} },
          state: {}, elements: { archiveGrid: grid },
          value: String, figure: String, displayUnit: (unit, value) => `${value} M km²`,
        });
        controller.render([
          { id: 'building', name: 'Building', project_status: 'generating', seed: 7,
            stats: { continent_count: 0, total_land_mkm2: 0 } },
          { id: 'bare', name: 'Bare', ready: true, updated_at: 5, stats: {} },
          { id: 'done', name: 'Done', ready: true, updated_at: 9,
            stats: { continent_count: 5, total_land_mkm2: 118.39 } },
        ]);
        const cards = grid.innerHTML.split('<article').slice(1);
        const card = name => cards.find(row => row.includes(`>${name}`));
        return { building: card('Building'), bare: card('Bare'), done: card('Done') };
    """)
    assert "Continents and land not solved yet" in result["building"]
    assert "0 continents" not in result["building"] and "0 M km²" not in result["building"]
    assert "Continents and land not solved yet" in result["bare"]
    assert "5 continents" in result["done"] and "not solved yet" not in result["done"]


def test_an_unwritten_summary_gives_no_figures_rather_than_zeros(tmp_path):
    from world.manager import _summary_facts
    folder = tmp_path / "w"
    folder.mkdir()
    assert "stats" not in _summary_facts(str(folder))
    (folder / "world_summary.json").write_text(json.dumps({"names": {"world": "Djetuhotep"}}))
    facts = _summary_facts(str(folder))
    assert facts["name"] == "Djetuhotep" and "stats" not in facts
    (folder / "world_summary.json").write_text(json.dumps({
        "landmasses": [{"area_km2": 3e6}], "planet": {"land_area_km2": 3e6, "land_fraction": 0.3}}))
    stats = _summary_facts(str(folder))["stats"]
    assert stats["continent_count"] == 1 and stats["total_land_mkm2"] == 3.0


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
@pytest.mark.parametrize("active", [False, True])
def test_a_world_is_renamed_from_its_card_as_canon(active):
    """The audit found no obvious rename. The card and the Continue hero
    offer one; the name is saved as canon (lore_overrides renames.world),
    through the Lore editor when the world is the open one."""
    result = _run_library_async("""
        const requests = [], asked = [], renamedActive = [];
        const hero = { innerHTML: '', hidden: true, querySelectorAll: () => [] };
        const grid = { innerHTML: '', querySelector: () => null, querySelectorAll: () => [] };
        const world = { id: 'djetuhotep-9a48', name: 'Djetuhotep', ready: true, updated_at: 5, stats: {} };
        const controller = library.create({
          document: { getElementById: id => (id === 'library-continue' ? hero : null), dispatchEvent() {} },
          state: { savedWorlds: [world], activeWorldId: ACTIVE ? world.id : null },
          elements: { archiveGrid: grid }, value: String, displayUnit: () => '',
          requestTextInput: async options => { asked.push(options); return '  Elaris   prototype '; },
          renameActiveWorld: async name => { renamedActive.push(name); return true; },
          announce: () => {},
          fetch: async (url, options = {}) => {
            requests.push({ url, method: options.method || 'GET', body: options.body });
            if (url.endsWith('/lore_overrides')) {
              return { ok: true, json: async () => (options.method === 'PATCH'
                ? { overrides: JSON.parse(options.body).overrides, revision: 'r2' }
                : { overrides: { renames: { cities: { C1: 'Ankh' } } }, revision: 'r1' }) };
            }
            return { ok: true, json: async () => ({ worlds: [world], entries: [] }) };
          },
        });
        controller.render([world]);
        const card = grid.innerHTML, continueHtml = hero.innerHTML;
        const renamed = await controller.renameWorld(world.id);
        return { card, continueHtml, renamed, asked, requests, renamedActive };
    """.replace("ACTIVE", json.dumps(active)))
    assert 'data-ui-action="rename-world" data-world-id="djetuhotep-9a48"' in result["card"]
    assert 'aria-label="More actions for Djetuhotep"' in result["card"]
    # A copy can be kept from the card, without opening the world first.
    assert 'data-ui-action="backup-world" data-world-id="djetuhotep-9a48"' in result["card"]
    assert 'data-world-details="djetuhotep-9a48"' in result["continueHtml"]
    assert result["renamed"] is True and result["asked"][0]["initial"] == "Djetuhotep"
    patches = [row for row in result["requests"] if row["method"] == "PATCH"]
    if active:
        assert result["renamedActive"] == ["Elaris prototype"] and not patches
    else:
        assert result["renamedActive"] == []
        body = json.loads(patches[0]["body"])
        assert body["revision"] == "r1"
        assert body["overrides"]["renames"] == {"cities": {"C1": "Ankh"}, "world": "Elaris prototype"}


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_shelf_heading_says_when_a_world_was_last_touched():
    result = _run_library("""
        const noon = new Date(2026, 10, 11, 12, 0, 0).getTime();
        const ago = days => (noon - days * 86400000) / 1000;
        return [0.1, 1, 3, 20, 90, 0].map(days => library.whenBand(days ? ago(days) : 0, noon));
    """)
    assert result == ["Today", "Yesterday", "This week", "This month", "Earlier", "Earlier"]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_an_empty_shelf_says_what_would_put_a_world_on_it():
    result = _run_library("""
        const listeners = {};
        const control = id => ({
          id, value: '', addEventListener(type, handler) { listeners[`${id}:${type}`] = handler; },
          removeEventListener() {},
        });
        const controls = Object.fromEntries(['trash-list', 'library-shelf-tools', 'library-search']
          .map(id => [id, control(id)]));
        const archiveGrid = {innerHTML: '', querySelectorAll() { return []; }, addEventListener() {}};
        const state = {savedWorlds: [{id: 'one', name: 'One', project_status: 'committed', stats: {}}]};
        const controller = library.create({
          document: {getElementById: id => controls[id] || null},
          state, elements: {archiveGrid}, fetch: () => {},
          value: value => String(value), displayUnit: (_kind, value) => String(value),
        });
        controller.init();
        const shelf = listeners['library-shelf-tools:input'];
        const said = [];
        for (const value of ['archived', 'favourites']) {
          shelf({target: {id: 'library-filter', value}});
          said.push(archiveGrid.innerHTML);
        }
        shelf({target: {id: 'library-search', value: 'nothing like it'}});
        said.push(archiveGrid.innerHTML);
        return said;
    """)
    assert "Nothing is archived." in result[0]
    assert "More menu" in result[0]
    assert "No favourites yet." in result[1]
    assert "No worlds match this view." in result[2]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_an_archived_card_offers_restore_beside_open():
    result = _run_library("""
        const listeners = {};
        const control = id => ({
          id, value: '', addEventListener(type, handler) { listeners[`${id}:${type}`] = handler; },
          removeEventListener() {},
        });
        const controls = Object.fromEntries(['trash-list', 'library-shelf-tools'].map(id => [id, control(id)]));
        const archiveGrid = {innerHTML: '', querySelectorAll() { return []; }, addEventListener() {}};
        const state = {savedWorlds: [
          {id: 'kept', name: 'Kept', project_status: 'committed', archived: true, stats: {}},
          {id: 'shown', name: 'Shown', project_status: 'committed', stats: {}}]};
        const controller = library.create({
          document: {getElementById: id => controls[id] || null},
          state, elements: {archiveGrid}, fetch: () => {},
          value: value => String(value), displayUnit: (_kind, value) => String(value),
        });
        controller.init();
        controller.render(state.savedWorlds);
        const main = archiveGrid.innerHTML;
        listeners['library-shelf-tools:input']({target: {id: 'library-filter', value: 'archived'}});
        return {main, archived: archiveGrid.innerHTML};
    """)
    assert 'class="btn btn-ghost" data-ui-action="archive-world"' not in result["main"]
    assert 'class="btn btn-ghost" data-ui-action="archive-world" data-world-id="kept" data-archived="false"' in result["archived"]
    assert ">Restore</button>" in result["archived"]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_shelf_card_pictures_wait_until_the_card_is_near_the_view():
    """1.3.1 Library scale: with 60 worlds every built card fetched its
    picture (and a not-yet-drawn card its stand-in sheet) on open, off
    screen too. With IntersectionObserver a card's picture waits in
    data-src, and its stand-in in data-placeholder-src, until the card is
    near the shelf's visible edge; the Continue band's loads at once."""
    result = _run_library("""
        globalThis.IntersectionObserver = class { observe() {} unobserve() {} disconnect() {} };
        const node = () => ({innerHTML: '', hidden: true, classList: {add() {}, remove() {}, toggle() {}},
                             style: {setProperty() {}, removeProperty() {}}, querySelectorAll() { return []; },
                             setAttribute() {}});
        const shown = world => {
          const band = node();
          const grid = node();
          library.create({
            document: {getElementById: id => id === 'library-continue' ? band : null},
            state: {}, elements: {archiveGrid: grid}, value: String, displayUnit: () => '',
          }).render([world]);
          return {band: band.innerHTML, card: grid.innerHTML};
        };
        try {
          return {
            globe: shown({id: 'g', name: 'G', ready: true, stats: {}, card: {v: 'abc', ready: true}}),
            flat: shown({id: 'f', name: 'F', ready: true, stats: {}, card: {v: 'f1', ready: false},
                         flat_world: {sheet_km: [6000, 4000]}}),
          };
        } finally {
          delete globalThis.IntersectionObserver;
        }
    """)
    globe, flat = result["globe"], result["flat"]
    assert 'data-src="/api/worlds/g/card-picture?size=720&amp;v=abc"' in globe["card"]
    assert ' src="' not in globe["card"] and "<img src=" not in globe["card"]
    assert 'src="/api/worlds/g/card-picture?size=1600&amp;v=abc"' in globe["band"]
    assert 'data-placeholder-src="/api/worlds/f/file/02_biomes.png?caption=0"' in flat["card"]
    assert "background-image" not in flat["card"]


def test_every_world_shows_its_one_card_picture_on_its_card_and_band():
    """Owner (27 Nov 2026): the cards changed with the map look, and every
    kind of world wore its own style. Every world now shows its one picture
    (world/card_picture.py) on its card and, larger, in the Continue band;
    a world whose picture is not drawn yet shows the picture it had while it
    is; only an author's chosen showcase cover takes its place."""
    result = _run_library("""
        const node = () => ({innerHTML: '', hidden: true, classList: {add() {}, remove() {}, toggle() {}},
                             style: {setProperty() {}, removeProperty() {}}, querySelectorAll() { return []; },
                             setAttribute() {}});
        const shown = world => {
          const band = node();
          const grid = node();
          library.create({
            document: {getElementById: id => id === 'library-continue' ? band : null},
            state: {}, elements: {archiveGrid: grid}, value: String, displayUnit: () => '',
          }).render([world]);
          return {band: band.innerHTML, card: grid.innerHTML};
        };
        return {
          globe: shown({id: 'g', name: 'G', ready: true, stats: {}, card: {v: 'abc', ready: true}}),
          disc: shown({id: 'd', name: 'D', ready: true, stats: {}, card: {v: 'd1', ready: true}, region_world: {
            shape: 'disc', picture: '/api/worlds/d/region-world/picture'}}),
          region: shown({id: 'r', name: 'R', ready: true, stats: {}, card: {v: 'r1', ready: false}, region_world: {
            picture: '/api/worlds/r/region-world/picture'}}),
          flat: shown({id: 'f', name: 'F', ready: true, stats: {}, card: {v: 'f1', ready: false},
                       flat_world: {sheet_km: [6000, 4000]}}),
          doughnut: shown({id: 't', name: 'T', ready: true, stats: {},
                          flat_world: {sheet_km: [6000, 4000], edge: 'torus'}}),
          bare: shown({id: 'b', name: 'B', ready: true, stats: {}}),
          unpublished: shown({id: 'u', name: 'U', ready: true, stats: {},
            region_world: {shape: 'disc'}}),
        };
    """)
    assert 'Doughnut planet · ' in result['doughnut']['card']
    assert 'Flat world · ' in result['flat']['card']
    globe = result["globe"]
    # A card's picture loads as the card nears the view (1.3.1); the band's at once.
    assert ('src="/api/worlds/g/card-picture?size=720&amp;v=abc" alt="" data-world-shape="globe"'
            ' loading="lazy" decoding="async"'
            ' data-thumb-fallback="/api/worlds/g/file/02_biomes.png?caption=0"') in globe["card"]
    assert 'loading="lazy"' not in globe["band"]
    assert 'src="/api/worlds/g/card-picture?size=1600&amp;v=abc"' in globe["band"]
    # The card's own picture stands in while the band's larger one is drawn.
    assert "background-image: url('/api/worlds/g/card-picture?size=720&amp;v=abc')" in globe["band"]
    assert "data-placeholder" not in globe["card"]
    for shape in ("globe", "disc", "region", "flat"):
        assert f'data-world-shape="{shape}"' in result[shape]["card"]
        assert "/card-picture?size=720" in result[shape]["card"]
        assert "card-picture-whole" not in result[shape]["card"] + result[shape]["band"]
        assert "title-picture" not in result[shape]["band"]
        assert "/cover?" not in result[shape]["card"] + result[shape]["band"]
    # Not drawn yet: the picture the world had stands in on its card.
    assert "background-image: url('/api/worlds/r/region-world/picture')" in result["region"]["card"]
    assert "background-image: url('/api/worlds/f/file/02_biomes.png?caption=0')" in result["flat"]["card"]
    # A world listed without one (an unchosen region) keeps its sheet.
    assert 'src="/api/worlds/b/file/02_biomes.png?caption=0"' in result["bare"]["card"]
    assert 'src=""' not in result["unpublished"]["card"]
    assert 'class="card-media-missing">No picture</span>' in result["unpublished"]["card"]
    assert not result["unpublished"]["band"]


def test_library_counts_are_grouped_like_the_area_beside_them():
    """A region card said "2642 villages" beside "3 141 593 km²": its counts now
    take the same grouping as the units' figures."""
    result = _run_library("""
        const archiveGrid = {innerHTML: '', querySelectorAll() { return []; },
                             parentElement: {insertBefore() {}}};
        const controller = library.create({
          document: {getElementById: () => null},
          state: {}, elements: {archiveGrid, archiveCount: {textContent: ''}},
          value: String, displayUnit: (_kind, value) => `${value} km²`,
        });
        controller.render([{project_status: 'completed', active_revision: 'r0001', stats: {},
          id: 'region', name: 'Region',
          region_world: {size: 'large', facts: {area_km2: 3141593, places: {town: 1200, village: 2642}}}}]);
        return {html: archiveGrid.innerHTML};
    """)
    html = result["html"]
    assert "2 642 villages" in html and "1 200 towns" in html, html
    assert "2642" not in html


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_disc_still_building_waits_on_its_card_and_never_leads_continue():
    """Audit (2026-11-25): a disc whose map was still building became
    "Continue your world", with no figures and a big "No preview rendered".
    Its globe is saved, so it reads as ready; Continue takes the last world
    that has its own map, and the building disc's card says it is building."""
    result = _run_library("""
        const node = () => ({innerHTML: '', hidden: true, classList: {add() {}, remove() {}, toggle() {}},
                             style: {setProperty() {}, removeProperty() {}}, querySelectorAll() { return []; },
                             setAttribute() {}});
        const worlds = [
          {id: 'old', name: 'Old', ready: true, updated_at: 100, stats: {}},
          {id: 'disc', name: 'Disc', ready: true, updated_at: 900, stats: {},
           region_world: {shape: 'disc', disc: {diameter_km: 2000}, built: false, status: 'rebuild_needed'}},
          {id: 'again', name: 'Again', ready: true, updated_at: 800, stats: {},
           region_world: {shape: 'disc', disc: {diameter_km: 3000}, built: true, status: 'ready',
                          picture: '/api/worlds/again/region-world/picture'}},
        ];
        const shown = state => {
          const band = node();
          const grid = node();
          const controller = library.create({
            document: {getElementById: id => id === 'library-continue' ? band : null},
            state, elements: {archiveGrid: grid}, value: String, displayUnit: () => '',
          });
          controller.render(worlds);
          return {band: band.innerHTML, card: grid.innerHTML, summary: controller.continueSummary()};
        };
        return {idle: shown({}), busy: shown({activeJobId: 'again'}), opened: shown({activeWorldId: 'disc'})};
    """)
    # Never built: not resumed, even when it was the world last opened.
    assert 'data-world-id="again">Resume' in result["idle"]["band"]
    assert 'data-world-id="disc">Resume' not in result["opened"]["band"]
    # Building now: the world before it leads, and its card says so.
    assert 'data-world-id="old">Resume' in result["busy"]["band"]
    assert result["busy"]["summary"]["id"] == "old"
    assert "Building the disc map" in result["busy"]["card"]
    assert "Building the disc map" not in result["idle"]["card"]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_continue_tells_the_title_screen_a_ring_from_a_flat_sheet():
    """RD13 (1): a ringworld is a flat world whose sheet is its belt
    unrolled; the title screen turns it as a band, so Continue says so and
    gives the belt's width over its circumference."""
    result = _run_library("""
        const node = () => ({innerHTML: '', hidden: true, classList: {add() {}, remove() {}, toggle() {}},
                             style: {setProperty() {}, removeProperty() {}}, querySelectorAll() { return []; },
                             setAttribute() {}});
        const summary = world => {
          const controller = library.create({
            document: {getElementById: id => id === 'library-continue' ? node() : null},
            state: {}, elements: {archiveGrid: node()}, value: String, displayUnit: () => '',
          });
          controller.render([world]);
          return controller.continueSummary();
        };
        return {
          ring: summary({id: 'arc', name: 'Arc', ready: true, updated_at: 1, stats: {},
                         flat_world: {sheet_km: [12000, 2000], edge: 'ring', outline: 'rectangle'}}),
          flat: summary({id: 'sheet', name: 'Sheet', ready: true, updated_at: 1, stats: {},
                         flat_world: {sheet_km: [4000, 3000], edge: 'walled', outline: 'rectangle'}}),
          globe: summary({id: 'orb', name: 'Orb', ready: true, updated_at: 1, stats: {}}),
        };
    """)
    ring, flat, globe = result["ring"], result["flat"], result["globe"]
    assert ring["shape"] == "flat" and ring["ring"] is True
    assert ring["ringAspect"] == pytest.approx(2000 / 12000)
    assert ring["sheet"] == "/api/worlds/arc/file/maps/relief.png"
    assert flat["ring"] is False and flat["ringAspect"] == 0
    assert flat["sheetKm"] == [4000, 3000]
    assert flat["aspect"] == pytest.approx(4000 / 3000)
    assert flat["regionId"] == "" and ring["regionId"] == ""
    assert globe["ring"] is False and globe["ringAspect"] == 0


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_fit_build_history_entry_names_the_grid_and_peak():
    result = _run_library("""
        const grid = { innerHTML: '', setAttribute() {}, removeAttribute() {}, querySelector: () => null, querySelectorAll: () => [] };
        const panel = {dataset:{},querySelectorAll:()=>[],querySelector:()=>null};
        const hero = { innerHTML: '', hidden: true, querySelectorAll: () => [] };
        const controller = library.create({
          document: { getElementById: id => (id === 'library-continue' ? hero : id === 'library-details' ? panel : null), dispatchEvent() {} },
          state: {}, elements: { archiveGrid: grid },
          value: String, figure: String, displayUnit: (unit, value) => String(value),
        });
        controller.render([
          { id: 'fit', name: 'Fitted', ready: true, updated_at: 300, stats: {},
            fit_memory: { width: 1440, height: 720, cells: 1036800, cell_km: 26.6,
              estimate_bytes: 6348865535, budget_bytes: 16000000000,
              too_small: false, resampled: false, tier: 'full' },
            builds: [{ kind: 'new', tier: 'full', seconds: 75, finished_at: 300 }] },
        ]);
        controller.showDetails('fit');
        return panel.innerHTML;
    """)
    assert '<summary>Build history and storage</summary>' in result
    assert '<dt>Fit to my memory</dt><dd>Fit to my memory: 1440 × 720' in result
    assert '1\u00a0036\u00a0800 cells' in result
    assert '26.6 km at the equator' in result
    assert 'about 6.3 GB at peak' in result


def test_stop_during_update_start_waits_for_server_registration():
    result = _run_library_async("""
        const calls = [];
        let release, starting;
        const pending = new Promise(resolve => starting = resolve);
        const strip = {innerHTML:'', hidden:true};
        const controller = library.create({
          document:{getElementById:id => id === 'library-version-updates' ? strip : null},
          state:{savedWorlds:[{id:'old', name:'Ashvale'}]},
          elements:{archiveGrid:{innerHTML:'', querySelectorAll:()=>[]}},
          value:String, displayUnit:()=>'', requestConfirmation:async()=>true,
          fetch:async (url, options={})=>{
            if (url.endsWith('/version-update') && options.body === '{}') {
              starting();
              await new Promise(resolve => release = resolve);
              calls.push('registered');
            }
            if (url.endsWith('/generate/cancel')) calls.push(JSON.parse(options.body).world_id);
            return {ok:true, json:async()=>url.includes('/generate/status')
              ? {status:'cancelled'} : {available:true, running:'1.2', worlds:[], entries:[]}};
          },
        });
        const update = controller.updateWorldVersion('old');
        await pending;
        const stopping = controller.stopWorldUpdates();
        release();
        await Promise.all([update, stopping]);
        return calls;
    """)
    assert result == ["registered", "old"]

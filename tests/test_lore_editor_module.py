"""Regeneration-safe Lore Editor frontend ownership contracts."""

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
    module = (WEB / "lore-editor.js").as_posix()
    source = textwrap.dedent(f"""
        const lore = require({json.dumps(module)});
        const result = (() => {{ {script} }})();
        Promise.resolve(result).then(value =>
          process.stdout.write(JSON.stringify(value)));
    """)
    result = subprocess.run([NODE, "-e", source], capture_output=True,
                            text=True, timeout=60)
    if result.returncode:
        raise AssertionError(result.stderr.strip() or "node failed")
    return json.loads(result.stdout)


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_lore_editor_lifecycle_is_idempotent_and_disposes_owned_listeners():
    result = _run("""
      const changes = [], controls = new Map();
      const control = id => {
        if (!controls.has(id)) controls.set(id, {
          id, value: '', style: {}, classList: {toggle() {}},
          addEventListener(type, handler) { changes.push(['add', id, type]); },
          removeEventListener(type, handler) { changes.push(['remove', id, type]); },
          querySelectorAll() { return []; },
        });
        return controls.get(id);
      };
      const state = {activeWorldId: null};
      const controller = lore.create({
        document: {getElementById: control}, state,
      });
      const first = controller.init(), second = controller.init();
      const added = changes.slice();
      controller.dispose(); controller.dispose();
      return {same: first === controller && second === controller,
        lifecycle: ['init','render','dispose'].every(
          name => typeof controller[name] === 'function'),
        added, removed: changes.slice(added.length),
        overrides: state.loreOverrides};
    """)
    assert result["same"] is True
    assert result["lifecycle"] is True
    # Ten edit controls, two naming suggestions, note insertion, the generated-lore switch,
    # plus Undo, Redo, Reload the latest lore, and the recorded events' era selector.
    # Realms & settlements is a line and a way to the world dashboard here,
    # filled and listened to by realms-control.js, so it adds none.
    # Choosing a realm fills its quick edit's motto and ruler; the recorded
    # events and hooks lists each take a Remove click; the body keeps typed drafts;
    # Faiths of the realms: faith, ticks, tick all, clear, pick and apply.
    assert len(result["added"]) == 28
    assert result["removed"] == [
        ["remove", row[1], row[2]] for row in reversed(result["added"])
    ]
    assert result["overrides"]["timeline"] == {"append": [], "eras": {}}


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_lore_rename_catalog_covers_social_and_geographic_identities():
    result = _run("""
      const state = {activeWorldData: {
        lore: {realms: [{name:'Realm One',capital:'City One'}],
          cultures:[{name:'Culture One'}], religions:[{name:'Faith One'}],
          places_of_power:[{name:'Wonder One'}]},
        summary: {names: {continents:{C1:'Northland'}, oceans:{O1:'Wide Sea'},
          ranges:{R1:'High Teeth'}, rivers:{V1:'Silver Run'},
          lakes:{L1:'Stillmere'}, waters:{W1:'Blue Gulf'}, deserts:{D1:'Ash'}}},
      }};
      const controller = lore.create({document:{},state});
      return Object.fromEntries(['realm','city','power','culture','religion',
        'continent','ocean','range','river','lake','water','desert']
        .map(kind => [kind, controller.renameOptions(kind)]));
    """)
    assert result["realm"][0] == {"value": "Realm One", "label": "Realm One (C1)"}
    assert result["city"][0]["value"] == "C1"
    assert result["range"][0] == {"value": "R1", "label": "High Teeth (R1)"}
    assert result["desert"][0]["label"] == "Ash (D1)"


def test_app_commands_use_injected_controllers():
    from app_composition_probe import assert_app_commands
    assert_app_commands('compendium-editing', 'loreEditorDomain', [
        ('loadLoreOverrides', 'load', []),
        ('refreshWorldData', 'refreshWorldData', [{'redrawLabels': False}]),
        ('setupLoreEditor', 'init', []),
    ])


def test_lore_editor_owns_durable_override_routes_and_all_save_paths():
    source = (WEB / "lore-editor.js").read_text(encoding="utf-8")
    # Every edit button saves through the one whole-document path, each with
    # the label its Undo will name.
    assert source.count("saveLoreOverrides(") >= 9
    assert "/lore_overrides" in source
    # The PATCH itself is the shared one every lore save goes through
    # (shared-helpers.js), naming the revision the copy was read at.
    assert "Helpers.saveLoreOverrides({ fetch: request }, worldId, held?.revision, mine," in source
    helpers = (WEB / "shared-helpers.js").read_text(encoding="utf-8")
    assert "method: 'PATCH'" in helpers
    assert "body: JSON.stringify({ overrides: attempt.overrides, revision: attempt.revision })" in helpers
    assert "/handbooks/zip" in source


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
@pytest.mark.parametrize('bucket', ['world', 'cities', 'realms'])
def test_saved_names_automatically_redraw_once_and_completion_does_not_loop(bucket):
    result = _run(f"""
      return (async () => {{
        const bucket = {json.dumps(bucket)};
        const names = {{world:'Before',cities:{{C1:'Before'}},realms:{{C1:'Before'}}}};
        const state = {{activeWorldId:'one',activeWorldData:{{summary:{{names}}}}}};
        const changed = JSON.parse(JSON.stringify(names));
        if (bucket === 'world') changed.world = 'After'; else changed[bucket].C1 = 'After';
        let redraws = 0;
        const world = {{name:'After',manifest:{{health:{{maps_stale:true}}}},
          summary:{{names:changed,atlas_plates:[{{kind:'world',variant:'named'}}]}}}};
        const controller = lore.create({{document:{{getElementById:()=>null}}, state,
          elements:{{activeWorldTitle:{{}}}},
          fetch:async()=>({{ok:true,json:async()=>JSON.parse(JSON.stringify(world))}}),
          refreshAtlasLabels:async()=>{{redraws++;}}}});
        await controller.refreshWorldData();
        await controller.refreshWorldData(); // completion / unrelated prose save
        return {{redraws,names:state.activeWorldData.summary.names}};
      }})();
    """)
    assert result['redraws'] == 1
    assert result['names'][bucket] == ('After' if bucket == 'world' else {'C1': 'After'})


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_read_of_names_another_window_saved_leaves_the_redraw_to_that_window():
    result = _run("""
      return (async () => {
        const state = {activeWorldId:'one',activeWorldData:{summary:{names:{world:'Before'}}}};
        let redraws = 0;
        const controller = lore.create({document:{getElementById:()=>null}, state,
          elements:{activeWorldTitle:{}},
          fetch:async()=>({ok:true,json:async()=>({name:'After',manifest:{health:{maps_stale:true}},
            summary:{names:{world:'After'},atlas_plates:[{kind:'world',variant:'named'}]}})}),
          refreshAtlasLabels:async()=>{redraws++;}});
        await controller.refreshWorldData({redrawLabels:false});
        return {redraws,name:state.activeWorldData.summary.names.world};
      })();
    """)
    assert result == {'redraws': 0, 'name': 'After'}


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
@pytest.mark.parametrize('switch_world', [False, True])
def test_saved_canon_awaits_new_map_catalog_before_redrawing(switch_world):
    result = _run("""
      return (async()=>{
        const state={activeWorldId:'one',activeWorldData:{summary:{names:{world:'Before'}}}};
        let release,catalogs=0,redraws=0;
        const controller=lore.create({document:{getElementById:()=>null},state,
          elements:{activeWorldTitle:{}},
          fetch:async()=>({ok:true,json:async()=>({name:'After',manifest:{health:{maps_stale:true}},
            summary:{names:{world:'After'},atlas_plates:[{kind:'world',variant:'named'}]}})}),
          loadMapCatalog:()=>{catalogs++;return new Promise(resolve=>{release=resolve;});},
          refreshAtlasLabels:async()=>{redraws++;}});
        const pending=controller.refreshWorldData();
        await new Promise(resolve=>setTimeout(resolve,0));
        const before={catalogs,redraws};
        if(SWITCH_WORLD)state.activeWorldId='two';
        release?.();await pending;
        return {before,catalogs,redraws};
      })();
    """.replace('SWITCH_WORLD', json.dumps(switch_world)))
    assert result['before'] == {'catalogs': 1, 'redraws': 0}
    assert result['catalogs'] == 1
    assert result['redraws'] == (0 if switch_world else 1)


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
@pytest.mark.parametrize("receipt", ["after", "before"])
def test_folder_rename_follows_only_the_canonical_label_job(receipt):
    result = _run("""
      return (async () => {
        const receipt = """ + json.dumps(receipt) + """;
        const state = {activeWorldId: 'before', loreOverrides: {renames: {world: 'After'}},
          activeWorldData: {summary: {names: {world: 'Before'}}}};
        let catalogs = 0;
        const redraws = [];
        globalThis.AtlasWorldFolder = {current: () => state.activeWorldId};
        const controller = lore.create({state, document: {getElementById: () => null},
          elements: {activeWorldTitle: {}}, setTimeout: () => {},
          loadMapCatalog: async () => { catalogs++; },
          refreshAtlasLabels: async options => { redraws.push(options); },
          fetch: async (url, options = {}) => {
            if (options.method === 'PATCH') {
              state.activeWorldId = 'after';
              return {ok: true, json: async () => ({overrides: state.loreOverrides,
                revision: 'r2', atlas_label_job: receipt, folder: {moved_from: 'before', world_id: 'after'}})};
            }
            if (url !== '/api/worlds/after') throw new Error(url);
            return {ok: true, json: async () => ({name: 'After', manifest: {health: {maps_stale: true}},
              summary: {names: {world: 'After'}, atlas_plates: [{variant: 'named'}]}})};
          }});
        const saved = await controller.save('rename', {record: false});
        return {saved, catalogs, redraws, title: state.activeWorldData.name};
      })();
    """)
    assert result == {'saved': True, 'catalogs': 1, 'title': 'After',
                      'redraws': [{'ownedWorldId': 'after'}] if receipt == 'after' else []}


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_world_switch_during_name_refresh_cannot_redraw_the_next_world():
    result = _run("""
      return (async () => {
        const state = {activeWorldId:'one', activeWorldData:{summary:{names:{world:'One'}}}};
        let redraws=0, respond;
        const controller = lore.create({document:{getElementById:()=>null},state,
          fetch:()=>new Promise(resolve=>{respond=resolve;}),refreshAtlasLabels:()=>{redraws++;}});
        const pending = controller.refreshWorldData();
        state.activeWorldId='two';
        respond({ok:true,json:async()=>({name:'Changed One',manifest:{health:{maps_stale:true}},
          summary:{names:{world:'Changed One'},atlas_plates:[{kind:'world'}]}})});
        await pending;
        return {redraws,name:state.activeWorldData.summary.names.world};
      })();
    """)
    assert result == {'redraws': 0, 'name': 'One'}


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_lore_rename_catalog_groups_natural_regions_and_lists_every_settlement():
    result = _run("""
      const state = {activeWorldData: {
        lore: {realms: [], cultures: [], religions: [], places_of_power: []},
        summary: {names: {cities: {C1: 'Capital', s7: 'Birchrest'}}},
      }};
      const regions = [
        {id: 'phys_2', name: 'Gwaeleryn', label: 'frozen hills', landform: 'hills', area_km2: 5},
        {id: 'phys_1', name: 'Sunyama', label: 'alpine mountains', landform: 'mountains', area_km2: 9},
      ];
      const controller = lore.create({document: {}, state,
        landRegions: () => regions,
        groupLandRegions: rows => [
          {key: 'mountains', regions: rows.filter(r => r.landform === 'mountains')},
          {key: 'hills', regions: rows.filter(r => r.landform === 'hills')},
        ],
        landformLabel: key => ({hills: 'Hills', mountains: 'Mountains'})[key],
      });
      const escape = value => String(value).replace(/[&<>"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
      const option = (value, label) => `<option value="${escape(value)}">${escape(label)}</option>`;
      const region = controller.renameOptions('region');
      return {town: controller.renameOptions('town'), region,
        markup: controller.renameTargetMarkup(region, option),
        flat: controller.renameTargetMarkup(controller.renameOptions('town'), option)};
    """)
    assert result["town"] == [{"value": "C1", "label": "Capital (C1)"},
                              {"value": "s7", "label": "Birchrest (s7)"}]
    assert result["region"] == [
        {"value": "phys_1", "label": "Sunyama · alpine mountains", "group": "Mountains"},
        {"value": "phys_2", "label": "Gwaeleryn · frozen hills", "group": "Hills"},
    ]
    assert result["markup"].startswith('<optgroup label="Mountains">')
    assert '<optgroup label="Hills"><option value="phys_2">' in result["markup"]
    assert "<optgroup" not in result["flat"]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_renaming_a_renamed_thing_updates_the_earlier_override():
    result = _run("""
      const calls = [];
      const state = {activeWorldId: 'w1',
        loreOverrides: {renames: {realms: {Nimavaniath: 'The Amber March'}}}};
      const controller = lore.create({document: {getElementById: () => null}, state,
        fetch: async () => ({ok: true, json: async () => ({})}),
        elements: {activeWorldTitle: {}}});
      controller.saveStub = true;
      return controller.rename('realms', 'realm_1', 'The Amber Reach', 'The Amber March')
        .then(() => state.loreOverrides.renames.realms)
        .catch(() => state.loreOverrides.renames.realms);
    """)
    assert result == {"Nimavaniath": "The Amber Reach"}



@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_note_save_commits_only_acknowledged_data_and_never_destroys_inline_drafts():
    result = _run("""
      return (async () => {
        const state = {activeWorldId:'one', loreOverrides:{notes:{kept:'Earlier answer'}},
          activeWorldData:{lore:{}}};
        let respond, rerenders = 0;
        const editor = lore.create({document:{getElementById:()=>null}, state,
          fetch:() => new Promise(resolve => {respond=resolve;}),
          renderActiveCodexView:() => {rerenders++;}});
        const pending = editor.saveNote('new', 'My draft');
        const during = JSON.parse(JSON.stringify(state.loreOverrides));
        respond({ok:false, json:async()=>({error:'Disk write failed'})});
        const failed = await pending;
        const afterFailure = JSON.parse(JSON.stringify(state.loreOverrides));
        const retry = editor.saveNote('new', 'My draft');
        respond({ok:true, json:async()=>({overrides:{notes:{kept:'Earlier answer',new:'My draft'}},
          lore:{world_name:'One'}})});
        const saved = await retry;
        return {during, failed, afterFailure, saved, overrides:state.loreOverrides, rerenders};
      })();
    """)
    assert result["during"] == result["afterFailure"] == {"notes": {"kept": "Earlier answer"}}
    assert result["failed"] == {"ok": False, "error": "Disk write failed"}
    assert result["saved"] == {"ok": True}
    assert result["overrides"]["notes"]["new"] == "My draft"
    assert result["rerenders"] == 0


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_an_answer_form_replaces_only_the_saved_answer_it_opened_on():
    """The inline answer's save names the text it opened on: a form opened
    on the blank template never writes over an answer that arrived (or was
    saved in another window) after it opened, held copy or 409 copy."""
    result = _run("""
      return (async () => {
        const writes = [];
        let server = {notes:{water:'The wardens keep the well.'}}, revision = 'r2';
        const fetch = async (_url, options = {}) => {
          if (options.method !== 'PATCH') return {ok:true, json:async()=>({overrides:server, revision})};
          const body = JSON.parse(options.body);
          if (body.revision !== revision) return {ok:false, status:409,
            json:async()=>({error:'stale', conflict:{overrides:server, revision}})};
          writes.push(body.overrides.notes);
          server = body.overrides; revision = revision + '+';
          return {ok:true, json:async()=>({overrides:server, revision})};
        };
        const state = {activeWorldId:'one', loreOverrides:null, loreSaved:null};
        let read = 0;
        const editor = lore.create({document:{getElementById:()=>null}, state, fetch,
          answersRead:() => { read++; }});
        // Before the answers are read nothing is written.
        const unread = await editor.saveNote('water', '## Template', {replaces:''});
        await editor.load();
        // Opened on the blank template ('') while 'The wardens…' was saved.
        const blank = await editor.saveNote('water', '## Template', {replaces:''});
        // Opened on the saved answer: the edit goes through.
        const edit = await editor.saveNote('water', 'The pilgrims elect the wardens.',
          {replaces:'The wardens keep the well.'});
        // Another window answers meanwhile; this window still holds r2+.
        server = {notes:{water:'Elsewhere.'}}; revision = 'r9';
        const raced = await editor.saveNote('water', 'Mine.', {replaces:'The pilgrims elect the wardens.'});
        return {unread, blank, edit, raced, writes, server:server.notes, read};
      })();
    """)
    assert result["unread"]["ok"] is False and "still being read" in result["unread"]["error"]
    assert result["blank"]["ok"] is False and "saved after this one opened" in result["blank"]["error"]
    assert result["edit"] == {"ok": True}
    assert result["raced"]["ok"] is False and "saved after this one opened" in result["raced"]["error"]
    assert result["writes"] == [{"water": "The pilgrims elect the wardens."}]
    assert result["server"] == {"water": "Elsewhere."}
    assert result["read"] == 1


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_concurrent_answers_wait_for_acknowledged_state_before_merging():
    result = _run("""
      return (async () => {
        const state = {activeWorldId:'one', loreOverrides:{notes:{}}};
        const writes = [], releases = [];
        const editor = lore.create({document:{getElementById:()=>null}, state,
          fetch:(_url, options) => {
            const overrides = JSON.parse(options.body).overrides;
            writes.push(overrides.notes);
            return new Promise(resolve => releases.push(() => resolve({
              ok:true, json:async()=>({overrides})})));
          }});
        const first = editor.saveNote('first', 'First answer');
        const second = editor.saveNote('second', 'Second answer');
        const before = writes.length;
        releases.shift()(); await first;
        releases.shift()(); await second;
        return {before, writes, notes:state.loreOverrides.notes};
      })();
    """)
    assert result['before'] == 1
    assert result['writes'] == [
        {'first': 'First answer'},
        {'first': 'First answer', 'second': 'Second answer'},
    ]
    assert result['notes'] == result['writes'][-1]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_canon_edits_undo_and_redo_through_the_same_whole_document_save():
    result = _run("""
      const saved = [];
      const state = {activeWorldId: 'w1'};
      const fetch = async (url, options = {}) => {
        if (options.method === 'PATCH') {
          const body = JSON.parse(options.body); saved.push(body.overrides);
          return {ok: true, json: async () => ({overrides: body.overrides})};
        }
        if (url.endsWith('/lore_overrides')) return {ok: true, json: async () => ({overrides: {renames: {}}})};
        return {ok: true, json: async () => ({name: 'W', lore: null})};
      };
      const controller = lore.create({document: {getElementById: () => null}, state, fetch,
        elements: {activeWorldTitle: {}}});
      return (async () => {
        await controller.load();
        await controller.rename('realms', 'realm_1', 'The Amber March');
        await controller.rename('realms', 'realm_2', 'The Salt Coast');
        const afterTwo = controller.history();
        await controller.undo();
        const afterUndo = JSON.parse(JSON.stringify(state.loreOverrides.renames.realms));
        await controller.redo();
        const afterRedo = JSON.parse(JSON.stringify(state.loreOverrides.renames.realms));
        await controller.undo(); await controller.undo();
        const bare = JSON.parse(JSON.stringify(state.loreOverrides.renames.realms || {}));
        const nothing = await controller.undo();
        return {afterTwo, afterUndo, afterRedo, bare, nothing, saves: saved.length, final: controller.history()};
      })();
    """)
    assert result["afterTwo"]["undo"] == ["renaming realm_1 to The Amber March", "renaming realm_2 to The Salt Coast"]
    assert result["afterUndo"] == {"realm_1": "The Amber March"}
    assert result["afterRedo"] == {"realm_1": "The Amber March", "realm_2": "The Salt Coast"}
    assert result["bare"] == {}
    assert result["nothing"] is False
    assert result["saves"] == 6, "two edits, undo, redo, two undos: each a whole-document save"
    assert result["final"] == {"undo": [], "redo": ["renaming realm_1 to The Amber March",
                                                    "renaming realm_2 to The Salt Coast"][::-1]}


# A server that keeps one overrides document and its revision, and answers a
# save made from an older revision the way the route does.
LORE_SERVER = """
  const disk = {revision: 1, overrides: {renames: {}, markets: {edits: {}}}};
  const writes = [], refused = [];
  const elements = new Map();
  const node = id => {
    if (!elements.has(id)) elements.set(id, {id, textContent: '', style: {}, dataset: {},
      hidden: new Set(['le-conflict']).has(id),
      classList: {toggle(name, on) { if (name === 'hidden') node(id).hidden = on; }}});
    return elements.get(id);
  };
  const document = {getElementById: id => id === 'lore-editor-body' ? null : node(id)};
  const copy = value => JSON.parse(JSON.stringify(value));
  const fetch = async (url, options = {}) => {
    if (url.endsWith('/lore_overrides') && !options.method)
      return {ok: true, status: 200, json: async () => ({overrides: copy(disk.overrides), revision: `r${disk.revision}`})};
    if (options.method === 'PATCH') {
      const body = JSON.parse(options.body);
      if (body.revision !== `r${disk.revision}`) return refused.push(body.revision) && {ok: false, status: 409, json: async () => ({
        error: 'The lore changed in another window or editor since this one read it.',
        conflict: {overrides: copy(disk.overrides), revision: `r${disk.revision}`}})};
      writes.push(body.overrides);
      disk.overrides = copy(body.overrides); disk.revision += 1;
      return {ok: true, status: 200, json: async () => ({overrides: copy(disk.overrides), revision: `r${disk.revision}`})};
    }
    return {ok: true, json: async () => ({name: 'W', lore: null, lore_revision: `r${disk.revision}`})};
  };
  // Another window or panel saving straight to the server.
  const elsewhere = change => { change(disk.overrides); disk.revision += 1; };
  const state = {activeWorldId: 'w1'};
  const editor = lore.create({document, state, fetch, elements: {activeWorldTitle: {}},
    setTimeout: () => {}});
"""


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
@pytest.mark.parametrize('outcome', ['ready', 'failed', 'switched', 'newer'])
def test_durable_canon_status_does_not_wait_for_map_catalogue(outcome):
    result = _run(LORE_SERVER + """
      return (async () => {
        let release, reject, catalogStarted;
        let calls = 0;
        const started = new Promise(resolve => { catalogStarted = resolve; });
        const notices = [];
        const controller = lore.create({document, state, fetch, elements: {activeWorldTitle: {}},
          setTimeout: () => {}, announceInteraction: (...args) => notices.push(args),
          loadMapCatalog: () => {
            if (++calls > 1) return;
            catalogStarted();
            return new Promise((yes, no) => { release = yes; reject = no; });
          }});
        await controller.load();
        const pending = controller.rename('realms', 'realm_1', 'The Amber March');
        await started;
        const before = {status: node('lore-editor-status').textContent,
                        name: disk.overrides.renames.realms.realm_1, revision: state.loreSaved.revision};
        if (OUTCOME === 'switched') {
          state.activeWorldId = 'w2';
          node('lore-editor-status').textContent = 'New world status';
        }
        if (OUTCOME === 'newer') {
          await controller.rename('realms', 'realm_1', 'The Amber Reach');
        }
        if (OUTCOME === 'ready') release();
        else reject(new Error('The map catalogue is unavailable'));
        return {before, saved: await pending, status: node('lore-editor-status').textContent, notices,
          finalName: disk.overrides.renames.realms.realm_1};
      })();
    """.replace('OUTCOME', json.dumps(outcome)))
    assert result['before'] == {'status': 'saved & reapplied', 'name': 'The Amber March', 'revision': 'r2'}
    assert result['saved'] is True
    assert result['finalName'] == ('The Amber Reach' if outcome == 'newer' else 'The Amber March')
    assert result['status'] == ('New world status' if outcome == 'switched' else 'saved & reapplied')
    assert result['notices'] == ([['failed', 'saved & reapplied', 'The map catalogue is unavailable']]
                                 if outcome == 'failed' else [])


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_stale_canon_edit_keeps_what_another_window_saved_or_says_why_it_cannot():
    result = _run(LORE_SERVER + """
      return (async () => {
        await editor.load();
        // The market editor in another window keeps a currency meanwhile.
        elsewhere(doc => { doc.markets.currency = {name: 'crown', per_index: 2}; });
        const merged = await editor.rename('realms', 'realm_1', 'The Amber March');
        const afterMerge = {disk: copy(disk.overrides), status: node('lore-editor-status').textContent,
                            held: copy(state.loreOverrides)};
        // Then that window renames the same realm: the same entry on both sides.
        elsewhere(doc => { doc.renames.realms.realm_1 = 'The Salt March'; });
        const before = writes.length;
        const clash = await editor.rename('realms', 'realm_1', 'The Amber Reach');
        return {merged, afterMerge, clash, written: writes.length - before,
                disk: copy(disk.overrides), mine: state.loreOverrides.renames.realms.realm_1,
                shown: !node('le-conflict').hidden, message: node('le-conflict-text').textContent,
                status: node('lore-editor-status').textContent};
      })();
    """)
    assert result["merged"] is True
    # Both edits survive: their currency, my rename.
    assert result["afterMerge"]["disk"]["markets"]["currency"]["name"] == "crown"
    assert result["afterMerge"]["disk"]["renames"]["realms"] == {"realm_1": "The Amber March"}
    assert result["afterMerge"]["held"] == result["afterMerge"]["disk"]
    assert result["afterMerge"]["status"] == "saved & reapplied, with the changes made elsewhere kept"
    # The same entry: nothing written, the newer name stays, the author's
    # edit stays in the editor and the page says why.
    assert result["clash"] is False and result["written"] == 0
    assert result["disk"]["renames"]["realms"]["realm_1"] == "The Salt March"
    assert result["mine"] == "The Amber Reach"
    assert result["shown"] is True
    assert result["message"].startswith("Not saved: another window or editor has changed the same names")
    assert result["status"] == "not saved: changed elsewhere"


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_undo_takes_back_this_editors_edit_and_keeps_what_was_saved_since():
    result = _run(LORE_SERVER + """
      return (async () => {
        await editor.load();
        await editor.rename('realms', 'realm_1', 'The Amber March');
        // The describe sheet (or another window) saves a note afterwards.
        elsewhere(doc => { doc.notes = {kept: 'Written elsewhere'}; });
        const undone = await editor.undo();
        const afterUndo = copy(disk.overrides);
        const redone = await editor.redo();
        return {undone, afterUndo, redone, disk: copy(disk.overrides)};
      })();
    """)
    assert result["undone"] is True
    assert result["afterUndo"]["renames"].get("realms", {}) == {}
    assert result["afterUndo"]["notes"] == {"kept": "Written elsewhere"}
    assert result["redone"] is True
    assert result["disk"]["renames"]["realms"] == {"realm_1": "The Amber March"}
    assert result["disk"]["notes"] == {"kept": "Written elsewhere"}


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_rename_saved_through_its_own_route_reaches_the_editor_before_its_next_save():
    """A name lock (PATCH names) writes the overrides itself and then refreshes
    the world; the editor takes that copy then, so its next save is made from
    it instead of being answered 409."""
    result = _run(LORE_SERVER + """
      return (async () => {
        await editor.load();
        state.loreOverrides.notes = {draft: 'Unsaved, kept'};
        elsewhere(doc => { doc.renames.cities = {C1: 'Westhaven'}; });
        await editor.refreshWorldData();
        const held = copy(state.loreOverrides);
        await editor.rename('realms', 'realm_1', 'The Amber March');
        return {held, refused, disk: copy(disk.overrides)};
      })();
    """)
    assert result["held"]["renames"]["cities"] == {"C1": "Westhaven"}
    assert result["held"]["notes"] == {"draft": "Unsaved, kept"}
    assert result["refused"] == []
    assert result["disk"]["renames"] == {"cities": {"C1": "Westhaven"},
                                         "realms": {"realm_1": "The Amber March"}}


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_an_earlier_saves_timer_leaves_a_later_saves_saved_line():
    # Two saves in a row both say "saved & reapplied"; the first save's
    # timer used to put the resting line back over the second's.
    server = (LORE_SERVER
              .replace("setTimeout: () => {}", "setTimeout: callback => timers.push(callback)")
              .replace("const writes = [], refused = [];",
                       "const writes = [], refused = [], timers = [];"))
    result = _run(server + """
      return (async () => {
        await editor.load();
        await editor.rename('realms', 'realm_1', 'The Amber March');
        await editor.rename('realms', 'realm_2', 'The Salt Coast');
        const status = node('lore-editor-status');
        timers[0]();
        const afterFirst = status.textContent;
        timers[1]();
        return {afterFirst, afterSecond: status.textContent, timers: timers.length};
      })();
    """)
    assert result == {"afterFirst": "saved & reapplied",
                      "afterSecond": "survives regeneration", "timers": 2}


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_typed_lore_fields_outlive_the_editor_and_come_back_on_reopen():
    result = _run("""
      const store = new Map();
      globalThis.localStorage = {getItem: key => store.has(key) ? store.get(key) : null,
        setItem: (key, value) => store.set(key, String(value)), removeItem: key => store.delete(key)};
      const fields = new Map(), handlers = new Map();
      const node = id => {
        if (!fields.has(id)) fields.set(id, {id, value: '', textContent: '', style: {}, dataset: {}, options: [],
          classList: {toggle() {}}, querySelectorAll() { return []; },
          addEventListener(type, handler) { handlers.set(id + ':' + type, handler); },
          removeEventListener() {}});
        return fields.get(id);
      };
      const document = {getElementById: node};
      const state = {activeWorldId: 'w1'};
      const fetch = async () => ({ok: true, json: async () => ({overrides: {renames: {}}, revision: 'r1'})});
      const open = () => { const editor = lore.create({document, state, fetch, elements: {activeWorldTitle: {}}}); editor.init(); return editor; };
      return (async () => {
        let editor = open();
        await editor.load();
        node('le-event-text').value = 'The comet returned.';
        handlers.get('lore-editor-body:input')({target: node('le-event-text')});
        node('le-note-text').value = 'typed then removed';
        handlers.get('lore-editor-body:input')({target: node('le-note-text')});
        node('le-note-text').value = '';
        handlers.get('lore-editor-body:input')({target: node('le-note-text')});
        const kept = JSON.parse(store.get('cartovox.loreEditorDraft.v1:w1'));
        editor.dispose();
        // Closed and opened again: the field starts empty and gets its words back.
        node('le-event-text').value = '';
        editor = open();
        await editor.load();
        const restored = node('le-event-text').value;
        const status = node('lore-editor-status').textContent;
        state.activeWorldId = 'w2';
        await editor.load();
        const otherWorld = store.has('cartovox.loreEditorDraft.v1:w2');
        state.activeWorldId = 'w1';
        await handlers.get('le-reload-latest:click')();
        return {kept: Object.keys(kept), keptValue: kept['le-event-text'].value, restored, status,
                otherWorld, afterReload: store.has('cartovox.loreEditorDraft.v1:w1')};
      })();
    """)
    assert result["kept"] == ["le-event-text"]
    assert result["keptValue"] == "The comet returned."
    assert result["restored"] == "The comet returned."
    assert result["status"] == "1 unsaved field kept from last time"
    assert result["otherWorld"] is False
    # Asking for the latest lore sets the drafts aside.
    assert result["afterReload"] is False


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_raw_json_draft_comes_back_with_the_lore_it_was_started_from():
    result = _run("""
      const store = new Map();
      globalThis.localStorage = {getItem: key => store.has(key) ? store.get(key) : null,
        setItem: (key, value) => store.set(key, String(value)), removeItem: key => store.delete(key)};
      const fields = new Map(), handlers = new Map();
      const node = id => {
        if (!fields.has(id)) fields.set(id, {id, value: '', textContent: '', style: {}, dataset: {}, options: [],
          classList: {toggle() {}}, querySelectorAll() { return []; },
          addEventListener(type, handler) { handlers.set(id + ':' + type, handler); },
          removeEventListener() {}});
        return fields.get(id);
      };
      const document = {getElementById: node};
      const state = {activeWorldId: 'w1', activeWorldData: {
        lore: {world_name: 'Test', realms: [], cultures: [], religions: [], timeline: [], story_hooks: []},
        summary: {names: {}}}};
      let saved = {renames: {}};
      const fetch = async () => ({ok: true, json: async () => ({overrides: saved, revision: 'r1'})});
      const open = () => { const editor = lore.create({document, state, fetch, elements: {activeWorldTitle: {}}}); editor.init(); return editor; };
      return (async () => {
        let editor = open();
        await editor.load();
        const started = node('le-json').value;
        node('le-json').value = '{"renames": {}, "notes": {"tide": "Typed in the JSON"}}';
        handlers.get('lore-editor-body:input')({target: node('le-json')});
        const kept = JSON.parse(store.get('cartovox.loreEditorDraft.v1:w1'))['le-json'];
        editor.dispose();
        // Meanwhile the lore moved on (a rename saved elsewhere).
        saved = {renames: {cities: {C1: 'Saltmere'}}};
        node('le-json').value = '';
        editor = open();
        await editor.load();
        const restored = node('le-json').value;
        await handlers.get('le-apply-json:click')();
        return {base: kept.base === started && started.includes('renames'), restored,
                warned: node('lore-editor-status').textContent};
      })();
    """)
    assert result["base"] is True
    assert result["restored"] == '{"renames": {}, "notes": {"tide": "Typed in the JSON"}}'
    # The draft began before the rename, so Save JSON warns before taking it back.
    assert result["warned"] == "not saved: the lore changed since this JSON was started"

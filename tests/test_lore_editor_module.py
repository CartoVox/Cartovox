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
    # plus Undo, Redo, and the recorded events' era selector.
    # Realms & settlements is a line and a way to the world dashboard here,
    # filled and listened to by realms-control.js, so it adds none.
    assert len(result["added"]) == 17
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
        ('refreshWorldData', 'refreshWorldData', []),
        ('setupLoreEditor', 'init', []),
    ])


def test_lore_editor_owns_durable_override_routes_and_all_save_paths():
    source = (WEB / "lore-editor.js").read_text(encoding="utf-8")
    # Every edit button saves through the one whole-document path, each with
    # the label its Undo will name.
    assert source.count("saveLoreOverrides(") >= 9
    assert "/lore_overrides" in source
    assert "method: 'PATCH'" in source
    assert "body: JSON.stringify({ overrides: state.loreOverrides })" in source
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

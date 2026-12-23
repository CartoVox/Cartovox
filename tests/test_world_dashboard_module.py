"""Executable ownership and stale-response contracts for the World dashboard."""

from app_composition_probe import run_app_section


import json
import re
import shutil
import subprocess
import textwrap
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
NODE = shutil.which("node")


def _run(script):
    module = (WEB / "world-dashboard.js").as_posix()
    source = textwrap.dedent(f"""
        const worldDashboard = require({json.dumps(module)});
        function element(id) {{
          const classes = new Set();
          return {{id,innerHTML:'',textContent:'',dataset:{{}},style:{{}},value:'',
            classList:{{add:name=>classes.add(name),remove:name=>classes.delete(name),
              contains:name=>classes.has(name),
              toggle(name,on){{if(on)classes.add(name);else classes.delete(name);}}}},
          }};
        }}
        const host=element('world-build-record');
        const dashboard=element('world-dashboard');
        const controls={{'world-build-record':host,'world-dashboard':dashboard}};
        const listeners=new Map();
        const document={{
          getElementById:id=>controls[id]||null,
          addEventListener(name,handler){{
            if(!listeners.has(name)) listeners.set(name,new Set());
            listeners.get(name).add(handler);
          }},
          removeEventListener(name,handler){{listeners.get(name)?.delete(handler);}},
        }};
        const escapeHtml=value=>String(value??'').replaceAll('&','&amp;')
          .replaceAll('<','&lt;').replaceAll('>','&gt;').replaceAll('"','&quot;');
        {script}
    """)
    result = subprocess.run(
        [NODE, "-e", source], capture_output=True, text=True, timeout=60)
    if result.returncode != 0:
        raise AssertionError(result.stderr.strip() or "node failed")
    return json.loads(result.stdout)


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
@pytest.mark.parametrize('failure', [False, True])
def test_previous_version_drawing_pause_covers_mutation_and_reopen(failure):
    result = _run("""
      (async()=>{
        const events=[];
        const controller=worldDashboard.create({document,
          state:{activeWorldId:'kept',activeWorldData:{version_update:{kept_from:{world_id:'source'}}}},
          requestConfirmation:async()=>true,
          pauseMapDrawing:()=>{events.push('pause');return()=>events.push('resume');},
          fetch:async()=>{events.push('post');return {ok:!FAILURE,
            json:async()=>({world_id:'source',error:'failed'})};},
          loadArchive:async()=>events.push('archive'),
          openWorld:async()=>events.push('open'),announce:()=>events.push('notice')});
        controller.init();await controller.putBackVersion();controller.dispose();
        process.stdout.write(JSON.stringify(events));
      })();
    """.replace('FAILURE', json.dumps(failure)))
    assert result == (['pause', 'post', 'notice', 'resume'] if failure else
                      ['pause', 'post', 'archive', 'open', 'resume'])


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_saved_story_mismatch_is_visible_beside_the_thesis():
    result = _run("""
      const controller=worldDashboard.create({document,state:{activeWorldId:'world_1'},escapeHtml});
      controller.init();controller.render({name:'A world',brief:{thesis:'Three continents.'},
        manifest:{},summary:{},preview:{},stats:{},story_checks:[{
          kind:'count',mode:'must',metric:'major_continent_count',passed:false,value:5,
          label:'Three continents',target:'exactly 3 major continents'}]});
      process.stdout.write(JSON.stringify({html:dashboard.innerHTML}));
    """)
    assert 'Missed:' in result['html']
    assert '5 major continents, where you asked for exactly 3 major continents' in result['html']
    assert result['html'].index('Missed:') < result['html'].index('dashboard-facts')


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_world_built_from_a_card_says_which_of_its_promises_held():
    result = _run("""
      const controller=worldDashboard.create({document,state:{activeWorldId:'world_1'},escapeHtml});
      controller.init();controller.render({name:'A world',brief:{thesis:'Three continents.'},
        manifest:{},summary:{},preview:{},stats:{},story_checks:[
          {id:'count-b2d3c7165e',label:'three continents',passed:false,
           actual:'2 major continents',target:'exactly 3 major continents'},
          {id:'topology-9551633595',label:'No overwhelming landmass',passed:true,
           actual:'51%',target:'≤ 82%'}],
        candidate_promise:{inputs_match:true,checks:[
          {id:'count-b2d3c7165e',label:'three continents',card_passed:true,
           saved_passed:false,held:false,changed:true,on_card:'3 major continents'},
          {id:'topology-9551633595',label:'No overwhelming landmass',card_passed:true,
           saved_passed:true,held:true,changed:false,on_card:'48%'}]}});
      process.stdout.write(JSON.stringify({html:dashboard.innerHTML}));
    """)
    html = result['html']
    assert 'The preview you picked:' in html
    assert 'The finished world kept 1 of the 2 things its preview showed.' in html
    assert ('three continents: 2 major continents, where you asked for exactly 3 major continents.'
            ' The preview showed 3 major continents.') in html
    assert 'No overwhelming landmass: 51%, where you asked for ≤ 82%.</li>' in html
    assert 'Card grid' not in html and 'Chosen card' not in html
    assert 'different settings' not in html


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_raw_revision_is_presented_only_once_in_world_panel_content():
    result = _run("""
      const controller=worldDashboard.create({document,state:{activeWorldId:'world_1'},
        escapeHtml,value:value=>String(value??'—')});
      controller.init();controller.render({name:'One place',active_revision:'r0001',
        revision_count:1,seed:7,brief:{},summary:{},preview:{},stats:{},manifest:{
          revisions:[{id:'r0001',kind:'generation',label:'Initial generation',created_at:1762819200}]}});
      process.stdout.write(JSON.stringify({html:dashboard.innerHTML}));
    """)
    # Said as the day it was saved; the id is data for what waits on it.
    # (The day is written as the device's clock and language write it.)
    assert re.search(r'data-active-revision="r0001">Current version, saved [^<]*1[01][^<]*</span>',
                     result["html"])
    assert "Active r0001" not in result["html"]
    assert "<strong>r0001</strong>" not in result["html"]
    assert "1 revision" not in result["html"]
    assert "Initial generation" in result["html"]
    assert "Current version" in result["html"]


@pytest.mark.skipif(not NODE, reason="node is required")
def test_rebuild_source_refreshes_without_recreating_the_controls():
    result = _run("""
      const settings=element('world-rebuild-settings'),mode=element('world-rebuild-mode');
      controls[settings.id]=settings;controls[mode.id]=mode;
      const state={activeWorldId:'one'};
      const controller=worldDashboard.create({document,state,escapeHtml});
      const seen=[];
      for(const source of ['recipe','terrain','world']){
        controller.render({has_numerical_archive:true,rebuild_preservation:{mode:source}});
        seen.push({hidden:settings.hidden,key:mode.dataset.i18n,text:mode.textContent});
      }
      state.activeWorldId=null;controller.render({});
      process.stdout.write(JSON.stringify({seen,hidden:settings.hidden,same:controls[settings.id]===settings}));
    """)
    assert result == {'seen': [
        {'hidden': False, 'key': 'Original recipe', 'text': 'Original recipe'},
        {'hidden': False, 'key': 'Saved terrain', 'text': 'Saved terrain'},
        {'hidden': False, 'key': 'Saved world', 'text': 'Saved world'},
    ], 'hidden': True, 'same': True}


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_disclosure_listener_is_single_owned_lazy_and_disposable():
    result = _run("""
      const state={activeWorldId:'world one'};
      const requests=[];
      const controller=worldDashboard.create({document,state,escapeHtml,
        fetch:async url=>{requests.push(url);return {ok:true,
          async json(){return {recorded:false,note:'Older world'};}};}});
      controller.init();controller.init();
      const panel={open:false};
      const summary={closest:selector=>selector==='.build-record-panel'?panel:null};
      const target={closest:selector=>selector==='.build-record-panel > summary'
        ?summary:null};
      const handler=[...listeners.get('click')][0];
      handler({target});
      setTimeout(()=>{
        const beforeDispose=listeners.get('click').size;
        controller.dispose();
        process.stdout.write(JSON.stringify({requests,html:host.innerHTML,
          loadedFor:host.dataset.loadedFor,beforeDispose,
          afterDispose:listeners.get('click').size,
          initialized:controller.isInitialized()}));
      },0);
    """)
    assert result["requests"] == ["/api/worlds/world%20one/build-record"]
    assert result["loadedFor"] == "world one"
    assert "Older world" in result["html"]
    assert result["beforeDispose"] == 1
    assert result["afterDispose"] == 0
    assert result["initialized"] is False


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_pending_build_record_keeps_its_disclosure_across_same_revision_repaint():
    result = _run("""
      (async () => {
        let respond;
        const state = {activeWorldId: 'kept'};
        const heading = element('build-summary');
        const buildPanel = {
          open: true,
          querySelector: () => heading,
          insertAdjacentHTML() {},
          remove() { delete controls[host.id]; },
        };
        const oldContent = {remove() {}};
        dashboard.childNodes = [oldContent, buildPanel];
        dashboard.querySelector = selector => selector.endsWith('.build-record-panel')
          ? buildPanel : null;
        const controller = worldDashboard.create({document, state, escapeHtml,
          fetch: () => new Promise(resolve => { respond = resolve; })});
        controller.init();
        const world = {name: 'Kept', active_revision: 'r0001'};
        controller.render(world);
        Object.defineProperty(dashboard, 'innerHTML', {set() { buildPanel.remove(); }});
        const pending = controller.loadBuildRecord('kept');
        controller.render(world);
        respond({ok: true, json: async () => ({recorded: false, note: 'Older world'})});
        await pending;
        process.stdout.write(JSON.stringify({
          attached: controls[host.id] === host,
          open: buildPanel.open,
          loaded: host.innerHTML.includes('Older world'),
        }));
      })();
    """)
    assert result == {"attached": True, "open": True, "loaded": True}


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_late_build_record_cannot_overwrite_a_new_world_panel():
    result = _run("""
      let resolveFetch;
      const state={activeWorldId:'old'};
      const controller=worldDashboard.create({document,state,escapeHtml,
        fetch:()=>new Promise(resolve=>{resolveFetch=resolve;})});
      controller.init();
      const pending=controller.loadBuildRecord('old');
      state.activeWorldId='new';
      resolveFetch({ok:true,async json(){return {recorded:false,note:'Stale'};}});
      pending.then(()=>process.stdout.write(JSON.stringify({
        html:host.innerHTML,loadedFor:host.dataset.loadedFor})));
    """)
    assert "Reading the saved configuration" in result["html"]
    assert "Stale" not in result["html"]
    assert result["loadedFor"] == "old"


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_checkpoint_is_encoded_and_updates_only_the_current_world():
    result = _run("""
      const state={activeWorldId:'world one',activeWorldData:{name:'Before'},
        isGenerating:false};
      const calls={requests:[],badges:[],archives:0,announced:[]};
      const controller=worldDashboard.create({document,state,escapeHtml,
        requestTextInput:async()=> 'Before roads',
        fetch:async (url,options)=>{calls.requests.push([url,JSON.parse(options.body)]);
          return {ok:true,async json(){return {world:{id:'world one',name:'After',
            manifest:{},summary:{},preview:{},stats:{}}};}};},
        updateActiveWorldBadge:world=>calls.badges.push(world.name),
        loadArchive:async()=>{calls.archives+=1;},
        announce:(...args)=>calls.announced.push(args),value:value=>String(value??'—')});
      controller.init();
      controller.createCheckpoint().then(()=>process.stdout.write(JSON.stringify({
        calls,name:state.activeWorldData.name,html:dashboard.innerHTML})));
    """)
    assert result["calls"]["requests"] == [[
        "/api/worlds/world%20one/checkpoint", {"label": "Before roads"}]]
    assert result["calls"]["badges"] == ["After"]
    assert result["calls"]["archives"] == 1
    assert result["calls"]["announced"] == []
    assert result["name"] == "After"
    assert "After" in result["html"]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_refused_restore_says_why_in_one_sentence():
    result = _run("""
      const state={activeWorldId:'world_1fd8fe1e631e',isGenerating:false};
      const step=element('generation-step');
      const controller=worldDashboard.create({document,state,escapeHtml,
        elements:{generationStepText:step},
        requestConfirmation:async()=>true,
        fetch:async()=>({ok:false,async json(){return {error:
          'The local CartoVox server could not complete that request.'};}}),
        value:value=>String(value??'—')});
      controller.init();
      controller.restoreRevision('r0012').then(()=>process.stdout.write(JSON.stringify({
        text:step.textContent,generating:state.isGenerating})));
    """)
    assert result["text"] == (
        "Could not restore that saved version: The local CartoVox server could "
        "not complete that request. The active revision remains unchanged.")
    assert result["generating"] is False


def test_app_commands_use_injected_controllers():
    from app_composition_probe import assert_app_commands
    assert_app_commands('world', 'worldDashboardDomain', [
        ('setupWorldDashboard', 'init', []),
        ('renderStatsStrip', 'renderStats', ['sample-stats']),
        ('renderWorldDashboard', 'render', [{'id': 'world-a', 'name': 'World A', 'seed': 17}]),
        ('upgradeSimulationResolution', 'upgradeResolution', []),
        ('loadWorldBuildRecord', 'loadBuildRecord', ['sample-worldId']),
        ('renderWorldBuildRecord', 'renderBuildRecord', [{'id': 'world-a', 'name': 'World A', 'seed': 17}]),
        ('reuseWorldRecipe', 'reuseRecipe', []),
        ('renderProjectFinding', 'renderFinding', ['sample-finding']),
        ('renderProjectFindings', 'renderFindings', ['sample-findings']),
        ('renderSimulationHealth', 'renderHealth', [{'id': 'world-a', 'name': 'World A', 'seed': 17}, 'sample-canLoad', 'sample-reviewFindings']),
        ('loadSimulationHealth', 'loadHealth', [{'id': 'world-a', 'name': 'World A', 'seed': 17}]),
        ('createCheckpoint', 'createCheckpoint', []),
        ('restoreRevision', 'restoreRevision', ['sample-revisionId']),
    ])


def test_opening_a_saved_world_clears_the_preview_badge():
    result = run_app_section('library', """
      const calls=[];elements.activeWorldBadge={hidden:false,textContent:'Approximate Preview',style:{}};
      services.voxelViewer={syncWorld:world=>calls.push(world?.id??null)};
      section.updateActiveWorldBadge({id:'saved',active_revision:'r5',revision_count:7});
      const snapshot={...elements.activeWorldBadge};
      section.updateActiveWorldBadge(null);return {calls,snapshot};
    """)
    assert result == {'calls': ['saved', None],
                      'snapshot': {'hidden': True, 'textContent': '', 'style': {}}}


def _findings_for(world_json):
    return _run(f"""
      const controller=worldDashboard.create({{document,state:{{activeWorldId:'world_1'}},
        escapeHtml,value:value=>String(value??'—')}});
      controller.init();
      controller.render(Object.assign({{name:'A world',brief:{{}},summary:{{}},
        preview:{{}},stats:{{}},manifest:{{}}}}, {world_json}));
      process.stdout.write(JSON.stringify({{html:dashboard.innerHTML}}));
    """)["html"]


GENERATOR = {
    "status": "older", "title": "Made with Delta V2",
    "detail": ("Rebuilding with Delta V4 re-simulates the planet with the newer "
               "generator, so continents and coasts will come out differently."),
}
MIGRATION = {"is_current": False,
             "summary": "Saved with config schema v12: 5 new settings filled from current defaults."}


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_world_another_generator_made_gets_one_notice_with_the_settings_in_it():
    html = _findings_for(json.dumps({"generator": GENERATOR,
                                     "config_migration": MIGRATION}))
    assert "Made with Delta V2" in html
    assert "continents and coasts will come out differently" in html
    assert "5 new settings filled from current defaults" in html
    # One notice, not the generator's and the schema's side by side.
    assert "older settings schema" not in html
    assert html.count("Saved with config schema v12") == 1


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_world_this_generator_made_says_nothing_of_builds():
    html = _findings_for(json.dumps({"generator": None,
                                     "config_migration": {"is_current": True}}))
    assert "Made with" not in html and "older settings schema" not in html
    # A schema change alone keeps its own, narrower warning.
    html = _findings_for(json.dumps({"generator": None, "config_migration": MIGRATION}))
    assert "Made with" not in html
    assert "Saved with an older settings schema" in html


OFFER = {"status": "older", "made_with": "Delta V4", "running": "Delta V6",
         "changes": [], "available": True, "reason": ""}


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_update_to_this_version_replaces_the_generator_notice():
    html = _findings_for(json.dumps({"generator": GENERATOR, "config_migration": MIGRATION,
                                     "version_update": {"offer": OFFER}}))
    assert 'id="world-version-update"' in html
    assert ">Update to this version</button>" in html
    assert "Made with Delta V4" in html
    # Said once, with its action: the finding it answers is not repeated.
    assert "Made with Delta V2" not in html
    blocked = _findings_for(json.dumps({"version_update": {"offer": {
        **OFFER, "available": False, "reason": "Finish or recover this world first."}}}))
    assert 'disabled data-disabled-reason="Finish or recover this world first."' in blocked


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_an_updated_world_and_its_kept_copy_point_at_each_other():
    done = _findings_for(json.dumps({"version_update": {"last": {
        "from_label": "Delta V4", "to_label": "Delta V6", "kept_present": True,
        "summary": "2.1% of the land moved", "kept": {"world_id": "world_kept"},
        "report": {"names": {"waiting": 2}, "entries_waiting": 0}}}}))
    assert "Updated from Delta V4 to Delta V6" in done
    assert 'data-ui-action="open-world" data-world-id="world_kept" data-i18n="Open previous version">Open previous version' in done
    assert 'data-ui-action="open-codex-view" data-view="names"' in done
    kept = _findings_for(json.dumps({"version_update": {"kept_from": {
        "world_id": "world_old", "name": "Old", "updated_to": "Delta V6"}}}))
    assert "Previous version of Old" in kept
    assert 'data-world-id="world_old">Open Old</button>' in kept
    assert 'data-ui-action="put-back-world-version" data-i18n="Use this version">Use this version</button>' in kept
    gone = _findings_for(json.dumps({"version_update": {"last": {
        "from_label": "Delta V4", "to_label": "Delta V6", "kept_present": False}}}))
    assert "world-version-update" not in gone


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_updated_overview_offers_review_when_a_renamed_capital_waits():
    """A renamed capital can wait even when the names-and-notes delta is 0.
    The overview still has to offer Review."""
    html = _findings_for(json.dumps({"version_update": {"last": {
        "from_label": "Delta V4", "to_label": "Delta V6", "kept_present": True,
        "summary": "1 waiting for review", "kept": {"world_id": "world_kept"},
        "report": {"names": {"waiting": 0}, "entries_waiting": 0,
                   "capitals_waiting": 1}}}}))
    assert 'data-ui-action="open-codex-view" data-view="names"' in html


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
@pytest.mark.parametrize('measured', [False, True])
def test_rift_review_is_separate_from_measured_saved_promises(measured):
    result = _run("""
      const controller=worldDashboard.create({document,state:{activeWorldId:'world_1'},escapeHtml});
      controller.init();controller.render({name:'A world',brief:{thesis:'The Old Empire calls this the Rift.'},
        manifest:{},summary:{},preview:{},stats:{},candidate_promise:{inputs_match:true,
          checks:MEASURED ? [{id:'m',card_passed:true,saved_passed:true,held:true}] : [],
          review_checks:[{label:'Rift valleys and flooded grabens <author>',
            unmeasured:'Current geometry checks do not observe rifts.'}]}});
      process.stdout.write(JSON.stringify({html:dashboard.innerHTML}));
    """.replace('MEASURED', json.dumps(measured)))
    assert '1 left for you to judge: Rift valleys and flooded grabens &lt;author&gt;.' in result['html']
    assert ('kept the one thing its preview showed' in result['html']) is measured
    assert '<li class="review"><strong data-i18n="The preview you picked:">The preview you picked:</strong>' in result['html']
    assert 'The Old Empire calls this the Rift.' in result['html']



@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_sharper_preview_discloses_the_current_unmeasured_shape_boundary():
    result = _run("""
      const controller=worldDashboard.create({document,state:{activeWorldId:null},escapeHtml});
      controller.init();controller.render({name:'Candidate',manifest:{},summary:{},stats:{},
        preview:{contract:{checks:[{label:'Rift valleys and flooded grabens',scored:false,
          unmeasured:'Current geometry checks do not observe rifts.'}]},
          story_affordances:['In the chosen ice-age scenario, ice could divide the land.']}});
      process.stdout.write(JSON.stringify({html:dashboard.innerHTML}));
    """)
    assert 'Left to you:' in result['html'] and 'Current geometry checks do not observe rifts.' in result['html']
    assert 'chosen ice-age scenario' in result['html']
    assert 'Saved-world mismatch' not in result['html']



@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
@pytest.mark.parametrize('mode', ['recipe', 'keep_ground'])
def test_resolution_upgrade_sends_explicit_selected_terrain_mode(mode):
    result = _run("""
      (async()=>{
        controls['resolution-upgrade-terrain-mode']={value:MODE};
        const sent=[],confirmations=[],polls=[];
        const controller=worldDashboard.create({document,
          state:{activeWorldId:'source',activeWorldData:{name:'Source',resolution:{width:720,height:360,full_width:1440,full_height:720}}},
          requestConfirmation:async value=>{confirmations.push(value);return true;},
          fetch:async(url,options)=>{sent.push({url,body:JSON.parse(options.body)});return {ok:true,json:async()=>({world_id:'copy'})};},
          pollGenerationLogs:id=>polls.push(id)});
        controller.init();await controller.upgradeResolution();
        process.stdout.write(JSON.stringify({sent,confirmations,polls}));
      })();
    """.replace('MODE', json.dumps(mode)))
    assert result['sent'] == [{'url': '/api/worlds/source/upgrade-resolution', 'body': {'terrain_mode': mode}}]
    assert result['polls'] == ['copy']
    notice = result['confirmations'][0]['description']
    assert 'This project remains untouched' in notice
    if mode == 'keep_ground':
        assert 'nearest neighbour' in notice and 'no new subcell terrain evidence' in notice
    else:
        assert 'same seed and saved recipe' in notice


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
@pytest.mark.parametrize('builds,reduced,expected', [
    ([{'kind': 'new', 'tier': 'full', 'seconds': 290}], False, 'Full world complete'),
    ([], False, 'Full world complete'),
    ([{'kind': 'new', 'tier': 'quick', 'seconds': 90}], True, 'Quick world · choose'),
])
def test_the_output_heading_names_the_tier_the_world_was_built_at(builds, reduced, expected):
    """The audit's Full build with deferred plates read "Quick world complete"."""
    result = _run("""
      const controller=worldDashboard.create({document,state:{activeWorldId:'w'},escapeHtml});
      controller.init();controller.render({name:'W',seed:1,manifest:{builds:BUILDS},
        summary:{atlas_render:{available_later:true,deferred:['world']}},stats:{},
        resolution:{width:1440,height:720,full_width:2880,full_height:1440,reduced:REDUCED}});
      process.stdout.write(JSON.stringify({html:dashboard.innerHTML}));
    """.replace('BUILDS', json.dumps(builds)).replace('REDUCED', json.dumps(reduced)))
    assert expected in result['html']
    if 'Full' in expected:
        assert 'Quick world' not in result['html']


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_dashboard_refresh_keeps_the_live_revision_disclosure_and_its_keyboard_focus():
    result = _run("""
      let picker = null;
      const makePicker = () => {
        const summary = {textContent:'', focus: () => { document.activeElement = summary; }};
        let rows = [];
        const list = {
          contains: node => rows.includes(node),
          querySelectorAll: () => rows.filter(row => !row.disabled),
        };
        Object.defineProperty(list, 'innerHTML', {set(markup) {
          if (rows.includes(document.activeElement)) document.activeElement = null;
          rows = [...markup.matchAll(/data-revision-id="([^"]+)" ([^>]*)>/g)].map(([,id,attrs]) => ({
            dataset: {revisionId:id}, disabled: attrs.includes('disabled'),
            focus() { document.activeElement = this; },
          }));
        }});
        return {open:false, summary, list, insertAdjacentHTML() {},
          querySelector: selector => selector.endsWith('summary') ? summary : list};
      };
      Object.defineProperties(dashboard, {
        childNodes: {get: () => [picker]},
        innerHTML: {set(markup) {
          document.activeElement = null;
          picker = makePicker();
          picker.list.innerHTML = markup;
        }},
      });
      // Only the revision picker is drawn here; the Reality check fold is not.
      dashboard.querySelector = selector => selector === '[data-reality-check]' ? null : picker;
      const state = {activeWorldId:'one'};
      const world = {name:'World',active_revision:'r0002',
        manifest:{revisions:[{id:'r0001',label:'First'},{id:'r0002',label:'Second'}]}};
      const controller = worldDashboard.create({document,state,escapeHtml,
        value:value=>String(value??'—')});
      controller.render(world);

      // Start the pointer action before the refresh. The same live summary
      // must receive the default action and open its disclosure after it.
      const pressed = picker.summary;
      controller.render({...world,name:'World, refreshed'});
      const pointerTargetRetained = picker.summary === pressed;
      picker.open = pointerTargetRetained;

      let earlier = picker.list.querySelectorAll()[0];
      earlier.focus();
      controller.render(world);
      const unchangedFocus = document.activeElement === earlier;
      const updated = {...world,manifest:{revisions:[
        {id:'r0001',label:'First corrected'},{id:'r0002',label:'Second'}]}};
      controller.render(updated);
      const changedFocus = document.activeElement?.dataset.revisionId;
      const pickerStillOpen = picker.open;

      controller.render({...updated,active_revision:'r0001'});
      const summaryFocused = document.activeElement === pressed;
      state.activeWorldId = 'second';
      controller.render(world);
      process.stdout.write(JSON.stringify({pointerTargetRetained, unchangedFocus,
        changedFocus, pickerStillOpen, summaryFocused, newWorldClosed:!picker.open,
        newWorldDifferent:picker.summary !== pressed}));
    """)
    assert result == {
        "pointerTargetRetained": True, "unchangedFocus": True,
        "changedFocus": "r0001", "pickerStillOpen": True, "summaryFocused": True,
        "newWorldClosed": True, "newWorldDifferent": True,
    }

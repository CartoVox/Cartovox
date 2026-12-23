"""Executable contracts for generation start, progress, and terminal states."""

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
    module = (WEB / "generation-runner.js").as_posix()
    workflow = (WEB / "create-workflow.js").as_posix()
    language_module = (WEB / "interface-language.js").as_posix()
    french_catalog = (WEB / "locales" / "fr.json").as_posix()
    source = textwrap.dedent(f"""
        const generationRunner = require({json.dumps(module)});
        const workflow = require({json.dumps(workflow)});
        const interfaceLanguage = require({json.dumps(language_module)});
        const french = require({json.dumps(french_catalog)}).messages;
        function node(id) {{
          const classes=new Set();const attributes=new Map();
          return {{id,value:'',checked:false,disabled:false,hidden:false,
            textContent:'',innerHTML:'',dataset:{{}},style:{{}},children:[],
            scrollTop:0,clientHeight:100,scrollHeight:100,
            classList:{{add:name=>classes.add(name),remove:name=>classes.delete(name),
              toggle(name,on){{if(on)classes.add(name);else classes.delete(name);}},
              contains:name=>classes.has(name)}},
            setAttribute(name,value){{attributes.set(name,String(value));}},
            getAttribute(name){{return attributes.get(name)||null;}},
            scrollIntoView(options){{this.scrolled=options;}},
            appendChild(child){{const rows=child.isFragment?child.children:[child];
              this.children.push(...rows);this.scrollHeight+=rows.length*10;}},
          }};
        }}
        const tierRadios=['sketch','quick','full'].map(value=>{{
          const radio=node(`header-tier-${{value}}`);radio.value=value;return radio;}});
        tierRadios.find(radio=>radio.value==='quick').checked=true;
        const ids=['header-atlas','btn-work-elsewhere',
          'generation-operation-note','import-workshop','terrain-heightfield-status','modal-title',
          'create-foundation-map','btn-create-review-map','btn-generation-name-review'];
        const nodes=Object.fromEntries(ids.map(id=>[id,node(id)]));
        nodes['header-atlas'].checked=true;
        const document={{getElementById:id=>nodes[id]||null,
          querySelector(selector){{
            return selector==='input[name="header-tier"]:checked'
              ? (tierRadios.find(radio=>radio.checked)||null) : null;}},
          querySelectorAll:selector=>
            selector==='input[name="header-tier"]'?tierRadios:[],
          createDocumentFragment(){{return {{isFragment:true,children:[],
            appendChild(child){{this.children.push(child);}}}};}},
          createElement:tag=>node(tag)}};
        const elements={{headerSeedInput:node('seed'),generationModal:node('modal'),
          generationProgressBar:node('progress'),generationStepText:node('step'),
          generationLogTerminal:node('log'),generationSubtitle:node('subtitle'),
          generationClock:node('clock'),btnViewGeneratedWorld:node('view'),
          btnCancelGeneration:node('cancel')}};
        elements.generationModal.classList.add('hidden');
        elements.btnViewGeneratedWorld.classList.add('hidden');
        const timerCallbacks=new Map();const cleared=[];let nextTimer=1;
        const setInterval=(callback)=>{{const id=nextTimer++;
          timerCallbacks.set(id,callback);return id;}};
        const clearInterval=id=>{{cleared.push(id);timerCallbacks.delete(id);}};
        {script}
    """)
    result = subprocess.run(
        [NODE, "-e", source], capture_output=True, text=True, timeout=60)
    if result.returncode != 0:
        raise AssertionError(result.stderr.strip() or "node failed")
    return json.loads(result.stdout)


@pytest.mark.parametrize('active,modal,expected', [
    ('rebuilt', False, False), ('rebuilt', True, False),
    ('other', True, True), ('other', False, None),
])
def test_finished_rebuild_refreshes_without_taking_over_navigation(active, modal, expected):
    result = _run("""
      const opened=[],state={activeWorldId:ACTIVE};
      if(MODAL)elements.generationModal.classList.remove('hidden');
      const controller=generationRunner.create({document,state,elements,
        setInterval,clearInterval,loadArchive:async()=>{},
        loadWorldIntoStudio:async(id,options)=>opened.push([id,options.restoreTab]),
        fetch:async()=>({ok:true,json:async()=>({status:'completed',world_id:'rebuilt',
          progress:100,logs:[],log_from:0,log_total:0})})});
      controller.init();controller.poll('rebuilt');
      timerCallbacks.get(2)().then(()=>{
        controller.dispose();process.stdout.write(JSON.stringify(opened));});
    """.replace('ACTIVE', json.dumps(active)).replace('MODAL', json.dumps(modal)))
    assert result == ([] if expected is None else [['rebuilt', expected]])


@pytest.mark.parametrize('second', [True, False])
def test_the_globe_of_a_region_build_is_not_offered_as_the_map(second):
    """Between its two builds the reveal said Finished and offered to open the globe."""
    result = _run("""
      const state={activeWorldId:'other'},handed=[];
      for(const id of ['generation-preview','generation-preview-tag'])nodes[id]=node(id);
      elements.generationModal.classList.remove('hidden');
      const controller=generationRunner.create({document,state,elements,
        setInterval,clearInterval,loadArchive:async()=>{},loadWorldIntoStudio:async()=>{},
        fetch:async()=>({ok:true,json:async()=>({status:'completed',world_id:'globe',kind:'generation',
          progress:100,logs:[],log_from:0,log_total:0})})});
      controller.init();
      controller.poll('globe',{kind:'generation',reveal:true,
        onComplete:()=>{handed.push(elements.btnViewGeneratedWorld.classList.contains('hidden'));},
        ...(SECOND?{next:'The region is drawn next.',nextStep:'Framing the region…'}:{})});
      nodes['generation-preview'].classList.remove('hidden');
      nodes['generation-preview-tag'].textContent='Still taking shape';
      timerCallbacks.get(2)().then(()=>{controller.dispose();
        process.stdout.write(JSON.stringify([handed,nodes['generation-preview-tag'].textContent]));});
    """.replace('SECOND', json.dumps(second)))
    assert result == ([[True], 'Still taking shape'] if second else [[False], 'Finished'])


@pytest.mark.parametrize('kind,expected_fresh', [('generation', True), ('rebuild', None)])
def test_completion_fits_generations_and_clears_old_rebuild_recipes(kind, expected_fresh):
    result = _run("""
      const kind = KIND;
      const recipe = {name:'Last generated · Glass Reach', overrides:{radius_km:6000}};
      const state = {activeWorldId:'built', rememberedRecipe:recipe};
      const opened = [], notes = [];
      const controller = generationRunner.create({document,state,elements,
        setInterval,clearInterval,loadArchive:async()=>{},
        setGenerationRecipeNote:record=>notes.push(record?.name || null),
        loadWorldIntoStudio:async(id,options)=>opened.push([id,options.fresh]),
        fetch:async()=>({ok:true,json:async()=>({status:'completed',world_id:'built', kind,
          progress:100,logs:[],log_from:0,log_total:0})})});
      controller.init();controller.poll('built',{kind});
      timerCallbacks.get(2)().then(()=>{
        controller.dispose();process.stdout.write(JSON.stringify({opened,notes}));});
    """.replace('KIND', json.dumps(kind)))
    assert result['opened'] == [['built', expected_fresh]]
    assert result['notes'][-1] == ('Last generated · Glass Reach' if kind == 'generation' else None)
    if kind == 'rebuild':
        assert result['notes'] and all(note is None for note in result['notes'])


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
@pytest.mark.parametrize('status,hidden,permission,desktop,expected', [
    ('completed', True, 'granted', False, ['Harbour Reach is ready']),
    ('failed', True, 'granted', False, ['Harbour Reach stopped building']),
    ('completed', False, 'granted', False, []),
    ('completed', True, 'denied', False, []),
    ('completed', True, 'granted', True, []),
])
def test_a_build_that_ends_behind_another_window_says_so_through_the_os(
        status, hidden, permission, desktop, expected):
    result = _run("""
      const shown=[];
      class Notice { constructor(title, options) { shown.push(title); this.options=options; } }
      Notice.permission=PERMISSION;
      document.hidden=HIDDEN; document.hasFocus=()=>!HIDDEN;
      const state={activeWorldId:'other',savedWorlds:[{id:'w1',name:'Harbour Reach'}]};
      const controller=generationRunner.create({document,state,elements,Notification:Notice,
        window:DESKTOP?{pywebview:{}}:{},
        setInterval,clearInterval,loadArchive:async()=>{},loadWorldIntoStudio:async()=>{},
        fetch:async()=>({ok:true,json:async()=>({status:STATUS,world_id:'w1',error:'Out of memory',
          progress:100,logs:[],log_from:0,log_total:0})})});
      controller.init();controller.poll('w1');
      timerCallbacks.get(2)().then(()=>{
        controller.dispose();process.stdout.write(JSON.stringify(shown));});
    """.replace('STATUS', json.dumps(status)).replace('HIDDEN', json.dumps(hidden))
       .replace('PERMISSION', json.dumps(permission)).replace('DESKTOP', json.dumps(desktop)))
    assert result == expected


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_start_preserves_recipe_before_exact_request_and_hands_off_to_poller():
    result = _run("""
      const order=[];const requests=[];const notes=[];
      const state={activePreset:'balanced',isGenerating:false,terrainImportUpload:null};
      const fetch=async(url,options)=>{order.push('request');requests.push({url,
        method:options.method,headers:options.headers,body:JSON.parse(options.body)});
        return {ok:true,async json(){return {world_id:'world-18'};}};};
      const controller=generationRunner.create({document,state,elements,fetch,
        sessionStorage:{setItem:(key,value)=>order.push(`store:${key}:${value}`)},
        interactionState:{setDisabled:(button,disabled)=>button.disabled=disabled},
        formatDuration:value=>`${value}s`,setInterval,clearInterval,
        seedValue:value=>/^\\d+$/.test(String(value))?Number(value):null,
        syncPresetUI:value=>order.push(`preset:${value}`),
        generationInputs:()=>workflow.generationInputs({brief:{thesis:'A divided sea'},
          planetOverrides:{rain:1,orbit:3},settingsOverrides:{rain:2},
          planetProfile:'glaciated',tectonicIntent:{mode:'guided'}}),
        chosenCandidate:seed=>null,
        rememberGenerationRecipe:preset=>{order.push(`remember:${preset}`);
          return {id:'auto'};},setGenerationRecipeNote:value=>notes.push(value),
        collectAtlasOptions:()=>({quality:'publication',include_world:true}),
        nationBriefPayload:()=>({realms:[{name:'North'}]}),
        resetDockDismissal:()=>order.push('reset-dock')});
      controller.init();
      controller.start('0','archipelago',{foundationHistoryId:'era-2'}).then(value=>{
        process.stdout.write(JSON.stringify({value,requests,order,notes,state,
          seed:elements.headerSeedInput.value,subtitle:elements.generationSubtitle.textContent,
          modal:elements.generationModal.dataset.interactionState,
          cancelHidden:elements.btnCancelGeneration.hidden,timerCount:timerCallbacks.size}));
      });
    """)
    assert result["value"] == {"world_id": "world-18"}
    request = result["requests"][0]
    assert request["url"] == "/api/generate"
    assert request["method"] == "POST"
    assert request["headers"] == {"Content-Type": "application/json"}
    assert request["body"] == {
        "seed": 0, "preset": "archipelago", "atlas": True,
        "atlas_options": {"quality": "publication", "include_world": True},
        # The Advanced changes alone: the planet is sent as itself and
        # composed under the brief on the server (world/composition.py).
        "tier": "quick", "overrides": {"rain": 2},
        "memory_profile": "standard",
        "brief": {"thesis": "A divided sea"},
        "planet_profile": "glaciated",
        "foundation_history_id": "era-2", "terrain_import": None,
        "nation_brief": {"realms": [{"name": "North"}]},
        "tectonic_intent": {"mode": "guided"},
    }
    assert result["order"].index("remember:archipelago") < \
        result["order"].index("request")
    assert "store:cartovox.lastJob:world-18" in result["order"]
    assert result["notes"][0] is None
    assert result["state"]["activeJobId"] == "world-18"
    assert result["state"]["rememberedRecipe"] == {"id": "auto"}
    assert result["seed"] == "0"
    assert "selected deep-time era" in result["subtitle"]
    assert "1 custom setting ·" in result["subtitle"]
    assert result["modal"] == "loading"
    assert result["cancelHidden"] is False
    assert result["timerCount"] == 2


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
@pytest.mark.parametrize('foundation',['procedural','import','era','candidate'])
def test_discovery_selection_only_applies_to_fresh_procedural_builds(foundation):
    result=_run("""
      const kind=FOUNDATION,requests=[];
      nodes['collection-discover']=node('collection-discover');
      nodes['collection-discover'].checked=true;
      const state={activePreset:'balanced',isGenerating:false,
        terrainImportUpload:kind==='import'?{interpretation:{confirmed:true}}:null};
      const controller=generationRunner.create({document,state,elements,setInterval,clearInterval,
        seedValue:Number,chosenCandidate:()=>kind==='candidate'?{seed:77881}:null,
        fetch:async(url,options)=>{requests.push(JSON.parse(options.body));
          return {ok:true,json:async()=>({world_id:'world-new'})};}});
      controller.init();
      controller.start('77881','balanced',kind==='era'?{foundationHistoryId:'era-2'}:{}).then(()=>{
        process.stdout.write(JSON.stringify({request:requests[0],checked:nodes['collection-discover'].checked}));
      });
    """.replace('FOUNDATION',json.dumps(foundation)))
    assert result['request'].get('discover_card',False) is (foundation=='procedural')
    assert result['checked'] is (foundation=='procedural')
    assert result['request']['seed']==77881


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_an_already_started_job_is_adopted_by_the_complete_generation_ui():
    result = _run("""
      const docks=[];const stores=[];const resets=[];
      const state={isGenerating:false,activeJobId:null};
      const controller=generationRunner.create({document,state,elements,
        fetch:async()=>({ok:true,json:async()=>({status:'running',logs:[]})}),
        sessionStorage:{setItem:(key,value)=>stores.push([key,value])},
        interactionState:{setDisabled:(button,disabled)=>button.disabled=disabled},
        setInterval,clearInterval,showDock:job=>docks.push(job),
        resetDockDismissal:()=>resets.push('reset')});
      controller.init();
      const attached=controller.attach('world-example',{
        kind:'generation',startText:'Starting the example world…',
        subtitle:'Example world · Quick simulation'});
      process.stdout.write(JSON.stringify({attached,state,docks,stores,resets,
        modalHidden:elements.generationModal.classList.contains('hidden'),
        interaction:elements.generationModal.dataset.interactionState,
        progress:elements.generationProgressBar.style.width,
        working:elements.generationProgressBar.classList.contains('working'),
        step:elements.generationStepText.textContent,
        subtitle:elements.generationSubtitle.textContent,
        cancelHidden:elements.btnCancelGeneration.hidden,
        timerCount:timerCallbacks.size}));
    """)
    assert result["attached"] is True
    assert result["state"]["isGenerating"] is True
    assert result["state"]["activeJobId"] == "world-example"
    assert result["docks"][0]["world_id"] == "world-example"
    assert result["docks"][0]["status"] == "running"
    assert result["stores"] == [["cartovox.lastJob", "world-example"]]
    assert result["resets"] == ["reset", "reset"]
    assert result["modalHidden"] is False
    assert result["interaction"] == "loading"
    assert result["progress"] == "0%"
    assert result["working"] is True
    assert result["step"] == "Starting the example world…"
    assert result["subtitle"] == "Example world · Quick simulation"
    assert result["cancelHidden"] is False
    assert result["timerCount"] == 2


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
@pytest.mark.parametrize('outcome', ['matching', 'other-level', 'replaced'])
def test_a_sculpt_region_job_resolves_before_the_library_refresh(outcome):
    result = _run("""
      const calls = [];
      const state = {activeWorldId:'world'};
      let reply, release;
      const held = new Promise(resolve => { release = resolve; });
      const controller = generationRunner.create({document, state, elements, setInterval, clearInterval,
        fetch:() => new Promise(resolve => { reply = resolve; }),
        loadArchive:() => { calls.push('archive'); return held; },
        loadWorldIntoStudio:() => calls.push('opened-world')});
      const payload = {status:'completed', kind:'region_map', world_id:'world', outputs:{
        region:'actual-region', level:OUTCOME === 'other-level' ? 'detailed' : 'standard',
        status:'generated'}};
      controller.init();
      controller.poll('world', {kind:'region_map', regionView:{region:'actual-region', level:'standard'},
        onComplete:() => calls.push('complete'), onFailure:() => calls.push('failed'),
        onCancel:() => calls.push('abandoned')});
      const polling = timerCallbacks.get(2)();
      if (OUTCOME === 'replaced') controller.poll('another');
      reply({ok:true, json:async() => payload});
      (async () => {
        for (let turn = 0; turn < 10 && !calls.includes('archive') && OUTCOME !== 'replaced'; turn++)
          await Promise.resolve();
        const beforeLibrary = {calls:[...calls], active:state.activeJobId, generating:state.isGenerating};
        release();
        await polling;
        process.stdout.write(JSON.stringify({beforeLibrary, calls, active:state.activeJobId}));
      })();
    """.replace('OUTCOME', json.dumps(outcome)))
    expected = ['complete' if outcome == 'matching' else 'failed', 'archive']
    active, generating = None, False
    if outcome == 'replaced':
        expected, active, generating = ['abandoned'], 'another', True
    assert result['beforeLibrary'] == {'calls': expected, 'active': active, 'generating': generating}
    assert result['calls'] == expected
    assert result['active'] == active


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_completion_owns_logs_clock_dock_archive_and_resolution_copy():
    result = _run("""
      const calls={dock:[],archive:0,open:[],complete:[],disabled:[],errors:[]};
      const state={isGenerating:true,activeJobId:'world-18',
        rememberedRecipe:{id:'auto'},generationAtlasPhase:true};
      const payload={status:'completed',world_id:'world-full',cancellable:false,
        atlas_phase:false,log_from:0,logs:['<unsafe log>'],log_total:1,
        progress:87,current_step:'Finalizing',elapsed:125,eta:0,
        outputs:{resolution_upgrade:{source_world_id:'world-quick'},
          atlas_render:{available_later:true}}};
      const controller=generationRunner.create({document,state,elements,
        fetch:async()=>({ok:true,async json(){return payload;}}),
        sessionStorage:{setItem(){}},formatDuration:value=>value===125?'2m 05s':`${value}s`,
        interactionState:{setDisabled:(button,disabled)=>calls.disabled.push(disabled)},
        setInterval,clearInterval,showDock:value=>calls.dock.push(value),
        loadArchive:async()=>{calls.archive+=1;throw new Error('library offline');},
        loadWorldIntoStudio:id=>calls.open.push(id),
        setGenerationRecipeNote:value=>calls.recipe=value,
        logError:(...args)=>calls.errors.push(args.map(String).join(' '))});
      elements.generationModal.classList.remove('hidden');
      controller.init();controller.poll('world-18',{doneText:'Derivative ready.',
        onComplete:data=>calls.complete.push(data.world_id)});
      timerCallbacks.get(2)().then(()=>process.stdout.write(JSON.stringify({calls,state,
        step:elements.generationStepText.textContent,
        clock:elements.generationClock.textContent,
        width:elements.generationProgressBar.style.width,
        modal:elements.generationModal.dataset.interactionState,
        viewHidden:elements.btnViewGeneratedWorld.classList.contains('hidden'),
        logs:elements.generationLogTerminal.children.map(row=>row.textContent),
        logHtml:elements.generationLogTerminal.children.map(row=>row.innerHTML),
        cleared,timerCount:timerCallbacks.size})));
    """)
    assert result["calls"]["archive"] == 1
    assert "library offline" in result["calls"]["errors"][0]
    assert result["calls"]["open"] == ["world-full"]
    assert result["calls"]["complete"] == ["world-full"]
    assert result["calls"]["dock"][0]["status"] == "completed"
    assert result["calls"]["recipe"] == {"id": "auto"}
    assert result["state"]["isGenerating"] is False
    assert result["state"]["activeJobId"] is None
    assert result["state"]["generationAtlasPhase"] is False
    assert result["step"] == "Derivative ready."
    assert result["clock"] == "finished in 2m 05s"
    assert result["width"] == "100%"
    assert result["modal"] == "completed"
    assert result["viewHidden"] is False
    assert result["logs"] == ["<unsafe log>"]
    assert result["logHtml"] == [""]
    assert result["cleared"] == [1, 2]
    assert result["timerCount"] == 0


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
@pytest.mark.parametrize("outputs,expected", [
    ("{tier:'sketch',atlas_render:{available_later:true}}",
     "Your Sketch world is saved. Its illustrated atlas plates can be drawn any time from Atlas."),
    ("{tier:'full',atlas_render:{available_later:true}}",
     "Your Full world is saved. Its illustrated atlas plates can be drawn any time from Atlas."),
    # A Quick build opens as a Sketch: the finish names what is still coming.
    ("{tier:'sketch',refining:'quick',atlas_render:{available_later:true}}",
     "Your world is ready to explore. Its Quick detail is still being made, and place names may change when it arrives."),
    ("{rebuilt:'local'}", "rebuilt locally"),
    ("{rebuilt:'whole'}", "rebuilt whole"),
])
def test_the_finish_says_the_tier_and_rebuild_the_job_reports(outputs, expected):
    result = _run("""
      const payload={status:'completed',world_id:'world-1',logs:[],log_total:0,
        progress:100,elapsed:3,eta:0,outputs:%s};
      const controller=generationRunner.create({document,elements,
        state:{isGenerating:true,activeJobId:'world-1'},
        fetch:async()=>({ok:true,async json(){return payload;}}),
        sessionStorage:{setItem(){}},formatDuration:value=>`${value}s`,
        interactionState:{setDisabled(){}},setInterval,clearInterval,showDock(){},
        loadArchive:async()=>{},loadWorldIntoStudio(){},logError(){}});
      controller.init();controller.poll('world-1',{doneText:job=>
        `rebuilt ${job.outputs.rebuilt === 'local' ? 'locally' : 'whole'}`});
      timerCallbacks.get(2)().then(()=>process.stdout.write(JSON.stringify({
        step:elements.generationStepText.textContent})));
    """ % outputs)
    assert result["step"] == expected


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_fit_to_memory_finish_names_the_fit_not_its_base_tier():
    """QA116S: a Fit to my memory world built on the 720 grid finished with
    "Your Quick world is saved", the job's base tier, not the author's pick."""
    fit = ("Your fit-to-memory world is saved: its maps, its places and their story."
           " Its illustrated atlas can be drawn any time from Atlas.")
    result = _run("""
      const payload={status:'completed',world_id:'world-1',logs:[],log_total:0,
        progress:100,elapsed:3,eta:0,outputs:{tier:'quick',atlas_render:{available_later:true}}};
      const controller=generationRunner.create({document,elements,
        state:{isGenerating:true,activeJobId:'world-1'},
        fetch:async()=>({ok:true,async json(){return payload;}}),
        sessionStorage:{setItem(){}},formatDuration:value=>`${value}s`,
        interactionState:{setDisabled(){}},setInterval,clearInterval,showDock(){},
        loadArchive:async()=>{},loadWorldIntoStudio(){},logError(){}});
      controller.init();controller.poll('world-1',{fit:true,doneText:%s});
      timerCallbacks.get(2)().then(()=>process.stdout.write(JSON.stringify({
        step:elements.generationStepText.textContent})));
    """ % json.dumps(fit))
    assert result["step"] == fit


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
@pytest.mark.parametrize("scrolled_back", [False, True])
def test_a_finished_log_ends_on_its_last_line_unless_the_author_scrolled_back(scrolled_back):
    """The finish redraws the window round the log; a log that was following
    its last line is left on it, one the author scrolled back stays put."""
    result = _run("""
      const payload={status:'completed',world_id:'world-1',log_from:0,logs:['saved'],log_total:1,
        progress:100,elapsed:3,eta:0,outputs:{}};
      const log=elements.generationLogTerminal;
      log.scrollHeight=500;log.clientHeight=100;log.scrollTop=%s;
      const controller=generationRunner.create({document,elements,
        state:{isGenerating:true,activeJobId:'world-1'},
        fetch:async()=>({ok:true,async json(){return payload;}}),
        sessionStorage:{setItem(){}},formatDuration:value=>`${value}s`,
        interactionState:{setDisabled(){}},setInterval,clearInterval,showDock(){},
        // The finished window grows round the log and leaves it short of its end.
        setGenerationRecipeNote(){if(log.scrollTop>300)log.scrollTop=300;},
        loadArchive:async()=>{},loadWorldIntoStudio(){},logError(){}});
      controller.init();controller.poll('world-1',{});
      timerCallbacks.get(2)().then(()=>process.stdout.write(JSON.stringify({
        top:log.scrollTop,height:log.scrollHeight})));
    """ % ("0" if scrolled_back else "400"))
    if scrolled_back:
        assert result["top"] == 0
    else:
        assert result["top"] == result["height"]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
@pytest.mark.parametrize("kind,status,deferred,title", [
    ('atlas_deferred', 'completed', 0, 'Atlas ready'),
    ('atlas_variants', 'completed', 2, 'Atlas partially ready'),
    ('atlas_deferred', 'failed', 0, 'Atlas rendering failed'),
    ('atlas_deferred', 'cancelled', 2, 'Atlas rendering stopped'),
    ('city_plans', 'completed', 0, 'City plans ready'),
])
def test_saved_render_terminals_keep_their_identity_and_actual_completeness(kind, status, deferred, title):
    payload = {'kind': kind, 'status': status, 'world_id': 'saved-world',
               'logs': [], 'log_from': 0, 'log_total': 0, 'elapsed': 6,
               'error': 'Disk full' if status == 'failed' else None,
               'outputs': {'atlas_render': {'deferred': [{}] * deferred}}}
    result = _run(f"""
      const docks=[],opened=[];
      const controller=generationRunner.create({{document,state:{{isGenerating:true}},elements,
        fetch:async()=>({{ok:true,json:async()=>({json.dumps(payload)})}}),
        setInterval,clearInterval,showDock:job=>docks.push(job),
        loadWorldIntoStudio:id=>opened.push(id)}});
      elements.generationModal.classList.remove('hidden');
      controller.init();controller.poll('saved-world',{{reattached:true}});
      timerCallbacks.get(2)().then(()=>process.stdout.write(JSON.stringify({{
        title:nodes['modal-title'].textContent,step:elements.generationStepText.textContent,
        destination:elements.generationModal.dataset.jobDestination,
        button:elements.btnViewGeneratedWorld.textContent,docks,opened}})));
    """)
    assert result['title'] == title
    assert result['destination'] == 'atlas'
    assert result['button'] == 'View in Atlas'
    assert result['docks'][0]['kind'] == kind
    assert result['opened'] == []  # Saved rendering does not force Map navigation.
    if status == 'completed':
        assert 'saved' in result['step']
        assert 'World generated' not in result['step']
        if deferred:
            assert '2 atlas plates remain deferred' in result['step']
    elif status == 'failed':
        assert 'Disk full' in result['step']
        assert 'Completed sheets remain saved' in result['step']


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
@pytest.mark.parametrize("answer,removed,requested", [(True, True, False),
                                                      (False, False, True)])
def test_an_unchecked_map_offers_its_own_removal_instead_of_blocking_generate(
        answer, removed, requested):
    """Generate stays reachable for an author who wants an ordinary world.

    An imported map outlives the run it was brought in for. While its
    coastline was unconfirmed, Generate used to jump to Advanced settings,
    land on the settings sheet rather than the map review it pointed at, and
    leave the map attached -- so the next ordinary world could not be started
    at all.
    """
    result = _run("""
      const upload={name:'coast.png',interpretation:{confirmed:false}};
      const state={activePreset:'balanced',isGenerating:false,
        terrainImportUpload:upload};
      const asked=[];const tabs=[];const reviews=[];const requests=[];
      const controller=generationRunner.create({document,state,elements,
        setInterval,clearInterval,seedValue:value=>Number(value),
        fetch:async(url)=>{requests.push(url);
          return {ok:true,json:async()=>({world_id:'world-3'})};},
        requestConfirmation:async options=>{asked.push(options);return ANSWER;},
        clearTerrainImport:()=>{state.terrainImportUpload=null;},
        reviewImportMap:()=>{reviews.push('review');return true;},
        switchTab:tab=>tabs.push(tab)});
      controller.init();
      controller.start(7,'balanced').then(value=>process.stdout.write(
        JSON.stringify({value:Boolean(value),asked,tabs,reviews,requests,
          upload:state.terrainImportUpload,
          scrolled:Boolean(nodes['create-foundation-map'].scrolled),
          status:nodes['terrain-heightfield-status'].textContent})));
    """.replace("ANSWER", "true" if answer else "false"))
    assert result["asked"][0]["title"] == \
        "Remove the map and generate an ordinary world?"
    assert result["asked"][0]["confirmLabel"] == "Remove map and generate"
    assert "coast.png" in result["asked"][0]["description"]
    assert (result["upload"] is None) is removed
    assert bool(result["requests"]) is removed
    # Declining is not a request to be moved to another workspace. It is a
    # request to be shown the thing that is blocking, and the review panel
    # is already on this sheet -- so reviewImportMap lands on its
    # confirmation rather than scrolling to a button that pointed at it.
    assert result["tabs"] == []
    if requested:
        assert result["reviews"] == ["review"]
    if requested:
        assert "remove the map" in result["status"]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_new_simulation_resets_an_old_atlas_title_and_destination():
    result = _run("""
      const controller=generationRunner.create({document,state:{},elements,
        fetch:async()=>({ok:true,json:async()=>({world_id:'new-world'})}),
        setInterval,clearInterval});
      controller.init();controller.presentJob({kind:'atlas_deferred',status:'completed'});
      controller.start(1,'balanced').then(()=>process.stdout.write(JSON.stringify({
        title:nodes['modal-title'].textContent,
        destination:elements.generationModal.dataset.jobDestination,
        button:elements.btnViewGeneratedWorld.textContent})));
    """)
    assert result == {'title': 'new-world · Calculating', 'destination': 'studio', 'button': 'Open the map'}

@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
@pytest.mark.parametrize('new_world,edition,look,expected', [
    (True, 'none', {'map_style': 'dusk', 'shallows': 'glow'}, [{'map_style': 'dusk'}]),
    (True, 'none', {'map_style': 'natural', 'shallows': 'ripples'}, [{'shallows': 'ripples'}]),
    (True, 'none', None, []),
    (True, 'bound', {'map_style': 'dusk'}, []),
    (False, 'none', {'map_style': 'dusk'}, []),
])
def test_a_world_create_built_opens_in_the_default_look(new_world, edition, look, expected):
    """M3: the map look made the default is set on a world Create has just
    built, before it opens; an import, a bound edition or nothing saved leaves
    the world exactly as the build wrote it."""
    result = _run("""
      const look = LOOK;
      const order = [], patches = [];
      const state = {activeWorldId:'built'};
      const preferences = {get:()=>({defaults: look ? {mapLook: look} : {}})};
      const controller = generationRunner.create({document,state,elements,preferences,
        setInterval,clearInterval,loadArchive:async()=>{},
        loadWorldIntoStudio:async id=>order.push(['open', id]),
        fetch:async(url, options)=>{
          if (options?.method === 'PATCH') {
            patches.push(JSON.parse(options.body)); order.push(['patch', url]);
            return {ok:true, json:async()=>({})};
          }
          return {ok:true,json:async()=>({status:'completed',world_id:'built',kind:'generation',
            outputs:{atlas_edition:{state:EDITION}},progress:100,logs:[],log_from:0,log_total:0})};
        }});
      controller.init();controller.poll('built',{kind:'generation', newWorld:NEW});
      timerCallbacks.get(2)().then(()=>{
        controller.dispose();process.stdout.write(JSON.stringify({order,patches}));});
    """.replace('LOOK', json.dumps(look)).replace('EDITION', json.dumps(edition))
       .replace('NEW', json.dumps(new_world)))
    assert result['patches'] == expected
    if expected:
        assert result['order'][0] == ['patch', '/api/worlds/built/presentation']
    assert ['open', 'built'] in result['order']


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_recipe_takes_the_new_world_name_after_the_library_refresh():
    result = _run("""
      const notes=[];
      const state={isGenerating:true, activeJobId:'building', rememberedRecipe:{id:'auto', name:'from Islands'},
                   savedWorlds:[{id:'open',name:'The previously opened world'}]};
      const controller=generationRunner.create({document,state,elements,setInterval,clearInterval,
        fetch:async()=>({ok:true,json:async()=>({status:'completed',kind:'generation',
          world_id:'named',moved_from:'building',progress:100,log_total:0,logs:[]})}),
        loadArchive:async()=>state.savedWorlds.push({id:'named',name:'Narrows'}),
        nameGenerationRecipe:(record,name)=>({...record,name}),
        setGenerationRecipeNote:record=>notes.push(record?.name)});
      controller.init();
      controller.poll('building');
      timerCallbacks.get(2)().then(()=>{
        controller.dispose();
        process.stdout.write(JSON.stringify({notes,name:state.rememberedRecipe.name}));
      });
    """)
    assert result == {"notes": ["from Islands", "Narrows"], "name": "Narrows"}


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_failed_and_cancelled_terminals_have_distinct_recovery_contracts():
    result = _run("""
      async function exercise(status){
        const local={...elements,generationModal:node(`modal-${status}`),
          generationProgressBar:node(`progress-${status}`),
          generationStepText:node(`step-${status}`),generationLogTerminal:node(`log-${status}`),
          generationSubtitle:node(`subtitle-${status}`),generationClock:node(`clock-${status}`),
          btnViewGeneratedWorld:node(`view-${status}`),
          btnCancelGeneration:node(`cancel-${status}`)};
        const state={isGenerating:true,activeJobId:'world-1',rememberedRecipe:{id:'auto'}};
        const calls={archive:0,failure:0,cancel:0};const timers=new Map();let next=1;
        const add=callback=>{const id=next++;timers.set(id,callback);return id;};
        const data={status,error:status==='failed'?'solver stopped':undefined,
          current_step:status==='cancelled'?'Cancelled after hydrology':undefined,
          log_from:0,logs:[],log_total:0,progress:44,elapsed:19};
        const controller=generationRunner.create({document,state,elements:local,
          fetch:async()=>({ok:true,async json(){return data;}}),sessionStorage:{setItem(){}},
          formatDuration:value=>`${value}s`,setInterval:add,
          clearInterval:id=>timers.delete(id),loadArchive:async()=>{calls.archive+=1;}});
        controller.init();controller.poll('world-1',{
          onFailure:()=>calls.failure+=1,onCancel:()=>calls.cancel+=1});
        await timers.get(2)();
        return {calls,state,step:local.generationStepText.textContent,
          clock:local.generationClock.textContent,
          modal:local.generationModal.dataset.interactionState,
          failed:local.generationProgressBar.classList.contains('failed')};
      }
      Promise.all([exercise('failed'),exercise('cancelled')]).then(values=>
        process.stdout.write(JSON.stringify(values)));
    """)
    failed, cancelled = result
    assert failed["calls"] == {"archive": 0, "failure": 1, "cancel": 0}
    assert failed["modal"] == "failed"
    assert failed["failed"] is True
    assert "solver stopped" in failed["step"]
    assert failed["clock"] == "stopped after 19s"
    assert cancelled["calls"] == {"archive": 1, "failure": 0, "cancel": 1}
    assert cancelled["modal"] == "deferred"
    assert cancelled["failed"] is False
    assert cancelled["step"] == "Cancelled after hydrology"
    assert cancelled["clock"] == "cancelled after 19s"
    for terminal in result:
        assert terminal["state"]["isGenerating"] is False
        assert terminal["state"]["activeJobId"] is None


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_slow_polls_never_stack_and_late_results_cannot_cross_disposal():
    result = _run("""
      let resolveRequest;let requests=0;
      const pending=new Promise(resolve=>{resolveRequest=resolve;});
      const state={isGenerating:true,activeJobId:'world-late'};
      elements.generationStepText.textContent='untouched';
      const controller=generationRunner.create({document,state,elements,
        fetch:()=>{requests+=1;return pending;},sessionStorage:{setItem(){}},
        setInterval,clearInterval});
      controller.init();controller.poll('world-late');
      const callback=timerCallbacks.get(2);
      const first=callback();const second=callback();controller.dispose();
      resolveRequest({async json(){return {status:'completed',progress:100,
        elapsed:5,logs:[],log_from:0,log_total:0};}});
      Promise.all([first,second]).then(()=>process.stdout.write(JSON.stringify({
        requests,step:elements.generationStepText.textContent,state,
        initialized:controller.isInitialized(),cleared,timerCount:timerCallbacks.size})));
    """)
    assert result["requests"] == 1
    assert result["step"] == "untouched"
    assert result["state"]["isGenerating"] is True
    assert result["state"]["activeJobId"] == "world-late"
    assert result["initialized"] is False
    assert result["cleared"] == [1, 2]
    assert result["timerCount"] == 0


def test_app_commands_use_injected_controllers():
    from app_composition_probe import assert_app_commands
    assert_app_commands('create-generation', 'generationRunnerDomain', [
        ('setupGenerationRunner', 'init', []),
        ('formatDuration', 'formatDuration', [2]),
        ('appendLogLines', 'appendLogLines', ['sample-lines']),
        ('setGenerationClock', 'setClock', ['sample-pct', 'sample-elapsed', 'sample-eta']),
        ('setGenerationCancellationAvailable', 'setCancellationAvailable', ['sample-available', 'sample-atlasPhase']),
        ('triggerFullGeneration', 'start', [17, 'sample-preset', {'force': True, 'persist': False}]),
        ('pollGenerationLogs', 'poll', ['sample-worldId', 'sample-opts']),
    ])


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_worker_health_line_reads_memory_and_idleness():
    result = _run("""
      nodes['generation-health']=node('generation-health');
      const controller=generationRunner.create({document,state:{},elements,
        fetch:async()=>({ok:false}),setInterval,clearInterval});
      controller.init();
      const fine=controller.describeHealth({idle_seconds:2,rss_bytes:7.9e9,
        available_bytes:6.1e9,total_bytes:34e9});
      const paging=controller.describeHealth({idle_seconds:2,rss_bytes:14e9,
        available_bytes:0.4e9,total_bytes:16e9});
      const stalled=controller.describeHealth({idle_seconds:600,rss_bytes:1e9,
        available_bytes:20e9,total_bytes:34e9});
      const unknown=controller.describeHealth({idle_seconds:1,rss_bytes:0,
        available_bytes:0,total_bytes:0});
      controller.setHealth({idle_seconds:600,rss_bytes:1e9,available_bytes:20e9,
        total_bytes:34e9}, true);
      const shown={text:nodes['generation-health'].textContent,
        warning:nodes['generation-health'].classList.contains('is-warning'),
        hidden:nodes['generation-health'].classList.contains('hidden')};
      controller.setHealth(null, false);
      console.log(JSON.stringify({fine,paging,stalled,unknown,shown,
        hiddenAfter:nodes['generation-health'].classList.contains('hidden'),
        none:controller.describeHealth(undefined)}));
    """)
    assert result["fine"] == {
        "text": "Worker active now · using 7.9 GB · 6.1 GB free of 34 GB",
        "warning": False,
    }
    assert result["paging"]["warning"] is True
    assert "paging" in result["paging"]["text"]
    assert result["stalled"]["warning"] is True
    assert result["stalled"]["text"].startswith("Worker last reported ")
    assert " ago · using 1.0 GB · 20 GB free of 34 GB. Nothing has been reported" in result["stalled"]["text"]
    assert result["unknown"] == {"text": "Worker active now", "warning": False}
    assert result["shown"]["warning"] is True and result["shown"]["hidden"] is False
    assert result["hiddenAfter"] is True
    assert result["none"] is None


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_health_line_reports_the_whole_app_with_the_builds_share():
    """A tester's dialog said the worker used 11 GB while Task Manager said
    23.9: the window and its web view were not in the figure."""
    result = _run("""
      const controller=generationRunner.create({document,state:{},elements,
        fetch:async()=>({ok:false}),setInterval,clearInterval});
      controller.init();
      const desktop=controller.describeHealth({idle_seconds:1,rss_bytes:11e9,
        app_bytes:23.9e9,worker_bytes:11.2e9,window_bytes:12.7e9,
        available_bytes:6e9,total_bytes:32e9});
      const browser=controller.describeHealth({idle_seconds:1,rss_bytes:11e9,
        app_bytes:10.5e9,worker_bytes:10.5e9,window_bytes:null,
        available_bytes:6e9,total_bytes:32e9});
      const parked=controller.describeHealth({idle_seconds:1,rss_bytes:11e9,
        app_bytes:12e9,worker_bytes:11e9,window_bytes:1e9,parked_bytes:4e9,
        available_bytes:6e9,total_bytes:32e9});
      const helpers=controller.describeHealth({idle_seconds:1,rss_bytes:0.4e9,
        app_bytes:5.42e9,worker_bytes:5.4e9,window_bytes:21e6,helper_count:24,
        available_bytes:11e9,total_bytes:34e9});
      console.log(JSON.stringify({desktop,browser,parked,helpers}));
    """)
    # The Windows Ultra disc: 24 tile helpers are the build's, and a 21 MB
    # window is said in megabytes, not as "0.0 GB".
    assert result["helpers"]["text"] == (
        "Worker active now · CartoVox using 5.4 GB (build 5.4 GB across 25"
        " processes, window 21 MB) · 11 GB free of 34 GB")
    assert result["desktop"]["text"] == (
        "Worker active now · CartoVox using 24 GB (build 11 GB, window 13 GB)"
        " · 6.0 GB free of 32 GB")
    assert result["browser"]["text"] == "Worker active now · using 11 GB · 6.0 GB free of 32 GB"
    assert result["parked"]["text"] == (
        "Worker active now · CartoVox using 12 GB (build 11 GB, 4.0 GB of it kept"
        " for reuse, window 1.0 GB) · 6.0 GB free of 32 GB")


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_clock_quotes_the_band_then_the_measured_figure():
    """Until a phase has finished the clock quotes the preflight's band; then
    one figure with the confidence the job reports, counted down each second."""
    result = _run("""
      const controller=generationRunner.create({document,state:{},elements,
        fetch:async()=>({ok:false}),setInterval,clearInterval,
        formatDuration:seconds=>`${seconds}s`});
      controller.init();
      controller.setClock(4, 12, 160, {range:[150, 270], confidence:'low'});
      const band=elements.generationClock.textContent;
      controller.setClock(40, 90, 100, {range:null, confidence:'medium'});
      const figure=elements.generationClock.textContent;
      controller.setClock(40, 90, 100);
      const fallback=elements.generationClock.textContent;
      console.log(JSON.stringify({band,figure,fallback}));
    """)
    assert result["band"] == "4%  ·  elapsed 12s  ·  about 2–5 min left  ·  a rough guess"
    assert result["figure"] == "40%  ·  elapsed 90s  ·  about 100s left  ·  a fair guess"
    assert result["fallback"] == "40%  ·  elapsed 90s  ·  about 100s left"


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_duration_ranges_read_as_the_preflight_rounds_them():
    module = (WEB / "job-presentation.js").as_posix()
    source = f"""
      const p=require({json.dumps(module)});
      console.log(JSON.stringify([p.durationRange(30,60),p.durationRange(45,45),
        p.durationRange(150,270),p.durationRange(600,600),p.durationRange(3600,7200)]));
    """
    out = subprocess.run([NODE, "-e", source], capture_output=True, text=True, timeout=60)
    assert json.loads(out.stdout) == ["30–60s", "45s", "2–5 min", "10 min", "1–2 h"]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_region_map_build_is_not_called_simulating_the_world():
    """Updating a region's tiles after an edit said "Simulating the world"
    while the world was not simulated again."""
    module = (WEB / "job-presentation.js").as_posix()
    source = f"""
      const p=require({json.dumps(module)});
      console.log(JSON.stringify([p.describe({{kind:'region_map',status:'running'}}).title,
        p.describe({{kind:'region_map',status:'completed'}}).title]));
    """
    out = subprocess.run([NODE, "-e", source], capture_output=True, text=True, timeout=60)
    assert json.loads(out.stdout) == ["Building the region map", "Region map ready"]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_failed_rebuild_that_put_its_world_back_says_nothing_was_lost():
    module = (WEB / "job-presentation.js").as_posix()
    source = f"""
      const p=require({json.dumps(module)});
      console.log(JSON.stringify([
        p.describe({{kind:'resimulate',status:'failed',failure:{{kind:'world_unchanged'}}}}).recovery,
        p.describe({{kind:'resimulate',status:'failed',failure:{{kind:'simulation'}}}}).recovery]));
    """
    out = subprocess.run([NODE, "-e", source], capture_output=True, text=True, timeout=60)
    assert json.loads(out.stdout) == [
        "The world is as it was before this rebuild; nothing was lost.", "Your recipe is kept."]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_progress_track_reports_the_width_the_bar_shows():
    result = _run("""
      const track=node('track');track.removeAttribute=name=>track.setAttribute(name,'');
      elements.generationProgressBar.parentElement=track;
      const observers=[];
      globalThis.MutationObserver=class{constructor(callback){this.callback=callback;
        this.disconnected=false;observers.push(this);}
        observe(target,options){this.target=target;this.options=options;}
        disconnect(){this.disconnected=true;}};
      const controller=generationRunner.create({document,state:{},elements,
        fetch:()=>Promise.resolve(),sessionStorage:{setItem(){}},setInterval,clearInterval});
      controller.init();controller.init();
      const readings=[];
      for(const width of ['37.6%','120%','']){
        elements.generationProgressBar.style.width=width;observers[0].callback();
        readings.push(track.getAttribute('aria-valuenow'));}
      controller.dispose();
      process.stdout.write(JSON.stringify({readings,count:observers.length,
        watched:observers[0].options.attributeFilter,
        disconnected:observers[0].disconnected}));
    """)
    # One observer however often init runs, watching only the style attribute.
    assert result["count"] == 1
    assert result["watched"] == ["style"]
    # Rounded, clamped, and withdrawn while the bar has no width to report.
    assert result["readings"] == ["38", "100", None]
    assert result["disconnected"] is True


def test_both_progress_bars_are_named_progressbars_and_the_stage_is_announced():
    index = (WEB / "index.html").read_text(encoding="utf-8")
    modal = index[index.index('<div id="generation-modal"'):]
    modal = modal[:modal.index('id="generation-log-terminal"')]
    assert 'class="progress-bar-container" role="progressbar"' in modal
    assert 'aria-labelledby="modal-title" aria-valuemin="0" aria-valuemax="100"' in modal
    step = modal[modal.index('id="generation-step-text"'):]
    assert 'aria-live="polite"' in step[:step.index('>')]
    clock = modal[modal.index('id="generation-clock"'):]
    # The clock ticks every second; announcing it would read the time aloud
    # once a second for the length of a build.
    assert "aria-live" not in clock[:clock.index('>')]
    dock = index[index.index('<div class="dock-progress"'):]
    assert 'role="progressbar" aria-label="Build progress"' in dock[:dock.index('>')]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_generation_first_use_and_reload_poll_wait_for_workbench_assets():
    result = _run("""
      const calls=[];let release;
      const state={isGenerating:false};
      const controller=generationRunner.create({document,state,elements,setInterval,clearInterval,
        prepareWorld:()=>{calls.push('prepare');return new Promise(resolve=>release=resolve);},
        fetch:async url=>{calls.push(url);return {ok:true,json:async()=>({world_id:'new-world',status:'running'})};}});
      controller.init();
      (async()=>{
        const start=controller.start(991,'balanced');await Promise.resolve();
        const beforeStart=calls.slice();release();await start;
        const afterStart=calls.slice();
        const poll=timerCallbacks.get(2)();await Promise.resolve();
        const beforePoll=calls.slice();release();await poll;
        controller.dispose();
        process.stdout.write(JSON.stringify({beforeStart,afterStart,beforePoll,afterPoll:calls}));
      })();
    """)
    assert result['beforeStart'] == ['prepare']
    assert result['afterStart'] == ['prepare', '/api/generate']
    assert result['beforePoll'] == ['prepare', '/api/generate', 'prepare']
    assert result['afterPoll'][-1] == '/api/generate/status?world_id=new-world&since=0'


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
@pytest.mark.parametrize("event", ["beforeunload", "pagehide"])
def test_navigation_aborts_only_the_pending_poll_and_a_cancelled_navigation_can_retry(event):
    result = _run("""
      const handlers=new Map();
      const window={addEventListener(name, handler){
        if(!handlers.has(name))handlers.set(name,new Set());
        handlers.get(name).add(handler);
      },removeEventListener(name,handler){handlers.get(name)?.delete(handler);}};
      const state={isGenerating:true,activeJobId:'world-reload'};
      const errors=[];const requests=[];let rejectPending;
      const controller=generationRunner.create({document,window,state,elements,
        fetch:(url,options)=>{requests.push({url,signal:options?.signal});
          return new Promise((resolve,reject)=>{rejectPending=reject;});},
        setInterval,clearInterval,logError:(...args)=>errors.push(args[0])});
      (async()=>{
        controller.init();controller.init();controller.poll('world-reload');
        const hooks=Object.fromEntries([...handlers].map(([name,set])=>[name,set.size]));
        const callback=timerCallbacks.get(2);const first=callback();
        for(const handler of handlers.get(EVENT)||[])handler();
        rejectPending(new TypeError('Failed to fetch'));await first;
        const afterNavigation={errors:[...errors],aborted:requests[0].signal?.aborted,
          state:{...state},step:elements.generationStepText.textContent};
        // A blocked navigation leaves this page alive. The next poll must
        // get its own signal and still report a genuine connection failure.
        const second=callback();rejectPending(new TypeError('offline'));await second;
        const afterRetry={errors:[...errors],aborted:requests[1].signal?.aborted,
          step:elements.generationStepText.textContent};
        const third=callback();controller.dispose();
        rejectPending(new TypeError('disposed'));await third;
        process.stdout.write(JSON.stringify({hooks,afterNavigation,afterRetry,
          disposedAborted:requests[2].signal?.aborted,
          hooksAfterDispose:[...handlers.values()].map(set=>set.size),
          errors,timerCount:timerCallbacks.size}));
      })();
    """.replace("EVENT", json.dumps(event)))
    assert result["hooks"] == {
        "beforeunload": 1, "pagehide": 1, "atlas:interface-language-changed": 1,
    }
    assert result["afterNavigation"]["errors"] == []
    assert result["afterNavigation"]["aborted"] is True
    assert result["afterNavigation"]["state"] == {
        "isGenerating": True, "activeJobId": "world-reload",
        # The kind followed, so background plates can give way (item 54).
        "generationJobKind": "generation"}
    assert "Lost touch" not in result["afterNavigation"]["step"]
    assert result["afterRetry"]["errors"] == ["Poll error:"]
    assert result["afterRetry"]["aborted"] is False
    assert "Lost touch" in result["afterRetry"]["step"]
    assert result["disposedAborted"] is True
    assert result["hooksAfterDispose"] == [0, 0, 0]
    assert result["errors"] == ["Poll error:"]
    assert result["timerCount"] == 0


@pytest.mark.parametrize("outcome", ["completed", "failed", "cancelled", "switch", "dispose", "request-failed"])
def test_rebuild_drawing_hold_survives_until_reload_or_terminal_cleanup(outcome):
    result = _run("""
      const order=[];const state={activeWorldId:'world-rebuild',isGenerating:true};
      let finishReload;const reload=new Promise(resolve=>{finishReload=resolve;});
      const controller=generationRunner.create({document,state,elements,
        pauseMapDrawing:()=>{order.push('pause');return()=>order.push('resume');},
        loadWorldIntoStudio:async()=>{order.push('reload');await reload;order.push('loaded');},
        loadArchive:async()=>{},setInterval,clearInterval,
        fetch:async()=>({ok:true,json:async()=>({status:STATUS,world_id:'world-rebuild',
          kind:'civilisation',progress:100,elapsed:1,logs:[],log_from:0,log_total:0})})});
      (async()=>{
        controller.init();const release=controller.holdDrawing('world-rebuild');
        if(OUTCOME==='request-failed'){release();release();}
        else{
          controller.poll('world-rebuild');
          if(OUTCOME==='switch'){state.activeWorldId='world-other';timerCallbacks.get(1)();}
          else if(OUTCOME==='dispose')controller.dispose();
          else{
            const pending=timerCallbacks.get(2)();
            if(OUTCOME==='completed'){
              while(!order.includes('reload'))await new Promise(resolve=>setTimeout(resolve,0));
              if(order.includes('resume'))throw Error('drawing resumed before fresh catalogue');
              if(!state.isGenerating)throw Error('rebuild ended before fresh catalogue');
              finishReload();
            }
            await pending;
          }
        }
        controller.dispose();
        process.stdout.write(JSON.stringify({order,timers:timerCallbacks.size}));
      })();
    """.replace("STATUS", json.dumps(outcome if outcome in ("completed", "failed", "cancelled")
                                     else "running")).replace("OUTCOME", json.dumps(outcome)))
    assert result["order"] == (["pause", "reload", "loaded", "resume"]
                                if outcome == "completed" else ["pause", "resume"])
    assert result["timers"] == 0


@pytest.mark.parametrize("kind", ["atlas_variants", "atlas_pdf", "render_studio"])
def test_derived_output_jobs_leave_live_map_drawing_available(kind):
    result = _run("""
      let pauses=0;const state={activeWorldId:'world-output'};
      const controller=generationRunner.create({document,state,elements,
        setInterval,clearInterval,pauseMapDrawing:()=>{pauses++;return()=>{};}});
      controller.init();controller.poll('world-output',{kind:KIND});
      controller.dispose();process.stdout.write(JSON.stringify({pauses}));
    """.replace("KIND", json.dumps(kind)))
    assert result["pauses"] == 0


@pytest.mark.parametrize('drawn', [False, True])
@pytest.mark.parametrize('answer', [None, 'The Glass Sea', ''])
def test_imported_and_drawn_worlds_ask_for_a_name_before_starting(drawn, answer):
    result = _run("""
      const prompts=[], requests=[];
      let resolveName;
      const state={isGenerating:false,terrainImportUpload:{
        name:'coast.png',drawn:DRAWN,interpretation:{confirmed:true}}};
      const controller=generationRunner.create({document,state,elements,
        setInterval,clearInterval,seedValue:Number,
        requestTextInput:options=>{prompts.push(options);
          return new Promise(resolve=>{resolveName=resolve;});},
        fetch:async(url,options)=>{requests.push(JSON.parse(options.body));
          return {ok:true,json:async()=>({world_id:'named-world'})};}});
      controller.init();
      const first=controller.start(17,'balanced');
      const pending={requests:requests.length,generating:state.isGenerating};
      controller.start(17,'balanced').then(second=>{
        resolveName(ANSWER);
        first.then(value=>{
          controller.dispose();
          process.stdout.write(JSON.stringify({prompts,requests,pending,second,value}));
        });
      });
    """.replace('DRAWN', json.dumps(drawn)).replace('ANSWER', json.dumps(answer)))
    assert result['prompts'][0]['title'] == 'Name your world'
    assert len(result['prompts']) == 1
    assert result['pending'] == {'requests': 0, 'generating': False}
    assert result['second'] is False
    if answer is None:
        assert result['requests'] == [] and result['value'] is False
    else:
        assert len(result['requests']) == 1
        assert result['requests'][0].get('name', '') == answer


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
@pytest.mark.parametrize('typed,expected', [('  The   Glass Sea ', 'The Glass Sea'), ('', None)])
@pytest.mark.parametrize('drawn', [False, True], ids=['generated', 'drawn'])
def test_a_world_takes_the_name_typed_on_the_build_step(typed, expected, drawn):
    """The Build name is the single optional field for Generate and Draw."""
    result = _run("""
      const requests=[];
      nodes['create-world-name']=node('create-world-name');
      nodes['create-world-name'].value=TYPED;
      const state={isGenerating:false,terrainImportUpload:DRAWN ? {name:'drawing.png',drawn:{},interpretation:{confirmed:true}} : null};
      const controller=generationRunner.create({document,state,elements,
        setInterval,clearInterval,seedValue:Number,
        requestTextInput:()=>{throw new Error('the Build field already supplies the name');},
        fetch:async(url,options)=>{requests.push(JSON.parse(options.body));
          return {ok:true,json:async()=>({world_id:'named-world'})};}});
      controller.init();
      controller.start(17,'balanced').then(()=>{
        controller.dispose();process.stdout.write(JSON.stringify({requests}));});
    """.replace('TYPED', json.dumps(typed)).replace('DRAWN', json.dumps(drawn)))
    assert len(result['requests']) == 1
    assert result['requests'][0].get('name') == expected


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_an_imported_map_takes_the_name_on_the_build_step_without_asking_again():
    """The import's Build step shows "Name this world"; a dialog repeated it."""
    result = _run("""
      const requests=[];
      nodes['create-world-name']=node('create-world-name');
      nodes['create-world-name'].value='The Glass Sea';
      nodes['create-world-name'].offsetParent={};
      const state={isGenerating:false,terrainImportUpload:{name:'coast.png',interpretation:{confirmed:true}}};
      const controller=generationRunner.create({document,state,elements,
        setInterval,clearInterval,seedValue:Number,
        requestTextInput:()=>{throw new Error('the Build field already supplies the name');},
        fetch:async(url,options)=>{requests.push(JSON.parse(options.body));
          return {ok:true,json:async()=>({world_id:'named-world'})};}});
      controller.init();
      controller.start(17,'balanced').then(()=>{
        controller.dispose();process.stdout.write(JSON.stringify({requests}));});
    """)
    assert len(result['requests']) == 1
    assert result['requests'][0].get('name') == 'The Glass Sea'


# --- the build reveal (1.0 polish 2C) ------------------------------------

@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_reveal_refines_the_pinned_candidate_but_never_replaces_real_relief():
    result = _run("""
      for (const id of ['generation-preview', 'generation-preview-image', 'generation-preview-under'])
        nodes[id] = node(id);
      const draw = [], encodes = [], revoked = [];
      let refine, stopped = 0;
      const createElement = document.createElement;
      document.createElement = tag => tag === 'canvas'
        ? {toBlob(callback) {encodes.push(callback);}} : createElement(tag);
      const window = {
        AtlasMapProjection: {paintEqualEarthPreview(canvas, source) {draw.push(source); return true;}},
        URL: {createObjectURL: blob => 'blob:' + blob, revokeObjectURL: url => revoked.push(url)},
      };
      const state = {};
      const controller = generationRunner.create({document, state, elements, window,
        setInterval, clearInterval, seedValue: Number,
        chosenCandidate: () => ({seed: 17}),
        openingCandidateImage: () => ({image: 'pinned',
          refine(callback) {refine = callback; return () => {stopped += 1;};}}),
        fetch: async url => ({ok: true, json: async () => url === '/api/generate'
          ? {world_id: 'built'} : {status: 'running', world_id: 'built',
            live_preview: {stage: 'relief', file: 'previews/live-relief.png'}}}),
      });
      controller.init();
      (async () => {
        await controller.start(17, 'balanced');
        const image = nodes['generation-preview-image'];
        const under = nodes['generation-preview-under'];
        const imageEvents = {};
        image.getAttribute = key => key === 'src' ? image.src : null;
        image.addEventListener = (name, handler) => {imageEvents[name] = handler;};
        encodes[0]('projected-card');
        const first = image.src;
        refine('selected-tier');
        await timerCallbacks.get(2)();
        const underneathWhileLoading = under.hidden ? null : under.src;
        imageEvents.load({type: 'load'});
        encodes[1]('projected-sharp');
        process.stdout.write(JSON.stringify({first, last: image.src, draw, stopped, revoked,
          underneathWhileLoading, hiddenAfterDecode: under.hidden}));
      })();
    """)
    assert result["first"] == "blob:projected-card"
    assert result["last"].startswith("/api/worlds/built/file/previews/live-relief.png?")
    assert result["underneathWhileLoading"] == "blob:projected-card"
    assert result["hiddenAfterDecode"] is True
    assert result["draw"] == ["pinned", "selected-tier"]
    assert result["stopped"] == 1
    assert result["revoked"] == []


def _presentation(script):
    module = (WEB / "job-presentation.js").as_posix()
    source = f"const p=require({json.dumps(module)});\n{script}"
    out = subprocess.run([NODE, "-e", source], capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_every_pipeline_step_reads_as_a_stage_of_the_reveal():
    """A globe's phases, a flat world's, a region's or disc's tiles and
    peoples, and a continent's: each step the server reports says which of
    plates, relief, climate, rivers, biomes and peoples the world is in."""
    steps = {
        "Tectonics — plates, cratons, orogeny": "plates",
        "Applying your terrain sculpt edits": "relief",
        "Glacial history — ice flow and terrain legacy": "relief",
        "Climate — winds, currents, moisture transport": "climate",
        "Hydrology — depressions, flow routing, rivers": "rivers",
        "Final terrain — climate and water routing": "rivers",
        "Biomes — Koeppen classification and canopy": "biomes",
        "Resources — geological prospectivity": "biomes",
        "Civilisation — suitability and hearths": "peoples",
        "Forging lore, history and the Compendium vault": "peoples",
        "Rendering the data maps": "maps",
        "Rendering the atlas plates — plate 3 of 11": "atlas",
        "Visual styles and vector exports": "finish",
        "Reading the world for the disc map…": "plates",
        "Building step 1 of 3: tile 2 of 9": "relief",
        "Routing the rivers of step 1 of 3: tile 2 of 9": "rivers",
        "Classifying the ground and life of step 1 of 3: tile 1 of 9": "biomes",
        "Placing towns, villages and hamlets…": "peoples",
        "Measuring the continent's rivers: tile 1 of 4": "plates",
        "Growing the continent's forests, soils and farmland: tile 1 of 4": "biomes",
        "sunlight": "climate",
        "soils and resources": "biomes",
        "names and lore": "peoples",
    }
    keys = _presentation(
        "console.log(JSON.stringify(%s.map(step=>p.buildStage({current_step:step}).key)));"
        % json.dumps(list(steps)))
    assert dict(zip(steps, keys)) == steps


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_ladder_never_steps_back_and_a_picture_sets_its_floor():
    result = _presentation("""
      const ice=p.buildStage({current_step:'Glacial history — ice flow'}, 2);
      const framed=p.buildStage({current_step:'Working', live_preview:{stage:'biomes'}}, 0);
      const done=p.buildStage({status:'completed'}, 3);
      const late=p.buildStage({current_step:'Rendering the data maps'}, 0);
      console.log(JSON.stringify({ice:ice.key, framed:framed.key,
        rungs:framed.ladder.map(r=>r.state), done:done.ladder.every(r=>r.state==='done'),
        late:late.ladder.map(r=>r.state), names:late.ladder.map(r=>r.name), line:late.line}));
    """)
    assert result["ice"] == "climate"
    assert result["framed"] == "biomes"
    assert result["rungs"] == ["done", "done", "done", "done", "current", "next"]
    assert result["done"] is True
    # Drawing the maps keeps the ladder on its last rung and says so.
    assert result["late"] == ["done"] * 5 + ["current"]
    assert result["names"] == ["Tectonic plates", "Relief", "Climate", "Rivers", "Biomes", "Peoples"]
    assert result["line"] == "The maps are drawn"


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_rebuild_caption_follows_the_ladder_during_an_earlier_frame():
    result = _presentation("""
      const frame = {stage:'biomes', file:'rebuild-biomes.png', label:'Biomes and rivers',
        note:'Towns, realms and names come next.'};
      const stage = p.buildStage({current_step:'Civilisation — suitability and hearths',
        live_preview:frame});
      console.log(JSON.stringify({stage, picture:p.livePicture(frame,stage.index),
        early:p.livePicture(frame,stage.index-1)}));
    """)
    assert result['stage']['key'] == 'peoples'
    assert result['picture']['label'] == result['stage']['line']
    assert result['picture']['note'] == ''
    assert result['picture']['alt'].startswith('Biomes and rivers')
    assert result['early']['label'] == 'Biomes and rivers'
    assert result['early']['note']


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_reveal_says_the_time_left_honestly():
    result = _presentation("""
      console.log(JSON.stringify([
        p.plainTimeLeft({}),
        p.plainTimeLeft({eta_range:[150,270]}),
        p.plainTimeLeft({eta:30}),
        p.plainTimeLeft({eta:70}),
        p.plainTimeLeft({eta:200, eta_confidence:'low'}),
        p.plainTimeLeft({eta:200, eta_confidence:'high'}),
        p.plainTimeLeft({eta:5000}),
        p.plainTimeLeft({eta:0, progress:60}),
        p.plainTimeLeft({eta:0, progress:100}),
        p.plainTimeLeft({status:'queued', eta:40})]));
    """)
    assert result == [
        "Measuring how long this will take",
        "About 2–5 min left · a first guess",
        "Less than a minute left",
        "About a minute left",
        "About 3 minutes left · a rough guess",
        "About 3 minutes left",
        "About 1 h 23 min left",
        "Taking a little longer than expected",
        "Almost done",
        "",
    ]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_only_world_builds_are_revealed_and_only_worlds_offer_next_steps():
    result = _presentation("""
      const kinds=['generation','resimulate','version_update','resolution_upgrade','region_map',
        'continent_map','atlas_deferred','render_studio','atlas_pdf','large_map_export','city_plans'];
      console.log(JSON.stringify(Object.fromEntries(kinds.map(kind=>{
        const copy=p.describe({kind,status:'running'});return [kind,[copy.reveal,copy.nextSteps]];}))));
    """)
    assert result == {
        "generation": [True, True], "resimulate": [True, True], "version_update": [True, True],
        "resolution_upgrade": [True, True], "region_map": [True, False],
        "continent_map": [True, False], "atlas_deferred": [False, False],
        "render_studio": [False, False], "atlas_pdf": [False, False],
        "large_map_export": [False, False], "city_plans": [False, False],
    }


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_build_is_revealed_stage_by_stage_and_lands_on_its_named_world():
    result = _run("""
      for (const id of ['build-stage-line','build-stage-ladder','build-time-left','build-next-steps',
          'generation-preview','generation-preview-image','generation-preview-under'])
        nodes[id]=node(id);
      nodes['build-next-steps'].classList.add('hidden');
      elements.generationModal.classList.remove('hidden');
      const answers=[
        {status:'running',kind:'generation',world_id:'w1',progress:30,cancellable:true,
         current_step:'Hydrology — depressions, flow routing, rivers',eta:200,eta_confidence:'low',
         live_preview:{stage:'climate',file:'previews/live-climate.png',label:'Rain and warmth',index:2,count:4},
         logs:[],log_from:0,log_total:0},
        {status:'completed',kind:'generation',world_id:'w1',progress:100,elapsed:34,
         live_preview:{stage:'map',file:'20_landmarks_routes.png',label:'Towns',index:4,count:4},
         outputs:{tier:'quick',atlas_render:{available_later:true}},logs:[],log_from:0,log_total:0}];
      const state={activeWorldId:null,savedWorlds:[{id:'w1',name:'Vorgunddun'}]};
      const controller=generationRunner.create({document,state,elements,
        fetch:async()=>({ok:true,json:async()=>answers.shift()}),
        sessionStorage:{setItem(){}},formatDuration:value=>`${value}s`,
        interactionState:{setDisabled(){}},setInterval,clearInterval,showDock(){},
        loadArchive:async()=>{},loadWorldIntoStudio:async id=>{state.activeWorldId=id;},logError(){}});
      controller.init();controller.poll('w1');
      (async()=>{
        await timerCallbacks.get(2)();
        const running={reveal:elements.generationModal.classList.contains('is-reveal'),
          line:nodes['build-stage-line'].textContent,
          rungs:nodes['build-stage-ladder'].children.slice(-6).map(row=>row.dataset.state),
          picture:nodes['generation-preview-image'].src,
          pictured:elements.generationModal.classList.contains('has-picture')};
        await timerCallbacks.get(2)();
        process.stdout.write(JSON.stringify({running,
          line:nodes['build-stage-line'].textContent,
          time:nodes['build-time-left'].textContent,
          revealed:elements.generationModal.classList.contains('is-revealed'),
          next:!nodes['build-next-steps'].classList.contains('hidden'),
          // The fake list keeps every row it was given; the last six are shown.
          rungs:nodes['build-stage-ladder'].children.slice(-6).map(row=>row.dataset.state)}));
      })();
    """)
    running = result["running"]
    assert running["reveal"] is True
    assert running["line"] == "Rivers find their way to the sea"
    assert running["rungs"] == ["done", "done", "done", "current", "next", "next"]
    assert running["picture"].startswith("/api/worlds/w1/file/previews/live-climate.png?frame=")
    assert running["pictured"] is True
    # The finish: the world's name on the stage, every rung lit, the next
    # three steps offered once the world is the one open.
    assert result["line"] == "Vorgunddun"
    assert result["time"].endswith("Built in 34s.")
    assert result["revealed"] is True
    assert result["next"] is True
    assert result["rungs"] == ["done"] * 6


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_open_reveal_switches_language_without_a_new_frame_or_status_read():
    result = _run("""
      const revealIds = ['build-stage-line', 'build-stage-ladder', 'generation-preview',
        'generation-preview-image', 'generation-preview-label', 'generation-preview-note',
        'generation-preview-tag'];
      for (const id of revealIds) nodes[id] = node(id);
      const image = nodes['generation-preview-image'];
      const sources = [];
      Object.defineProperty(image, 'src', {set: url => sources.push(url)});
      const win = new EventTarget();
      elements.generationModal.classList.remove('hidden');
      const state = {};
      let requests = 0;
      const controller = generationRunner.create({document, window: win, state, elements,
        setInterval, clearInterval,
        fetch: async () => {
          requests++;
          return {ok: true, json: async () => ({
            status: 'running', progress: 33, current_step: 'Hydrology — rivers',
            live_preview: {stage: 'climate', file: 'previews/live-climate.png',
              label: 'Rain and warmth',
              note: 'The first climate on the raw land. Ice and rivers will still reshape it.'},
          })};
        },
      });
      controller.init();
      controller.poll('w1');
      const caption = () => ({
        line: nodes['build-stage-line'].textContent,
        rung: nodes['build-stage-ladder'].children.slice(-6).find(row => row.dataset.state === 'current').textContent,
        tag: nodes['generation-preview-tag'].textContent,
        label: nodes['generation-preview-label'].textContent,
        note: nodes['generation-preview-note'].textContent,
        alt: image.alt,
      });
      const switchLanguage = messages => {
        globalThis.AtlasInterfaceLanguage = {t: (key, values) =>
          interfaceLanguage.message(messages, key, values)};
        win.dispatchEvent(new Event('atlas:interface-language-changed'));
      };
      (async () => {
        await timerCallbacks.get(2)();
        const original = caption();
        switchLanguage(french);
        const translated = caption();
        switchLanguage({});
        const restored = caption();
        await timerCallbacks.get(2)();
        process.stdout.write(JSON.stringify({original, translated, restored, requests,
          frames: sources.length, sameJob: state.activeJobId === 'w1', timers: [...timerCallbacks.keys()]}));
      })();
    """)
    assert result["translated"] == {
        "line": "Les rivières trouvent leur chemin vers la mer",
        "rung": "Rivières",
        "tag": "En formation",
        "label": "Les rivières trouvent leur chemin vers la mer",
        "note": "",
        "alt": "Pluie et chaleur, dessiné pendant la construction du monde",
    }
    assert result["restored"] == result["original"]
    assert result["sameJob"]
    assert result["requests"] == 2  # The two explicit status ticks only.
    assert result["frames"] == 1
    assert result["timers"] == [1, 2]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
@pytest.mark.parametrize("next_world", ["w1", "w2"])
@pytest.mark.parametrize("terminal_frame", ["rebuild-biomes.png", "rebuild-relief.png"])
def test_rebuild_reveal_does_not_reopen_discarded_frames(next_world, terminal_frame):
    result = _run("""
      const writes=[];
      for (const id of ['generation-preview','generation-preview-image','generation-preview-under'])
        nodes[id]=node(id);
      const image=nodes['generation-preview-image'];
      const under=nodes['generation-preview-under'];
      for (const picture of [image,under]) {
        picture.removeAttribute=name=>picture.setAttribute(name,'');
        Object.defineProperty(picture,'src',{
          get:()=>picture.getAttribute('src') || '',
          set:src=>{picture.setAttribute('src',src);writes.push([picture.id,src]);},
        });
      }
      const before='/api/worlds/w1/region-world/picture?revision=before';
      const saved='/api/worlds/w1/region-world/picture?revision=saved';
      image.setAttribute('src',before);
      elements.generationModal.classList.remove('hidden');
      const next=NEXT_WORLD;
      const answers=[
        {status:'running',world_id:'w1',live_preview:{stage:'biomes',file:'previews/rebuild-biomes.png'}},
        {status:'completed',world_id:'w1',live_preview:{stage:'map',file:'previews/' + TERMINAL_FRAME}},
        {status:'running',world_id:next,live_preview:{stage:'biomes',file:'previews/rebuild-biomes.png'}},
      ];
      const state={activeWorldId:'w1',savedWorlds:[{id:'w1',name:'Region',region_world:{picture:saved}}]};
      const controller=generationRunner.create({document,state,elements,
        fetch:async()=>({ok:true,json:async()=>({kind:'resimulate',logs:[],...answers.shift()})}),
        interactionState:{setDisabled(){}},setInterval,clearInterval,showDock(){},
        loadArchive:async()=>{},loadWorldIntoStudio:async()=>{},logError(){}});
      controller.init();controller.poll('w1',{kind:'resimulate'});
      (async()=>{
        const poll=timerCallbacks.get(2);
        await poll();
        const running=[image.src,under.src,under.hidden];
        await poll();
        const completed=[image.src,under.src,under.hidden];
        controller.poll(next,{kind:'resimulate'});
        await [...timerCallbacks.values()].at(-1)();
        process.stdout.write(JSON.stringify({running,completed,next:image.src,writes}));
      })();
    """.replace("NEXT_WORLD", json.dumps(next_world)).replace(
        "TERMINAL_FRAME", json.dumps(terminal_frame)))
    image, under = "generation-preview-image", "generation-preview-under"
    opening = "/api/worlds/w1/region-world/picture?revision=before"
    saved = "/api/worlds/w1/region-world/picture?revision=saved"
    first = result["running"][0]
    assert first.startswith("/api/worlds/w1/file/previews/rebuild-biomes.png?frame=")
    assert result["running"] == [first, opening, False]
    assert result["completed"] == [saved, "", True]
    assert result["next"].startswith(f"/api/worlds/{next_world}/file/previews/rebuild-biomes.png?frame=")
    assert result["writes"] == [
        [under, opening], [image, first], [image, saved], [under, saved], [image, result["next"]],
    ]


def _first_frame(draws):
    return _run("""
      for (const id of ['build-stage-line','build-stage-ladder','build-time-left','build-next-steps',
          'generation-preview','generation-preview-image','generation-preview-under',
          'generation-preview-label','generation-preview-tag'])
        nodes[id]=node(id);
      nodes['generation-preview-image'].getBoundingClientRect=()=>({width:1200,height:500});
      elements.generationModal.classList.remove('hidden');
      const answers=[
        {status:'running',kind:'generation',world_id:'w1',progress:60,cancellable:true,
         current_step:'Biomes — Koeppen classification and canopy',
         live_preview:{stage:'biomes',file:'previews/live-biomes.png',label:'Biomes and rivers',index:3,count:4},
         logs:[],log_from:0,log_total:0},
        {status:'running',kind:'generation',world_id:'w1',progress:80,cancellable:true,
         current_step:'Rendering the data maps',
         live_preview:{stage:'map',file:'previews/live-biomes.png',label:'Towns, roads and names',index:4,count:4},
         logs:[],log_from:0,log_total:0},
        {status:'completed',kind:'generation',world_id:'w1',progress:100,elapsed:34,
         live_preview:{stage:'map',file:'previews/live-biomes.png',label:'Towns, roads and names',index:4,count:4},
         outputs:{tier:'quick',atlas_render:{available_later:true}},logs:[],log_from:0,log_total:0}];
      const view={id:'relief',title:'Physical relief',layout:'world-map',
        url:'/api/worlds/w1/file/01_relief.png?projection=equal-earth'};
      const state={activeWorldId:null,savedWorlds:[{id:'w1',name:'Vorgunddun'}]};
      const asked=[];const sources=[];
      const window={devicePixelRatio:2,
        AtlasMapProjection:{activeId:()=>'equal-earth',centreLongitude:()=>30,
          describe:()=>({aspect:2.05458})},
        AtlasMapTiles:{visibleTiles(){return null;}},
        AtlasMapFirstFrame:{draw:async options=>{asked.push({view:options.view.id,
          projection:options.projection,centre:options.centre,address:options.address,
          width:Math.round(options.width),height:Math.round(options.height),dpr:options.dpr});
          return DRAWS ? {toBlob:done=>done({blob:true})} : null;}},
        URL:{createObjectURL:()=>'blob:first-frame',revokeObjectURL(){}}};
      const controller=generationRunner.create({document,state,elements,window,
        fetch:async()=>({ok:true,json:async()=>answers.shift()}),
        sessionStorage:{setItem(){}},formatDuration:value=>`${value}s`,
        interactionState:{setDisabled(){}},setInterval,clearInterval,showDock(){},
        mapViewUrl:row=>`${row.url}&appearance=natural`,
        loadArchive:async()=>{},logError(){},
        loadWorldIntoStudio:async id=>{state.activeWorldId=id;state.mapCatalog=[view];
          state.activeLayer='relief';}});
      controller.init();controller.poll('w1');
      (async()=>{
        await timerCallbacks.get(2)();
        sources.push(nodes['generation-preview-image'].src);
        await timerCallbacks.get(2)();
        sources.push(nodes['generation-preview-image'].src);
        const label=nodes['generation-preview-label'].textContent;
        await timerCallbacks.get(2)();
        for (let i=0;i<5;i++) await new Promise(resolve=>setTimeout(resolve,0));
        process.stdout.write(JSON.stringify({asked,sources,label,
          last:nodes['generation-preview-image'].src,
          finalLabel:nodes['generation-preview-label'].textContent}));
      })();
    """.replace("DRAWS", "true" if draws else "false"))


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_reveal_ends_on_the_world_maps_own_first_frame():
    """The last picture is the World map as it opens: its view, projection
    and turn, drawn at the reveal's device pixels; the Towns stage keeps the
    biomes picture up under its own caption rather than switching to the
    Landmarks sheet."""
    result = _first_frame(True)
    assert result["sources"][0].startswith("/api/worlds/w1/file/previews/live-biomes.png?frame=")
    # The same picture, captioned for the stage it now stands for.
    assert result["sources"][1] == result["sources"][0]
    assert result["label"] == "Towns, roads and names"
    assert result["asked"] == [{
        "view": "relief", "projection": "equal-earth", "centre": 30,
        "address": "/api/worlds/w1/file/01_relief.png?projection=equal-earth&appearance=natural",
        # Contained in the 1200 x 500 box at the sheet's own aspect.
        "width": 1027, "height": 500, "dpr": 2}]
    assert result["last"] == "blob:first-frame"
    assert result["finalLabel"] == "Physical relief"


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_reveal_without_tiles_ends_on_the_maps_own_sheet():
    result = _first_frame(False)
    assert result["last"] == "/api/worlds/w1/file/01_relief.png?projection=equal-earth&appearance=natural"


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_cancel_stays_in_view_while_a_build_that_cannot_stop_runs():
    result = _run("""
      const reasons=[];
      const controller=generationRunner.create({document,state:{},elements,
        interactionState:{setDisabled(button,disabled,reason){button.disabled=disabled;reasons.push(reason);}},
        setInterval,clearInterval});
      controller.init();
      controller.setCancellationAvailable(false,false,true);
      const running={hidden:elements.btnCancelGeneration.hidden,disabled:elements.btnCancelGeneration.disabled,
        elsewhere:nodes['btn-work-elsewhere'].classList.contains('hidden')};
      controller.setCancellationAvailable(false);
      process.stdout.write(JSON.stringify({running,reason:reasons[0],
        endedHidden:elements.btnCancelGeneration.hidden}));
    """)
    assert result["running"] == {"hidden": False, "disabled": True, "elsewhere": False}
    assert "cannot be stopped" in result["reason"]
    assert result["endedHidden"] is True


def test_a_cancel_on_its_way_to_a_safe_point_keeps_its_button_stopping():
    # The next status read used to offer Cancel run again, as if the click
    # had been lost.
    result = _run("""
      const reasons=[];
      let status={status:'running',kind:'continent_map',cancellable:true,cancel_requested:true,
        progress:40,elapsed:9,logs:[],log_from:0,log_total:0};
      const state={isGenerating:true,activeJobId:'w'};
      const controller=generationRunner.create({document,state,elements,
        interactionState:{setDisabled(button,disabled,reason){button.disabled=disabled;reasons.push(reason);}},
        fetch:async()=>({ok:true,status:200,json:async()=>status}),setInterval,clearInterval});
      controller.init();
      controller.attach('w',{kind:'continent_map'});
      const read=async()=>{for(const tick of [...timerCallbacks.values()])await tick();
        await new Promise(done=>setTimeout(done,0));
        return [elements.btnCancelGeneration.textContent,elements.btnCancelGeneration.disabled];};
      (async()=>{
        const stopping=await read();const reason=reasons.at(-1);
        status={...status,cancel_requested:false};
        const running=await read();
        process.stdout.write(JSON.stringify({stopping,reason,running}));
      })();
    """)
    assert result["stopping"] == ["Stopping…", True]
    assert "next safe point" in result["reason"]
    assert result["running"] == ["Cancel run", False]


def test_the_reveal_holds_still_for_reduced_motion():
    css = (WEB / "generation-dock.css").read_text(encoding="utf-8")
    assert ':root[data-motion="reduced"] #generation-modal #generation-preview-image' in css
    assert "@media (prefers-reduced-motion: reduce)" in css
    # The cross-fade and the drift are timed by the motion tokens, so the
    # reduced-motion setting reaches them too.
    assert "transition: opacity calc(var(--dur-3) * 4) var(--ease)" in css
    assert "animation: reveal-settle calc(var(--dur-3) * 25)" in css


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_region_frame_lies_under_the_next_only_while_the_build_keeps_it():
    """A region build keeps the two frames before its newest
    (live_preview.numbered_picture). The frame on screen goes under the next
    one only when it is the one just before: a poll that skipped a frame
    (2, then 4) asked for 2 again after 4 had removed it, a 404."""
    result = _run("""
      for (const id of ['generation-preview','generation-preview-image','generation-preview-under'])
        nodes[id]=node(id);
      const image=nodes['generation-preview-image'];
      const under=nodes['generation-preview-under'];
      for (const picture of [image,under]) {
        picture.removeAttribute=name=>picture.setAttribute(name,'');
        Object.defineProperty(picture,'src',{
          get:()=>picture.getAttribute('src') || '',
          set:src=>picture.setAttribute('src',src),
        });
      }
      elements.generationModal.classList.remove('hidden');
      const frame=n=>({status:'running',world_id:'w1',live_preview:{stage:'relief',file:`previews/region-${n}.png`}});
      const answers=[frame(2),frame(4),frame(5)];
      const controller=generationRunner.create({document,state:{activeWorldId:'w1',savedWorlds:[]},elements,
        fetch:async()=>({ok:true,json:async()=>({kind:'region_map',logs:[],...answers.shift()})}),
        interactionState:{setDisabled(){}},setInterval,clearInterval,showDock(){},
        loadArchive:async()=>{},loadWorldIntoStudio:async()=>{},logError(){}});
      controller.init();controller.poll('w1',{kind:'region_map'});
      (async()=>{
        const poll=timerCallbacks.get(2);
        const seen=[];
        for (let k=0;k<3;k+=1) {
          await poll();
          seen.push([image.src,under.hidden ? '' : under.src]);
        }
        process.stdout.write(JSON.stringify(seen));
      })();
    """)
    (two, _), (four, skipped), (five, kept) = result
    assert "/previews/region-2.png?frame=" in two
    assert "/previews/region-4.png?frame=" in four and skipped == ""
    assert "/previews/region-5.png?frame=" in five and kept == four


def test_reveal_buttons_have_translated_hover_help_for_their_actions():
    from html import unescape
    import re

    markup = (WEB / 'index.html').read_text()
    buttons = re.findall(r'<button\b[^>]*(?:data-build-next="[^"]+"|id="btn-(?:view-generated-world|work-elsewhere|cancel-generation)")[^>]*>', markup)
    assert len(buttons) == 6
    keys = set()
    for button in buttons:
        assert 'data-i18n-attrs="title"' in button
        keys.add(unescape(re.search(r'\btitle="([^"]+)"', button)[1]))
    for lang in ('de', 'es', 'fr', 'pl', 'pt'):
        messages = json.loads((WEB / 'locales' / f'{lang}.json').read_text())['messages']
        assert keys <= messages.keys()


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_an_attached_rebuild_waits_for_the_server_before_offering_cancel():
    result = _run("""
      let cancellable=false;
      const controller=generationRunner.create({document,state:{},elements,
        fetch:async()=>({ok:true,json:async()=>({status:'running',kind:'climate',
          world_id:'w1',progress:1,cancellable,logs:[]})}),
        interactionState:{setDisabled(button,disabled){button.disabled=disabled;}},
        setInterval,clearInterval});
      controller.init();
      controller.attach('w1',{kind:'climate'});
      const disabled=()=>elements.btnCancelGeneration.disabled;
      const poll=timerCallbacks.get(2);
      (async()=>{
        const initial=disabled();
        await poll();
        const protectedStep=disabled();
        cancellable=true;
        await poll();
        process.stdout.write(JSON.stringify({initial,protectedStep,stoppable:!disabled()}));
      })();
    """)
    assert result == {"initial": True, "protectedStep": True, "stoppable": True}


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_loaded_shape_reaches_build_only_for_the_matching_recipe_sheet():
    world_recipe = json.dumps((WEB / "world-recipe.js").as_posix())
    result = _run("""
      const recipeModule=require(WORLD_RECIPE);
      const state={activePreset:'balanced',isGenerating:false};
      const sheet={brief:{thesis:'restored defaults'},overrides:{},planet_profile:'earthlike'};
      const fetch=async(url,options)=>({ok:true,async json(){return {world_id:'shaped'};}});
      const loader=recipeModule.create({state,document,fetch,hooks:{collectWorldRecipe:()=>sheet}});
      const original={seed:77,preset:'balanced',candidate:{seed:77,choice_id:99},
        candidate_shape:{digest:'accepted'},brief:null,overrides:{}};
      (async()=>{
        await loader.apply(original);
        const requests=[];
        const controller=generationRunner.create({document,state,elements,
          fetch:async(url,options)=>{requests.push(JSON.parse(options.body));return fetch(url,options);},
          seedValue:Number, generationInputs:()=>sheet,recipeCandidate:loader.candidateFor,
          setInterval,clearInterval});
        controller.init();
        await controller.start('77','balanced');
        const other=loader.candidateFor(78,'balanced',sheet);
        const changed=loader.candidateFor(77,'balanced',{...sheet,overrides:{gravity:4}});
        await loader.apply(original,{includeSeed:false});
        const reseed=loader.candidateFor(77,'balanced',sheet);
        console.log(JSON.stringify({request:requests[0],other,changed,reseed}));
      })();
    """.replace("WORLD_RECIPE", world_recipe))
    assert result["request"]["candidate_shape"] == {"digest": "accepted"}
    assert result["request"]["candidate"]["choice_id"] == 99
    assert result["request"]["brief"] is None
    assert result["other"] is result["changed"] is result["reseed"] is None


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
@pytest.mark.parametrize("answer,offer,possible,sent", [
    ("true", "sketch", True, [["quick", None], ["sketch", None]]),
    ("'alternative'", "sketch", True, [["quick", None], ["quick", True]]),
    ("false", "sketch", True, [["quick", None]]),
    ("true", None, True, [["quick", None], ["quick", True]]),
    ("true", None, False, [["quick", None]]),
])
def test_a_build_with_too_little_memory_asks_before_it_starts(answer, offer, possible, sent):
    result = _run("""
      const state={activePreset:'balanced',isGenerating:false,terrainImportUpload:null};
      const asked=[];const sent=[];
      const memory={text:'It needs 6 GiB.',offer:OFFER,possible:POSSIBLE,
        offer_label:'Build Sketch instead',anyway_label:'Build Quick anyway'};
      const controller=generationRunner.create({document,state,elements,
        setInterval,clearInterval,seedValue:value=>Number(value),
        fetch:async(url,options)=>{const body=JSON.parse(options.body);
          sent.push([body.tier,body.accept_memory??null]);
          if(!body.memory_check)throw new Error('the server was not asked');
          for(const radio of tierRadios)if(radio.value!==body.tier)radio.checked=false;
          return sent.length===1
            ? {ok:false,status:409,json:async()=>({error:'x',refused:true,memory})}
            : {ok:true,status:200,json:async()=>({world_id:'world-3'})};},
        requestConfirmation:async options=>{asked.push({...options,
          hidden:elements.generationModal.classList.contains('hidden')});
          if(ANSWER===true&&OFFER)for(const radio of tierRadios)radio.checked=false;
          return ANSWER;}});
      controller.init();
      controller.start(7,'balanced').then(()=>process.stdout.write(
        JSON.stringify({asked,sent,generating:state.isGenerating,
          step:elements.generationStepText.textContent})));
    """.replace("ANSWER", answer).replace("OFFER", json.dumps(offer))
       .replace("POSSIBLE", json.dumps(possible)))
    assert result["sent"] == sent
    asked = result["asked"][0]
    assert asked["hidden"] is True and asked["description"] == "It needs 6 GiB."
    assert asked["alternativeLabel"] == ("Build Quick anyway" if offer and possible else "")
    assert result["generating"] is (len(sent) == 2)
    assert "could not start" not in result["step"]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_finished_build_met_after_a_reload_has_words_and_a_picture():
    """Details on such a notice opened a dark, empty screen."""
    result = _run("""
      nodes['build-stage-line']={textContent:''};nodes['build-time-left']={textContent:''};
      const controller=generationRunner.create({document,elements,setInterval,clearInterval,
        state:{isGenerating:false,savedWorlds:[{id:'w1',name:'Manangaro'}]},
        fetch:async()=>({ok:true,json:async()=>({})})});
      controller.init();
      controller.presentJob({kind:'version_update',status:'completed',world_id:'w1',elapsed:60,
        current_step:'Updated to CartoVox 9 in 60s'});
      process.stdout.write(JSON.stringify({line:nodes['build-stage-line']?.textContent,
        time:nodes['build-time-left']?.textContent,step:elements.generationStepText?.textContent,
        done:elements.generationModal.classList.contains('is-revealed')}));
    """)
    assert result == {"line": "World updated", "time": "Updated to CartoVox 9 in 60s",
                      "step": "Updated to CartoVox 9 in 60s", "done": True}


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_an_upgrade_finish_says_a_renamed_capital_waits_and_offers_the_review():
    result = _run("""
          nodes['btn-generation-name-review'].classList.add('hidden');
          nodes['btn-generation-name-review'].hidden = true;
          nodes['btn-generation-name-review'].setAttribute('data-ui-action','open-codex-view');
          nodes['btn-generation-name-review'].setAttribute('data-view','names');
      const payload={status:'completed',world_id:'world-full',logs:[],log_total:0,
        progress:100,elapsed:12,eta:0,outputs:{resolution_upgrade:{source_world_id:'world-quick'},
          name_review:{waiting:2,capitals:1}}};
      const controller=generationRunner.create({document,elements,
        state:{isGenerating:true,activeJobId:'world-full'},
        fetch:async()=>({ok:true,async json(){return payload;}}),
        sessionStorage:{setItem(){}},formatDuration:value=>`${value}s`,
        setInterval,clearInterval,loadArchive:async()=>{},
        loadWorldIntoStudio:async()=>{}});
      elements.generationModal.classList.remove('hidden');
      controller.init();controller.poll('world-full',{kind:'resolution_upgrade',
        doneText:'Full-resolution simulation ready — the complete Map Library was rebuilt in a separate project.'});
      timerCallbacks.get(2)().then(()=>process.stdout.write(JSON.stringify({
        step:elements.generationStepText.textContent,
        reviewHidden:nodes['btn-generation-name-review'].classList.contains('hidden')
          || nodes['btn-generation-name-review'].hidden,
        reviewAction:nodes['btn-generation-name-review'].getAttribute('data-ui-action'),
        reviewView:nodes['btn-generation-name-review'].getAttribute('data-view')})));
    """)
    assert "2 of your names and notes need a new place" in result["step"]
    assert "renamed capital waits in the name review" in result["step"]
    assert result["reviewHidden"] is False
    assert result["reviewAction"] == "open-codex-view"
    assert result["reviewView"] == "names"
    markup = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    assert 'id="btn-generation-name-review"' in markup
    assert 'data-ui-action="open-codex-view" data-view="names"' in markup


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_an_upgrade_finish_met_after_a_reload_still_offers_the_name_review():
    result = _run("""
          nodes['btn-generation-name-review'].classList.add('hidden');
          nodes['btn-generation-name-review'].hidden = true;
          nodes['btn-generation-name-review'].setAttribute('data-ui-action','open-codex-view');
          nodes['btn-generation-name-review'].setAttribute('data-view','names');
          nodes['build-stage-line']={textContent:''};nodes['build-time-left']={textContent:''};
      const controller=generationRunner.create({document,elements,setInterval,clearInterval,
        state:{isGenerating:false,savedWorlds:[{id:'world-full',name:'Highcairn'}]},
        fetch:async()=>({ok:true,json:async()=>({})})});
      controller.init();
      controller.presentJob({kind:'resolution_upgrade',status:'completed',world_id:'world-full',
        elapsed:12,current_step:'Finished full-resolution rebuild in 12.0s',
        outputs:{name_review:{waiting:2,capitals:1}}});
      process.stdout.write(JSON.stringify({
        step:elements.generationStepText.textContent,
        reviewHidden:nodes['btn-generation-name-review'].classList.contains('hidden')
          || nodes['btn-generation-name-review'].hidden}));
    """)
    assert "2 of your names and notes need a new place" in result["step"]
    assert "renamed capital waits in the name review" in result["step"]
    assert result["reviewHidden"] is False


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_version_update_finish_met_after_a_reload_still_offers_the_name_review():
    result = _run("""
          nodes['btn-generation-name-review'].classList.add('hidden');
          nodes['btn-generation-name-review'].hidden = true;
          nodes['btn-generation-name-review'].setAttribute('data-ui-action','open-codex-view');
          nodes['btn-generation-name-review'].setAttribute('data-view','names');
          nodes['build-stage-line']={textContent:''};nodes['build-time-left']={textContent:''};
      const controller=generationRunner.create({document,elements,setInterval,clearInterval,
        state:{isGenerating:false,savedWorlds:[{id:'w1',name:'Highcairn'}]},
        fetch:async()=>({ok:true,json:async()=>({})})});
      controller.init();
      controller.presentJob({kind:'version_update',status:'completed',world_id:'w1',elapsed:60,
        current_step:'Updated to CartoVox 9 in 60s',
        outputs:{version_update:{report:{names:{waiting:0},entries_waiting:0,capitals_waiting:1}}}});
      process.stdout.write(JSON.stringify({
        step:elements.generationStepText.textContent,
        reviewHidden:nodes['btn-generation-name-review'].classList.contains('hidden')
          || nodes['btn-generation-name-review'].hidden}));
    """)
    assert "renamed capital waits in the name review" in result["step"]
    assert result["reviewHidden"] is False

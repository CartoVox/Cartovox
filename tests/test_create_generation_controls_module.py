"""Executable contracts for Create generation options and static actions."""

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
    module = (WEB / "create-generation-controls.js").as_posix()
    workflow = (WEB / "create-workflow.js").as_posix()
    source = textwrap.dedent(f"""
        const createControls = require({json.dumps(module)});
        const createWorkflow = require({json.dumps(workflow)});
        function node(id) {{
          const classes=new Set();const attributes=new Map();const listeners=new Map();
          return {{id,value:'',checked:false,disabled:false,hidden:false,
            textContent:'',dataset:{{}},selectedOptions:[],focusCount:0,
            classList:{{add:name=>classes.add(name),remove:name=>classes.delete(name),
              toggle(name,on){{if(on)classes.add(name);else classes.delete(name);}},
              contains:name=>classes.has(name)}},
            setAttribute(name,value){{attributes.set(name,String(value));}},
            getAttribute(name){{return attributes.get(name)||null;}},
            addEventListener(type,handler){{const rows=listeners.get(type)||[];
              rows.push(handler);listeners.set(type,rows);}},
            removeEventListener(type,handler){{listeners.set(type,
              (listeners.get(type)||[]).filter(item=>item!==handler));}},
            dispatch(type){{for(const handler of [...(listeners.get(type)||[])])
              handler({{type,target:this}});}},
            listenerCount(){{return Array.from(listeners.values())
              .reduce((sum,rows)=>sum+rows.length,0);}},
            focus(){{this.focusCount+=1;}},
          }};
        }}
        /* The tier is a radio group, so it is addressed by name rather than
           by id, exactly as the real markup is. */
        const tierRadios=['sketch','quick','full'].map(value=>{{
          const radio=node(`header-tier-${{value}}`);radio.value=value;return radio;}});
        const setTier=value=>tierRadios.forEach(
          radio=>{{radio.checked=radio.value===value;}});
        const currentTier=()=>tierRadios.find(radio=>radio.checked)?.value||'';
        setTier('full');
        const ids=['header-atlas','header-atlas-quality',
          'header-atlas-label-output','header-atlas-label-profile',
          'header-lake-display-profile','header-atlas-world',
          'header-atlas-continents','header-atlas-regions',
          'header-atlas-label-detail','header-atlas-options',
          'create-contract-inputs','brief-thesis','brief-must-have','brief-avoid',
          'btn-settings-generate','create-primary-note',
          'create-generate-consequence','create-output-summary',
          'candidate-preview-generate','create-foundation-map',
          'create-foundation-name','create-foundation-state',
          'btn-create-review-map','btn-create-remove-map','create-contract',
          'tab-explorer','create-steps','create-build-details','create-build-lead',
          'create-build-output','create-build-cost','create-build-location',
          'create-cost-summary','create-seed-path','create-seed-path-seed',
          'create-seed-path-build','btn-create-seed-shortcut','btn-create-seed-exit',
          'brief-budget','candidate-search-cost'];
        const controls=Object.fromEntries(ids.map(id=>[id,node(id)]));
        const mapOption=node('map-option');
        const candidate=node('candidate-generate');
        const document={{getElementById:id=>controls[id]||null,
          querySelector(selector){{
            if(selector==='input[name="header-tier"]:checked'){{
              return tierRadios.find(radio=>radio.checked)||null;}}
            return null;
          }},
          querySelectorAll(selector){{
            if(selector==='input[name="header-tier"]') return tierRadios;
            if(selector.includes('.candidate-generate')) return [candidate,
              controls['candidate-preview-generate']];
            if(selector.includes('#header-map-options')) return [mapOption,
              controls['header-atlas-label-output']];
            return [];
          }}}};
        const elements={{headerSeedInput:node('seed'),headerPresetSelect:node('preset'),
          btnQuickPreview:node('preview'),btnGenerateFull:node('generate'),
          btnRollBatch:node('search'),btnRollSimilar:node('similar'),
          btnCloseModal:node('close'),generationModal:node('modal'),
          btnCancelGeneration:node('cancel'),generationStepText:node('step'),
          btnViewGeneratedWorld:node('view'),btnExportMarkdown:node('export')}};
        elements.headerPresetSelect.value='archipelago';
        elements.headerPresetSelect.selectedOptions=[{{textContent:'Archipelago'}}];
        const records=new Map();
        const storage={{getItem:key=>records.get(key)||null,
          setItem:(key,value)=>records.set(key,String(value)),
          removeItem:key=>records.delete(key)}};
        {script}
    """)
    result = subprocess.run(
        [NODE, "-e", source], capture_output=True, text=True, timeout=60)
    if result.returncode != 0:
        raise AssertionError(result.stderr.strip() or "node failed")
    return json.loads(result.stdout)


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_preferences_migrate_without_losing_options_and_contract_copy_is_exact():
    result = _run("""
      records.set(createControls.STORAGE_KEY,JSON.stringify({tier:'quick',atlas:false,
        atlasQuality:'draft',atlasLabelOutput:'unlabelled',
        atlasVillageDensity:0.9,lakeDisplayProfile:'major',atlasWorld:true,
        atlasContinents:false,atlasRegions:true}));
      elements.headerSeedInput.value='0';
      controls['brief-thesis'].value='A warm inner sea';
      controls['brief-must-have'].value='inner sea, northern ice';
      controls['brief-avoid'].value='single empire';
      const state={activePreset:'balanced',briefSaveFailed:false,
        settingsValues:{rain:2,wind:1},settingsBaseline:{rain:1,wind:1}};
      const controller=createControls.create({document,state,elements,storage,
        workflow:createWorkflow});
      const restored=controller.restorePreferences();
      const model=controller.syncAction();
      const saved=JSON.parse(records.get(createControls.STORAGE_KEY));
      process.stdout.write(JSON.stringify({restored,model,saved,
        tier:currentTier(),atlas:controls['header-atlas'].checked,
        profile:controls['header-atlas-label-profile'].value,
        profileDisabled:controls['header-atlas-label-profile'].disabled,
        detailHidden:controls['header-atlas-label-detail'].hidden,
        optionsDisabled:controls['header-atlas-options'].classList.contains('is-disabled'),
        contract:controls['create-contract-inputs'].textContent,
        invalid:elements.headerSeedInput.getAttribute('aria-invalid'),
        generate:elements.btnGenerateFull.textContent,
        workflow:elements.btnGenerateFull.dataset.workflow,
        candidate:candidate.textContent,preview:controls['candidate-preview-generate'].textContent}));
    """)
    assert result["restored"] == {
        "quality": "draft",
        "include_world": True,
        "include_continents": False,
        "include_regions": True,
        "label_output": "unlabelled",
        "label_profile": "reference",
        "lake_profile": "major",
        "projection": "equal-earth",
        "edition": "none",
    }
    assert result["tier"] == "quick"
    assert result["atlas"] is False
    assert result["profile"] == "reference"
    assert result["profileDisabled"] is True
    assert result["detailHidden"] is True
    assert result["optionsDisabled"] is True
    assert result["model"]["id"] == "quick-world"
    assert result["generate"] == result["candidate"] == result["preview"] == (
        "Create Quick world")
    assert result["workflow"] == "quick-world"
    for phrase in (
        "Archipelago", "seed 0", "brief autosaved", "2 must-haves",
        "1 avoid", "1 advanced change autosaved",
    ):
        assert phrase in result["contract"]
    assert result["invalid"] == "false"
    assert result["saved"]["atlasLabelProfile"] == "reference"
    assert "atlasVillageDensity" not in result["saved"]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_create_names_the_attached_foundation_map_and_can_send_it_away():
    """An imported or drawn map is an input, so Create states it like one.

    It outlives the run it was brought in for and replaces the geography of
    every later world built from this sheet. While it was invisible here,
    "Generate" either rebuilt the same imported world or refused to run, and
    neither outcome said why.
    """
    result = _run("""
      const calls={review:0,remove:0};
      const state={activePreset:'balanced',settingsValues:{},settingsBaseline:{},
        terrainImportUpload:{name:'coast.png',interpretation:{confirmed:false}}};
      const controller=createControls.create({document,state,elements,storage,
        workflow:createWorkflow,reviewImportMap:()=>calls.review++,
        removeImportMap:()=>calls.remove++});
      controller.init();
      controller.renderContract();
      const waiting={hidden:controls['create-foundation-map'].hidden,
        name:controls['create-foundation-name'].textContent,
        state:controls['create-foundation-state'].textContent,
        review:controls['create-foundation-map'].classList.contains('needs-review'),
        contract:controls['create-contract-inputs'].textContent};
      state.terrainImportUpload.interpretation.confirmed=true;
      controller.renderContract();
      const confirmed={state:controls['create-foundation-state'].textContent,
        review:controls['create-foundation-map'].classList.contains('needs-review'),
        contract:controls['create-contract-inputs'].textContent};
      controls['btn-create-remove-map'].dispatch('click');
      state.terrainImportUpload=null;
      controller.renderContract();
      process.stdout.write(JSON.stringify({waiting,confirmed,calls,
        model:controller.foundationMapModel(),
        hidden:controls['create-foundation-map'].hidden,
        contract:controls['create-contract-inputs'].textContent}));
    """)
    assert result["waiting"]["hidden"] is False
    assert result["waiting"]["name"] == "coast.png"
    assert "not confirmed" in result["waiting"]["state"]
    assert result["waiting"]["review"] is True
    assert "imported map coast.png · not confirmed" in result["waiting"]["contract"]

    assert "replaces generated geography" in result["confirmed"]["state"]
    assert result["confirmed"]["review"] is False
    assert result["confirmed"]["contract"].endswith("imported map coast.png")

    # The card offers one action now. "Review map" pointed at the review
    # panel, which is on screen exactly when this card is -- the workshop
    # only carries `hidden` when there is no upload, and this card is only
    # shown when there is one.
    assert result["calls"] == {"review": 0, "remove": 1}
    # Removed, the sheet says nothing about a map, because there is none.
    assert result["model"] is None
    assert result["hidden"] is True
    assert "map" not in result["contract"]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_one_create_commit_is_primary_as_the_workflow_advances():
    """Describe, preview candidates, choose, build: one brass button per stage.

    Previewing one seed used to be the step after the brief, so a first-time
    author met "Preview this seed" in brass, then the search, and read one
    seed and many seeds as two steps of the same thing. The search is the
    main road now; one known seed is its own short path.
    """
    result = _run("""
      const state={activePreset:'balanced',candidateWorlds:[],
        settingsValues:{},settingsBaseline:{}};
      elements.headerSeedInput.value='17';
      elements.headerPresetSelect.value='archipelago';
      const controller=createControls.create({document,state,elements,storage,
        workflow:createWorkflow});
      const snapshot=()=>({
        stage:controls['create-contract'].dataset.createPrimaryStage,
        preview:elements.btnQuickPreview.classList.contains('btn-primary'),
        search:elements.btnRollBatch.classList.contains('btn-primary'),
        generate:elements.btnGenerateFull.classList.contains('btn-primary'),
        review:controls['create-contract'].dataset.createPrimaryStage==='review-map',
        thesis:controls['brief-thesis'].classList.contains('is-create-next-field'),
        path:controls['create-steps'].dataset.createPath,
        step:controls['create-steps'].dataset.createStep,
        results:controls['tab-explorer'].dataset.createResults,
        building:!controls['create-build-details'].hidden,
      });
      controller.syncAction();
      const brief=snapshot();
      controls['brief-thesis'].value='An inner sea divides rival shores';
      controller.syncPrimaryAction();
      const search=snapshot();
      state.candidateWorlds=[{seed:41,preset:'archipelago'}];
      state.createCandidateBrief=controller.briefSignature();
      controller.syncPrimaryAction();
      const choose=snapshot();
      elements.headerSeedInput.value='41';
      controller.syncPrimaryAction();
      const typed=snapshot();
      elements.headerSeedInput.value='17';
      state.candidateSelected=41;
      controller.syncPrimaryAction();
      const build=snapshot();
      build.field=elements.headerSeedInput.value;
      controls['brief-thesis'].value='A changed brief needs fresh evidence';
      controller.syncPrimaryAction();
      const changedBrief=snapshot();
      state.terrainImportUpload={name:'coast.png',interpretation:{confirmed:false}};
      controller.syncPrimaryAction();
      const review=snapshot();
      state.terrainImportUpload.interpretation.confirmed=true;
      controller.syncPrimaryAction();
      const foundation=snapshot();
      state.terrainImportUpload=null;
      controls['tab-explorer'].dataset.createPath='import';
      controller.syncPrimaryAction();
      const bringMap=snapshot();
      process.stdout.write(JSON.stringify({brief,search,choose,typed,build,
        changedBrief,review,foundation,bringMap}));
    """)
    assert result["brief"] == {
        "stage": "brief", "preview": False, "search": False,
        "generate": False, "review": False, "thesis": True,
        "path": "search", "step": "describe", "results": "false",
        "building": False,
    }
    # With a brief, the search is next -- not a preview of one seed.
    assert result["search"]["stage"] == "search"
    assert result["search"]["search"] is True
    assert result["search"]["preview"] is False
    assert result["search"]["step"] == "candidates"
    assert result["choose"]["stage"] == "choose-candidate"
    assert result["choose"]["step"] == "choose"
    assert result["choose"]["results"] == "true"
    assert not any(result["choose"][key] for key in (
        "preview", "search", "generate", "review"))
    # A seed that happens to be a candidate's is not a choice; a click is.
    assert result["typed"]["stage"] == "choose-candidate"
    assert result["build"]["stage"] == "build-candidate"
    # Build reads the field, so it follows the chosen world.
    assert result["build"]["field"] == "41"
    assert result["build"]["generate"] is True
    assert result["build"]["step"] == "build"
    assert result["build"]["building"] is True
    # A changed brief makes the shortlist stale: back to the search.
    assert result["changedBrief"]["stage"] == "search"
    assert result["changedBrief"]["search"] is True
    assert result["changedBrief"]["building"] is False
    assert result["review"]["stage"] == "review-map"
    assert result["review"]["review"] is True
    assert (result["review"]["path"], result["review"]["step"]) == ("own", "review")
    assert result["foundation"]["stage"] == "build-foundation"
    assert result["foundation"]["generate"] is True
    assert result["foundation"]["building"] is True
    # The Import route before a map arrives: its own first step, no brass.
    assert result["bringMap"]["stage"] == "bring-map"
    assert (result["bringMap"]["path"], result["bringMap"]["step"]) == ("own", "map")
    assert not any(result["bringMap"][key] for key in (
        "preview", "search", "generate"))


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_step_bar_opens_a_step_once_the_work_reaches_it():
    """The model the step bar navigates by, published on #create-steps.

    Describe is always open. Candidates opens with a shortlist, and stays
    open after the brief changes, because going back must not lose the
    results. Choose opens with a chosen world (a candidate from a shortlist
    that still answers the brief, or a seed the author brought); Build once
    that world has a valid seed. On Import/Draw, review and build open with
    a map attached.
    """
    result = _run("""
      const state={activePreset:'balanced',candidateWorlds:[],
        settingsValues:{},settingsBaseline:{}};
      elements.headerSeedInput.value='17';
      const controller=createControls.create({document,state,elements,storage,
        workflow:createWorkflow,previewSeed:()=>{},rollBatch:()=>{}});
      controller.init();
      const reach=()=>{controller.syncPrimaryAction();
        return controls['create-steps'].dataset.createReachable;};
      const rows={};
      rows.empty=reach();
      controls['brief-thesis'].value='An inner sea divides rival shores';
      rows.described=reach();
      state.candidateWorlds=[{seed:41}];
      state.createCandidateBrief=controller.briefSignature();
      rows.results=reach();
      state.candidateSelected=41;
      rows.chosen=reach();
      controls['brief-thesis'].value='A changed brief';
      rows.changed=reach();
      controls['btn-create-seed-shortcut'].dispatch('click');
      rows.seed=reach();
      elements.headerSeedInput.value='';
      rows.noSeed=reach();
      controls['btn-create-seed-exit'].dispatch('click');
      rows.invalidOnSearch=reach();
      controls['tab-explorer'].dataset.createPath='import';
      rows.importing=reach();
      state.terrainImportUpload={name:'coast.png',interpretation:{confirmed:false}};
      rows.mapped=reach();
      process.stdout.write(JSON.stringify(rows));
    """)
    assert result == {
        "empty": "describe",
        "described": "describe",
        "results": "describe candidates",
        "chosen": "describe candidates choose build",
        "changed": "describe candidates",
        "seed": "describe candidates choose build",
        "noSeed": "describe candidates choose",
        # An invalid seed blocks the search, so its field stays reachable.
        "invalidOnSearch": "describe candidates choose",
        "importing": "map",
        "mapped": "map review build",
    }


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_i_have_a_seed_previews_and_builds_one_world_without_a_search():
    """The known-seed shortcut reuses the seed field and the two dock
    buttons: it only moves the brass from Preview to Build and tells the step
    line which path it is on. It needs no brief, because it searches nothing,
    and asking for candidates leaves it."""
    result = _run("""
      const state={activePreset:'balanced',candidateWorlds:[],
        settingsValues:{},settingsBaseline:{}};
      elements.headerSeedInput.value='17';
      elements.headerPresetSelect.value='archipelago';
      const controller=createControls.create({document,state,elements,storage,
        workflow:createWorkflow,previewSeed:()=>{},rollBatch:()=>{}});
      controller.init();
      const snapshot=()=>({
        stage:controls['create-contract'].dataset.createPrimaryStage,
        preview:elements.btnQuickPreview.classList.contains('btn-primary'),
        search:elements.btnRollBatch.classList.contains('btn-primary'),
        generate:elements.btnGenerateFull.classList.contains('btn-primary'),
        path:controls['create-steps'].dataset.createPath,
        step:controls['create-steps'].dataset.createStep,
        card:!controls['create-seed-path'].hidden,
        shortcut:!controls['btn-create-seed-shortcut'].hidden,
        seedNote:controls['create-seed-path-seed'].textContent,
        seedField:elements.headerSeedInput.classList.contains('is-create-next-field'),
        building:!controls['create-build-details'].hidden,
        lead:controls['create-build-lead'].textContent,
      });
      controller.syncAction();
      const before=snapshot();
      controls['btn-create-seed-shortcut'].dispatch('click');
      const entered=snapshot();
      const focused=elements.headerSeedInput.focusCount;
      elements.headerSeedInput.value='not a seed';
      controller.syncPrimaryAction();
      const invalid=snapshot();
      elements.headerSeedInput.value='4242';
      controller.syncPrimaryAction();
      elements.btnQuickPreview.dispatch('click');
      const previewed=snapshot();
      controls['btn-create-seed-exit'].dispatch('click');
      const left=snapshot();
      controls['btn-create-seed-shortcut'].dispatch('click');
      elements.btnRollBatch.dispatch('click');
      const searched=snapshot();
      process.stdout.write(JSON.stringify({before,entered,focused,invalid,
        previewed,left,searched}));
    """)
    assert result["before"]["stage"] == "brief"
    assert result["before"]["card"] is False
    assert result["before"]["shortcut"] is True
    # A valid seed in hand opens Build at once (the step bar's fourth
    # step); previewing first is offered, not required.
    assert result["entered"] == {
        "stage": "seed-preview", "preview": True, "search": False,
        "generate": False, "path": "seed", "step": "preview", "card": True,
        "shortcut": False, "seedNote": "seed 17", "seedField": False,
        "building": True, "lead": "Build seed 17 into your World Library",
    }
    assert result["focused"] >= 1, "the shortcut puts the author in the seed field"
    assert result["invalid"]["stage"] == "seed"
    assert result["invalid"]["seedField"] is True
    assert not any(result["invalid"][key] for key in ("preview", "search", "generate"))
    assert result["previewed"]["stage"] == "seed-build"
    assert result["previewed"]["generate"] is True
    assert result["previewed"]["building"] is True
    assert result["previewed"]["lead"] == "Build seed 4242 into your World Library"
    assert result["left"]["path"] == "search"
    assert result["left"]["card"] is False
    assert result["searched"]["path"] == "search"


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_build_step_names_outputs_cost_and_where_the_world_is_saved():
    result = _run("""
      const state={activePreset:'balanced',candidateWorlds:[{seed:41}],
        candidateSelected:41,settingsValues:{},settingsBaseline:{},
        createPreflight:{storage:{location:'~/CartoVox/worlds',
          free:{available:true,free_text:'120 GiB'}}}};
      controls['brief-thesis'].value='An inner sea';
      elements.headerSeedInput.value='41';
      controls['header-atlas'].checked=true;
      controls['header-atlas-world'].checked=true;
      controls['header-atlas-continents'].checked=false;
      controls['header-atlas-regions'].checked=true;
      controls['header-atlas-label-output'].value='both';
      controls['create-cost-summary'].textContent='20 min-25 min · 337 MiB-883 MiB';
      const controller=createControls.create({document,state,elements,storage,
        workflow:createWorkflow});
      state.createCandidateBrief=controller.briefSignature();
      controller.syncAction();
      process.stdout.write(JSON.stringify({
        hidden:controls['create-build-details'].hidden,
        output:controls['create-build-output'].textContent,
        cost:controls['create-build-cost'].textContent,
        location:controls['create-build-location'].textContent}));
    """)
    assert result["hidden"] is False
    assert result["output"] == (
        "Saved world · World and regional plates, labelled and unlabelled")
    assert result["cost"] == "20 min-25 min · 337 MiB-883 MiB · 120 GiB free"
    assert result["location"] == "~/CartoVox/worlds"


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_reset_preferences_returns_every_create_output_option_to_default():
    result = _run("""
      setTier('quick');controls['header-atlas'].checked=false;
      controls['header-atlas-quality'].value='draft';
      controls['header-atlas-label-output'].value='unlabelled';
      controls['header-atlas-label-profile'].value='reference';
      controls['header-lake-display-profile'].value='major';
      controls['header-atlas-world'].checked=false;
      controls['header-atlas-continents'].checked=false;
      controls['header-atlas-regions'].checked=false;
      const controller=createControls.create({document,state:{activePreset:'balanced',
        settingsValues:{},settingsBaseline:{}},elements,storage,
        workflow:createWorkflow});
      const defaults=controller.resetPreferences();
      process.stdout.write(JSON.stringify({defaults,
        tier:currentTier(),
        atlas:controls['header-atlas'].checked,
        saved:JSON.parse(records.get(createControls.STORAGE_KEY))}));
    """)
    assert result["tier"] == "full"
    assert result["atlas"] is True
    assert result["defaults"] == {
        "quality": "publication",
        "include_world": True,
        "include_continents": True,
        "include_regions": True,
        "label_output": "both",
        "label_profile": "balanced",
        "lake_profile": "balanced",
        "projection": "equal-earth",
        "edition": "none",
    }
    assert result["saved"]["tier"] == "full"
    assert result["saved"]["atlas"] is True


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_init_is_idempotent_and_every_static_action_has_one_owner():
    result = _run("""
      const calls={preview:[],tabs:[],search:[],generate:[],opened:[]};
      const state={activePreset:'balanced',activeWorldId:'world-7',
        candidateSelected:17,settingsValues:{},settingsBaseline:{}};
      elements.headerSeedInput.value='17';
      const controller=createControls.create({document,state,elements,storage,
        workflow:createWorkflow,previewSeed:(...args)=>calls.preview.push(args),
        switchTab:value=>calls.tabs.push(value),
        rollBatch:(...args)=>calls.search.push(args),
        triggerFullGeneration:(...args)=>calls.generate.push(args),
        openExternal:(...args)=>calls.opened.push(args),fetch:async()=>({ok:true,
          async json(){return {};}})});
      controller.init();const listenerCount=controller.listenerCount();controller.init();
      elements.btnQuickPreview.dispatch('click');
      elements.btnGenerateFull.dispatch('click');
      elements.btnRollBatch.dispatch('click');
      elements.btnRollSimilar.dispatch('click');
      elements.btnViewGeneratedWorld.dispatch('click');
      elements.btnExportMarkdown.dispatch('click');
      elements.headerSeedInput.value='';elements.btnGenerateFull.dispatch('click');
      const beforeDispose={listenerCount,calls,focus:elements.headerSeedInput.focusCount,
        activeSeed:state.activeSeed,activePreset:state.activePreset,
        modalHidden:elements.generationModal.classList.contains('hidden')};
      controller.dispose();elements.headerSeedInput.value='22';
      elements.btnQuickPreview.dispatch('click');
      process.stdout.write(JSON.stringify({beforeDispose,after:calls,
        initialized:controller.isInitialized(),listeners:controller.listenerCount()}));
    """)
    before = result["beforeDispose"]
    assert before["listenerCount"] > 0
    assert before["calls"]["preview"] == [[17, "archipelago"]]
    assert before["calls"]["generate"] == [[17, "archipelago"]]
    assert before["calls"]["search"] == [[12], [24, 17]]
    assert before["calls"]["tabs"] == ["studio", "studio"]
    assert before["calls"]["opened"] == [[
        "/api/worlds/world-7/file/WORLDBOOK.md", "_blank"]]
    assert before["focus"] == 1
    assert before["activeSeed"] == 17
    assert before["activePreset"] == "archipelago"
    assert before["modalHidden"] is True
    assert result["after"] == before["calls"]
    assert result["initialized"] is False
    assert result["listeners"] == 0


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_cancel_request_is_exact_and_a_late_result_cannot_cross_disposal():
    result = _run("""
      const pending=[];const requests=[];const disabled=[];
      const fetch=(url,options)=>new Promise(resolve=>{
        requests.push([url,JSON.parse(options.body)]);pending.push(resolve);});
      const state={activeJobId:'world-9',generationAtlasPhase:true,
        settingsValues:{},settingsBaseline:{}};
      const controller=createControls.create({document,state,elements,storage,
        workflow:createWorkflow,fetch,interactionState:{setDisabled:(...args)=>
          disabled.push([args[1],args[2]||null])}});
      controller.init();const first=controller.cancelGeneration();
      const during=elements.generationStepText.textContent;
      pending[0]({ok:true,status:200,async json(){return {status:'cancelling'};}});
      first.then(async firstValue=>{
        const second=controller.cancelGeneration();controller.dispose();
        pending[1]({ok:false,status:500,async json(){return {error:'late'};}});
        const secondValue=await second;
        process.stdout.write(JSON.stringify({firstValue,secondValue,requests,disabled,
          during,after:elements.generationStepText.textContent,
          initialized:controller.isInitialized(),listeners:controller.listenerCount()}));
      });
    """)
    assert result["requests"] == [
        ["/api/generate/cancel", {"world_id": "world-9", "mode": "atlas"}],
        ["/api/generate/cancel", {"world_id": "world-9", "mode": "atlas"}],
    ]
    assert result["firstValue"] is True
    assert result["secondValue"] is False
    assert result["during"].startswith("Finishing the current plate")
    assert result["after"].startswith("Finishing the current plate")
    assert result["disabled"][0][0] is True
    assert result["disabled"][1][0] is False
    assert result["initialized"] is False
    assert result["listeners"] == 0


def test_module_loads_after_policy_before_app_and_keeps_compatibility_shims():
    index = (WEB / "index.html").read_text(encoding="utf-8")
    app = (WEB / "app.js").read_text(encoding="utf-8")
    source = (WEB / "create-generation-controls.js").read_text(encoding="utf-8")
    assert index.index('src="create-workflow.js"') < index.index(
        'src="create-generation-controls.js"') < index.index('src="app.js"')
    assert "window.AtlasCreateGenerationControls.create({" in app
    for name, owner in (
        ("currentGenerationActionModel", "actionModel"),
        ("syncGenerationAction", "syncAction"),
        ("generationSeedValue", "seedValue"),
        ("renderCreateContractInputs", "renderContract"),
        ("focusInvalidGenerationSeed", "focusInvalidSeed"),
        ("saveGenerationPreferences", "savePreferences"),
        ("restoreGenerationPreferences", "restorePreferences"),
        ("collectAtlasOptions", "atlasOptions"),
        ("setupActions", "init"),
    ):
        assert f"function {name}" in app
        assert f"createGenerationControlsDomain.{owner}" in app
    assert "fetch('/api/generate/cancel'" not in app
    assert "request('/api/generate/cancel'" in source
    assert "removeEventListener" in source
    assert "version !== cancelVersion" in source


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_chosen_candidate_holds_the_seed_until_a_seed_is_entered_on_purpose():
    """Opening a saved world writes its seed into the field without an
    event; the chosen candidate takes it back. An input event that leaves the
    candidate (a recipe's seed, a typed seed) ends the choice instead."""
    result = _run("""
      const state={activePreset:'balanced',candidateWorlds:[{seed:41},{seed:52}],
        candidateSelected:41,settingsValues:{},settingsBaseline:{}};
      let dropped=0;
      controls['brief-thesis'].value='An inner sea divides rival shores';
      elements.headerSeedInput.value='41';
      const controller=createControls.create({document,state,elements,storage,
        workflow:createWorkflow,previewSeed:()=>{},rollBatch:()=>{},
        onSelectionDropped:()=>{dropped+=1;}});
      controller.init();
      state.createCandidateBrief=controller.briefSignature();
      elements.headerSeedInput.value='9001';
      controller.syncPrimaryAction();
      const followed=elements.headerSeedInput.value;
      elements.headerSeedInput.value='777';
      elements.headerSeedInput.dispatch('input');
      process.stdout.write(JSON.stringify({followed,dropped,
        selected:state.candidateSelected,field:elements.headerSeedInput.value,
        chosen:controller.chosenSeed(),
        reach:controls['create-steps'].dataset.createReachable}));
    """)
    assert result == {
        "followed": "41",
        "dropped": 1,
        "selected": None,
        "field": "777",
        "chosen": None,
        "reach": "describe candidates",
    }

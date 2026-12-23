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
        const makeRadios=['sketch','quick','full','atlas'].map(value=>{{
          const radio=node(`create-make-${{value}}`);radio.value=value;return radio;}});
        const currentMake=()=>makeRadios.find(radio=>radio.checked)?.value||'';
        const costs=['sketch','quick','full','atlas'].map(value=>{{
          const cost=node(`cost-${{value}}`);cost.dataset.makeCost=value;return cost;}});
        const memories=['sketch','quick','full','atlas'].map(value=>{{
          const memory=node(`memory-${{value}}`);memory.dataset.makeMemory=value;return memory;}});
        const ids=['header-atlas','header-atlas-quality','header-memory-profile',
          'header-atlas-label-output','header-atlas-label-profile',
          'header-lake-display-profile','header-atlas-world','header-atlas-world-format',
          'header-atlas-continents','header-atlas-regions',
          'header-atlas-label-detail','header-atlas-options',
          'create-contract-inputs','brief-thesis','brief-must-have','brief-avoid',
          'create-primary-note',
          'create-seed-hint','create-chosen-seed','create-world-seed',
          'header-tier-choice','create-build-run','create-run-title',
          'create-run-step','create-run-clock','create-run-bar',
          'btn-create-run-details','btn-create-run-open','btn-create-build-generation','btn-dock-open',
          'candidate-preview-generate','create-foundation-map',
          'create-foundation-name','create-foundation-state',
          'btn-create-review-map','btn-create-remove-map','create-contract',
          'tab-explorer','create-steps','create-build-details','create-build-lead',
          'create-build-output','create-build-cost','create-build-location',
          'create-seed-path','create-seed-path-seed',
          'create-seed-path-build','create-step-build','btn-create-seed-exit',
          'brief-budget','candidate-rail-cost'];
        const controls=Object.fromEntries(ids.map(id=>[id,node(id)]));
        controls['btn-create-build-generation'].hidden=true;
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
            if(selector==='input[name="create-make"]') return makeRadios;
            if(selector==='[data-make-cost]') return costs;
            if(selector==='[data-make-memory]') return memories;
            if(selector.includes('candidate-preview-generate')) return [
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
        hint:controls['create-seed-hint'].textContent,
        make:currentMake(),
        tiersHidden:controls['header-tier-choice'].hidden,
        platesHidden:controls['header-atlas-options'].hidden,
        invalid:elements.headerSeedInput.getAttribute('aria-invalid'),
        generate:elements.btnGenerateFull.textContent,
        workflow:elements.btnGenerateFull.dataset.workflow,
        candidate:candidate.textContent,preview:controls['candidate-preview-generate'].textContent}));
    """)
    assert result["restored"] == {
        "world_format": "projected",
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
    # The World preview's own build button reads what Build's Generate does.
    assert result["generate"] == result["preview"] == "Create Quick world"
    assert result["workflow"] == "quick-world"
    assert result["contract"] == (
        "“A warm inner sea” · Archipelago · 2 must-haves · 1 avoid · "
        "1 advanced change")
    assert result["hint"] == ""
    # What to make is read from the tier and the atlas switch; World detail
    # and the plate options belong to the atlas alone.
    assert result["make"] == "quick"
    assert result["tiersHidden"] is True
    assert result["platesHidden"] is True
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
        seedHidden:controls['create-world-seed'].hidden,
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
        seedHidden:controls['create-world-seed'].hidden,
        contract:controls['create-contract-inputs'].textContent}));
    """)
    assert result["waiting"]["hidden"] is False
    assert result["waiting"]["name"] == "coast.png"
    assert result["waiting"]["state"] == "coastline not confirmed"
    assert result["waiting"]["review"] is True
    # The map is named where the seed would be, not in the brief's line.
    assert result["waiting"]["seedHidden"] is True
    assert "coast.png" not in result["waiting"]["contract"]

    assert result["confirmed"]["state"] == "coastline confirmed"
    assert result["confirmed"]["review"] is False

    # The card offers one action now. "Review map" pointed at the review
    # panel, which is on screen exactly when this card is -- the workshop
    # only carries `hidden` when there is no upload, and this card is only
    # shown when there is one.
    assert result["calls"] == {"review": 0, "remove": 1}
    # Removed, the sheet says nothing about a map, because there is none.
    assert result["model"] is None
    assert result["hidden"] is True
    assert result["seedHidden"] is False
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
        building:controls['create-steps'].dataset.createReachable.split(' ').includes('build'),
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
        "building": True,
    }
    # With a brief, the search is next -- not a preview of one seed.
    assert result["search"]["stage"] == "search"
    assert result["search"]["search"] is True
    assert result["search"]["preview"] is False
    assert result["search"]["step"] == "candidates"
    assert result["choose"]["stage"] == "choose-candidate"
    assert result["choose"]["step"] == "candidates"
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
    assert result["changedBrief"]["building"] is True
    assert result["review"]["stage"] == "review-map"
    assert result["review"]["review"] is True
    assert (result["review"]["path"], result["review"]["step"]) == ("own", "review")
    # Build waits for the coastline to be confirmed.
    assert result["review"]["building"] is False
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
    that world has a valid seed. On Import/Draw, the review opens with a map
    attached and Build once its coastline is confirmed.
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
      controls['create-step-build'].dispatch('click');
      rows.seed=reach();
      elements.headerSeedInput.value='';
      rows.noSeed=reach();
      controls['btn-create-seed-exit'].dispatch('click');
      rows.invalidOnSearch=reach();
      controls['tab-explorer'].dataset.createPath='import';
      rows.importing=reach();
      state.terrainImportUpload={name:'coast.png',interpretation:{confirmed:false}};
      rows.mapped=reach();
      state.terrainImportUpload.interpretation.confirmed=true;
      rows.confirmed=reach();
      process.stdout.write(JSON.stringify(rows));
    """)
    assert result == {
        "empty": "describe candidates build",
        "described": "describe candidates build",
        "results": "describe candidates build",
        "chosen": "describe candidates build",
        "changed": "describe candidates build",
        "seed": "describe candidates build",
        "noSeed": "describe candidates build",
        # An invalid seed blocks the search, so its field stays reachable.
        "invalidOnSearch": "describe candidates build",
        "importing": "map",
        # A map opens its pages; its Candidates and Build wait for its
        # coastline (Candidates joined the Import/Draw path in 7e7496ab).
        "mapped": "map review placement guides details",
        "confirmed": "map review placement guides details choices build",
    }


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_selected_candidate_with_an_empty_description_can_choose_and_build():
    result = _run("""
      const state={activePreset:'balanced',candidateWorlds:[{seed:41}],
        candidateSelected:41,settingsValues:{},settingsBaseline:{}};
      elements.headerSeedInput.value='17';
      const controller=createControls.create({document,state,elements,storage,
        workflow:createWorkflow,previewSeed:()=>{},rollBatch:()=>{}});
      state.createCandidateBrief=controller.briefSignature();
      controller.init();
      controller.syncPrimaryAction();
      controls['create-step-build'].dispatch('click');
      const chosen={seed:controller.chosenSeed(), field:elements.headerSeedInput.value,
        reachable:controls['create-steps'].dataset.createReachable,
        stage:controller.primaryActionModel().stage};
      controls['brief-thesis'].value='A different brief';
      controller.syncPrimaryAction();
      process.stdout.write(JSON.stringify({chosen,stale:controller.chosenSeed(),
        reachable:controls['create-steps'].dataset.createReachable}));
    """)
    assert result == {
        'chosen': {'seed': 41, 'field': '41',
                   'reachable': 'describe candidates build',
                   'stage': 'build-candidate'},
        'stale': None, 'reachable': 'describe candidates build',
    }


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_build_opens_the_seed_field_and_builds_without_a_search():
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
        seedNote:controls['create-seed-path-seed'].textContent,
        seedField:elements.headerSeedInput.classList.contains('is-create-next-field'),
        building:controls['create-steps'].dataset.createReachable.split(' ').includes('build'),
        lead:controls['create-build-lead'].textContent,
        seed:elements.headerSeedInput.value,
      });
      controller.syncAction();
      const before=snapshot();
      controls['create-step-build'].dispatch('click');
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
      controls['create-step-build'].dispatch('cartovox:restore-seed');
      const restored=snapshot();
      elements.btnRollBatch.dispatch('click');
      const searched=snapshot();
      process.stdout.write(JSON.stringify({before,entered,focused,invalid,
        previewed,left,restored,searched}));
    """)
    assert result["before"]["stage"] == "brief"
    assert result["before"]["card"] is False
    # A valid seed in hand opens Build at once (the step bar's fourth
    # step); previewing first is offered, not required, and Generate is
    # brass on the step that holds it.
    assert result["entered"] == {
        "stage": "seed-preview", "preview": False, "search": False,
        "generate": True, "path": "seed", "step": "build", "card": True,
        "seedNote": "seed 17", "seedField": False,
        "building": True, "lead": "Your world", "seed": "17",
    }
    assert result["focused"] >= 1, "the shortcut puts the author in the seed field"
    assert result["invalid"]["stage"] == "seed"
    assert result["invalid"]["seedField"] is True
    assert not any(result["invalid"][key] for key in ("preview", "search", "generate"))
    assert result["previewed"]["stage"] == "seed-build"
    assert result["previewed"]["generate"] is True
    assert result["previewed"]["building"] is True
    assert result["previewed"]["lead"] == "Your world"
    assert result["previewed"]["seed"] == "4242"
    assert result["left"]["path"] == "search"
    assert result["left"]["card"] is False
    assert result['restored']['path'] == 'seed'
    assert result["searched"]["path"] == "search"


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_build_step_names_outputs_cost_and_where_the_world_is_saved():
    result = _run("""
      const state={activePreset:'balanced',candidateWorlds:[{seed:41}],
        candidateSelected:41,settingsValues:{},settingsBaseline:{},
        createPreflight:{storage:{location:'~/CartoVox/worlds',
          range_text:'337 MiB–883 MiB',
          free:{available:true,free_text:'120 GiB'}}},
        createMakeChoices:{
          sketch:{time:'15 sec–45 sec',memory:'about 980 MiB',fits:true},
          quick:{time:'60 sec–2 min',memory:'about 1.8 GiB',fits:true},
          full:{time:'3 min–8 min',memory:'about 4.1 GiB',fits:false},
          atlas:{time:'20 min–25 min',memory:'about 4.1 GiB',fits:false}}};
      controls['brief-thesis'].value='An inner sea';
      elements.headerSeedInput.value='41';
      controls['header-atlas'].checked=true;
      controls['header-atlas-world'].checked=true;
      controls['header-atlas-continents'].checked=false;
      controls['header-atlas-regions'].checked=true;
      controls['header-atlas-label-output'].value='both';
      const controller=createControls.create({document,state,elements,storage,
        workflow:createWorkflow,chosenName:seed=>seed===41?'World A':''});
      state.createCandidateBrief=controller.briefSignature();
      controller.syncAction();
      process.stdout.write(JSON.stringify({
        lead:controls['create-build-lead'].textContent,
        seed:elements.headerSeedInput.value,
        make:currentMake(),
        tiersHidden:controls['header-tier-choice'].hidden,
        output:controls['create-build-output'].textContent,
        cost:controls['create-build-cost'].textContent,
        location:controls['create-build-location'].textContent,
        costs:costs.map(cost=>cost.textContent),
        memories:memories.map(memory=>[memory.textContent,
          memory.classList.contains('is-warning')])}));
    """)
    # The chosen candidate by the name Choose gave it, and its seed, locked.
    assert result["lead"] == "World A"
    assert result["seed"] == "41"
    assert result["make"] == "atlas"
    assert result["tiersHidden"] is False
    assert result["output"] == (
        "Saved world · World and regional plates, labelled and unlabelled")
    assert result["cost"] == "337 MiB–883 MiB · 120 GiB free"
    assert result["location"] == "~/CartoVox/worlds"
    # One unit said once; memory that will not fit is marked.
    assert result["costs"] == ["15–45 sec", "60 sec–2 min", "3–8 min", "20–25 min"]
    assert result["memories"] == [
        ["980 MiB memory", False], ["1.8 GiB memory", False],
        ["4.1 GiB memory", True], ["4.1 GiB memory", True]]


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
        "world_format": "projected",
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
      // A finished player atlas is downloaded from the campaign.
      elements.generationModal.dataset={...elements.generationModal.dataset,jobDestination:'campaign'};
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
    assert before["calls"]["tabs"] == ["studio", "studio", "campaign"]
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


def test_app_commands_use_injected_controllers():
    from app_composition_probe import assert_app_commands
    assert_app_commands('create-generation', 'createGenerationControlsDomain', [
        ('currentGenerationActionModel', 'actionModel', []),
        ('syncGenerationAction', 'syncAction', []),
        ('generationSeedValue', 'seedValue', []),
        ('focusInvalidGenerationSeed', 'focusInvalidSeed', []),
        ('saveGenerationPreferences', 'savePreferences', []),
        ('restoreGenerationPreferences', 'restorePreferences', []),
        ('collectAtlasOptions', 'atlasOptions', []),
        ('setupActions', 'init', []),
    ])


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
        "reach": "describe candidates build",
    }


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_shortlist_goes_stale_when_the_planet_a_setting_or_the_drawing_changes():
    """The search was drawn from the brief, the Advanced changes, the planet
    and the tectonic drawing; the build of its candidate is given all four,
    so changing any of them stales the shortlist, as editing the brief
    always did. The planet's settings are composed from the planet on the
    server, so the planet itself is what is compared."""
    result = _run("""
      const state={activePreset:'balanced',candidateWorlds:[{seed:41}],
        candidateSelected:41,settingsValues:{},settingsBaseline:{},
        activeBrief:{thesis:'An inner sea'}};
      let profile='thin_cold';let settings={};let intent=null;
      controls['brief-thesis'].value='An inner sea';
      elements.headerSeedInput.value='41';
      const controller=createControls.create({document,state,elements,storage,
        workflow:createWorkflow,previewSeed:()=>{},rollBatch:()=>{},
        generationInputs:(options={})=>createWorkflow.generationInputs({
          brief:'brief' in options?options.brief:state.activeBrief,
          settingsOverrides:settings,planetProfile:profile,
          tectonicIntent:intent})});
      controller.init();
      state.createCandidateBrief=controller.briefSignature();
      const rows={fresh:controller.chosenSeed()};
      for (const [name,change,undo] of [
          ['profile',()=>{profile='glaciated';},()=>{profile='thin_cold';}],
          ['setting',()=>{settings={n_plates:9};},()=>{settings={};}],
          ['drawing',()=>{intent={plates:[{id:'p',lat:0,lon:0}]};},()=>{intent=null;}],
          ['brief',()=>{state.activeBrief={thesis:'A dry world'};},
            ()=>{state.activeBrief={thesis:'An inner sea'};}]]) {
        change();rows[name]=controller.chosenSeed();undo();
      }
      rows.back=controller.chosenSeed();
      process.stdout.write(JSON.stringify(rows));
    """)
    assert result == {"fresh": 41, "profile": None, "setting": None,
                      "drawing": None, "brief": None, "back": 41}


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_what_to_make_is_one_choice_written_through_the_tier_and_the_atlas():
    """The four choices on the Build sheet are a view of the two saved
    controls: choosing one writes the tier radios and the atlas switch (with
    the events their own listeners save on), and anything that sets those
    -- a recipe, the route's purpose, a reset -- is read back as a choice."""
    result = _run("""
      const state={activePreset:'balanced',settingsValues:{},settingsBaseline:{}};
      const changes=[];
      for (const radio of tierRadios) radio.dispatchEvent=event=>changes.push(`tier:${radio.value}`);
      controls['header-atlas'].dispatchEvent=event=>changes.push(`atlas:${controls['header-atlas'].checked}`);
      const controller=createControls.create({document,state,elements,storage,
        workflow:createWorkflow,Event:class{constructor(type){this.type=type;}}});
      controller.init();
      controller.resetPreferences();
      const rows={reset:currentMake()};
      makeRadios[1].checked=true;makeRadios[1].dispatch('change');
      rows.quick=[currentMake(),currentTier(),controls['header-atlas'].checked,
        elements.btnGenerateFull.textContent,controls['header-tier-choice'].hidden];
      makeRadios[3].checked=true;makeRadios[3].dispatch('change');
      rows.atlas=[currentMake(),currentTier(),controls['header-atlas'].checked,
        elements.btnGenerateFull.textContent,controls['header-tier-choice'].hidden];
      // World detail for the plates stays the author's while the atlas does.
      setTier('quick');controller.syncAction();
      rows.atlasQuick=[currentMake(),currentTier()];
      controller.chooseMake('atlas');
      rows.again=[currentMake(),currentTier()];
      controller.applyOptions({tier:'sketch',atlas:false});
      rows.recipe=currentMake();
      rows.changes=changes;
      rows.saved=JSON.parse(records.get(createControls.STORAGE_KEY));
      process.stdout.write(JSON.stringify(rows));
    """)
    assert result["reset"] == "atlas"
    assert result["quick"] == ["quick", "quick", False, "Create Quick world", True]
    assert result["atlas"] == ["atlas", "full", True, "Generate publication atlas", False]
    assert result["atlasQuick"] == ["atlas", "quick"]
    assert result["again"] == ["atlas", "quick"]
    assert result["recipe"] == "sketch"
    assert result["changes"] == ["tier:quick", "atlas:false", "tier:full", "atlas:true"]
    assert result["saved"]["tier"] == "sketch"
    assert result["saved"]["atlas"] is False


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_build_sheet_follows_the_job_the_dock_follows():
    result = _run("""
      const state={activePreset:'balanced',settingsValues:{},settingsBaseline:{}};
      const controller=createControls.create({document,state,elements,storage,
        workflow:createWorkflow});
      controller.init();
      let opened=0;controls['btn-dock-open'].click=()=>{opened+=1;};
      elements.generationModal.classList.add('hidden');
      controller.renderRun({state:'loading',title:'Building a world',
        step:'Solving climate',clock:'41% · 1m 2s',percent:41,canOpen:false,
        openLabel:'Open generated world'});
      const running={hidden:controls['create-build-run'].hidden,
        title:controls['create-run-title'].textContent,
        step:controls['create-run-step'].textContent,
        clock:controls['create-run-clock'].textContent,
        state:controls['create-build-run'].dataset.runState,
        open:controls['btn-create-run-open'].hidden};
      controls['btn-create-run-details'].dispatch('click');
      const details=!elements.generationModal.classList.contains('hidden');
      controller.renderRun({state:'completed',title:'World ready',step:'',
        clock:'2m 4s',percent:100,canOpen:true,openLabel:'Open generated world'});
      const done={open:controls['btn-create-run-open'].hidden,
        label:controls['btn-create-run-open'].textContent};
      controls['btn-create-run-open'].dispatch('click');
      controller.renderRun(null);
      process.stdout.write(JSON.stringify({running,details,done,opened,
        hidden:controls['create-build-run'].hidden}));
    """)
    assert result["running"] == {
        "hidden": False, "title": "Building a world", "step": "Solving climate",
        "clock": "41% · 1m 2s", "state": "loading", "open": True}
    assert result["details"] is True
    assert result["done"] == {"open": False, "label": "Open generated world"}
    assert result["opened"] == 1
    assert result["hidden"] is True


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
@pytest.mark.parametrize("drawn", [False, True], ids=["import", "draw"])
@pytest.mark.parametrize("inline_host", [True, False], ids=["inline-panel", "without-inline-panel"])
def test_build_footer_reopens_tracked_progress_without_starting_another_job(drawn, inline_host):
    result = _run("""
      const state={activePreset:'balanced',settingsValues:{},settingsBaseline:{},
        terrainImportUpload:{name:'authored-map.png',drawn:DRAWN,
          interpretation:{confirmed:true}}};
      const calls={fetch:0,generate:0,preview:0,search:0};
      const progress=controls['btn-create-build-generation'];
      const initial=progress.hidden;
      // The footer is independent of the optional inline run panel, which
      // may be hidden by the active route or absent in a reduced surface.
      if(!INLINE_HOST) delete controls['create-build-run'];
      elements.generationModal.dataset.jobId='existing-map-job';
      elements.generationModal.textContent='The existing progress report';
      elements.generationModal.classList.add('hidden');
      const controller=createControls.create({document,state,elements,storage,
        workflow:createWorkflow,fetch:()=>{calls.fetch+=1;},
        triggerFullGeneration:()=>{calls.generate+=1;},
        previewSeed:()=>{calls.preview+=1;},rollBatch:()=>{calls.search+=1;}});
      controller.init();controller.init();
      const initialListeners=progress.listenerCount();
      const views=[];
      for(const jobState of ['loading','completed','failed','deferred']){
        elements.generationModal.classList.add('hidden');
        const view={state:jobState,title:'Existing job',step:'Retained progress',
          clock:'42% · 1m',percent:42,canOpen:jobState==='completed'};
        controller.renderRun(view);
        const shown=!progress.hidden;
        progress.dispatch('click');
        views.push({state:jobState,shown,
          reopened:!elements.generationModal.classList.contains('hidden'),
          jobId:elements.generationModal.dataset.jobId,
          content:elements.generationModal.textContent});
      }
      controller.renderRun(null);
      const noJobHidden=progress.hidden;
      controller.dispose();controller.dispose();
      elements.generationModal.classList.add('hidden');
      progress.dispatch('click');
      const disposed={listeners:progress.listenerCount(),
        modalHidden:elements.generationModal.classList.contains('hidden')};
      controller.init();controller.init();
      controller.renderRun({state:'loading',title:'Existing job',percent:42});
      const reinitializedListeners=progress.listenerCount();
      progress.dispatch('click');
      const reopenedAfterReinit=!elements.generationModal.classList.contains('hidden');
      controller.dispose();
      process.stdout.write(JSON.stringify({initial,initialListeners,views,
        noJobHidden,disposed,reinitializedListeners,reopenedAfterReinit,calls,
        finalListeners:progress.listenerCount()}));
    """.replace("DRAWN", json.dumps(drawn)).replace("INLINE_HOST", json.dumps(inline_host)))
    assert result["initial"] is True
    assert result["initialListeners"] == result["reinitializedListeners"] == 1
    assert result["views"] == [
        {"state": state, "shown": True, "reopened": True,
         "jobId": "existing-map-job", "content": "The existing progress report"}
        for state in ["loading", "completed", "failed", "deferred"]
    ]
    assert result["noJobHidden"] is True
    assert result["disposed"] == {"listeners": 0, "modalHidden": True}
    assert result["reopenedAfterReinit"] is True
    assert result["finalListeners"] == 0
    assert result["calls"] == {"fetch": 0, "generate": 0, "preview": 0, "search": 0}


@pytest.mark.skipif(not NODE, reason='node required')
def test_low_memory_selection_is_saved_and_other_output_choices_clear_it():
    result = _run('''
      const controller=createControls.create({document,state:{},elements,storage,workflow:createWorkflow});
      controller.init();controls['header-memory-profile'].value='low_memory';
      controls['header-memory-profile'].dispatch('change');
      const chosen={tier:currentTier(),atlas:controls['header-atlas'].checked,
        saved:JSON.parse(records.get(createControls.STORAGE_KEY)).memoryProfile};
      setTier('full');tierRadios.find(r=>r.value==='full').dispatch('change');
      const cleared=controls['header-memory-profile'].value;
      records.set(createControls.STORAGE_KEY,JSON.stringify({memoryProfile:'low_memory',tier:'full',atlas:true}));
      controller.dispose();const restored=createControls.create({document,state:{},elements,storage,workflow:createWorkflow});
      restored.restorePreferences();
      const recovered={tier:currentTier(),atlas:controls['header-atlas'].checked,
        profile:controls['header-memory-profile'].value};
      restored.applyOptions({tier:'full',atlas:true});
      process.stdout.write(JSON.stringify({chosen,cleared,recovered,recipe:controls['header-memory-profile'].value}));
    ''')
    assert result['chosen'] == {'tier': 'quick', 'atlas': False, 'saved': 'low_memory'}
    assert result['cleared'] == 'standard'
    assert result['recovered'] == {'tier': 'quick', 'atlas': False, 'profile': 'low_memory'}
    assert result['recipe'] == 'standard'


def test_city_maps_choice_is_independent_of_atlas_and_restores_with_recipes():
    result = _run('''
      controls['header-city-maps']=node('header-city-maps');
      controls['header-city-maps'].checked=true;
      const controller=createControls.create({document,state:{},elements,storage,workflow:createWorkflow});
      controller.init();
      controls['header-city-maps'].checked=false;
      controls['header-city-maps'].dispatch('change');
      const chosen=controller.atlasOptions().city_maps;
      const saved=JSON.parse(records.get(createControls.STORAGE_KEY)).cityMaps;
      controls['header-city-maps'].checked=true;
      controller.dispose();
      const restored=createControls.create({document,state:{},elements,storage,workflow:createWorkflow});
      restored.restorePreferences();
      const recovered=controls['header-city-maps'].checked;
      restored.applyOptions({atlas:false,atlas_options:{city_maps:false}});
      const recipe=controls['header-city-maps'].checked;
      restored.applyOptions({atlas:false});
      process.stdout.write(JSON.stringify({chosen,saved,recovered,recipe,legacy:controls['header-city-maps'].checked}));
    ''')
    assert result == {'chosen': False, 'saved': False, 'recovered': False, 'recipe': False, 'legacy': True}


def test_standard_profile_keeps_detail_and_an_older_fast_reads_as_standard():
    result = _run('''
      setTier('full');controls['header-atlas'].checked=false;
      const controller=createControls.create({document,state:{},elements,storage,workflow:createWorkflow});
      controller.init();controls['header-memory-profile'].value='standard';
      controls['header-memory-profile'].dispatch('change');
      const chosen={tier:currentTier(),atlas:controls['header-atlas'].checked,
        saved:JSON.parse(records.get(createControls.STORAGE_KEY)).memoryProfile};
      controller.dispose();
      // An older build saved Fast; every run now does what it did, so it is the default.
      records.set(createControls.STORAGE_KEY,JSON.stringify({
        ...JSON.parse(records.get(createControls.STORAGE_KEY)),memoryProfile:'fast'}));
      const restored=createControls.create({document,state:{},elements,storage,workflow:createWorkflow});
      restored.restorePreferences();const recovered=controls['header-memory-profile'].value;
      controls['header-memory-profile'].value='low_memory';
      restored.applyOptions({tier:'quick',atlas:true,memory_profile:'fast'});
      process.stdout.write(JSON.stringify({chosen,recovered,recipe:controls['header-memory-profile'].value,tier:currentTier()}));
    ''')
    assert result == {'chosen': {'tier': 'full', 'atlas': False, 'saved': 'standard'},
                      'recovered': 'standard', 'recipe': 'standard', 'tier': 'quick'}


def test_world_atlas_formats_persist_and_restore_with_a_recipe():
    result = _run('''
      const controller=createControls.create({document,state:{},elements,storage,workflow:createWorkflow});
      controller.init();
      controls['header-atlas-world-format'].value='both';
      controls['header-atlas-world-format'].dispatch('change');
      const saved=JSON.parse(records.get(createControls.STORAGE_KEY)).atlasWorldFormat;
      controller.dispose();
      controls['header-atlas-world-format'].value='projected';
      const restored=createControls.create({document,state:{},elements,storage,workflow:createWorkflow});
      const recovered=restored.restorePreferences().world_format;
      restored.applyOptions({atlas:true,atlas_options:{world_format:'rectangular'}});
      const recipe=restored.atlasOptions().world_format;
      restored.resetPreferences();
      process.stdout.write(JSON.stringify({saved,recovered,recipe,reset:restored.atlasOptions().world_format}));
    ''')
    assert result == {'saved': 'both', 'recovered': 'both', 'recipe': 'rectangular', 'reset': 'projected'}

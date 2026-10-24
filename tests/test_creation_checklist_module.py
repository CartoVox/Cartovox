"""Executable contracts for the extracted creation-checklist controller."""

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
    module = (WEB / "creation-checklist.js").as_posix()
    source = textwrap.dedent(f"""
      const checklistModule=require({json.dumps(module)});
      function classList(initial=[]){{return {{values:new Set(initial),
        add(name){{this.values.add(name);}},remove(name){{this.values.delete(name);}},
        toggle(name,on){{if(on)this.values.add(name);else this.values.delete(name);}},
        contains(name){{return this.values.has(name);}}}};}}
      const created=[];
      function node(id){{return {{id,textContent:'',innerHTML:'',hidden:false,
        checked:false,open:false,value:'',dataset:{{}},attributes:{{}},children:[],
        isConnected:true,classList:classList(),listeners:{{}},queries:{{}},
        addEventListener(name,handler){{this.listeners[name]=handler;}},
        removeEventListener(name,handler){{if(this.listeners[name]===handler)delete this.listeners[name];}},
        setAttribute(name,value){{this.attributes[name]=String(value);}},
        dispatchEvent(event){{this.lastEvent=event.type;}},
        querySelector(selector){{return this.queries[selector]||null;}},
        querySelectorAll(){{return []; }},
        appendChild(child){{child.isConnected=true;this.children.push(child);}},
        remove(){{this.isConnected=false;}}}};}}
      const ids=['creation-checklist','checklist-steps','btn-checklist-mode',
        'btn-expert-mode','checklist-progress','checklist-progress-chip',
        'create-generation-preflight','create-cost-details','create-run-notices',
        'preflight-notices','header-preset-select','header-atlas',
        'header-atlas-quality','header-atlas-label-output','header-atlas-world',
        'header-atlas-continents','header-atlas-regions','btn-open-checklist',
        'create-start','create-build-review'];
      const nodes=Object.fromEntries(ids.map(id=>[id,node(id)]));
      nodes['creation-checklist'].hidden=true;
      nodes['create-start'].classList.add('hidden');
      nodes['header-preset-select'].value='balanced';
      const tierRadios=['sketch','quick','full'].map(value=>{{
        const radio=node(`header-tier-${{value}}`);radio.value=value;return radio;}});
      tierRadios.find(radio=>radio.value==='quick').checked=true;
      const shortcuts=[node('shortcut-shape'),node('shortcut-seed')];
      shortcuts[0].dataset.checklistShortcut='shape';
      shortcuts[1].dataset.checklistShortcut='seed';
      const document={{getElementById:id=>nodes[id]||null,
        querySelector:selector=>selector==='input[name="header-tier"]:checked'
          ?(tierRadios.find(radio=>radio.checked)||null):null,
        querySelectorAll:selector=>
          selector==='[data-checklist-shortcut]'?shortcuts:
          selector==='input[name="header-tier"]'?tierRadios:[],
        createElement:tag=>{{const made=node(`${{tag}}-${{created.length}}`);
          const close=node('close');const draft=node('draft');
          made.queries['.preflight-notice-close']=close;
          made.queries['[data-preflight-draft]']=draft;
          created.push(made,close,draft);return made;}}}};
      const values=new Map();const storage={{getItem:key=>values.get(key)||null,
        setItem:(key,value)=>values.set(key,value)}};
      const state={{settingsPreset:'balanced',settingsValues:{{mode:'calm',count:4}},
        settingsBaseline:{{mode:'calm',count:3}},settingsHelp:{{
          count:{{definition:'How many',cost:{{id:'deep'}}}}}}}};
      const calls=[];let timerId=0;const timers=new Map();
      class Event {{constructor(type,options){{this.type=type;this.options=options;}}}}
      const escapeHtml=value=>String(value??'').replaceAll('&','&amp;')
        .replaceAll('<','&lt;').replaceAll('>','&gt;').replaceAll('"','&quot;');
      const base={{document,state,storage,route:{{path:'generate',purpose:'writing'}},
        skipped:'__skipped__',Event,escapeHtml,cssId:value=>String(value).replaceAll('_','-'),
        renderSettingChoiceOptions:(choices,value)=>choices.map(choice=>
          `<option value="${{choice.value}}"${{choice.value===value?' selected':''}}>${{choice.label}}</option>`).join(''),
        fetch:async()=>({{ok:false,status:503,json:async()=>({{error:'offline'}})}}),
        setTimeout:(callback,delay)=>{{const id=++timerId;timers.set(id,{{callback,delay}});return id;}},
        clearTimeout:id=>timers.delete(id),collectSettingsOverrides:()=>({{count:4}}),
        collectAtlasOptions:()=>({{quality:'publication'}}),
        saveGenerationPreferences:()=>calls.push('save-preferences'),
        onSettingChange:()=>calls.push('setting-change'),
        renderSettings:()=>calls.push('settings'),switchTab:tab=>calls.push(['tab',tab]),
        revealControl:id=>calls.push(['reveal',id]),
        openCreateRouteChooser:()=>calls.push('route'),skipCreateRoute:()=>calls.push('skip')}};
      const plan={{ready:false,answered:['begin'],blocking:['goal'],steps:[
        {{id:'begin',state:'done',number:1,name:'Begin',required:true,
          summary:'Route chosen',question:'How?',why:'Sets the path',tab:'explorer',
          element:'create-start'}},
        {{id:'review',state:'blocking',number:2,name:'Review',required:true,
          summary:'Check output',question:'Ready?',why:'Makes cost visible'}}],
        preflight:{{shape:{{atlas:false,grid:{{text:'720 × 360'}},bundle_text:'Maps'}},
          time:{{range_text:'1–2 min',text:'Measured locally.'}},storage:{{
            range_text:'90–110 MiB',source:'Recent builds',free:{{available:true,
            free_text:'10 GiB'}}}},warnings:[]}},estimate:{{known:true,text:'1–2 min',
          shape:['720 × 360']}},outputs:[{{name:'World',detail:'Saved'}}],exclusions:[],
        choices:{{quick:{{tier:'quick',atlas:false,time:'1–2 min',memory:'about 1.8 GiB',
          fits:true,output:'90–110 MiB'}}}}}};
      (async()=>{{
        {script}
      }})().catch(error=>{{console.error(error);process.exitCode=1;}});
    """)
    result = subprocess.run([NODE, "-e", source], capture_output=True,
                            text=True, timeout=60)
    if result.returncode != 0:
        raise AssertionError(result.stderr.strip() or "node failed")
    return json.loads(result.stdout)


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_persisted_progress_is_sanitized_and_request_payload_is_exact():
    result = _run("""
      values.set('cartovox.creationChecklist',JSON.stringify({open:'review',
        visited:['begin',4,null],expert:true,compact:false}));
      const controller=checklistModule.create(base);controller.readChecklistState();
      const normal=controller.checklistPayload();
      controller.checklist.visited=['begin'];base.route.path='__skipped__';
      base.route.purpose='__skipped__';const skipped=controller.checklistPayload();
      controller.saveChecklistState();
      process.stdout.write(JSON.stringify({normal,skipped,state:controller.checklist,
        stored:JSON.parse(values.get('cartovox.creationChecklist'))}));
    """)
    assert result["normal"] == {
        "path": "generate", "purpose": "writing", "preset": "balanced",
        "values": {"count": 4}, "tier": "quick", "atlas": False,
        "memory_profile": "standard",
        "atlas_options": {"quality": "publication"},
        "visited": ["begin"],
    }
    assert result["skipped"]["path"] == ""
    assert result["skipped"]["purpose"] == ""
    assert result["stored"] == {
        "open": "review", "visited": ["begin"],
        "expert": True, "compact": False,
    }


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_cost_payload_uses_the_chosen_recipe_and_rejects_old_inflight_estimate():
    result = _run("""
      let coast=1.4, finish;
      const controller=checklistModule.create({...base,
        generationInputs:()=>({brief:{topology:{archetype:'archipelago'}},
          overrides:{coast_raggedness:coast},planet_profile:'earthlike'}),
        timingSource:()=>({terrain_import:true,nation_brief:false}),
        fetch:()=>new Promise(resolve=>{finish=resolve;})});
      controller.setupCreationChecklist();
      const before=controller.checklistPayload();coast=1.8;
      controller.refreshForInputs();
      finish({ok:true,json:async()=>plan});
      await Promise.resolve();await Promise.resolve();await Promise.resolve();
      const rejected=controller.checklist.plan===null;
      const queued=[...timers.values()].some(timer=>timer.delay===0||timer.delay===250);
      process.stdout.write(JSON.stringify({before,rejected,queued,
        cleared:state.createPreflight===null,after:controller.checklistPayload()}));
    """)
    assert result['before']['generation_inputs']['overrides']['coast_raggedness'] == 1.4
    assert result['before']['terrain_import'] is True
    assert result['after']['generation_inputs']['overrides']['coast_raggedness'] == 1.8
    assert result['rejected'] and result['queued'] and result['cleared']


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_successful_load_renders_progress_preflight_and_all_steps():
    result = _run("""
      let request=null;const controller=checklistModule.create({...base,
        fetch:async(url,options)=>{request={url,options};return {ok:true,
          status:200,json:async()=>plan};}});
      await controller.loadCreationChecklist();
      process.stdout.write(JSON.stringify({request:{url:request.url,
        method:request.options.method,body:JSON.parse(request.options.body)},
        chip:nodes['checklist-progress-chip'].textContent,
        progress:nodes['checklist-progress'].textContent,
        list:nodes['checklist-steps'].innerHTML,
        stored:state.createPreflight===plan.preflight,
        choices:state.createMakeChoices,
        preflight:nodes['create-generation-preflight'].innerHTML}));
    """)
    assert result["request"]["url"] == "/api/creation-checklist"
    assert result["request"]["method"] == "POST"
    assert result["request"]["body"]["visited"] == []
    assert result["chip"] == "Setup · 1/2 · Brief next"
    assert result["progress"] == "1 of 2 · Brief next"
    assert 'data-step="begin"' in result["list"]
    assert 'data-step="review"' in result["list"]
    # The Build sheet reads the run's facts and each choice's cost from
    # here rather than asking the server again.
    assert result["stored"] is True
    assert result["choices"]["quick"]["time"] == "1–2 min"
    assert "Free disk" in result["preflight"]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_build_review_and_costs_refresh_without_a_setup_window():
    result = _run("""
      delete nodes['creation-checklist'];delete nodes['checklist-steps'];
      delete nodes['btn-open-checklist'];
      const controller=checklistModule.create({...base,fetch:async()=>({
        ok:true,json:async()=>({...plan,outputs:[{name:'Maps <script>',detail:'Saved & portable'}],
          exclusions:[{text:'Clashing <choices>'}]})})});
      const initialized=controller.setupCreationChecklist();
      await new Promise(resolve=>setImmediate(resolve));
      process.stdout.write(JSON.stringify({initialized,
        stored:state.createPreflight===plan.preflight,
        costs:state.createMakeChoices,review:nodes['create-build-review'].innerHTML}));
      controller.dispose();
    """)
    assert result["initialized"] is True
    assert result["stored"] is True
    assert result["costs"]["quick"]["time"] == "1–2 min"
    # Which settings changed is the Build step's account of the brief now.
    assert "Changed settings" not in result["review"]
    assert "Maps &lt;script&gt;" in result["review"]
    assert "Saved &amp; portable" in result["review"]
    assert "Clashing &lt;choices&gt;" in result["review"]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_failed_build_review_keeps_previous_costs_and_offers_retry():
    result = _run("""
      delete nodes['creation-checklist'];delete nodes['checklist-steps'];
      state.createPreflight=plan.preflight;
      const controller=checklistModule.create(base);
      await controller.loadCreationChecklist();
      process.stdout.write(JSON.stringify({stored:state.createPreflight===plan.preflight,
        review:nodes['create-build-review'].innerHTML}));
    """)
    assert result["stored"] is True
    assert "Run details could not be refreshed" in result["review"]
    assert 'id="btn-retry-build-review"' in result["review"]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_ready_progress_is_short_and_does_not_keep_a_needed_count():
    result = _run("""
      const controller=checklistModule.create(base);
      controller.checklist.plan={...plan,ready:true,blocking:[],
        answered:['begin','review']};
      controller.renderCreationChecklist();
      process.stdout.write(JSON.stringify({
        chip:nodes['checklist-progress-chip'].textContent,
        progress:nodes['checklist-progress'].textContent}));
    """)
    assert result == {
        "chip": "Setup · 2/2 complete",
        "progress": "2 of 2 · Ready to build",
    }


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_failed_load_keeps_the_guide_operable_and_escapes_server_copy():
    result = _run("""
      const controller=checklistModule.create({...base,fetch:async()=>({
        ok:false,status:429,json:async()=>({error:'Wait <later>'})})});
      await controller.loadCreationChecklist();
      process.stdout.write(JSON.stringify({error:controller.checklist.error,
        chip:nodes['checklist-progress-chip'].textContent,
        list:nodes['checklist-steps'].innerHTML,
        compact:nodes['creation-checklist'].classList.values.has('is-compact')}));
    """)
    assert result["error"] == "Wait <later>"
    assert result["chip"] == "Setup guide · retry"
    assert "Wait &lt;later&gt;" in result["list"]
    assert 'id="btn-retry-checklist"' in result["list"]
    assert result["compact"] is True


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_preflight_separates_conditions_from_advice_and_disposes_all_work():
    result = _run("""
      const never=new Promise(()=>{});const controller=checklistModule.create({...base,
        fetch:async()=>never});const initialized=controller.setupCreationChecklist();
      controller.renderGenerationPreflight({...plan.preflight,warnings:[
        {id:'large-output',title:'Large output',text:'About <120 MiB>',action:'draft'},
        {id:'low-disk',title:'Disk is tight',text:'Free space is low'}]});
      controller.scheduleChecklistRefresh();
      const before={listeners:Object.values(nodes).concat(shortcuts,created).reduce(
        (count,current)=>count+Object.keys(current.listeners).length,0),
        timers:[...timers.values()].map(timer=>timer.delay).sort((a,b)=>a-b),
        notices:nodes['preflight-notices'].children.length,
        preflight:nodes['create-generation-preflight'].innerHTML,
        standing:nodes['create-run-notices'].innerHTML,
        open:nodes['create-cost-details'].open};
      controller.dispose();
      const after=Object.values(nodes).concat(shortcuts,created).reduce(
        (count,current)=>count+Object.keys(current.listeners).length,0);
      process.stdout.write(JSON.stringify({initialized,before,after,timers:timers.size}));
    """)
    assert result["initialized"] is True
    assert result["before"]["listeners"] > 10
    assert result["before"]["timers"] == [250, 5000]
    assert result["before"]["notices"] == 1
    # A condition stands on the sheet as one line, the whole of it on
    # hover; advice fades; neither is folded away in the run's details.
    assert "Disk is tight" in result["before"]["standing"]
    assert 'data-tip="Disk is tight. Free space is low"' in result["before"]["standing"]
    assert "Large output" not in result["before"]["standing"]
    assert "Disk is tight" not in result["before"]["preflight"]
    assert result["before"]["open"] is False
    assert result["after"] == 0
    assert result["timers"] == 0


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_field_and_review_rendering_escape_content_and_preserve_real_controls():
    result = _run("""
      const controller=checklistModule.create(base);controller.checklist.plan=plan;
      const select=controller.renderChecklistField({name:'mode',type:'str',
        choices:[{value:'calm',label:'Calm'},{value:'wild',label:'Wild'}],
        note:'Mode <unsafe>'});
      const count=controller.renderChecklistField({name:'count',type:'int',
        min:1,max:9,note:'Count'});const review=controller.renderChecklistReview();
      process.stdout.write(JSON.stringify({select,count,review}));
    """)
    assert "<select" in result["select"]
    assert "Mode &lt;unsafe&gt;" in result["select"]
    assert 'min="1" max="9"' in result["count"]
    assert "1 setting" in result["review"]
    assert "reaches the physical simulation" in result["review"]
    assert "Go to Generate" in result["review"]


def test_app_commands_use_injected_controllers():
    from app_composition_probe import assert_app_commands
    assert_app_commands('create-generation', 'creationChecklistDomain', [
        ('readChecklistState', 'readChecklistState', []),
        ('saveChecklistState', 'saveChecklistState', []),
        ('loadCreationChecklist', 'loadCreationChecklist', []),
        ('renderCreationChecklist', 'renderCreationChecklist', []),
        ('renderGenerationPreflight', 'renderGenerationPreflight', ['sample-preflight']),
        ('renderChecklistStep', 'renderChecklistStep', ['sample-step']),
        ('renderChecklistBody', 'renderChecklistBody', ['sample-step']),
        ('renderChecklistSettings', 'renderChecklistSettings', ['sample-step']),
        ('renderChecklistField', 'renderChecklistField', ['sample-field']),
        ('renderChecklistReview', 'renderChecklistReview', []),
        ('wireChecklistStep', 'wireChecklistStep', ['sample-list']),
        ('scheduleChecklistRefresh', 'scheduleChecklistRefresh', []),
        ('setChecklistOpen', 'setChecklistOpen', [True]),
        ('syncChecklistChip', 'syncChecklistChip', []),
        ('setupCreationChecklist', 'setupCreationChecklist', []),
    ])

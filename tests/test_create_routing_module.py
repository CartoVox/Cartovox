"""Executable lifecycle contracts for the extracted Create route controller."""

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
    module = (WEB / "create-routing.js").as_posix()
    source = textwrap.dedent(f"""
      const routingModule=require({json.dumps(module)});
      function classList(initial=[]){{return {{values:new Set(initial),
        add(name){{this.values.add(name);}},remove(name){{this.values.delete(name);}},
        toggle(name,on){{if(on)this.values.add(name);else this.values.delete(name);}},
        contains(name){{return this.values.has(name);}}}};}}
      function node(id){{return {{id,textContent:'',innerHTML:'',hidden:false,
        checked:false,inert:false,open:false,dataset:{{}},attributes:{{}},
        classList:classList(),listeners:{{}},events:[],
        addEventListener(name,handler){{this.listeners[name]=handler;}},
        removeEventListener(name,handler){{if(this.listeners[name]===handler)delete this.listeners[name];}},
        setAttribute(name,value){{this.attributes[name]=String(value);}},
        dispatchEvent(event){{this.events.push(event.type);}},querySelector:()=>null}};}}
      const ids=['tab-explorer','create-start','create-start-question','create-start-note',
        'create-start-choices','create-start-back','create-start-skip','create-route',
        'create-route-title','create-route-detail','create-route-steps','create-route-change',
        'creation-checklist','btn-open-checklist','create-workspace','create-foundry','nation-brief-panel',
        'domestication-intent','brief-domestication-hearths','header-atlas',
        'create-route-why'];
      const nodes=Object.fromEntries(ids.map(id=>[id,node(id)]));
      const tierRadios=['sketch','quick','full'].map(value=>{{
        const radio=node(`header-tier-${{value}}`);radio.value=value;return radio;}});
      tierRadios.find(radio=>radio.value==='full').checked=true;
      const document={{getElementById:id=>nodes[id]||null,
        querySelector(selector){{
          if(selector==='input[name="header-tier"]:checked'){{
            return tierRadios.find(radio=>radio.checked)||null;}}
          const found=tierRadios.find(
            radio=>selector===`input[name="header-tier"][value="${{radio.value}}"]`);
          return found||null;
        }},
        querySelectorAll:selector=>
          selector==='input[name="header-tier"]'?tierRadios:[]}};
      const values=new Map();const storage={{getItem:key=>values.get(key)||null,
        setItem:(key,value)=>values.set(key,value),removeItem:key=>values.delete(key)}};
      const state={{activeBrief:null}};const calls=[];let timerId=0;const timers=new Map();
      class Event {{constructor(type,options){{this.type=type;this.options=options;}}}}
      const workflow={{SKIPPED:'__skipped__',initialRouteState:()=>({{stage:'path',path:null,
        purpose:null,catalog:null,resolved:null,surfaceMode:'loading'}}),
        surfaceModel:(mode,resolved)=>({{mode,resolved,pathId:resolved?.path?.id||'',
          purposeId:resolved?.purpose?.id||'',flags:{{show_generation_toolbar:mode!=='asking',
            show_candidate_search:mode==='resolved',show_checklist:mode==='resolved'}},
          unavailable:{{start:mode!=='asking',route:!['resolved','manual'].includes(mode),
            checklist:mode!=='resolved',workspace:['loading','asking'].includes(mode),
            foundry:mode!=='resolved'}},nationBrief:{{visible:mode==='resolved',surfaced:mode==='resolved'}},
          domestication:{{visible:mode==='resolved',clear:mode==='manual'}}}}),
        restoreRoute:saved=>saved?.path==='__skipped__'
          ? {{action:'skip',state:{{path:'__skipped__',purpose:'__skipped__'}}}}
          : saved?.path?{{action:'resolve',state:saved}}
            : {{action:'ask',state:{{stage:'path',path:null,purpose:null}}}},
        questionModel:route=>({{question:route.stage==='path'?'How begin?':'What for?',
          note:'Choose deliberately',backVisible:route.stage!=='path',rows:[
            {{id:'generate',name:'Generate',summary:'Build from a seed',detail:'Search and compare worlds'}}]}}),
        resolvedControls:()=>({{atlas:true,quick:false}}),
        chooseRoute:(route,choice)=>({{resolve:false,state:{{stage:'purpose',path:choice}}}}),
        backRoute:()=>({{stage:'path',path:null,purpose:null}}),
        changeRoute:()=>({{stage:'path',path:null,purpose:null,resolved:null}}),
        skipRoute:()=>({{stage:'done',path:'__skipped__',purpose:'__skipped__',resolved:null}})}};
      const escapeHtml=value=>String(value).replaceAll('&','&amp;').replaceAll('<','&lt;');
      const base={{document,state,storage,workflow,Event,escapeHtml,
        fetch:async()=>({{json:async()=>({{}})}}),
        setTimeout:(callback,delay)=>{{const id=++timerId;timers.set(id,{{callback,delay}});return id;}},
        clearTimeout:id=>timers.delete(id),collectBrief:()=>calls.push('brief'),
        updateOverrideCount:()=>calls.push('override'),
        renderCapabilityTour:()=>calls.push('tour'),
        syncGenerationAction:()=>calls.push('sync'),
        loadSettingsSchema:async options=>calls.push(['schema',options]),
        renderCreateContractInputs:()=>calls.push('contract'),
        loadCreationChecklist:()=>calls.push('checklist'),
        switchTab:tab=>calls.push(['tab',tab]),revealControl:id=>calls.push(['reveal',id])}};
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
def test_search_opens_the_generate_purpose_with_focus_and_respects_skip():
    result = _run("""
      const controller=routingModule.create(base);
      controller.route.catalog={};
      let focused=false;
      nodes['create-start-choices'].querySelector=()=>({focus:()=>focused=true});
      const open=controller.openSearchPurpose();
      const question=nodes['create-start-question'].textContent;
      const stage=nodes['create-start'].dataset.createQuestion;
      const chosen=nodes['tab-explorer'].dataset.createAskingPath;
      controller.skipCreateRoute();
      const skipped=controller.openSearchPurpose();
      process.stdout.write(JSON.stringify({open,question,stage,chosen,focused,skipped}));
    """)
    assert result == {"open": True, "question": "What for?", "stage": "purpose",
                      "chosen": "generate", "focused": True, "skipped": False}


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_setup_guide_waits_for_the_route_to_make_it_available():
    result = _run("""
      const controller=routingModule.create(base);
      const states=['loading','asking','resolved'].map(mode=>{
        controller.setCreateRouteSurface(mode);
        return {mode,disabled:nodes['btn-open-checklist'].disabled,
          inert:nodes['creation-checklist'].inert};
      });
      process.stdout.write(JSON.stringify(states));
    """)
    assert result == [
        {'mode': 'loading', 'disabled': True, 'inert': True},
        {'mode': 'asking', 'disabled': True, 'inert': True},
        {'mode': 'resolved', 'disabled': False, 'inert': False},
    ]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_hung_catalogue_falls_back_to_complete_manual_surface_and_disposes():
    result = _run("""
      const never=new Promise(()=>{});const controller=routingModule.create({...base,
        fetch:async()=>never});controller.loadCreateRoute();
      const timeoutEntry=[...timers.entries()].find(([,timer])=>
        timer.delay===controller.routeTimeoutMs);timeoutEntry[1].callback();
      timers.delete(timeoutEntry[0]);const beforeDispose=timers.size;controller.dispose();
      process.stdout.write(JSON.stringify({mode:controller.route.surfaceMode,
        routeState:nodes['tab-explorer'].dataset.createRouteState,
        startHidden:nodes['create-start'].classList.contains('hidden'),
        workspaceInert:nodes['create-workspace'].inert,beforeDispose,
        timers:timers.size}));
    """)
    assert result["mode"] == "manual"
    assert result["routeState"] == "manual"
    assert result["startHidden"] is True
    assert result["workspaceInert"] is False
    assert result["beforeDispose"] >= 1
    assert result["timers"] == 0


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_resolved_route_updates_visible_controls_before_routing_to_next_action():
    result = _run("""
      const resolved={path:{id:'generate',name:'Generate a world'},
        purpose:{id:'writing',name:'Writing'},explanation:['A deliberate route.'],
        overrides:{rain:2},steps:[{tab:'explorer',element:'btn-roll-batch',
          label:'Find matches',detail:'Search real candidates'}],
        next_action:{tab:'explorer',element:'btn-roll-batch'}};
      const controller=routingModule.create({...base,fetch:async()=>({
        json:async()=>({resolved})})});controller.route.path='generate';
      controller.route.purpose='writing';const applied=await controller.applyCreateRoute();
      [...timers.values()].filter(timer=>timer.delay===0).forEach(timer=>timer.callback());
      process.stdout.write(JSON.stringify({applied,stored:JSON.parse(values.get('cartovox.createRoute')),
        atlas:nodes['header-atlas'].checked,
        tier:tierRadios.find(radio=>radio.checked)?.value||'',
        events:{atlas:nodes['header-atlas'].events,
          tier:tierRadios.find(radio=>radio.checked)?.events},
        title:nodes['create-route-title'].textContent,detail:nodes['create-route-detail'].textContent,
        steps:nodes['create-route-steps'].innerHTML,justSet:nodes['create-route'].attributes['data-just-set'],
        mode:controller.route.surfaceMode,calls}));
    """)
    assert result["applied"]["purpose"]["id"] == "writing"
    assert result["stored"] == {"path": "generate", "purpose": "writing"}
    assert result["atlas"] is True
    # An atlas run defaults to the production grid, so the tier stays Full.
    assert result["tier"] == "full"
    assert result["events"]["atlas"] == ["change"]
    assert result["title"] == "Generate a world · Writing"
    assert result["detail"] == "A deliberate route."
    assert 'aria-label="Go to Find matches"' in result["steps"]
    assert result["justSet"] == "true"
    assert result["mode"] == "resolved"
    assert ["schema", {"values": {"rain": 2}}] in result["calls"]
    assert ["tab", "explorer"] in result["calls"]
    assert ["reveal", "btn-roll-batch"] in result["calls"]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_route_title_follows_a_live_language_switch():
    """QA116S: switched to German, Create's strip still read "Generate a
    world · Writing and world building": the title was said once."""
    result = _run("""
      const resolved={path:{id:'generate',name:'Generate a world'},
        purpose:{id:'writing',name:'Writing'},explanation:[],overrides:{},steps:[]};
      const win=node('window');
      const controller=routingModule.create({...base,window:win,fetch:async()=>({
        json:async()=>({resolved})})});controller.setupCreateRoute();
      controller.route.path='generate';controller.route.purpose='writing';
      await controller.applyCreateRoute();
      const before=nodes['create-route-title'].textContent;
      globalThis.AtlasInterfaceLanguage={t:key=>`de:${key}`};
      win.listeners['atlas:interface-language-changed']();
      const after=nodes['create-route-title'].textContent;
      controller.dispose();
      process.stdout.write(JSON.stringify({before,after,
        unhooked:!win.listeners['atlas:interface-language-changed']}));
    """)
    assert result["before"] == "Generate a world · Writing"
    assert result["after"] == "de:Generate a world · de:Writing"
    assert result["unhooked"] is True


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_failed_answer_is_visible_but_silent_restore_recovers_to_manual():
    result = _run("""
      const controller=routingModule.create(base);controller.route.path='generate';
      controller.route.purpose='writing';const direct=await controller.applyCreateRoute();
      const message=nodes['create-start-note'].textContent;
      const silent=await controller.applyCreateRoute({silent:true});
      process.stdout.write(JSON.stringify({direct,silent,message,
        mode:controller.route.surfaceMode,startHidden:nodes['create-start'].classList.contains('hidden')}));
    """)
    assert result["direct"] is None
    assert result["silent"] is None
    assert "could not be applied" in result["message"]
    assert result["mode"] == "manual"
    assert result["startHidden"] is True


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_route_listeners_and_domestication_cleanup_share_disposable_owner():
    result = _run("""
      const controller=routingModule.create(base);controller.route.catalog={};
      const initialized=controller.setupCreateRoute();
      nodes['brief-domestication-hearths'].checked=true;state.activeBrief={thesis:'x'};
      controller.setCreateRouteSurface('manual');
      const why=nodes['create-route-why'];nodes['create-route-detail'].hidden=true;
      why.listeners.click();
      const listenerCount=Object.values(nodes).reduce((count,current)=>
        count+Object.keys(current.listeners).length,0);controller.dispose();
      process.stdout.write(JSON.stringify({initialized,checked:nodes['brief-domestication-hearths'].checked,
        detailHidden:nodes['create-route-detail'].hidden,why:why.textContent,calls,
        listenerCount,after:Object.values(nodes).reduce((count,current)=>
          count+Object.keys(current.listeners).length,0)}));
    """)
    assert result["initialized"] is True
    assert result["checked"] is False
    assert result["detailHidden"] is False
    assert result["why"] == "Hide explanation"
    assert "brief" in result["calls"] and "override" in result["calls"]
    assert result["listenerCount"] == 6
    assert result["after"] == 0


def test_app_commands_use_injected_controllers():
    from app_composition_probe import assert_app_commands
    assert_app_commands('create-routing', 'createRoutingDomain', [
        ('createRouteElements', 'createRouteElements', []),
        ('clearDomesticationIntent', 'clearDomesticationIntent', []),
        ('setCreateRouteSurface', 'setCreateRouteSurface', ['sample-mode', 'sample-resolved']),
        ('readSavedRoute', 'readSavedRoute', []),
        ('saveRoute', 'saveRoute', ['sample-value']),
        ('loadCreateRoute', 'loadCreateRoute', []),
        ('renderCreateRoute', 'renderCreateRoute', []),
        ('applyCreateRoute', 'applyCreateRoute', [{'force': True, 'persist': False}]),
        ('renderSkippedRoute', 'renderSkippedRoute', []),
        ('openCreateRouteChooser', 'openCreateRouteChooser', []),
        ('skipCreateRoute', 'skipCreateRoute', []),
    ])


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_selecting_a_creation_step_dismisses_the_starter_chooser():
    result = _run("""
      const controller = routingModule.create(base);
      controller.setupCreateRoute();
      controller.setCreateRouteSurface('asking');
      const tab = nodes['tab-explorer'];
      tab.listeners.click({target:{closest:selector=>selector.startsWith('li[data-create-step]') ? {} : null}});
      process.stdout.write(JSON.stringify({
        mode:tab.dataset.createRouteState, hidden:nodes['create-start'].classList.contains('hidden')}));
    """)
    assert result == {"mode": "manual", "hidden": True}

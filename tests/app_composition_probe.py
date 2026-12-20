"""Execute application composition owners with injected services in Node."""
import json
from pathlib import Path
import shutil
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[1]


def run_app_section(section: str, script: str, *, initialize: str = ''):
    return run_app_sections({'section': section}, script, initialize=initialize)


def run_app_sections(sections: dict[str, str], script: str, *, initialize: str = ''):
    """Compose owners against the same per-app state and injected services."""
    node = shutil.which("node")
    if not node:
        pytest.skip("node is required to exercise app composition")
    declarations = []
    for name, section in sections.items():
        assert name.isidentifier(), 'The owner alias must be a JavaScript identifier'
        if section == 'library':
            # These probes stub workspaceAssets.ensure('world').
            declarations.append("webModule('world-opening.js');")
        module = ROOT / "web" / f"app-{section}.js"
        declarations.append(f'const {name}=require({json.dumps(str(module))}).create(environment);'
                            f'Object.assign(actions,{name});')
    source = f"""
      global.window={{}};global.document={{}};
      const state={{}},elements={{}},services={{}},actions={{}};
      const webModule=name=>require(require('path').join({json.dumps(str(ROOT / 'web'))},name));
      const environment={{state,elements,services,actions,Formatting:{{}},InteractionState:null}};
      {initialize}
      {''.join(declarations)}
      (async()=>{{ {script} }})().then(value=>process.stdout.write(JSON.stringify(value)))
        .catch(error=>{{console.error(error);process.exitCode=1;}});
    """
    result = subprocess.run([node, "-e", source], capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def run_world_open_probe(script: str, additional_owners: dict[str, str] | None = None):
    """Read a declared saved-world response with unrelated panels spied out."""
    return run_app_sections({'section': 'library', **(additional_owners or {})}, """
      const calls=[],stored=new Map(),world={id:'saved',name:'Saved',seed:8,
        preset:'balanced',ready:true,brief:{theme:'saved world'}};
      state.savedWorlds=[world];state.activeWorldId='previous';
      document.getElementById=()=>null;
      elements.headerSeedInput={};elements.activeWorldTitle={};
      services.workspaceAssets={ensure:async group=>calls.push(['assets',group])};
      Object.setPrototypeOf(services,new Proxy({}, {get:()=>new Proxy({}, {get:()=>()=>{}})}));
      Object.setPrototypeOf(actions,new Proxy({}, {get:(_target,name)=>(...args)=>{
        calls.push([name,...args]);return Promise.resolve();
      }}));
      actions.trackWork=work=>work();
      global.localStorage={setItem:(key,value)=>stored.set(key,value),getItem:key=>stored.get(key)};
      global.fetch=async url=>{calls.push(['fetch',url]);return {ok:true,json:async()=>world};};
      window.mapEditor={activateWorld:id=>calls.push(['editor',id])};
      const openWorld=async options=>{
        await section.loadWorldIntoStudio('saved',options);
        if(calls.some(call=>call[0]==='announceInteraction'))throw Error('World opening failed');
      };
    """ + script)


def run_workspace_boot_probe(script: str, *, initialize: str = ''):
    """Exercise real boot callbacks with declared responses and DOM spies."""
    return run_app_section('startup', """
      const listeners={},calls=[];
      document.addEventListener=(event,callback)=>listeners[event]=callback;
      document.getElementById=()=>null;
      window.dispatchEvent=event=>calls.push(['event',event.type]);
      global.location={search:'',pathname:'/',hash:''};
      global.localStorage={getItem:()=>null};
      state.savedWorlds=[];state.candidateWorlds=[];elements.seedGrid={id:'candidates'};
      Object.setPrototypeOf(actions,new Proxy({}, {get:(_target,name)=>(...args)=>{
        calls.push([name,...args]);return Promise.resolve();
      }}));
      actions.renderProductState=(host,options)=>{
        calls.push(['empty',host.id,options]);
        return {insertAdjacentHTML:(position,html)=>calls.push(['placeholder',position,html])};
      };
      Object.setPrototypeOf(services,new Proxy({}, {get:(_target,name)=>({init:()=>calls.push(['init',name])})}));
      // Create's sheet registers with the workspace loader and is set up
      // once the Library has painted (app-startup.js bootCreateSheet).
      const sheet={boots:[],loaded:false};
      window.requestAnimationFrame=callback=>callback();window.setTimeout=callback=>callback();
      services.workspaceAssets={register:(group,boot)=>group==='brief'&&sheet.boots.push(boot),
        ready:async()=>{},isLoaded:group=>group==='brief'&&sheet.loaded,
        ensure:async group=>{if(group!=='brief'||sheet.loaded)return;
          for(const boot of sheet.boots)await boot();sheet.loaded=true;}};
      const boot=async()=>{section.installWorkspaceBoot();await listeners.DOMContentLoaded();};
    """ + script, initialize=initialize)


def assert_app_commands(section: str, service: str, cases: list):
    """Execute declared dispatch, arguments and return values without source scans.

    Cases name an entry point, controller method and arguments. Optional rules
    specify transformed arguments or a command that intentionally returns no
    value. A global fallback or dispatch into another controller fails.
    """
    rows = [[entry, method, args, *rules] for entry, method, args, *rules in cases]
    result = run_app_section(section, f"""
      const cases={json.dumps(rows)},calls=[],controller={{}};
      services[{json.dumps(service)}]=controller;
      for(const [entry,method] of cases){{
        global[entry]=()=>{{throw new Error('A command used a global fallback');}};
        controller[method]=(...args)=>{{
          const record={{method,args}};calls.push(record);return record;
        }};
      }}
      const results=[];
      for(const [entry,_method,args] of cases){{
        results.push(await section[entry](...args) ?? null);
      }}
      return {{calls,results}};
    """)
    expected = [dict(method=case[1], args=(case[3].get('arguments', case[2])
                                          if len(case) > 3 else case[2])) for case in cases]
    assert result['calls'] == expected
    assert result['results'] == [record if len(case) < 4 or case[3].get('returns', True) else None
                                 for case, record in zip(cases, expected)]

"""The browser sends one set of structural inputs to the search, every preview and the build.

AtlasCreateWorkflow.generationInputs makes the four fields a world is drawn
from -- the brief, the planet's settings with the Advanced changes on top,
the planet and the tectonic drawing. The candidate search, Choose's sharp
map, "Preview this seed" and the build each send exactly what it gives, so
a card cannot be drawn from other inputs than its build (the Python half of
the same promise is tests/test_generation_inputs.py).
"""

import json
import shutil
import subprocess
import textwrap
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
NODE = shutil.which("node")
FIELDS = ("brief", "overrides", "planet_profile", "tectonic_intent")


def _run(script):
    modules = {name: (WEB / f"{name}.js").as_posix() for name in (
        "create-workflow", "generation-runner", "candidate-results",
        "candidate-preview", "candidate-view")}
    source = textwrap.dedent(f"""
        const workflow=require({json.dumps(modules['create-workflow'])});
        const runner=require({json.dumps(modules['generation-runner'])});
        const results=require({json.dumps(modules['candidate-results'])});
        const preview=require({json.dumps(modules['candidate-preview'])});
        const view=require({json.dumps(modules['candidate-view'])});
        function node(id){{const classes=new Set();const attributes=new Map();
          return {{id,value:'',checked:false,hidden:false,textContent:'',innerHTML:'',
            dataset:{{}},style:{{}},children:[],scrollTop:0,clientHeight:0,scrollHeight:0,
            classList:{{add:n=>classes.add(n),remove:n=>classes.delete(n),
              toggle(n,on){{if(on)classes.add(n);else classes.delete(n);}},contains:n=>classes.has(n)}},
            setAttribute(n,v){{attributes.set(n,String(v));}},getAttribute:n=>attributes.get(n)??null,
            removeAttribute(n){{attributes.delete(n);}},appendChild(){{}},focus(){{}},
            scrollIntoView(){{}},querySelector:()=>null,querySelectorAll:()=>[],
            addEventListener(){{}},removeEventListener(){{}}}};}}
        const nodes={{}};
        const document={{getElementById:id=>nodes[id]||(nodes[id]=node(id)),
          querySelector:()=>null,querySelectorAll:()=>[],createElement:tag=>node(tag),
          createDocumentFragment:()=>({{children:[],appendChild(){{}}}})}};
        const requests=[];
        const fetch=async(url,options)=>{{requests.push([url,JSON.parse(options.body)]);
          return {{ok:true,status:200,json:async()=>({{world_id:'w',results:[],
            thumbnail:'data:image/png;base64,x',stats:{{}},metrics:{{}},contract:{{}}}})}};}};
        class Image{{set src(v){{queueMicrotask(()=>this.onload?.());}}}}
        {script}
    """)
    result = subprocess.run([NODE, "-e", source], capture_output=True,
                            text=True, timeout=60)
    if result.returncode != 0:
        raise AssertionError(result.stderr.strip() or "node failed")
    return json.loads(result.stdout)


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_planet_travels_as_itself_and_the_overrides_are_the_advanced_changes():
    """The planet's settings used to ride in `overrides`, after the brief,
    and silently beat the author's explicit choices. The planet is sent as
    its profile and composed on the server under the brief
    (world/composition.py); `overrides` hold the Advanced changes alone, so
    a stray planet row handed in is not sent."""
    result = _run("""
      const inputs=workflow.generationInputs({brief:{thesis:'Cold'},
        planetOverrides:{target_land_fraction:.2,polar_sst_c:-30},
        settingsOverrides:{polar_sst_c:-12,n_plates:9},planetProfile:'thin_cold',
        tectonicIntent:{plates:[{id:'p',lat:0,lon:0}]}});
      const empty=workflow.generationInputs({brief:'not a brief',planetOverrides:null,
        planetProfile:'',tectonicIntent:[]});
      const a=workflow.inputsSignature({x:1,y:{b:2,a:1}});
      const b=workflow.inputsSignature({y:{a:1,b:2},x:1});
      const changed=workflow.inputsSignature({x:1,y:{a:1,b:3}});
      process.stdout.write(JSON.stringify({inputs,empty,same:a===b,changed:a!==changed}));
    """)
    assert result["inputs"] == {
        "brief": {"thesis": "Cold"},
        "overrides": {"polar_sst_c": -12, "n_plates": 9},
        "planet_profile": "thin_cold",
        "tectonic_intent": {"plates": [{"id": "p", "lat": 0, "lon": 0}]},
    }
    assert result["empty"] == {"brief": None, "overrides": {}, "planet_profile": None,
                               "tectonic_intent": None}
    assert result["same"] is True and result["changed"] is True


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_search_variations_previews_and_the_build_send_the_same_inputs():
    result = _run("""
      const inputs=()=>workflow.generationInputs({brief:{thesis:'Six lands',must_have:['six continents']},
        planetOverrides:{target_land_fraction:.22,polar_sst_c:-30},settingsOverrides:{n_plates:14},
        planetProfile:'thin_cold',tectonicIntent:{cratons:[{id:'c',lat:10,lon:20,radius_km:900}]}});
      const state={activePreset:'balanced',candidateWorlds:[{seed:5,preset:'balanced'}],
        candidateVariations:[],candidateCuration:{},compareSeeds:new Set(),
        candidateFilter:'all',candidateSort:'score',isScanning:false,isGenerating:false};
      const elements={headerSeedInput:node('seed'),seedGrid:node('grid'),
        seedScanStatus:node('scan'),scanStatusText:node('scan-text'),
        generationModal:node('modal'),generationProgressBar:node('bar'),
        generationStepText:node('step'),generationLogTerminal:node('log'),
        generationSubtitle:node('subtitle'),generationClock:node('clock'),
        btnViewGeneratedWorld:node('view'),btnCancelGeneration:node('cancel'),
        mapLoadingState:node('loading'),activeMapImg:node('map')};
      const common={document,window:{},state,elements,fetch,Image,generationInputs:inputs};
      (async()=>{
        const search=results.create({...common,generationSeedValue:()=>60613,
          buildTasteProfile:()=>({}),escapeHtml:String,renderProductState:()=>{},
          value:String,rounded:String,displayUnit:String}).init();
        await search.search(12);
        await search.search(24,5);
        await preview.create({...common}).init().preview(5,'balanced');
        const sharp=view.create({...common,results:{}});sharp.init();
        sharp.sharpen({seed:5,preset:'balanced',candidate:true});
        await new Promise(resolve=>setTimeout(resolve,20));
        await runner.create({...common,seedValue:value=>Number(value),
          interactionState:{setDisabled(){}},setInterval:()=>0,clearInterval(){},
          chosenCandidate:seed=>seed===5?{seed:5,search_seed:60613,inputs_hash:'h',
            contract:{passed:true}}:null}).init().start(5,'balanced');
        process.stdout.write(JSON.stringify({requests,inputs:inputs()}));
      })().catch(error=>{console.error(error);process.exitCode=1;});
    """)
    by_url = {}
    for url, body in result["requests"]:
        by_url.setdefault(url, []).append(body)
    assert set(by_url) == {"/api/search", "/api/variations", "/api/preview", "/api/generate"}
    assert len(by_url["/api/preview"]) == 2, "Preview this seed, and Choose's sharp map"
    expected = {field: result["inputs"][field] for field in FIELDS}
    assert expected["overrides"] == {"n_plates": 14}
    assert expected["planet_profile"] == "thin_cold"
    for url, bodies in by_url.items():
        for body in bodies:
            assert {field: body.get(field) for field in FIELDS} == expected, url
    # The build of a chosen candidate carries its card's promise.
    assert by_url["/api/generate"][0]["candidate"] == {
        "seed": 5, "search_seed": 60613, "inputs_hash": "h", "contract": {"passed": True}}

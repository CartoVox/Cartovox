"""Executable contracts for the extracted map-import workshop controller."""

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
    module = (WEB / "import-workshop.js").as_posix()
    source = textwrap.dedent(f"""
      const workshopModule=require({json.dumps(module)});
      function classList(initial=[]){{return {{values:new Set(initial),
        add(name){{this.values.add(name);}},remove(name){{this.values.delete(name);}},
        contains(name){{return this.values.has(name);}}}};}}
      function node(id){{return {{id,value:'',files:[],disabled:false,title:'',
        textContent:'',innerHTML:'',dataset:{{}},classList:classList(),listeners:{{}},
        addEventListener(name,handler){{this.listeners[name]=handler;}},
        removeEventListener(name,handler){{if(this.listeners[name]===handler)delete this.listeners[name];}},
        querySelector:()=>null}};}}
      const ids=['import-workshop','terrain-heightfield-status',
        'terrain-heightfield-file','btn-clear-heightfield','heightfield-drop'];
      const nodes=Object.fromEntries(ids.map(id=>[id,node(id)]));
      const original=node('original');const readiness=node('readiness');const note=node('note');
      nodes['import-workshop'].querySelector=selector=>({{
        '[data-import-original]':original,'.import-uncommitted':readiness,
        '.import-confirm-note':note}}[selector]||null);
      const document={{getElementById:id=>nodes[id]||null}};
      const state={{terrainImportUpload:null,
        settingsValues:{{terrain_sea_level_fraction:0.42}},
        settingsBaseline:{{terrain_sea_level_fraction:0.5}}}};
      const calls=[];let overrides=0;let timerId=0;const timers=new Map();
      class FileReader {{readAsDataURL(file){{this.result='data:image/png;base64,AAAA';
        this.onload?.();}}}}
      const escapeHtml=value=>String(value).replaceAll('&','&amp;')
        .replaceAll('<','&lt;').replaceAll('>','&gt;');
      const base={{document,state,FileReader,escapeHtml,
        fetch:async()=>({{ok:false,json:async()=>({{error:'no response'}})}}),
        updateOverrideCount:()=>overrides++,
        setTimeout:(callback,delay)=>{{const id=++timerId;timers.set(id,{{callback,delay}});return id;}},
        clearTimeout:id=>timers.delete(id)}};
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
def test_inspection_posts_the_cleanup_recipe_and_requires_confirmation():
    result = _run("""
      state.terrainImportUpload={name:'coast.png',size:1024,
        data_url:'data:image/png;base64,AAAA',interpretation:null};
      const response={using_kind:'colour-map',preview_data_url:'data:image/png;base64,BBBB',
        detected:{kind:'colour-map',confidence:.91,reason:'edge ocean'},
        after:{land_share:.36,landmasses:4},applied:[{op:'despeckle'}]};
      const controller=workshopModule.create({...base,
        fetch:async(url,options)=>{calls.push({url,method:options.method,
          body:JSON.parse(options.body)});return {ok:true,json:async()=>response};}});
      const inspected=await controller.inspectImportSource();
      process.stdout.write(JSON.stringify({inspected,calls,
        interpretation:state.terrainImportUpload.interpretation,
        status:nodes['terrain-heightfield-status'].textContent,
        html:nodes['import-workshop'].innerHTML,original:original.src}));
    """)
    assert result["inspected"] is True
    assert result["interpretation"]["requested_kind"] == "auto"
    assert result["calls"][0]["url"] == "/api/import-workshop/inspect"
    assert result["calls"][0]["method"] == "POST"
    assert result["calls"][0]["body"] == {
        "data_url": "data:image/png;base64,AAAA",
        "filename": "coast.png",
        "operations": [{"op": "despeckle", "min_cells": 8}],
        "kind": "",
        "sea_level": 0.42,
        "ocean_sensitivity": 0.22,
        "crop_frame": True,
        "intents": ["coastline", "elevation"],
        "legend": [],
        "drawn": False,
        "painted_classes": [],
        "complete_world": None,
        "coverage_fraction": 0.68,
        "centre_latitude": 0,
        "completion_fill": "generated",
        # The whole sheet, ocean and all, until the author trims it, and no
        # target share until they type one.
        "ocean_margin": 1,
        "target_land_fraction": None,
        # Unanswered, the reader's own confidence decides (33335659): a
        # river-free outline's inlets used to be filled in as land.
        "import_rivers": "auto",
    }
    assert result["interpretation"]["confirmed"] is False
    assert result["interpretation"]["complete_world"] is False
    assert result["interpretation"]["coverage_fraction"] == 0.68
    assert result["status"] == "coast.png · preview ready · not generated yet"
    # What is kept and what is simulated still stands beside the preview.
    assert ">Kept:</strong>" in result["html"]
    assert ">Simulated:</strong>" in result["html"]
    assert result["original"] == "data:image/png;base64,AAAA"


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_an_untouched_sea_level_asks_the_reader_and_the_answer_comes_back():
    """Nobody's choice means "read it from the sheet", and the reading sticks.

    The panel used to post the sea-level *setting* whether or not anyone had
    moved it, so every heightfield was cut at 50% brightness. A terrain export
    with its ocean clipped flat came back as its highest peaks and nothing
    else. Absent a choice the request now carries no sea level at all, and the
    level the server read is what the confirmed interpretation carries into
    generation -- not the "work it out" that was sent.
    """
    result = _run("""
      state.settingsValues={terrain_sea_level_fraction:0.5};
      state.settingsBaseline={terrain_sea_level_fraction:0.5};
      state.terrainImportUpload={name:'gaea.png',size:1024,
        data_url:'data:image/png;base64,AAAA',interpretation:null};
      const response={using_kind:'heightfield',sea_level:0.07,
        sea_level_source:{method:'clipped floor',
          detail:'one flat tone carries the sea'},
        preview_data_url:'data:image/png;base64,BBBB',
        detected:{kind:'heightfield',confidence:.8,reason:'continuous tone'},
        after:{land_share:.21,landmasses:3},applied:[]};
      const controller=workshopModule.create({...base,
        fetch:async(url,options)=>{calls.push(JSON.parse(options.body));
          return {ok:true,json:async()=>response};}});
      await controller.inspectImportSource();
      process.stdout.write(JSON.stringify({sent:calls[0].sea_level,
        kept:state.terrainImportUpload.interpretation.sea_level,
        html:nodes['import-workshop'].innerHTML}));
    """)
    assert result["sent"] is None
    assert result["kept"] == 0.07
    assert "Sea level · 7% · read from your map" in result["html"]
    assert "one flat tone carries the sea" in result["html"]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
@pytest.mark.parametrize("previous_sea", [None, 0.01, 0.99], ids=["automatic", "low-height-cut", "high-height-cut"])
def test_accepting_a_trace_uses_binary_midpoint_instead_of_previous_heightfield_cut(previous_sea):
    result = _run("""
      const previousSea=PREVIOUS_SEA;
      state.settingsValues={terrain_sea_level_fraction:0.5};
      state.settingsBaseline={terrain_sea_level_fraction:0.5};
      state.activeBrief={thesis:'Keep the painted island names as authored lore.'};
      const prose=JSON.stringify(state.activeBrief);
      const source='data:image/png;base64,ORIGINAL';
      const controller=workshopModule.create({...base,
        fetch:async(url,options)=>{
          const sent=JSON.parse(options.body);calls.push({url,body:sent});
          return {ok:true,json:async()=>({using_kind:sent.kind||'heightfield',
            sea_level:sent.sea_level===null ? .0059 : sent.sea_level,
            source_data_url:sent.data_url,detected:{kind:sent.kind||'heightfield'},
            after:{land_share:.3,landmasses:2},applied:sent.operations})};}});
      if(previousSea===null){
        state.terrainImportUpload={name:'painted-map.png',size:1024,
          data_url:source,source_data_url:source,interpretation:null};
        await controller.inspectImportSource();
      }else{
        controller.restoreUpload({name:'painted-map.png',size:1024,data_url:source,
          interpretation:{kind:'heightfield',sea_level:previousSea,
            operations:[{op:'despeckle',min_cells:8}]}});
        await new Promise(resolve=>setImmediate(resolve));
      }
      const before=calls.at(-1).body;
      const polygons=[{kind:'land',points:[[10,10],[290,10],[290,190],[10,190]]},
        {kind:'water',points:[[50,50],[70,50],[70,70],[50,70]]}];
      const trace={data_url:'data:image/png;base64,BINARYTRACE',width:300,height:200,
        polygons,counts:{land:1,water:1},land_share:.3};
      const traceBefore=JSON.stringify(trace);
      const priorRequests=calls.length;
      const rejectedNoLand=await controller.applyTrace({...trace,counts:{land:0,water:1}});
      const rejectedStale=await controller.applyTrace(trace,{isCurrent:()=>false});
      const noRejectedRequests=calls.length===priorRequests;
      await controller.inspectImportSource();
      const levelAfterRejection=calls.at(-1).body.sea_level;
      const riversAfterRejection=calls.at(-1).body.import_rivers;
      const accepted=await controller.applyTrace(trace);
      await new Promise(resolve=>setImmediate(resolve));
      const sent=calls.at(-1);
      process.stdout.write(JSON.stringify({accepted,before,sent,
        rejectedNoLand,rejectedStale,noRejectedRequests,levelAfterRejection,riversAfterRejection,
        original:state.terrainImportOriginal,trace:state.terrainImportTrace,
        interpreted:state.terrainImportUpload.interpretation,
        uploadName:state.terrainImportUpload.name,
        sourceUnchanged:state.terrainImportOriginal.data_url===source,
        proseUnchanged:JSON.stringify(state.activeBrief)===prose,
        resultUnchanged:JSON.stringify(trace)===traceBefore}));
    """.replace("PREVIOUS_SEA", json.dumps(previous_sea)))
    assert result["before"]["sea_level"] == previous_sea
    assert result["before"]["kind"] == ("" if previous_sea is None else "heightfield")
    assert result["accepted"] is True
    assert result["rejectedNoLand"] is result["rejectedStale"] is False
    assert result["noRejectedRequests"] is True
    assert result["levelAfterRejection"] == previous_sea
    assert result["before"]["import_rivers"] == result["riversAfterRejection"] == "auto"
    assert result["sent"]["url"] == "/api/import-workshop/inspect"
    payload = result["sent"]["body"]
    assert payload["kind"] == "land-water"
    assert payload["sea_level"] == 0.5
    assert payload["import_rivers"] == "water"
    assert not any(operation["op"] in ("despeckle", "invert") for operation in payload["operations"])
    assert payload["data_url"] == "data:image/png;base64,BINARYTRACE"
    assert payload["filename"] == result["uploadName"] == "painted-map-traced.png"
    assert result["interpreted"]["sea_level"] == 0.5
    assert result["interpreted"]["import_rivers"] == "water"
    assert result["original"]["name"] == "painted-map.png"
    assert result["original"]["data_url"] == result["original"]["source_data_url"] == "data:image/png;base64,ORIGINAL"
    assert result["trace"]["polygons"] == [
        {"kind": "land", "points": [[10, 10], [290, 10], [290, 190], [10, 190]]},
        {"kind": "water", "points": [[50, 50], [70, 50], [70, 70], [50, 70]]},
    ]
    assert (result["trace"]["width"], result["trace"]["height"]) == (300, 200)
    assert result["sourceUnchanged"] and result["proseUnchanged"] and result["resultUnchanged"]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
@pytest.mark.parametrize("previous_rivers", ["generated", "water"])
@pytest.mark.parametrize("origin", ["drawing", "geojson"])
def test_accepted_trace_changes_only_raster_river_mode_and_keeps_carried_geometry(previous_rivers, origin):
    result = _run("""
      const previousRivers=PREVIOUS_RIVERS;
      const drawn={rivers:[{points:[[-20,10],[0,5],[20,0]]}],
        rivers_mode:'generated',labels:[{text:'Silverwater',kind:'river',lat:5,lon:0}],
        ...(ORIGIN==='geojson' ? {source:'geojson'} : {})};
      const controller=workshopModule.create({...base,
        fetch:async(url,options)=>{
          const sent=JSON.parse(options.body);calls.push(sent);
          return {ok:true,json:async()=>({using_kind:sent.kind||'heightfield',
            sea_level:sent.sea_level,detected:{kind:sent.kind||'heightfield'},
            after:{land_share:.3,landmasses:2},applied:sent.operations})};}});
      controller.restoreUpload({name:'carried-map.png',data_url:'data:image/png;base64,SOURCE',
        drawn,guides:{follow_biomes:false,height:{name:'height-guide.png',data_url:'data:image/png;base64,GUIDE'}},
        interpretation:{kind:'heightfield',sea_level:.19,import_rivers:previousRivers,
          map_labels:[{text:'Silverwater',kind:'river',lat:5,lon:0}]}});
      await new Promise(resolve=>setImmediate(resolve));
      const upload=state.terrainImportUpload;
      const carried=JSON.stringify({drawn:upload.drawn,guides:upload.guides,names:upload.restored_names});
      const before=calls.at(-1);const count=calls.length;
      const trace={data_url:'data:image/png;base64,TRACE',width:300,height:200,
        polygons:[{kind:'land',points:[[10,10],[290,10],[290,190]]}],counts:{land:1,water:0},land_share:.3};
      const stale=await controller.applyTrace(trace,{isCurrent:()=>false});
      const rejected=await controller.applyTrace({...trace,data_url:''});
      const rejectedUnchanged=JSON.stringify({drawn:upload.drawn,guides:upload.guides,names:upload.restored_names})===carried
        && calls.length===count && upload.interpretation.import_rivers===previousRivers;
      const accepted=await controller.applyTrace(trace);
      await new Promise(resolve=>setImmediate(resolve));
      process.stdout.write(JSON.stringify({before,stale,rejected,rejectedUnchanged,accepted,
        sent:calls.at(-1),interpreted:upload.interpretation,
        kept:JSON.stringify({drawn:upload.drawn,guides:upload.guides,names:upload.restored_names})===carried,
        drawn:upload.drawn}));
    """.replace("PREVIOUS_RIVERS", json.dumps(previous_rivers)).replace("ORIGIN", json.dumps(origin)))
    assert result["before"]["import_rivers"] == previous_rivers
    assert result["stale"] is result["rejected"] is False
    assert result["rejectedUnchanged"] is True
    assert result["accepted"] is result["kept"] is True
    # The river choice the author saved with the map stands through a trace.
    assert result["sent"]["import_rivers"] == result["interpreted"]["import_rivers"] == previous_rivers
    assert result["sent"]["guides"] == result["before"]["guides"]
    assert result["sent"]["drawn"] is True
    assert result["drawn"]["rivers_mode"] == "generated"
    assert result["drawn"]["rivers"] == [{"points": [[-20, 10], [0, 5], [20, 0]]}]
    assert result["drawn"]["labels"][0]["text"] == "Silverwater"
    if origin == "geojson":
        assert result["drawn"]["source"] == "geojson"


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
@pytest.mark.parametrize("chosen", ["author", "generated", "water"])
def test_accepting_a_trace_keeps_the_river_choice_the_author_made(chosen):
    result = _run('''
      const controller=workshopModule.create({...base,
        fetch:async(url,options)=>{
          if(url.endsWith('/limits')) return {ok:true,json:async()=>({})};
          const sent=JSON.parse(options.body);calls.push(sent);
          return {ok:true,json:async()=>({using_kind:sent.kind||'heightfield',
            sea_level:sent.sea_level,detected:{kind:sent.kind||'heightfield'},
            after:{land_share:.3,landmasses:2},applied:sent.operations})};}});
      controller.init();
      state.terrainImportUpload={name:'painted.png',size:1024,
        data_url:'data:image/png;base64,AAAA',interpretation:null};
      await controller.inspectImportSource();
      nodes['import-workshop'].querySelectorAll=()=>[];
      nodes['import-workshop'].listeners.change({target:{dataset:{importRivers:''},value:CHOSEN}});
      await new Promise(resolve=>setImmediate(resolve));
      const accepted=await controller.applyTrace({data_url:'data:image/png;base64,TRACE',
        width:300,height:200,polygons:[{kind:'land',points:[[10,10],[290,10],[290,190]]}],
        counts:{land:1,water:0},land_share:.3});
      await new Promise(resolve=>setImmediate(resolve));
      process.stdout.write(JSON.stringify({accepted,sent:calls.at(-1).import_rivers,
        kept:state.terrainImportUpload.interpretation.import_rivers}));
    '''.replace("CHOSEN", json.dumps(chosen)))
    assert result["accepted"] is True
    assert result["sent"] == result["kept"] == chosen


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_drawing_can_be_followed_as_a_guide_between_generating_and_keeping():
    """The tester's middle ground: "uses the drawing as a reference".

    The third choice reads the drawing's heights (kind heightfield) and
    answers the interview's two height questions "guide", so the settings,
    the recipe's answers and the build all carry it; the strength slider
    writes only a setting; leaving the guide restores both fields.
    """
    result = _run("""
      const interview={questions:['land_heights','sea_floor'].map(id=>({id,title:id,
        default:'keep',options:[{id:'keep',settings:{}},
          {id:'picture',settings:{}},{id:'guide',settings:{}},{id:'generated',settings:{}}]}))};
      const controller=workshopModule.create({...base,
        interview:require(INTERVIEW),
        fetch:async(url,options)=>{
          if(url.endsWith('/limits')) return {ok:true,json:async()=>({})};
          const sent=JSON.parse(options.body);calls.push(sent);
          return {ok:true,json:async()=>({using_kind:sent.kind||'heightfield',
            sea_level:.5,detected:{kind:'heightfield'},interview,
            after:{land_share:.3,landmasses:1},applied:sent.operations})};}});
      controller.init();
      state.settingsBaseline.terrain_land_heights='auto';
      state.settingsBaseline.terrain_sea_floor='auto';
      state.settingsBaseline.terrain_guide_strength=0.5;
      controller.applyDrawing({name:'drawn.png',data_url:'data:image/png;base64,DRAWING',
        land_share:.3,width:300,height:200,highest:.8,tools:['raise'],strokes:2});
      await new Promise(resolve=>setImmediate(resolve));
      const panel=nodes['import-workshop'];
      const kept=panel.innerHTML;
      panel.listeners.change({target:{dataset:{importRelief:''},value:'guide'}});
      await new Promise(resolve=>setImmediate(resolve));
      const guided={kind:calls.at(-1).kind,
        land:state.settingsValues.terrain_land_heights,sea:state.settingsValues.terrain_sea_floor,
        answers:state.terrainImportUpload.interpretation.answers,html:panel.innerHTML,
        requests:calls.length};
      panel.listeners.input({target:{dataset:{importGuideStrength:''},value:'0.85',
        style:{setProperty(){}}}});
      const strength=state.settingsValues.terrain_guide_strength;
      await new Promise(resolve=>setImmediate(resolve));
      const afterStrength=calls.length;
      panel.listeners.change({target:{dataset:{importRelief:''},value:'heightfield'}});
      await new Promise(resolve=>setImmediate(resolve));
      const back={kind:calls.at(-1).kind,land:state.settingsValues.terrain_land_heights,
        sea:state.settingsValues.terrain_sea_floor,
        answers:state.terrainImportUpload.interpretation.answers};
      controller.dispose();
      process.stdout.write(JSON.stringify({kept,guided,strength,requests:guided.requests,
        afterStrength,back}));
    """.replace("INTERVIEW", json.dumps((WEB / "import-interview.js").as_posix())))
    assert '<option value="guide" ' in result["kept"] and 'data-i18n="Use my drawing as a guide">Use my drawing as a guide</option>' in result["kept"]
    order = [result["kept"].index(f'<option value="{value}"')
             for value in ("land-water", "guide", "heightfield")]
    assert order == sorted(order), "the guide sits between the two existing choices"
    guided = result["guided"]
    assert guided["kind"] == "heightfield"
    assert (guided["land"], guided["sea"]) == ("guide", "guide")
    assert guided["answers"] == {"land_heights": "guide", "sea_floor": "guide"}
    assert 'value="guide" selected' in guided["html"]
    assert "data-import-guide-strength" in guided["html"]
    assert "Loosely" in guided["html"] and "Closely" in guided["html"]
    assert result["strength"] == 0.85
    assert result["afterStrength"] == result["requests"], "the slider never re-reads the drawing"
    assert result["back"] == {"kind": "heightfield", "land": "auto", "sea": "auto", "answers": {}}


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_trace_midpoint_does_not_override_restored_heightfield_or_later_author_choices():
    result = _run("""
      const controller=workshopModule.create({...base,
        fetch:async(url,options)=>{
          if(url.endsWith('/limits')) return {ok:true,json:async()=>({})};
          const sent=JSON.parse(options.body);calls.push(sent);
          return {ok:true,json:async()=>({using_kind:sent.kind||'heightfield',
            sea_level:sent.sea_level,detected:{kind:sent.kind||'heightfield'},
            after:{land_share:.3,landmasses:1},applied:sent.operations})};}});
      controller.init();
      controller.restoreUpload({name:'heights.png',data_url:'data:image/png;base64,HEIGHTS',
        interpretation:{kind:'heightfield',sea_level:.19}});
      await new Promise(resolve=>setImmediate(resolve));
      const restored={kind:calls.at(-1).kind,sea:calls.at(-1).sea_level};
      const panel=nodes['import-workshop'];
      panel.listeners.input({target:{dataset:{importSea:''},value:'0.77'}});
      await controller.inspectImportSource();
      const heightChoice={kind:calls.at(-1).kind,sea:calls.at(-1).sea_level};
      panel.listeners.change({target:{dataset:{importRelief:''},value:'land-water'}});
      await new Promise(resolve=>setImmediate(resolve));
      const reliefChoice={kind:calls.at(-1).kind,sea:calls.at(-1).sea_level};
      const drawingAccepted=controller.applyDrawing({name:'drawn-heights.png',
        data_url:'data:image/png;base64,DRAWING',land_share:.3,width:300,height:200,
        highest:.8,tools:['raise'],strokes:2});
      await new Promise(resolve=>setImmediate(resolve));
      const drawing={kind:calls.at(-1).kind,sea:calls.at(-1).sea_level};
      panel.listeners.input({target:{dataset:{importSea:''},value:'0.63'}});
      await controller.inspectImportSource();
      const drawingChoice={kind:calls.at(-1).kind,sea:calls.at(-1).sea_level};
      controller.dispose();
      process.stdout.write(JSON.stringify({restored,heightChoice,reliefChoice,
        drawingAccepted,drawing,drawingChoice}));
    """)
    assert result["restored"] == {"kind": "heightfield", "sea": 0.19}
    assert result["heightChoice"] == {"kind": "heightfield", "sea": 0.77}
    assert result["reliefChoice"] == {"kind": "land-water", "sea": 0.77}
    assert result["drawingAccepted"] is True
    assert result["drawing"] == {"kind": "heightfield", "sea": 0.5}
    assert result["drawingChoice"] == {"kind": "heightfield", "sea": 0.63}


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_an_attached_map_can_be_dropped_from_the_panel_it_blocks_generation_in():
    """A map that outlived the world it was imported for has a way out.

    The only control that removed one used to live in the Advanced sidebar,
    which is hidden behind a view switch while the map review is on screen --
    the exact moment a blocked Generate sends an author here.
    """
    result = _run("""
      state.terrainImportUpload={name:'coast.png',size:1024,
        data_url:'data:image/png;base64,AAAA',interpretation:{confirmed:true}};
      const asked=[];const opened=[];let contracts=0;
      const controller=workshopModule.create({...base,
        requestConfirmation:options=>{asked.push(options);return true;},
        openAdvanced:()=>opened.push('advanced'),
        showMapReview:()=>opened.push('review'),
        hideMapReview:()=>opened.push('hidden'),
        continueToCreate:()=>opened.push('create'),
        renderCreateContract:()=>contracts++});
      controller.init();
      controller.renderImportWorkshop(nodes['import-workshop'],
        {using_kind:'land-water',after:{land_share:.4},detected:{}});
      const html=nodes['import-workshop'].innerHTML;
      const reviewed=controller.reviewMap();
      nodes['import-workshop'].listeners.click({target:{
        closest:selector=>selector==='[data-import-remove]' ? node('remove') : null}});
      await Promise.resolve();
      process.stdout.write(JSON.stringify({asked,opened,reviewed,contracts,
        remove:html.includes('data-import-remove'),
        upload:state.terrainImportUpload,
        status:nodes['terrain-heightfield-status'].textContent}));
    """)
    assert result["remove"] is True
    assert result["reviewed"] is True
    # Reviewing opens the workspace on the review; removing from there ends
    # the reason that workspace was open, so the author lands back in Create.
    assert result["opened"] == ["advanced", "review", "hidden", "create"]
    assert result["asked"][0]["title"] == "Remove the imported map?"
    assert result["asked"][0]["confirmLabel"] == "Remove map"
    assert result["upload"] is None
    assert result["status"] == ""
    # Create states which map its Generate button will build from, so every
    # arrival, confirmation and removal has to reach that row.
    assert result["contracts"] > 0


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_confirmation_is_explicit_and_updates_the_build_contract():
    result = _run("""
      state.terrainImportUpload={name:'coast.png',interpretation:{confirmed:false}};
      const readinessChanges=[];
      const controller=workshopModule.create({...base,renderCreateContract:()=>
        readinessChanges.push(Boolean(state.terrainImportUpload?.interpretation?.confirmed))});
      const button=node('confirm');
      controller.syncImportGenerateAvailability();
      const before=Boolean(state.terrainImportUpload.interpretation.confirmed);
      const confirmed=controller.confirmImport(button,nodes['import-workshop']);
      process.stdout.write(JSON.stringify({before,confirmed,
        interpretation:state.terrainImportUpload.interpretation,
        after:Boolean(state.terrainImportUpload.interpretation.confirmed),readinessChanges,
        button:{text:button.textContent,disabled:button.disabled},
        readiness:readiness.textContent,note:note.textContent,
        status:nodes['terrain-heightfield-status'].textContent,overrides}));
    """)
    assert result["before"] is False
    assert result["confirmed"] is True
    assert result["interpretation"]["confirmed"] is True
    assert result["after"] is True
    assert result["readinessChanges"][0] is False
    assert result["readinessChanges"][-1] is True
    assert result["button"] == {"text": "Coastline confirmed", "disabled": True}
    assert result["readiness"] == "Ready to generate"
    # The band's own "Ready to generate" says it; no second sentence.
    assert result["note"] == ""
    assert result["status"] == "coast.png · coastline confirmed"
    assert result["overrides"] == 1


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_confirming_the_coastline_is_the_way_on_to_build():
    """The review generates nothing itself: confirming its coastline is the
    step's answer, and Create's Build step holds Generate. Coming back to a
    confirmed coastline, the way on stands beside the confirmation, and it
    leaves only once the coastline is confirmed."""
    result = _run("""
      state.terrainImportUpload={name:'coast.png',interpretation:{confirmed:false}};
      let continued=0;
      const next=node('continue');next.hidden=true;next.disabled=true;
      const panel=nodes['import-workshop'];
      const query=panel.querySelector;
      panel.querySelector=selector=>selector==='[data-import-continue]'?next:query(selector);
      const controller=workshopModule.create({...base,continueToCreate:()=>continued++});
      controller.init();
      const click=()=>panel.listeners.click({target:{
        closest:selector=>selector==='[data-import-continue]' ? next : null}});
      click(); const before=continued;
      const waiting={hidden:next.hidden,disabled:next.disabled};
      controller.confirmImport(node('confirm'));
      click(); const after=continued;
      process.stdout.write(JSON.stringify({before,after,waiting,
        shown:{hidden:next.hidden,disabled:next.disabled}}));
    """)
    assert result["waiting"] == {"hidden": True, "disabled": True}
    assert result["before"] == 0
    assert result["shown"] == {"hidden": False, "disabled": False}
    assert result["after"] == 1


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_typed_share_of_the_planet_becomes_the_width_the_server_resolved():
    """The two size controls can never drift: the placement settles both."""
    result = _run("""
      state.terrainImportUpload={name:'coast.png',data_url:'data:image/png;base64,AAAA',
        interpretation:null};
      const response={using_kind:'land-water',after:{land_share:.2,landmasses:1},
        detected:{kind:'land-water'},
        placement:{enabled:true,imported_land_fraction:0.0403,
          requested_longitude_fraction:0.36,max_coverage_fraction:0.61,
          land_fraction_reach:[0.0008,0.115],
          ocean_trim:{applied:false,water_share:0.85,water_removed:0}}};
      const controller=workshopModule.create({...base,
        fetch:async(url,options)=>{calls.push(JSON.parse(options.body));
          return {ok:true,json:async()=>response};}});
      controller.init();
      const panel=nodes['import-workshop'];
      panel.listeners.change({target:{dataset:{importLandTarget:''},value:'4'}});
      await new Promise(resolve=>setImmediate(resolve));
      process.stdout.write(JSON.stringify({calls,
        interpretation:state.terrainImportUpload.interpretation}));
    """)
    assert result["calls"][-1]["target_land_fraction"] == pytest.approx(0.04)
    # The width the server reached is adopted, and the target does not linger.
    assert result["interpretation"]["coverage_fraction"] == 0.36
    assert "target_land_fraction" not in result["interpretation"]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_ocean_trim_travels_with_the_confirmed_interpretation():
    result = _run("""
      state.terrainImportUpload={name:'coast.png',data_url:'data:image/png;base64,AAAA',
        interpretation:null};
      const response={using_kind:'land-water',after:{land_share:.2,landmasses:1},
        detected:{kind:'land-water'},
        placement:{enabled:true,imported_land_fraction:0.34,
          requested_longitude_fraction:0.5,max_coverage_fraction:0.5,
          land_fraction_reach:[0.004,0.34],
          ocean_trim:{applied:true,water_share:0.85,water_removed:0.95}}};
      const controller=workshopModule.create({...base,
        fetch:async(url,options)=>{calls.push(JSON.parse(options.body));
          return {ok:true,json:async()=>response};}});
      controller.init();
      const panel=nodes['import-workshop'];
      panel.listeners.change({target:{dataset:{importOceanMargin:''},value:'0'}});
      await new Promise(resolve=>setImmediate(resolve));
      const trimmed=state.terrainImportUpload.interpretation;
      controller.restoreUpload({name:'recipe.png',data_url:'data:image/png;base64,AAAA',
        interpretation:{...trimmed}});
      await controller.inspectImportSource();
      process.stdout.write(JSON.stringify({calls,
        interpretation:state.terrainImportUpload.interpretation}));
    """)
    assert result["calls"][0]["ocean_margin"] == 0
    assert result["interpretation"]["ocean_margin"] == 0
    # A recipe carrying the trim re-asks for exactly the same trim.
    assert result["calls"][-1]["ocean_margin"] == 0


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_choosing_who_puts_the_rivers_travels_to_generation():
    """Three answers, one of which is not "off": both river readings repair
    the coastline, so the only thing that changes is who decides the rivers."""
    result = _run("""
      state.terrainImportUpload={name:'coast.png',data_url:'data:image/png;base64,AAAA',
        interpretation:null};
      const response={using_kind:'land-water',after:{land_share:.4,landmasses:1},
        detected:{kind:'land-water'},
        map_rivers:{mode:'author',enabled:true,forced:true,count:3,rivers:[],
          overlay_data_url:'data:image/png;base64,CCCC'}};
      const controller=workshopModule.create({...base,
        fetch:async(url,options)=>{calls.push(JSON.parse(options.body));
          return {ok:true,json:async()=>response};}});
      controller.init();
      await controller.inspectImportSource();
      const panel=nodes['import-workshop'];
      const sent=[];
      for (const mode of ['generated','water','author']) {
        panel.listeners.change({target:{dataset:{importRivers:''},value:mode,
          checked:true},});
        await new Promise(resolve=>setImmediate(resolve));
        sent.push(calls[calls.length-1].import_rivers);
      }
      const interpretation=state.terrainImportUpload.interpretation;
      controller.restoreUpload({name:'recipe.png',data_url:'data:image/png;base64,AAAA',
        interpretation:{...interpretation, import_rivers:'generated'}});
      await controller.inspectImportSource();
      process.stdout.write(JSON.stringify({first:calls[0].import_rivers,sent,
        restored:calls[calls.length-1].import_rivers,
        interpretation:state.terrainImportUpload.interpretation}));
    """)
    # Unanswered until the author picks, so the reading's confidence decides
    # whether the water is kept as water (33335659).
    assert result["first"] == "auto"
    assert result["sent"] == ["generated", "water", "author"]
    # A recipe that chose the simulation's rivers re-asks for exactly that.
    assert result["restored"] == "generated"
    assert result["interpretation"]["import_rivers"] == "generated"


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_recipe_restores_full_image_choice_through_reinspection():
    result = _run("""
      const response={using_kind:'colour-map',after:{land_share:.4,landmasses:2},
        detected:{kind:'colour-map'},source:{frame:{applied:false}},
        preview_data_url:'data:image/png;base64,BBBB'};
      const controller=workshopModule.create({...base,
        fetch:async(url,options)=>{calls.push(JSON.parse(options.body));
          return {ok:true,json:async()=>response};}});
      controller.restoreUpload({name:'painted.png',data_url:'data:image/png;base64,AAAA',
        interpretation:{kind:'colour-map',crop_frame:false}});
      await controller.inspectImportSource();
      process.stdout.write(JSON.stringify({calls,
        interpretation:state.terrainImportUpload.interpretation,
        original:original.src,html:nodes['import-workshop'].innerHTML}));
    """)
    assert result["calls"] and all(call["crop_frame"] is False for call in result["calls"])
    assert result["interpretation"]["crop_frame"] is False
    assert result["interpretation"]["confirmed"] is False
    assert result["original"] == "data:image/png;base64,AAAA"


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_superseded_inspection_cannot_write_into_a_new_upload():
    result = _run("""
      let release;const pending=new Promise(resolve=>release=resolve);
      const first={name:'first.png',data_url:'data:first',interpretation:null};
      state.terrainImportUpload=first;
      const controller=workshopModule.create({...base,
        fetch:async()=>{await pending;return {ok:true,json:async()=>({using_kind:'heightfield',
          preview_data_url:'data:preview',detected:{},after:{land_share:.5}})};}});
      const inspection=controller.inspectImportSource();
      const second={name:'second.png',data_url:'data:second',interpretation:null};
      state.terrainImportUpload=second;release();const applied=await inspection;
      process.stdout.write(JSON.stringify({applied,first:first.interpretation,
        second:second.interpretation,status:nodes['terrain-heightfield-status'].textContent}));
    """)
    assert result == {"applied": False, "first": None, "second": None,
                      "status": ""}


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_file_limits_clear_and_listener_disposal_are_one_lifecycle():
    result = _run("""
      const controller=workshopModule.create(base);const initialized=controller.init();
      nodes['terrain-heightfield-file'].value='chosen';
      const tooLarge=controller.readImportFile({name:'huge.png',size:controller.maxSourceBytes+1});
      const largeStatus=nodes['terrain-heightfield-status'].textContent;
      const accepted=controller.readImportFile({name:'small.png',size:1024});
      await Promise.resolve();
      nodes['import-workshop'].listeners.input({target:{dataset:{importSea:''},value:'0.3'}});
      // The reading's own clock ticks each second beside the debounce.
      const timerDelay=[...timers.values()].map(timer=>timer.delay).find(delay=>delay!==1000);
      controller.clearTerrainImport();controller.dispose();
      process.stdout.write(JSON.stringify({initialized,tooLarge,largeStatus,accepted,
        upload:state.terrainImportUpload,input:nodes['terrain-heightfield-file'].value,
        status:nodes['terrain-heightfield-status'].textContent,
        clearHidden:nodes['btn-clear-heightfield'].classList.contains('hidden'),
        timerDelay,timers:timers.size,listeners:Object.values(nodes)
          .reduce((count,current)=>count+Object.keys(current.listeners).length,0)}));
    """)
    assert result["initialized"] is True
    assert result["tooLarge"] is False
    assert result["largeStatus"] == \
        "That file is larger than the current 24 MB limit."
    assert result["accepted"] is True
    assert result["upload"] is None
    assert result["input"] == ""
    assert result["status"] == ""
    assert result["clearHidden"] is True
    assert result["timerDelay"] == 250
    assert result["timers"] == 0
    assert result["listeners"] == 0


@pytest.mark.skipif(not NODE, reason="node is required")
def test_larger_rebuild_picker_allowance_keeps_the_image_limit():
    result = _run("""
      const controller=workshopModule.create({...base,fetch:async()=>({ok:true,json:async()=>({
        source_bytes:24*1024**2, source_mb:24, rebuild_source_bytes:1152*1024**2})})});
      controller.init();await controller.loadImportLimits();
      const image=controller.readImportFile({name:'large.png',size:300*1024**2});
      const rebuild=controller.readImportFile({name:'world.NPZ',size:300*1024**2});
      controller.dispose();process.stdout.write(JSON.stringify({image,rebuild}));
    """)
    assert result == {'image': False, 'rebuild': True}


def test_app_commands_use_injected_controllers():
    from app_composition_probe import assert_app_commands
    assert_app_commands('create-drawing', 'importWorkshopDomain', [
        ('resetImportCleanup', 'resetImportCleanup', []),
        ('syncImportGenerateAvailability', 'syncImportGenerateAvailability', []),
        ('importOperations', 'importOperations', []),
        ('inspectImportSource', 'inspectImportSource', []),
        ('renderImportWorkshop', 'renderImportWorkshop', ['sample-panel', {'id': 'world-a', 'name': 'World A', 'seed': 17}]),
        ('setupImportWorkshop', 'init', []),
    ])
    assert_app_commands('create-routing', 'importWorkshopDomain', [
        ('clearTerrainImport', 'clearTerrainImport', []),
    ])


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_cartovox_heightmap_brings_its_own_region_or_world_shape():
    result = _run("""
      const sent=[];
      const answer=extent=>({using_kind:'elevation-metres',preview_data_url:'',
        detected:{kind:'elevation-metres',confidence:1,reason:''},world_extent:extent,
        recommended_outcome:'as_supplied',outcomes:[{id:'as_supplied',available:true}],
        after:{land_share:.3,landmasses:1},applied:[]});
      const read=async extent=>{
        state.terrainImportUpload={name:'h.png',size:1024,data_url:'data:image/png;base64,AAAA',interpretation:null};
        const controller=workshopModule.create({...base,
          fetch:async(url,options)=>{sent.push(JSON.parse(options.body).shape||'');
            return {ok:true,json:async()=>answer(extent)}}});
        controller.init();
        await controller.inspectImportSource();
        await controller.whenSettled();
        return state.terrainImportUpload.interpretation;
      };
      const region=await read({suggested:'region-world',region_world:{size:'custom',width:806.4,
        height:409.6,unit:'km',latitude_band:'temperate'},reason:''});
      const flat=await read({suggested:'planet',shape:'flat',reason:''});
      const part=await read({suggested:'region',reason:''});
      process.stdout.write(JSON.stringify({region,flat,part,sent}));
    """)
    assert result["region"]["region_world"]["width"] == 806.4
    assert result["region"]["complete_world"] is False
    assert result["flat"]["shape"] == "flat"
    assert result["sent"] == ["", "", "flat", ""], "a sheet is read again on its own surface"
    assert result["part"]["complete_world"] is True


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_reader_suggests_region_or_planet_and_the_author_has_the_last_word():
    result = _run("""
      state.terrainImportUpload={name:'isle.png',size:1024,
        data_url:'data:image/png;base64,AAAA',interpretation:null};
      const response={using_kind:'colour-map',preview_data_url:'data:image/png;base64,BBBB',
        detected:{kind:'colour-map',confidence:.9,reason:'edge ocean'},
        world_extent:{suggested:'region',reason:'The land sits inside the picture with water all round it.'},
        after:{land_share:.3,landmasses:1},applied:[]};
      const controller=workshopModule.create({...base,
        fetch:async()=>({ok:true,json:async()=>response})});
      controller.init();
      await controller.inspectImportSource();
      const first={complete:state.terrainImportUpload.interpretation.complete_world,
        latitude:state.terrainImportUpload.interpretation.centre_latitude,
        html:nodes['import-workshop'].innerHTML};
      // The author says planet; a redraw must not overturn that.
      const panel=nodes['import-workshop'];
      panel.querySelectorAll=()=>[];
      panel.listeners.change({target:{dataset:{importExtent:''},value:'planet',closest:()=>null}});
      await controller.inspectImportSource();
      const afterChoice=state.terrainImportUpload.interpretation.complete_world;
      panel.listeners.change({target:{dataset:{importExtent:''},value:'region',closest:()=>null}});
      panel.listeners.input({target:{dataset:{importLatitude:''},value:'45'}});
      await controller.inspectImportSource();
      process.stdout.write(JSON.stringify({first,afterChoice,
        final:state.terrainImportUpload.interpretation,overrides}));
    """)
    assert result["first"]["complete"] is True, "a lone continent is suggested as a region"
    assert result["first"]["latitude"] == 0
    assert "What does this map show?" in result["first"]["html"]
    assert "water all round it" in result["first"]["html"]
    assert 'value="region" data-import-extent' in result["first"]["html"]
    assert result["afterChoice"] is False
    assert result["final"]["complete_world"] is True
    assert result["final"]["centre_latitude"] == 45


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_blank_canvas_keeps_its_coastline_frame_and_names_both_land_shares():
    result = _run("""
      const response={using_kind:'heightfield',sea_level:.5,detected:{kind:'heightfield'},preview_data_url:'data:image/png;base64,COAST',
        placement:{preview_data_url:'data:image/png;base64,PLACED',imported_land_fraction:.1577},
        world_extent:{suggested:'region',reason:'The land sits inside the picture with water all round it.'},
        after:{land_share:.112,landmasses:1},applied:[]};
      const controller=workshopModule.create({...base,
        fetch:async()=>({ok:true,json:async()=>response})});
      controller.init();
      controller.applyDrawing({name:'drawn.png',data_url:'data:image/png;base64,DRAWING',
        land_share:.112,width:1024,height:512});
      const ok = await controller.whenSettled();
      process.stdout.write(JSON.stringify({ok,html:nodes['import-workshop'].innerHTML,
        status:nodes['terrain-heightfield-status'].textContent,
        complete:state.terrainImportUpload.interpretation?.complete_world}));
    """)
    assert result["ok"], result["status"]
    assert result["complete"] is False
    assert 'src="data:image/png;base64,COAST"' in result["html"]
    assert 'src="data:image/png;base64,PLACED"' in result["html"]
    assert 'data-drawn-coast-preview' in result["html"]
    assert '11.2% of the picture and 15.8% of the globe' in result["html"]
    assert 'The drawing canvas spans the whole planet, from pole to pole.' in result["html"]
    assert 'water all round it' not in result["html"]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_author_chooses_what_they_want_from_the_map_and_it_travels():
    """D-5: the outcomes the file can have are offered; one it cannot have is
    shown with its reason and cannot be chosen; the choice rides the
    confirmed interpretation and survives a recipe."""
    result = _run("""
      state.terrainImportUpload={name:'heights.png',data_url:'data:image/png;base64,AAAA',
        interpretation:null};
      const outcomes=[
        {id:'reconstruct',label:'Rebuild a world from my map',available:true,note:'Rebuilt.'},
        {id:'as_supplied',label:'Keep my land and heights as they are',available:true,note:'Kept.'},
        {id:'picture',label:'Keep my picture as the map',available:true,note:'Picture.'},
        {id:'project',label:"Import the project's own places",available:false,
         note:'Places.',reason:'Only a project file carries places.'}];
      const response={using_kind:'heightfield',after:{land_share:.4,landmasses:1},
        detected:{kind:'heightfield'},outcomes};
      const controller=workshopModule.create({...base,
        fetch:async(url,options)=>{calls.push(JSON.parse(options.body));
          return {ok:true,json:async()=>response};}});
      controller.init();
      await controller.inspectImportSource();
      const panel=nodes['import-workshop'];
      const html=panel.innerHTML;
      const first=state.terrainImportUpload.interpretation.outcome;
      state.terrainImportUpload.interpretation.confirmed=true;
      panel.listeners.change({target:{dataset:{importOutcome:''},value:'as_supplied'}});
      const chosen=state.terrainImportUpload.interpretation.outcome;
      const stillConfirmed=state.terrainImportUpload.interpretation.confirmed;
      panel.listeners.change({target:{dataset:{importOutcome:''},value:'project'}});
      const refused=state.terrainImportUpload.interpretation.outcome;
      controller.restoreUpload({name:'recipe.png',data_url:'data:image/png;base64,AAAA',
        interpretation:{kind:'heightfield',outcome:'as_supplied'}});
      await controller.inspectImportSource();
      const restored=state.terrainImportUpload.interpretation.outcome;
      controller.restoreUpload({name:'recipe.png',data_url:'data:image/png;base64,AAAA',
        interpretation:{kind:'heightfield',outcome:'project'}});
      await controller.inspectImportSource();
      process.stdout.write(JSON.stringify({html,first,chosen,stillConfirmed,refused,restored,
        unavailable:state.terrainImportUpload.interpretation.outcome}));
    """)
    assert "What do you want from this map?" in result["html"]
    assert 'value="project"' in result["html"] and "Only a project file carries places." in result["html"]
    assert result["html"].count("data-import-outcome ") == 4
    assert result["first"] == "reconstruct"
    assert result["chosen"] == "as_supplied" and result["stillConfirmed"] is True
    assert result["refused"] == "reconstruct"
    assert result["restored"] == "as_supplied"
    assert result["unavailable"] == "reconstruct"


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_review_is_four_pages_each_saying_what_it_decides():
    """Tester, Delta V8: too much under one unassuming "Confirm coastline"
    header. The review is four pages now, each element marked with the page
    it belongs to, each page with its title, its purpose and what happens
    there and next; and the confirmation lives on the coastline's page."""
    result = _run("""
      state.terrainImportUpload={name:'coast.png',data_url:'data:image/png;base64,AAAA',
        interpretation:null};
      const response={using_kind:'land-water',after:{land_share:.3,landmasses:2},
        detected:{kind:'land-water'},placement:{enabled:true,imported_land_fraction:.2,
          preview_data_url:'data:image/png;base64,PPPP'},
        world_extent:{suggested:'planet',reason:'Land runs to the edge.'}};
      const controller=workshopModule.create({...base,
        fetch:async()=>({ok:true,json:async()=>response})});
      await controller.inspectImportSource();
      process.stdout.write(JSON.stringify({html:nodes['import-workshop'].innerHTML}));
    """)
    html = result["html"]
    for page, title in (("review", "Check the coastline"), ("placement", "Place it on the planet"),
                        ("guides", "Add guide layers"), ("details", "Your map's details")):
        assert f'<div class="import-review-layout import-page" data-import-page="{page}">' in html
        assert f'data-import-page-title="{page}" tabindex="-1">{title}</h5>' in html
    assert "Nothing is simulated yet." in html and "nothing is simulated until Build." in html
    placement = html[html.index('import-page" data-import-page="placement">'):
                     html.index('import-page" data-import-page="guides">')]
    assert "data-import-extent-field" in placement and "data-import-world-share" in placement
    assert 'data-confirm-import data-import-page="review"' in html
    assert "data-import-next" in html and "data-import-continue hidden disabled" in html


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
@pytest.mark.parametrize("target,webgl,offered", [
    ("{}", True, True),
    ("{complete_world:true}", True, True),
    ("{}", False, False),
    ("{shape:'disc'}", True, False),
    ("{shape:'torus'}", True, False),
    ("{region_world:{size:'custom',width:50,height:50,unit:'mi'}}", True, False),
])
def test_the_review_offers_a_globe_only_where_the_world_is_one(target, webgl, offered):
    result = _run(f"""
      const response={{using_kind:'land-water',after:{{land_share:.3,landmasses:2}},
        detected:{{kind:'land-water'}},placement:{{enabled:false,imported_land_fraction:.2,
          preview_data_url:'data:image/png;base64,PPPP',globe_data_url:'data:image/png;base64,GGGG'}},
        world_extent:{{suggested:'planet',reason:'Land runs to the edge.'}}}};
      const controller=workshopModule.create({{...base,globe:{{supported:()=>{json.dumps(webgl)}}},
        fetch:async()=>({{ok:true,json:async()=>response}})}});
      controller.restoreUpload({{name:'coast.png',data_url:'data:image/png;base64,AAAA',
        interpretation:{{kind:'land-water',confirmed:false,...{target}}}}});
      await controller.whenSettled();
      process.stdout.write(JSON.stringify({{html:nodes['import-workshop'].innerHTML}}));
    """)
    assert "Check the coastline" in result["html"]
    assert ('data-import-preview-show="globe"' in result["html"]) is offered
    assert ("data-import-globe hidden" in result["html"]) is offered


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_placing_the_map_keeps_the_confirmation_and_rereading_the_coastline_says_why():
    """A confirmed coastline is not silently lost on a later page: placing it
    on the planet keeps the confirmation; a change that reads land and sea
    again drops it and the review says which change did."""
    result = _run("""
      state.terrainImportUpload={name:'coast.png',data_url:'data:image/png;base64,AAAA',
        interpretation:null};
      const response={using_kind:'land-water',after:{land_share:.3,landmasses:2},
        detected:{kind:'land-water'},placement:{enabled:true,imported_land_fraction:.2,
          requested_longitude_fraction:.5}};
      const confirmedCalls=[];
      const controller=workshopModule.create({...base,
        onCoastlineConfirmed:()=>confirmedCalls.push(1),
        fetch:async()=>({ok:true,json:async()=>response})});
      controller.init();
      await controller.inspectImportSource();
      const panel=nodes['import-workshop'];
      const button=node('confirm');
      panel.querySelector=selector=>selector==='[data-confirm-import]'?button:null;
      panel.listeners.click({target:{closest:selector=>selector==='[data-confirm-import]'?button:null}});
      const confirmed=state.terrainImportUpload.interpretation.confirmed;
      panel.listeners.change({target:{dataset:{importCoverage:''},value:'0.5'}});
      const pending=state.terrainImportUpload.confirm_pending;
      await controller.whenSettled();
      const placed=state.terrainImportUpload.interpretation.confirmed;
      panel.listeners.change({target:{dataset:{importKind:''},value:'colour-map'}});
      await controller.whenSettled();
      process.stdout.write(JSON.stringify({confirmed,pending,placed,confirmedCalls,
        after:state.terrainImportUpload.interpretation.confirmed,
        lost:state.terrainImportUpload.confirmation_lost,
        html:panel.innerHTML}));
    """)
    assert result["confirmed"] is True and result["confirmedCalls"] == [1]
    assert result["pending"] is True, "Build stays open while the placement is read"
    assert result["placed"] is True
    assert result["after"] is False
    assert result["lost"] == "how the map is read"
    assert ("Your change to how the map is read re-read the coastline, so it needs "
            "confirming again before Build.") in result["html"]
    assert "data-import-reconfirm" in result["html"]
    assert "Changed: how the map is read · confirm again" in result["html"]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_each_guide_card_says_what_was_read_or_why_not():
    """The card, not a status line on a page that is not on screen, says
    what happened: the file, its size and pixels, what it was read as, the
    zones it carries, a picture of the reading -- or the reason."""
    result = _run("""
      state.terrainImportUpload={name:'coast.png',data_url:'data:image/png;base64,AAAA',
        interpretation:null,guides:{follow_biomes:true,
          koppen:{name:'zones.png',size:9216,data_url:'data:image/png;base64,KKKK'},
          height:{name:'flat.png',size:100,data_url:'data:image/png;base64,HHHH'}}};
      const response={using_kind:'land-water',after:{land_share:.3,landmasses:2},
        detected:{kind:'land-water'},
        guides:{follow_biomes:true,summary:'Cover follows the Köppen zones of zones.png.',
          layers:{koppen:{filename:'zones.png',file_bytes:9216,shape:[720,1440],
            summary:'Read 2 Köppen zones: BWh 60%, Cfb 38%; 2% not recognised.',
            codes:[{code:'BWh',hex:'#ff0000',share_of_land:.6},{code:'Cfb',hex:'#64ff50',share_of_land:.38}],
            preview_data_url:'data:image/png;base64,ZZZZ',notes:[]}},
          errors:{height:'The height guide is one flat tone over your land.'}}};
      const controller=workshopModule.create({...base,
        fetch:async(url,options)=>{calls.push(url);return {ok:true,json:async()=>response};}});
      await controller.inspectImportSource();
      process.stdout.write(JSON.stringify({html:nodes['import-workshop'].innerHTML,calls,
        count:controller.guideCount()}));
    """)
    html = result["html"]
    koppen = html[html.index('data-import-guide-row="koppen"'):html.index('data-import-guide-row="biome"')]
    assert 'data-guide-state="read"' in koppen
    assert "<b data-i18n=\"Added\">Added</b> zones.png · 9 KB · 1,440 × 720 px" in koppen
    assert "Read 2 Köppen zones: BWh 60%, Cfb 38%; 2% not recognised." in koppen
    assert 'src="data:image/png;base64,ZZZZ"' in koppen
    assert 'role="status"' in koppen
    height = html[html.index('data-import-guide-row="height"'):html.index('data-import-guide-row="koppen"')]
    assert 'data-guide-state="error"' in height and "one flat tone" in height
    assert 'class="workshop-warn import-guide-status is-error" data-import-guide-status role="status"' in height
    # How each kind is read is on the page before anything is chosen.
    assert "How each guide is read" in html
    assert "Matched, not guessed:" in html and "Grey tones:" in html
    assert 'data-import-key-download="koppen" data-key-format="png"' in html
    assert "Follow the Köppen map" in html
    assert result["count"] == 2
    assert "/api/import-workshop/guide-keys" in result["calls"]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_guide_reads_into_its_own_card_and_one_cover_map_replaces_the_other():
    result = _run("""
      state.terrainImportUpload={name:'coast.png',data_url:'data:image/png;base64,AAAA',
        interpretation:null,guides:{follow_biomes:true,
          biome:{name:'painted.png',size:10,data_url:'data:image/png;base64,BBBB'}}};
      const statusHtml=[];
      const card={dataset:{},querySelector:()=>({set outerHTML(value){statusHtml.push(value);}})};
      nodes['import-workshop'].querySelector=selector=>
        selector==='[data-import-guide-row="koppen"]'?card:null;
      let release;const pending=new Promise(resolve=>release=resolve);
      const controller=workshopModule.create({...base,
        fetch:async()=>{await pending;return {ok:true,json:async()=>({using_kind:'land-water',
          after:{land_share:.3},detected:{}})};}});
      const read=controller.readGuideFile('koppen',{name:'zones.png',size:2048});
      const guides=Object.keys(state.terrainImportUpload.guides).sort();
      const reading=statusHtml.at(-1);
      release();await controller.whenSettled();
      process.stdout.write(JSON.stringify({read,guides,reading,cardState:card.dataset.guideState,
        html:nodes['import-workshop'].innerHTML}));
    """)
    assert result["read"] is True
    assert result["guides"] == ["follow_biomes", "koppen"]
    assert "Reading zones.png…" in result["reading"] and 'role="status"' in result["reading"]
    assert result["cardState"] == "reading"
    assert ("Removed painted.png: the Köppen map you added says what grows where now."
            in result["html"])


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_undo_steps_back_through_the_readings_one_at_a_time():
    result = _run('''
      const controller=workshopModule.create({...base,
        fetch:async(url,options)=>{
          if(url.endsWith('/limits')) return {ok:true,json:async()=>({})};
          const sent=JSON.parse(options.body);calls.push(sent);
          return {ok:true,json:async()=>({using_kind:'colour-map',detected:{kind:'colour-map'},
            after:{land_share:.3,landmasses:2},applied:[]})};}});
      controller.init();
      state.terrainImportUpload={name:'painted.png',size:1024,
        data_url:'data:image/png;base64,AAAA',interpretation:null};
      await controller.inspectImportSource();
      const offeredFirst=nodes['import-workshop'].innerHTML.includes('data-import-undo');
      nodes['import-workshop'].querySelectorAll=()=>[];
      const panel=nodes['import-workshop'];
      panel.listeners.change({target:{dataset:{importClass:'3'},value:'forest'}});
      await controller.inspectImportSource();
      panel.listeners.change({target:{dataset:{importSpeckSize:''},value:'256'}});
      await new Promise(resolve=>setImmediate(resolve));
      const offered=panel.innerHTML.includes('data-import-undo');
      const click=selector=>panel.listeners.click({target:{
        closest:wanted=>wanted===selector ? node('button') : null}});
      click('[data-import-undo]');
      await new Promise(resolve=>setImmediate(resolve));
      const once=calls.at(-1);
      click('[data-import-undo]');
      await new Promise(resolve=>setImmediate(resolve));
      const twice=calls.at(-1);
      process.stdout.write(JSON.stringify({offeredFirst,offered,
        once:{legend:once.legend,ops:once.operations},
        twice:{legend:twice.legend,ops:twice.operations}}));
    ''')
    assert result["offeredFirst"] is False and result["offered"] is True
    assert result["once"] == {"legend": [{"cluster": 3, "class": "forest"}],
                              "ops": [{"op": "despeckle", "min_cells": 8}]}
    assert result["twice"] == {"legend": [], "ops": [{"op": "despeckle", "min_cells": 8}]}


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
@pytest.mark.parametrize("share,held", [(0.0, True), (1.0, True), (0.3, False)])
def test_a_sheet_of_one_side_is_held_at_the_coastline(share, held):
    result = _run('''
      const controller=workshopModule.create({...base,
        fetch:async()=>({ok:true,json:async()=>({using_kind:'land-water',
          detected:{kind:'land-water'},after:{land_share:SHARE,landmasses:0},applied:[]})})});
      state.terrainImportUpload={name:'sea.png',size:1024,
        data_url:'data:image/png;base64,AAAA',interpretation:null};
      await controller.inspectImportSource();
      const html=nodes['import-workshop'].innerHTML;
      const button=html.match(/<button[^>]*data-confirm-import[^>]*>/)[0];
      process.stdout.write(JSON.stringify({disabled:/\\bdisabled\\b/.test(button),
        swap:html.includes('data-import-swap-sides')}));
    '''.replace("SHARE", json.dumps(share)))
    assert result == {"disabled": held, "swap": held}


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
@pytest.mark.parametrize("kind,method,shown", [
    ("heightfield", "stated", True), ("heightfield", "tone gap", False),
    ("colour-map", "stated", False)])
def test_a_guessed_water_line_opens_its_control(kind, method, shown):
    result = _run('''
      state.settingsValues={};state.settingsBaseline={};
      const controller=workshopModule.create({...base,
        fetch:async()=>({ok:true,json:async()=>({using_kind:KIND,sea_level:.5,
          sea_level_source:{method:METHOD,detail:'read'},
          detected:{kind:KIND},after:{land_share:.4,landmasses:3},applied:[]})})});
      state.terrainImportUpload={name:'terrain.png',size:1024,
        data_url:'data:image/png;base64,AAAA',interpretation:null};
      await controller.inspectImportSource();
      const html=nodes['import-workshop'].innerHTML;
      process.stdout.write(JSON.stringify({hint:html.includes('data-import-water-guess'),
        open:/<details class="import-corrections" open/.test(html)}));
    '''.replace("KIND", json.dumps(kind)).replace("METHOD", json.dumps(method)))
    assert result == {"hint": shown, "open": shown}


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_island_size_to_clear_travels_with_the_reading():
    result = _run('''
      const controller=workshopModule.create({...base,
        fetch:async(url,options)=>{
          if(url.endsWith('/limits')) return {ok:true,json:async()=>({})};
          const sent=JSON.parse(options.body);calls.push(sent);
          return {ok:true,json:async()=>({using_kind:'land-water',detected:{kind:'land-water'},
            after:{land_share:.2,landmasses:341},applied:[]})};}});
      controller.init();
      state.terrainImportUpload={name:'scatter.png',size:1024,
        data_url:'data:image/png;base64,AAAA',interpretation:null};
      await controller.inspectImportSource();
      const offered=nodes['import-workshop'].innerHTML.includes('data-import-speck-size');
      nodes['import-workshop'].querySelectorAll=()=>[];
      nodes['import-workshop'].listeners.change({target:{dataset:{importSpeckSize:''},value:'256'}});
      await new Promise(resolve=>setImmediate(resolve));
      process.stdout.write(JSON.stringify({offered,
        first:calls[0].operations,last:calls.at(-1).operations}));
    ''')
    assert result["offered"] is True
    assert result["first"] == [{"op": "despeckle", "min_cells": 8}]
    assert result["last"] == [{"op": "despeckle", "min_cells": 256}]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_refused_file_says_the_limit_why_and_what_to_do():
    """On a 13.6 GB-free drive the limit is 70 MB: the refusal says so, says
    it is 0.5% of the free space where the worlds are, and the way on."""
    mb = 1024 * 1024
    result = _run(f"""
      const report={{source_bytes:{70 * mb},source_mb:70,rebuild_source_bytes:{70 * mb},
        free_disk_bytes:{int(13.6 * 1024 ** 3)},maximum_source_bytes:{2048 * mb},
        maximum_rebuild_source_bytes:{3072 * mb}}};
      const controller=workshopModule.create({{...base,
        fetch:async()=>({{ok:true,json:async()=>report}})}});
      const loaded=await controller.loadImportLimits();
      const refused=controller.readImportFile({{name:'large-coast.png',size:{81 * mb}}});
      const disk=nodes['terrain-heightfield-status'].textContent;
      Object.assign(report,{{source_bytes:{2048 * mb},source_mb:2048,rebuild_source_bytes:{3072 * mb}}});
      await controller.loadImportLimits();
      controller.readImportFile({{name:'huge.png',size:{2049 * mb}}});
      const largest=nodes['terrain-heightfield-status'].textContent;
      controller.dispose();
      process.stdout.write(JSON.stringify({{loaded,refused,disk,largest}}));
    """)
    assert result["loaded"] is True
    assert result["refused"] is False
    assert result["disk"] == (
        "That file is larger than the current 70 MB limit. The limit is 0.5% "
        "of the free space on the drive that holds your worlds, which has "
        "13.6 GB free. To import a bigger map, free some space on that drive, "
        "or move your worlds to a larger drive with Change save folder in App "
        "settings.")
    assert result["largest"] == (
        "That file is larger than the current 2048 MB limit. That is the "
        "largest map file CartoVox takes. Save the map at a smaller size and "
        "try again.")


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_legend_row_is_its_colour_not_its_cluster_number():
    """Naming a colour Water moves the coastline and the land's clusters
    renumber; the next colour named under the same number is a different
    colour and must not replace the first. Old recipes keep their numbers."""
    result = _run("""
      const controller=workshopModule.create({...base,
        fetch:async(url,options)=>{
          if(url.endsWith('/limits')) return {ok:true,json:async()=>({})};
          calls.push(JSON.parse(options.body));
          return {ok:true,json:async()=>({using_kind:'colour-map',detected:{kind:'colour-map'},
            after:{land_share:.3,landmasses:2},applied:[]})};}});
      controller.init();
      state.terrainImportUpload={name:'ocean.png',size:1024,
        data_url:'data:image/png;base64,AAAA',interpretation:null};
      await controller.inspectImportSource();
      nodes['import-workshop'].querySelectorAll=()=>[];
      const panel=nodes['import-workshop'];
      panel.listeners.change({target:{dataset:{importClass:'18',importHex:'#020709'},value:'water'}});
      await controller.inspectImportSource();
      const named=calls.at(-1).legend;
      panel.listeners.change({target:{dataset:{importClass:'18',importHex:'#5C813B'},value:'forest'}});
      panel.listeners.change({target:{dataset:{importClass:'24',importHex:'#081b22',importSea:'true'},
        value:'water'}});
      await controller.inspectImportSource();
      const both=calls.at(-1).legend;
      controller.restoreUpload({name:'recipe.png',data_url:'data:image/png;base64,AAAA',
        interpretation:{legend:[{cluster:5,class:'forest'},{cluster:18,class:'water',hex:'#020709'}]}});
      await controller.inspectImportSource();
      process.stdout.write(JSON.stringify({named,both,restored:calls.at(-1).legend}));
    """)
    assert result["named"] == [{"cluster": 18, "class": "water", "hex": "#020709"}]
    assert result["both"] == [{"cluster": 18, "class": "water", "hex": "#020709"},
                              {"cluster": 18, "class": "forest", "hex": "#5c813b"},
                              {"cluster": 24, "class": "water", "hex": "#081b22", "sea": True}]
    assert result["restored"] == [{"cluster": 5, "class": "forest"},
                                  {"cluster": 18, "class": "water", "hex": "#020709"}]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_region_map_comes_back_as_that_region_and_a_white_sea_as_water():
    """A saved recipe forgot that the map was a region of a given size and
    brought it back as a whole planet."""
    result = _run("""
      const region={size:'custom',width:80,height:50,unit:'km',latitude_band:'cool'};
      const response={using_kind:'heightfield',after:{land_share:.4,landmasses:1},
        detected:{kind:'heightfield'},white_sea:true,
        world_extent:{suggested:'planet',aspect:{ratio:1.6}}};
      const controller=workshopModule.create({...base,
        fetch:async(url,options)=>{calls.push(JSON.parse(options.body));
          return {ok:true,json:async()=>response};}});
      controller.init();
      controller.restoreUpload({name:'recipe.png',data_url:'data:image/png;base64,AAAA',
        interpretation:{kind:'heightfield',sea_level:null,region_world:region,complete_world:true,
          operations:[{op:'white_sea'}]}});
      await controller.inspectImportSource();
      process.stdout.write(JSON.stringify({region,calls,
        interpretation:state.terrainImportUpload.interpretation}));
    """)
    read = result["interpretation"]
    assert read["region_world"] == result["region"] and read["complete_world"] is False
    # No water line in the recipe leaves the sheet's own setting, not zero.
    assert result["calls"][-1]["sea_level"] == 0.42
    assert result["calls"][-1]["operations"][0] == {"op": "white_sea"}
    assert read["operations"][0] == {"op": "white_sea"}

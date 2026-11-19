"""Executable lifecycle and stale-image contracts for map drawing detail."""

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
    module = (WEB / "map-detail.js").as_posix()
    source = textwrap.dedent(f"""
        const mapDetail = require({json.dumps(module)});
        function control(id) {{
          const listeners=new Map(),classes=new Set(),attrs=new Map();
          const copy={{textContent:''}};
          return {{id,textContent:'',title:'',hidden:false,value:'',disabled:false,
            dataset:{{}},options:[],naturalWidth:0,naturalHeight:0,currentSrc:'',
            listeners,copy,
            classList:{{add:name=>classes.add(name),remove:name=>classes.delete(name),
              contains:name=>classes.has(name),
              toggle(name,on){{if(on)classes.add(name);else classes.delete(name);}}}},
            addEventListener(name,handler){{
              if(!listeners.has(name)) listeners.set(name,new Set());
              listeners.get(name).add(handler);
            }},
            removeEventListener(name,handler){{listeners.get(name)?.delete(handler);}},
            setAttribute(name,value){{attrs.set(name,String(value));}},
            getAttribute(name){{return name==='src'?this.src||null:attrs.get(name)||null;}},
            removeAttribute(name){{attrs.delete(name);}},
            querySelector(selector){{return selector==='span'?copy:null;}},
          }};
        }}
        const activeMapImg=control('active-map-img');activeMapImg.src='/original.png';
        const select=control('map-detail-select');
        select.options=['auto','original','2','3','4'].map(value=>({{value,disabled:false}}));
        const badge=control('map-resolution-badge');
        const summary=control('map-resolution-summary');
        const explanation=control('map-resolution-explanation');
        const toggle=control('map-resolution-toggle');
        const viewport=control('map-viewport');viewport.clientWidth=900;
        const status=control('map-detail-status');
        const openLink=control('open');const downloadLink=control('download');
        const controls={{'map-resolution-toggle':toggle,'map-viewport':viewport}};
        const document={{body:{{dataset:{{worldState:'saved'}}}},
          getElementById:id=>controls[id]||null}};
        const elements={{activeMapImg,mapResolutionBadge:badge,
          mapResolutionSummary:summary,mapResolutionExplanation:explanation,
          mapDetailControl:control('detail-control'),mapDetailSelect:select,
          mapDetailStatus:status,btnOpenCurrentMap:openLink,
          btnDownloadCurrentMap:downloadLink}};
        const imageRequests=[];
        class Image {{
          constructor(){{imageRequests.push(this);this._src='';}}
          set src(value){{this._src=value;}}
          get src(){{return this._src;}}
        }}
        {script}
    """)
    result = subprocess.run(
        [NODE, "-e", source], capture_output=True, text=True, timeout=60)
    if result.returncode != 0:
        raise AssertionError(result.stderr.strip() or "node failed")
    return json.loads(result.stdout)


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_init_is_idempotent_explanation_is_deliberate_and_dispose_cleans_up():
    result = _run("""
      const state={mapDetailRequestToken:0,mapDetailPending:false,
        mapDetailSelections:{}};
      const controller=mapDetail.create({document,body:document.body,state,elements,
        Image,storage:{},mapDensity:{},mapWorkspace:{}});
      controller.init();controller.init();
      const before={select:select.listeners.get('change').size,
        badge:badge.listeners.get('click').size,
        toggle:toggle.listeners.get('click').size,
        expanded:toggle.getAttribute('aria-expanded'),hidden:explanation.hidden};
      let prevented=0,stopped=0;
      [...toggle.listeners.get('click')][0]({preventDefault(){prevented+=1;},
        stopPropagation(){stopped+=1;}});
      const opened={expanded:toggle.getAttribute('aria-expanded'),
        hidden:explanation.hidden,label:toggle.textContent,prevented,stopped};
      controller.dispose();
      process.stdout.write(JSON.stringify({before,opened,
        after:{select:select.listeners.get('change').size,
          badge:badge.listeners.get('click').size,
          toggle:toggle.listeners.get('click').size,
          token:state.mapDetailRequestToken,
          initialized:controller.isInitialized()}}));
    """)
    assert result["before"] == {
        "select": 1, "badge": 1, "toggle": 1,
        "expanded": "false", "hidden": True,
    }
    assert result["opened"] == {
        "expanded": "true", "hidden": False,
        "label": "Hide explanation", "prevented": 1, "stopped": 1,
    }
    assert result["after"] == {
        "select": 0, "badge": 0, "toggle": 0,
        "token": 1, "initialized": False,
    }


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_high_density_drawing_swaps_only_after_both_images_are_ready():
    result = _run("""
      const view={id:'relief',original_url:'/durable.png',
        original_download_name:'relief.png',resolution:{selector:true,
          mode:'saved_field_rerender',current_scale:1,supported_scales:[1,4],
          simulation_dimensions:{width:720,height:360},km_per_cell:52}};
      const state={activeWorldId:'world-a',activeLayer:'relief',mapZoom:1,
        mapDetailSelections:{'world-a:relief':'4'},mapDetailRequestToken:0,
        mapDetailPending:false,mapDetailActiveScale:1,
        mapDetailActiveUrl:'/original.png',mapDetailFailedUrl:null,
        mapDetailDebounceTimer:null,mapDetailStatusTimer:null};
      const actions=[],timers=[];
      const controller=mapDetail.create({document,body:document.body,state,elements,
        Image,storage:{},mapDensity:{normaliseScales:v=>v,
          honestySummary:()=> 'honest resolution'},
        mapWorkspace:{detailTarget:()=>({url:'/scaled-4x.png',scale:4,original:false})},
        units:{convert:v=>v,unit:()=> 'km'},currentMapView:()=>view,
        mapViewUrl:()=>'/original.png',dynamicMapFilter:()=>null,
        setMapActionLink:(link,href,name)=>actions.push([link.id,href,name||null]),
        setTimeout:(fn,ms)=>{timers.push([fn,ms]);return timers.length;},
        clearTimeout:()=>{},devicePixelRatio:()=>2});
      controller.init();controller.request(view);
      const before={requests:imageRequests.map(image=>image.src),
        src:activeMapImg.src,pending:state.mapDetailPending,
        status:status.textContent,busy:activeMapImg.getAttribute('aria-busy'),
        filtering:activeMapImg.classList.contains('is-filtering')};
      imageRequests[0].onload();
      const during={src:activeMapImg.src,scale:state.mapDetailActiveScale,
        listeners:activeMapImg.listeners.get('load').size};
      [...activeMapImg.listeners.get('load')][0]();
      process.stdout.write(JSON.stringify({before,during,after:{
        src:activeMapImg.src,scale:state.mapDetailActiveScale,
        url:state.mapDetailActiveUrl,pending:state.mapDetailPending,
        busy:activeMapImg.getAttribute('aria-busy'),
        filtering:activeMapImg.classList.contains('is-filtering'),
        status:status.textContent,summary:summary.textContent,
        open:openLink.copy.textContent,download:downloadLink.copy.textContent,
        actions,timers:timers.map(row=>row[1])}}));
    """)
    assert result["before"] == {
        "requests": ["/scaled-4x.png"], "src": "/original.png",
        "pending": True,
        "status": "Drawing 4x view from the saved world…",
        "busy": "true", "filtering": True,
    }
    assert result["during"] == {
        "src": "/scaled-4x.png", "scale": 1, "listeners": 1,
    }
    assert result["after"]["src"] == "/scaled-4x.png"
    assert result["after"]["scale"] == 4
    assert result["after"]["url"] == "/scaled-4x.png"
    assert result["after"]["pending"] is False
    assert result["after"]["busy"] is None
    assert result["after"]["filtering"] is False
    assert result["after"]["status"] == "4x drawing ready"
    assert result["after"]["summary"] == "honest resolution"
    assert result["after"]["open"] == "4x drawing"
    assert result["after"]["download"] == "4x PNG"
    assert ["open", "/scaled-4x.png", None] in result["after"]["actions"]
    assert ["download", "/scaled-4x.png", "relief@4x.png"] in (
        result["after"]["actions"])
    assert result["after"]["timers"] == [1600]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_cancellation_invalidates_a_preloaded_drawing_before_it_can_swap():
    result = _run("""
      const view={id:'relief',resolution:{selector:true,
        mode:'saved_field_rerender',current_scale:1,supported_scales:[1,4]}};
      const state={activeWorldId:'world-a',activeLayer:'relief',mapZoom:1,
        mapDetailSelections:{'world-a:relief':'4'},mapDetailRequestToken:0,
        mapDetailPending:false,mapDetailActiveScale:1,
        mapDetailActiveUrl:'/original.png',mapDetailFailedUrl:null};
      const controller=mapDetail.create({document,body:document.body,state,elements,
        Image,storage:{},mapDensity:{normaliseScales:v=>v},
        mapWorkspace:{detailTarget:()=>({url:'/late.png',scale:4,original:false})},
        currentMapView:()=>view,mapViewUrl:()=>'/original.png',
        dynamicMapFilter:()=>null});
      controller.init();controller.request(view);controller.cancel();
      imageRequests[0].onload();
      process.stdout.write(JSON.stringify({src:activeMapImg.src,
        token:state.mapDetailRequestToken,pending:state.mapDetailPending,
        scale:state.mapDetailActiveScale,status:status.textContent}));
    """)
    assert result == {
        "src": "/original.png", "token": 2, "pending": False,
        "scale": 1, "status": "",
    }


def test_app_commands_use_injected_controllers():
    from app_composition_probe import assert_app_commands
    assert_app_commands('world-maps', 'mapDetailDomain', [
        ('setupMapDetail', 'init', []),
        ('mapDetailKey', 'detailKey', ['sample-view']),
        ('bestMapDrawingPreferenceKey', 'bestPreferenceKey', ['sample-worldId']),
        ('bestMapDrawingsPreferred', 'bestPreferred', ['sample-worldId']),
        ('saveBestMapDrawingPreference', 'saveBestPreference', [True, 'sample-worldId']),
        ('mapDetailCapability', 'capability', ['sample-view']),
        ('mapDetailSelection', 'selection', ['sample-view']),
        ('mapDetailOriginalScale', 'originalScale', ['sample-view']),
        ('activeMapDrawingDimensions', 'activeDrawingDimensions', ['sample-view']),
        ('updateMapResolutionBadge', 'updateResolutionBadge', ['sample-view']),
        ('setupMapResolutionBadge', 'init', []),
        ('mapDetailUnavailableCopy', 'unavailableCopy', ['sample-view']),
        ('setMapDetailStatus', 'setStatus', ['sample-message', 'sample-kind']),
        ('hideMapDetailStatusSoon', 'hideStatusSoon', []),
        ('cancelMapDetailRequest', 'cancel', ['sample-clearStatus']),
        ('updateMapDetailControl', 'updateControl', ['sample-view']),
        ('mapDetailTarget', 'target', ['sample-view']),
        ('finishMapDetailSwap', 'finishSwap', ['sample-view', 'sample-target', 'sample-token']),
        ('swapToPreloadedMapSource', 'swapToPreloadedSource', ['sample-view', 'sample-target', 'sample-token']),
        ('fallbackToOriginalMapSource', 'fallbackToOriginal', ['sample-view', 'sample-token']),
        ('requestMapDetail', 'request', ['sample-view', {'force': True, 'persist': False}]),
        ('scheduleAutoMapDetail', 'scheduleAuto', []),
        ('mapGlobeTextureUrl', 'globeTextureUrl', ['sample-view']),
        ('drawingDownloadName', 'downloadName', ['sample-view', 2]),
        ('updateMapDrawingActions', 'updateDrawingActions', ['sample-view', 'sample-target']),
    ])


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_dynamic_download_is_named_for_its_choices_and_can_carry_a_key():
    result = _run("""
      const keyBox=control('map-download-key');keyBox.checked=false;
      const keyField=control('map-download-key-field');
      controls['map-download-key']=keyBox;controls['map-download-key-field']=keyField;
      const view={id:'species_ranges',download_name:'species_ranges_filtered.png',
        dynamic:{mode:'variants',parameters:[{key:'species',default:'cattle'}]}};
      const actions=[];
      const controller=mapDetail.create({document,body:document.body,state:{},elements,Image,
        storage:{},dynamicMapFilter:()=>({parameters:{species:'coffee'}}),
        setMapActionLink:(link,href,name)=>actions.push([link.id,href,name||null])});
      controller.init();
      controller.updateDrawingActions(view,{url:'/api/worlds/w/dynamic-map?view=species_ranges&species=coffee',scale:1});
      const plain=actions.filter(a=>a[0]==='download').at(-1);
      const shown=!keyField.classList.contains('hidden');
      keyBox.checked=true;[...keyBox.listeners.get('change')][0]();
      const keyed=actions.filter(a=>a[0]==='download').at(-1);
      const saved={id:'relief',original_url:'/relief.png',original_download_name:'relief.png'};
      controller.updateDrawingActions(saved,{url:'/relief.png',scale:1});
      const durable=actions.filter(a=>a[0]==='download').at(-1);
      process.stdout.write(JSON.stringify({plain,keyed,durable,shown,
        hiddenForDurable:keyField.classList.contains('hidden')}));
    """)
    assert result["plain"][2] == "species_ranges_coffee.png"
    assert result["shown"] is True
    assert result["keyed"][1].endswith("&key=1") and result["keyed"][2] == "species_ranges_coffee_key.png"
    assert result["durable"][1] == "/relief.png" and result["hiddenForDurable"] is True


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_paused_drawing_cancels_and_resumes_only_after_all_mutations_finish():
    result = _run("""
      const state={activeWorldId:'saved',activeLayer:'relief',mapDetailRequestToken:0};
      const view={id:'relief'};let draws=0,clears=0;
      const controller=mapDetail.create({document,state,elements:{},
        currentMapView:()=>view,mapTiles:{create:()=>({eligible:()=>true,
          render:async()=>{draws++;return true;},clear:()=>clears++,dispose:()=>{}})}});
      controller.init();controller.request();
      const resumeA=controller.pause(),resumeB=controller.pause();
      controller.request();controller.scheduleAuto();const paused=draws;
      resumeA();resumeA();const first=draws;
      resumeB();const resumed=draws;
      const resumeDisposed=controller.pause();controller.dispose();resumeDisposed();
      process.stdout.write(JSON.stringify({paused,first,resumed,disposed:draws,clears}));
    """)
    assert result['paused'] == result['first'] == 1
    assert result['resumed'] == result['disposed'] == 2
    assert result['clears'] >= 3


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
@pytest.mark.parametrize('cancel', [False, True])
def test_preloaded_detail_waits_for_an_inflight_base_raster(cancel):
    result = _run("""
      const state={activeWorldId:'saved',activeLayer:'relief',mapDetailRequestToken:7};
      const controller=mapDetail.create({document,state,elements,Image,storage:{},mapDensity:{},mapWorkspace:{}});
      controller.init();
      const view={id:'relief',_mapDetailWorldId:'saved'};
      activeMapImg.complete=false;
      controller.swapToPreloadedSource(view,{url:'/ready-detail.png',scale:2},7);
      const before=activeMapImg.src;
      if(CANCEL)controller.cancel();
      activeMapImg.complete=true;
      for(const listener of [...(activeMapImg.listeners.get('load')||[])])listener();
      const after=activeMapImg.src;
      controller.dispose();
      process.stdout.write(JSON.stringify({before,after,
        error:activeMapImg.listeners.get('error')?.size||0}));
    """.replace('CANCEL', json.dumps(cancel)))
    assert result['before'] == '/original.png'
    assert result['after'] == ('/original.png' if cancel else '/ready-detail.png')
    assert result['error'] == 0


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
@pytest.mark.parametrize("view", [None, {}])
def test_resolution_refresh_before_catalog_has_no_viewport_drawing(view):
    result = _run(f"const view = {json.dumps(view)};" + """
      const state={activeWorldId:'world-a',mapViewportDrawing:null};
      const controller=mapDetail.create({document,body:document.body,state,elements,
        Image,mapDensity:{honestySummary:()=> 'Drawing and simulation resolution unavailable'},
        currentMapView:()=>view});
      controller.updateResolutionBadge();
      process.stdout.write(JSON.stringify({summary:summary.textContent,explanation:explanation.textContent}));
    """)
    assert result["summary"] == "Drawing and simulation resolution unavailable"
    assert "below the saved simulation grid" in result["explanation"]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_resolution_words_are_the_readout_tooltip_not_a_line_on_the_map():
    """Board item 49: the line is off the map surface; what it said is the
    bottom left readout's tooltip, given again only when it changes."""
    result = _run("""
      const readout=control('world-readout-line');controls['world-readout-line']=readout;
      let titles=0;const set=readout.setAttribute.bind(readout);
      readout.setAttribute=(name,value)=>{if(name==='title')titles+=1;set(name,value);};
      const state={activeWorldId:'world-a',mapViewportDrawing:null};
      const controller=mapDetail.create({document,body:document.body,state,elements,
        Image,mapDensity:{honestySummary:()=> '720 × 360 simulation'},
        currentMapView:()=>({id:'relief'})});
      controller.updateResolutionBadge();controller.updateResolutionBadge();
      process.stdout.write(JSON.stringify({tip:readout.getAttribute('title'),titles}));
    """)
    assert result["tip"].startswith("720 × 360 simulation\n")
    assert "below the saved simulation grid" in result["tip"]
    assert result["titles"] == 1


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_saved_picture_explains_why_its_seasonal_redraw_is_disabled():
    result = _run("""
      const controller=mapDetail.create({document,body:document.body,state:{},elements});
      process.stdout.write(JSON.stringify(controller.unavailableCopy({
        source_issue:'Saved seasonal field season_spring_temperature is invalid.',
        resolution:{reason:'required_saved_fields_invalid'}})));
    """)
    assert "season_spring_temperature" in result
    assert "saved picture remains available; redraw is disabled" in result


def test_releasing_previous_world_pause_does_not_request_its_catalogue_on_new_world():
    result = _run("""
      const state={activeWorldId:'old',activeLayer:'relief',mapDetailRequestToken:0};
      let draws=0;const controller=mapDetail.create({document,state,elements:{},
        currentMapView:()=>({id:'relief'}),mapTiles:{create:()=>({eligible:()=>true,
          render:async()=>{draws++;return true;},clear(){},dispose(){}})}});
      controller.init();const resume=controller.pause();state.activeWorldId='new';
      resume();resume();const afterRelease=draws;controller.request();
      process.stdout.write(JSON.stringify({afterRelease,afterFreshCatalogue:draws}));
    """)
    assert result == {"afterRelease": 0, "afterFreshCatalogue": 1}


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_tiles_wait_for_a_map_still_being_laid_out_before_falling_back():
    """A world opened while the page was still laying its map out found no map
    for the tiles to cover, and the unsharpened map stayed until the author
    zoomed or panned. The tiles try again until the map has a size (up to five
    seconds), and only then settle for the unsharpened map."""
    result = _run("""
      const state={activeWorldId:'saved',activeLayer:'relief',mapDetailRequestToken:0};
      const view={id:'relief'};const timers=[];
      let answers=['unplaced','unplaced',true],renders=0,clears=0;
      const controller=mapDetail.create({document,state,elements:{},setTimeout:fn=>timers.push(fn),
        currentMapView:()=>view,mapTiles:{create:()=>({eligible:()=>true,
          render:async()=>{renders++;return answers.shift();},clear:()=>clears++,dispose:()=>{}})}});
      controller.init();
      const settle=async(step=0)=>{for(let i=0;i<12;i++){await new Promise(r=>setImmediate(r));
        now+=step;timers.splice(0).forEach(fn=>fn());}};
      const realNow=Date.now;let now=realNow();Date.now=()=>now;
      (async()=>{
        let before=clears;controller.request();await settle();
        const placed={renders,fallbacks:clears-before};
        answers=new Array(50).fill('unplaced');renders=0;before=clears;
        controller.request();await settle(1000);
        Date.now=realNow;
        process.stdout.write(JSON.stringify({placed,never:{renders,fallbacks:clears-before}}));
      })();
    """)
    assert result['placed'] == {'renders': 3, 'fallbacks': 0}
    assert 5 <= result['never']['renders'] <= 8 and result['never']['fallbacks'] >= 1

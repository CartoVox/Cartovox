"""Executable lifecycle and stale-request contracts for the map catalogue."""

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
    module = (WEB / "map-catalog.js").as_posix()
    source = textwrap.dedent(f"""
        const mapCatalog = require({json.dumps(module)});
        const mapWorkspace = require({json.dumps((WEB / 'map-workspace.js').as_posix())});
        function control(id) {{
          const listeners=new Map(),classes=new Set(),attrs=new Map();
          return {{id,listeners,classes,attrs,dataset:{{}},style:{{}},
            textContent:'',innerHTML:'',title:'',value:'',disabled:false,
            scrollLeft:0,scrollWidth:0,clientWidth:0,src:'',alt:'',
            classList:{{add:name=>classes.add(name),remove:name=>classes.delete(name),
              contains:name=>classes.has(name),
              toggle(name,on){{if(on)classes.add(name);else classes.delete(name);}}}},
            addEventListener(name,handler){{
              if(!listeners.has(name)) listeners.set(name,new Set());
              listeners.get(name).add(handler);
            }},
            removeEventListener(name,handler){{listeners.get(name)?.delete(handler);}},
            setAttribute(name,value){{attrs.set(name,String(value));}},
            getAttribute(name){{return name==='src'?this.src:attrs.get(name)||null;}},
            removeAttribute(name){{attrs.delete(name);}},
            insertAdjacentHTML(position,markup){{this.innerHTML+=markup;}},
            querySelector(){{return null;}},querySelectorAll(){{return []; }},
            scrollBy(){{}},
          }};
        }}
        const layerBar=control('layer-bar');
        const categoryBar=control('map-category-bar');
        const evidenceFilter=control('map-evidence-filter');
        const activeEvidence=control('active-map-evidence');
        const evidenceClass=control('active-map-evidence-class');
        const evidenceDefinition=control('active-map-evidence-definition');
        const projectionBadge=control('active-map-projection');
        const evidenceScale=control('active-map-evidence-scale');
        const evidenceLimit=control('active-map-evidence-limitation');
        const legend=control('map-layer-legend');
        const previous=control('layer-scroll-prev');
        const next=control('layer-scroll-next');
        const image=control('active-map-img');
        const title=control('active-map-view-title');
        const description=control('active-map-view-description');
        const count=control('map-view-count');
        const coords=control('map-mouse-coords');
        const viewport=control('map-viewport');
        const viewName=control('map-view-name');
        const nodes={{'map-viewport':viewport,'map-view-name':viewName}};
        const document={{activeElement:null,getElementById:id=>nodes[id]||null}};
        const windowTarget=control('window');
        const elements={{layerBar,mapCategoryBar:categoryBar,
          mapEvidenceFilter:evidenceFilter,activeMapEvidence:activeEvidence,
          activeMapEvidenceClass:evidenceClass,
          activeMapEvidenceDefinition:evidenceDefinition,
          activeMapProjection:projectionBadge,
          activeMapEvidenceScale:evidenceScale,
          activeMapEvidenceLimitation:evidenceLimit,
          mapLayerLegend:legend,layerScrollPrev:previous,layerScrollNext:next,
          activeMapImg:image,activeMapViewTitle:title,
          activeMapViewDescription:description,mapViewCount:count,
          mapMouseCoords:coords}};
        const baseState={{activeWorldId:'world-a',activeLayer:'relief',
          activeMapGroup:'terrain',mapCatalog:[],mapCatalogGroups:[],
          mapEvidenceClasses:[],mapEvidenceFilter:'all',
          dynamicMapFilters:{{}},mapClassesCollapsed:null,
          mapDetailSelections:{{}},mapDetailPending:false,mapZoom:1,
          mapPan:{{x:0,y:0}}}};
        {script}
    """)
    result = subprocess.run(
        [NODE, "-e", source], capture_output=True, text=True, timeout=60)
    if result.returncode != 0:
        raise AssertionError(result.stderr.strip() or "node failed")
    return json.loads(result.stdout)


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_no_matches_in_essentials_keeps_the_catalogue_for_reset():
    result = _run("""
      const state={...baseState,mapEvidenceClasses:[{id:'proxy',label:'Proxy'}],
        mapCatalogGroups:[{id:'terrain',title:'Terrain'}],mapCatalog:[
          {id:'relief',title:'Relief',group:'terrain',available:true},
          {id:'resources',title:'Resources',group:'terrain',available:false,
            contract:{evidence:{included_classes:['proxy']}}}]};
      const controller=mapCatalog.create({document,window:windowTarget,state,elements,
        mapWorkspace,requestAnimationFrame:()=>{},
        surfaceDepth:{isEssentials:()=>true,isRevealed:()=>false,hidesMap:id=>id!=='relief'}});
      controller.init();controller.handleEvidenceFilterChange({target:{value:'proxy'}});
      const empty={count:state.mapCatalog.length,active:state.activeLayer,hasLayer:layerBar.innerHTML.includes('data-layer=')};
      controller.handleEvidenceFilterChange({target:{value:'all'}});
      process.stdout.write(JSON.stringify({empty,restored:layerBar.innerHTML.includes('Relief')}));
    """)
    assert result == {'empty': {'count': 2, 'active': 'relief', 'hasLayer': False}, 'restored': True}


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
@pytest.mark.parametrize('setter,value', [('changeProjection', 'robinson'),
    ('changeMapStyle', 'dusk'), ('changeShallows', 'flat')])
@pytest.mark.parametrize('ending', ['image', 'error', 'switch', 'dispose'])
def test_presentation_owns_drawing_until_handover_or_departure(setter, value, ending):
    result = _run("""
      const events=[],errors=[];
      const state={...baseState,mapPresentation:{projection:'equal-earth'}};
      image.src='/old.png';image.complete=false;image.naturalWidth=0;
      let finishPatch;
      const patch=new Promise(resolve=>finishPatch=resolve);
      const controller=mapCatalog.create({document,window:windowTarget,state,elements,
        pauseMapDrawing:()=>{events.push('pause');return ()=>events.push('resume');},
        fetch:async(url,options={})=>{
          if(options.method==='PATCH'){events.push('patch');return patch;}
          events.push('catalogue');
          return {ok:true,status:200,text:async()=>JSON.stringify({
            views:[{id:'relief',group:'terrain',title:'Relief',available:true,
              layout:'world-map',url:'/new.png'}],groups:[{id:'terrain',title:'Terrain'}],evidence_classes:[],
            presentation:{projection:'robinson'}})};
        },
        mapWorkspace:{catalogueSelection:payload=>({views:payload.views,groups:payload.groups,selected:payload.views[0]})},
        setTimeout,clearTimeout,logError:(label,error)=>errors.push(error.message)});
      controller.init();
      (async()=>{
        const pending=controller.SETTER(VALUE);
        const duringPatch=[...events];
        if(ENDING==='switch'){state.activeWorldId='world-b';await controller.loadMapCatalog();}
        if(ENDING==='dispose')controller.dispose();
        const departing=[...events];
        finishPatch({ok:ENDING!=='error',status:ENDING==='error'?500:200});
        await new Promise(resolve=>setImmediate(resolve));
        const duringImage=[...events];
        if(ENDING==='image'){
          events.push('image');image.complete=true;image.naturalWidth=100;
          for(const listener of [...image.listeners.get('load')||[]])listener();
        }
        const ok=await pending;
        controller.dispose();
        process.stdout.write(JSON.stringify({duringPatch,departing,duringImage,events,ok,errors,src:image.src}));
      })();
    """.replace('SETTER', setter).replace('VALUE', json.dumps(value))
        .replace('ENDING', json.dumps(ending)))
    assert result['duringPatch'] == ['pause', 'patch']
    assert result['events'].count('resume') == 1
    if ending == 'image':
        assert not result['errors'], result['errors']
        assert result['src'] == '/new.png', result['src']
        assert result['duringImage'] == ['pause', 'patch', 'catalogue'], result
        assert result['events'] == ['pause', 'patch', 'catalogue', 'image', 'resume']
        assert result['ok'] is True
    elif ending == 'switch':
        assert result['departing'] == ['pause', 'patch', 'resume', 'catalogue']
        assert result['ok'] is False
    elif ending == 'dispose':
        assert result['departing'] == ['pause', 'patch', 'resume']
        assert result['ok'] is False
    else:
        assert result['events'] == ['pause', 'patch', 'resume']
        assert result['ok'] is False


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_init_is_idempotent_and_dispose_removes_every_owned_listener():
    result = _run("""
      Object.assign(document,control('document'));
      const controller=mapCatalog.create({document,window:windowTarget,
        state:{...baseState},elements});
      controller.init();controller.init();
      const before={ramp:document.listeners.get('cartovox:colour-ramps-changed').size,
        ownMap:document.listeners.get('cartovox:own-map').size,layerClick:layerBar.listeners.get('click').size,
        layerKey:layerBar.listeners.get('keydown').size,
        categoryClick:categoryBar.listeners.get('click').size,
        categoryKey:categoryBar.listeners.get('keydown').size,
        evidenceChange:evidenceFilter.listeners.get('change').size,
        scroll:layerBar.listeners.get('scroll').size,
        previous:previous.listeners.get('click').size,
        next:next.listeners.get('click').size,
        legendClick:legend.listeners.get('click').size,
        legendChange:legend.listeners.get('change').size,
        resize:windowTarget.listeners.get('resize').size};
      controller.dispose();
      const after=[document,layerBar,categoryBar,evidenceFilter,legend,previous,next,windowTarget]
        .flatMap(node=>[...node.listeners.values()].map(set=>set.size));
      process.stdout.write(JSON.stringify({before,after,
        initialized:controller.isInitialized()}));
    """)
    assert set(result["before"].values()) == {1}
    assert set(result["after"]) == {0}
    assert result["initialized"] is False


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_retry_button_uses_the_single_delegated_category_listener():
    result = _run("""
      let requests=0;
      const controller=mapCatalog.create({document,window:windowTarget,
        state:{...baseState},elements,fetch:()=>{requests+=1;return new Promise(()=>{});}});
      controller.init();
      const handler=[...categoryBar.listeners.get('click')][0];
      handler({target:{closest:selector=>selector==='[data-retry-map-catalog]'
        ? {dataset:{}} : null}});
      process.stdout.write(JSON.stringify({requests,
        listeners:categoryBar.listeners.get('click').size}));
    """)
    assert result == {"requests": 1, "listeners": 1}


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_late_catalog_response_cannot_replace_the_new_world():
    result = _run("""
      function deferred(){let resolve;const promise=new Promise(done=>resolve=done);
        return {promise,resolve};}
      function response(id){return {ok:true,status:200,
        text:async()=>JSON.stringify({id})};}
      const first=deferred(),second=deferred(),queue=[first,second];
      const state={...baseState};
      const workspace={catalogueSelection:catalog=>({
        views:[{id:catalog.id,group:'terrain',available:true}],
        groups:[{id:'terrain',title:'Terrain'}],selected:null}),
        catalogueEntries:()=>[]};
      const controller=mapCatalog.create({document,window:windowTarget,state,
        elements,mapWorkspace:workspace,fetch:()=>queue.shift().promise,
        requestAnimationFrame:()=>{}});
      controller.init();
      const oldLoad=controller.loadMapCatalog();
      state.activeWorldId='world-b';
      const newLoad=controller.loadMapCatalog();
      second.resolve(response('new-view'));
      newLoad.then(newResult=>{
        first.resolve(response('stale-view'));
        oldLoad.then(oldResult=>process.stdout.write(JSON.stringify({
          newResult,oldResult,world:state.activeWorldId,
          views:state.mapCatalog.map(view=>view.id)})));
      });
    """)
    assert result == {
        "newResult": True,
        "oldResult": False,
        "world": "world-b",
        "views": ["new-view"],
    }


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_full_catalogue_keeps_the_first_drawing_and_author_camera():
    result = _run("""
      const state = {...baseState};
      const row = {id:'relief', title:'Relief', group:'terrain', available:true, url:'/relief.png',
        layout:'world-map', projection:{id:'equirectangular'}, resolution:{tiles:{revision:'paint-1'}}};
      const groups = [{id:'terrain',title:'Terrain'}];
      const full = {views:[row,{...row,id:'biomes',url:'/biomes.png'}],groups,
        presentation:{projection:'equirectangular',graticule:{lines:[]}}};
      const response = data => ({ok:true, text:async()=>JSON.stringify(data)});
      const opened = response({...full,views:[row],record_part:'opening'});
      let finishRead;
      const fullRead = new Promise(resolve=>{finishRead=resolve;});
      let opening = 0;
      let drawings = 0;
      const controller = mapCatalog.create({document,window:windowTarget,state,elements,
        mapWorkspace, fetch:()=>fullRead, requestAnimationFrame:()=>{},
        requestMapDetail:()=>drawings++});
      controller.init();
      (async () => {
        await controller.loadMapCatalog(Promise.resolve(opened), undefined, {onOpening:()=>opening++});
        state.mapZoom = 3;
        state.mapPan = {x:38,y:10};
        const reading = controller.loadMapCatalog(null, undefined, {keepCurrentDrawing:true});
        state.mapPresentation.graticule = {lines:[{name:'Home parallel',axis:'lat',value:50.2}]};
        finishRead(response(full));
        await reading;
        process.stdout.write(JSON.stringify({opening, drawings, zoom:state.mapZoom, pan:state.mapPan,
          source:image.src, views:state.mapCatalog.map(view=>view.id),
          graticule:state.mapPresentation.graticule}));
      })();
    """)
    assert result == {"opening": 1, "drawings": 1, "zoom": 3, "pan": {"x": 38, "y": 10},
                      "source": "/relief.png", "views": ["relief", "biomes"],
                      "graticule": {"lines": [{"name": "Home parallel", "axis": "lat", "value": 50.2}]}}


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
@pytest.mark.parametrize("failure", ["http", "invalid_json", "network"])
def test_catalog_errors_distinguish_server_responses_from_lost_connections(failure):
    result = _run("""
      const failure=""" + json.dumps(failure) + """;
      const announcements=[];let requests=0;
      categoryBar.hidden=true; // A layer search was open before reloading.
      const controller=mapCatalog.create({document,window:windowTarget,
        state:{...baseState},elements,requestAnimationFrame:()=>{},
        setTimeout:fn=>fn(),announce:(...args)=>announcements.push(args),
        fetch:async()=>{requests+=1;
          if(failure==='network')throw new TypeError('Failed to fetch');
          return {ok:failure!=='http',status:failure==='http'?503:200,
            text:async()=>failure==='http'
              ? JSON.stringify({error:'The generated map catalogue is temporarily unavailable.'})
              : '<html>Unexpected response</html>'};}});
      controller.init();controller.loadMapCatalog().then(loaded=>{
        process.stdout.write(JSON.stringify({loaded,requests,
          announcement:announcements.at(-1),description:description.textContent,
          retry:categoryBar.innerHTML.includes('data-retry-map-catalog'),hidden:categoryBar.hidden}));});
    """)
    assert result["loaded"] is False and result["requests"] == 3
    assert result["retry"] is True
    assert result["hidden"] is False
    if failure == "network":
        assert result["announcement"][1] == "Saved maps are temporarily unavailable"
        assert "could not be reached" in result["description"]
    else:
        assert result["announcement"][1] == "Saved maps could not be loaded"
        assert "CartoVox is running" in result["description"]
        assert "could not be reached" not in result["description"]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_dynamic_map_url_is_stable_and_keeps_variants_and_overlays():
    result = _run("""
      const state={...baseState};
      const controller=mapCatalog.create({document,window:windowTarget,state,
        elements,URL,origin:'http://localhost:8125'});
      const view={id:'biomes',dynamic:{endpoint:'/dynamic?view=biomes',
        categories:[{key:'b'},{key:'hidden',default:false},{key:'a'}],
        variants:[{key:'plain'},{key:'named',default:true}],
        parameters:[{key:'season',default:'spring',options:[
          {key:'spring'},{key:'autumn'}]},{key:'direction',default:'outbound',
          options:[{key:'outbound'},{key:'inbound'}]}],
        overlays:[{key:'rivers'},{key:'lakes',default:false}]}};
      process.stdout.write(JSON.stringify({url:controller.mapViewUrl(view),
        selected:[...controller.dynamicMapFilter(view).selected]}));
    """)
    assert result == {
        "url": "/dynamic?view=biomes&include=a%2Cb&variant=named&season=spring&direction=outbound&rivers=1&lakes=0",
        "selected": ["b", "a"],
    }


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
@pytest.mark.parametrize('switched', [False, True])
def test_failed_scenario_shows_server_reason_without_overwriting_a_new_view(switched):
    result = _run("""
      const state={...baseState,activeLayer:'human_migration'};
      const view={id:'human_migration',title:'Migration',available:true,
        url:'/dynamic?view=human_migration',dynamic:{endpoint:'/dynamic?view=human_migration'}};
      let resolve;
      const controller=mapCatalog.create({document,window:windowTarget,state,elements,URL,
        origin:'http://localhost:8125',fetch:()=>new Promise(r=>resolve=r)});
      controller.displayMapView(view);
      const handler=[...image.listeners.get('error')].at(-1);
      const work=handler();
      if (""" + json.dumps(switched) + """) {
        state.activeLayer='relief'; image.src='/relief.png'; description.textContent='Relief';
      }
      resolve({ok:false,status:400,json:async()=>({
        error:'Origin unreachable: no passable nearby land. Choose another start.'})});
      Promise.resolve(work).then(()=>process.stdout.write(JSON.stringify({text:description.textContent})));
    """)
    assert result['text'] == ('Relief' if switched else
        'Origin unreachable: no passable nearby land. Choose another start.')


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
@pytest.mark.parametrize('dynamic', [False, True])
@pytest.mark.parametrize('switched', [False, True])
def test_a_map_that_fails_to_draw_is_announced_not_left_blank(switched, dynamic):
    # The description sits in the folded map library: a tester's Languages
    # and Faiths maps failed with nothing on screen but a blank sheet. The
    # relief map said "Restart CartoVox", whatever the server had answered.
    result = _run("""
      const state={...baseState,activeLayer:'faiths'};
      const view={id:'faiths',title:'Faiths',available:true,
        url:'/dynamic?view=faiths',""" + ("dynamic:{endpoint:'/dynamic?view=faiths'}" if dynamic else "") + """};
      const said=[]; let removed=0;
      let resolve;
      const controller=mapCatalog.create({document,window:windowTarget,state,elements,URL,
        origin:'http://localhost:8125',fetch:()=>new Promise(r=>resolve=r),
        announce:(...args)=>{said.push(args);return {remove(){removed+=1;}};}});
      controller.displayMapView(view);
      const handler=[...image.listeners.get('error')].at(-1);
      const work=handler();
      if (""" + json.dumps(switched) + """) {
        state.activeLayer='relief'; image.src='/relief.png';
      }
      resolve({ok:false,status:400,json:async()=>({error:'No faiths in the saved lore.'})});
      Promise.resolve(work).then(()=>{
        const standing=said.length-removed;
        const load=[...image.listeners.get('load')].at(-1); load();
        process.stdout.write(JSON.stringify({said,standing,drawn:said.length-removed}));
      });
    """)
    assert result['said'] == ([] if switched else
        [['failed', 'The map could not be drawn', 'Faiths: No faiths in the saved lore.']])
    # Drawn after all: the failure no longer stands over the map.
    assert (result['standing'], result['drawn']) == ((0, 0) if switched else (1, 0))


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_numbered_markers_follow_their_dynamic_overlay_and_explain_the_action():
    result = _run("""
      const rendered=[];
      const point={id:'cradle_00',overlay_key:'cradles',latitude:12.5,
        longitude:-24,label:'Agricultural cradle #1'};
      const view={id:'domestication',group:'life_society',title:'Domestication',
        description:'Farming',available:true,url:'/domestication.png',
        inspectable:true,layout:'world-map',interaction_points:[point],
        dynamic:{endpoint:'/dynamic?view=domestication',categories:[],
          overlays:[{key:'cradles',default:true}]}};
      const state={...baseState,activeLayer:'domestication',mapCatalog:[view]};
      const controller=mapCatalog.create({document,window:windowTarget,state,
        elements,URL,origin:'http://localhost:8125',requestAnimationFrame:()=>{},
        renderMapInteractionPoints:value=>rendered.push(
          (value?.interaction_points||[]).map(row=>row.id))});
      controller.displayMapView(view);
      const before=coords.textContent;
      controller.dynamicMapFilter(view).overlays.cradles=false;
      controller.refreshActiveDynamicMap();
      process.stdout.write(JSON.stringify({rendered,before,after:coords.textContent}));
    """)
    assert result == {
        "rendered": [["cradle_00"], []],
        "before": "1 clickable pin",
        "after": "Hover for coordinates",
    }


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_evidence_filter_selects_a_matching_map_and_renders_scale_and_limit():
    result = _run("""
      const classes=[
        {id:'simulated_field',label:'Simulated field',description:'Solved'},
        {id:'proxy',label:'Proxy',description:'Authoring aid'},
        {id:'scenario',label:'Scenario',description:'What if'}];
      const evidence=(id,label,summary,limit)=>({primary_class:id,primary_label:label,
        classification_summary:summary,
        included_classes:[id],known_limitations:[limit],
        scale:{statement:'8×4 simulation · ~10 km/cell'}});
      const state={...baseState,mapEvidenceClasses:classes,mapCatalog:[
        {id:'relief',group:'terrain',title:'Relief',description:'Relief',
          available:true,url:'/relief.png',inspectable:true,
          contract:{evidence:evidence('simulated_field','Simulated field',
            'Saved numeric output from the world model.','Grid scale'),
            visual_encoding:{accessibility:{alt_text:'Relief map'}}}},
        {id:'resources',group:'terrain',title:'Resources',description:'Resources',
          available:true,url:'/resources.png',inspectable:true,
          projection:{id:'equal-earth',label:'Equal Earth',property:'equal-area',
            coverage:'whole world',distortion:'Shapes vary'},
          contract:{evidence:evidence('proxy','Proxy',
            'A decision aid, not a direct simulated measurement.','Not a reserve'),
            visual_encoding:{accessibility:{alt_text:'Resources map'}}}},
      ],mapCatalogGroups:[{id:'terrain',title:'Terrain',description:'Ground'}]};
      const workspace={catalogueEntries:(views,group)=>views
        .filter(view=>view.group===group).map(view=>({id:view.id,title:view.title,
          available:view.available,variantGroup:false,views:[view]})),
        resetView:()=>({zoom:1,pan:{x:0,y:0}})};
      const controller=mapCatalog.create({document,window:windowTarget,state,
        elements,mapWorkspace:workspace,requestAnimationFrame:()=>{}});
      controller.init();controller.renderMapCatalog();
      controller.handleEvidenceFilterChange({target:{value:'proxy'}});
      process.stdout.write(JSON.stringify({active:state.activeLayer,
        filter:state.mapEvidenceFilter,layers:layerBar.innerHTML,
        filterMarkup:evidenceFilter.innerHTML,classLabel:evidenceClass.textContent,
        definition:evidenceDefinition.textContent,
        projection:projectionBadge.textContent,
        scale:evidenceScale.textContent,limit:evidenceLimit.textContent}));
    """)
    assert result["active"] == "resources"
    assert result["filter"] == "proxy"
    assert "Resources" in result["layers"]
    assert "Relief" not in result["layers"]
    assert 'value="scenario" disabled' in result["filterMarkup"]
    assert result["classLabel"] == "Proxy"
    assert result["definition"] == (
        "A decision aid, not a direct simulated measurement.")
    assert result["projection"] == "Projection · Equal Earth"
    assert "10 km/cell" in result["scale"]
    assert result["limit"] == "Not a reserve"


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_stale_image_events_cannot_rewrite_the_new_world_ui():
    result = _run("""
      const state={...baseState,mapCatalog:[]};
      const view={id:'biomes',group:'terrain',title:'Biomes',available:true,
        url:'/old.png',layout:'world-map',dynamic:{endpoint:'/old.png',
          categories:[],overlays:[]}};
      state.mapCatalog=[view];
      const controller=mapCatalog.create({document,window:windowTarget,state,
        elements,URL,origin:'http://localhost:8125',
        mapWorkspace:{resetView:()=>({zoom:1,pan:{x:0,y:0}})}});
      controller.displayMapView(view);
      description.textContent='new world copy';
      state.activeWorldId='world-b';state.activeLayer='relief';
      [...image.listeners.get('error')][0]();
      process.stdout.write(JSON.stringify({description:description.textContent,
        filtering:image.classes.has('is-filtering')}));
    """)
    assert result == {"description": "new world copy", "filtering": True}


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_webp_plate_downloads_from_its_png_address():
    # Plates are kept as WebP; the server serves their .png address as PNG.
    result = _run("""
      const controller=mapCatalog.create({document,window:windowTarget,
        state:{...baseState},elements,mapWorkspace,requestAnimationFrame:()=>{}});
      const plate=control('download'),open=control('open');
      controller.setMapActionLink(plate,'/api/worlds/w/file/plates/00-world.webp?rev=1','00-world.png');
      controller.setMapActionLink(open,'/api/worlds/w/file/plates/00-world.webp?rev=1');
      process.stdout.write(JSON.stringify({download:plate.href,name:plate.attrs.get('download'),open:open.href}));
    """)
    assert result == {'download': '/api/worlds/w/file/plates/00-world.png?rev=1',
                      'name': '00-world.png',
                      'open': '/api/worlds/w/file/plates/00-world.webp?rev=1'}


def test_app_commands_use_injected_controllers():
    from app_composition_probe import assert_app_commands
    assert_app_commands('world-maps', 'mapCatalogDomain', [
        ('setMapActionLink', 'setMapActionLink', ['world-a', {'force': True}, 2]),
        ('clearMapCatalog', 'clearMapCatalog', ['world-a', {'force': True}, 2]),
        ('catalogViewsForGroup', 'catalogViewsForGroup', ['world-a', {'force': True}, 2]),
        ('mapLibraryEntriesForGroup', 'mapLibraryEntriesForGroup', ['world-a', {'force': True}, 2]),
        ('mapViewKindLabel', 'mapViewKindLabel', ['world-a', {'force': True}, 2]),
        ('updateLayerScrollControls', 'updateLayerScrollControls', ['world-a', {'force': True}, 2]),
        ('scrollLayerViews', 'scrollLayerViews', ['world-a', {'force': True}, 2]),
        ('handleTablistKey', 'handleTablistKey', ['world-a', {'force': True}, 2]),
        ('revealActiveLayerButton', 'revealActiveLayerButton', ['world-a', {'force': True}, 2]),
        ('renderMapLibraryEntry', 'renderMapLibraryEntry', ['world-a', {'force': True}, 2]),
        ('renderMapCatalog', 'renderMapCatalog', ['world-a', {'force': True}, 2]),
        ('selectMapGroup', 'selectMapGroup', ['world-a', {'force': True}, 2]),
        ('dynamicMapFilterKey', 'dynamicMapFilterKey', ['world-a', {'force': True}, 2]),
        ('dynamicMapFilter', 'dynamicMapFilter', ['world-a', {'force': True}, 2]),
        ('mapClassesAreCollapsed', 'mapClassesAreCollapsed', ['world-a', {'force': True}, 2]),
        ('setMapClassesCollapsed', 'setMapClassesCollapsed', ['world-a', {'force': True}, 2]),
        ('mapViewUrl', 'mapViewUrl', ['world-a', {'force': True}, 2]),
        ('updateMapViewDetails', 'updateMapViewDetails', ['world-a', {'force': True}, 2]),
        ('displayMapView', 'displayMapView', ['world-a', {'force': True}, 2]),
        ('refreshActiveDynamicMap', 'refreshActiveDynamicMap', ['world-a', {'force': True}, 2]),
        ('selectMapView', 'selectMapView', ['world-a', {'force': True}, 2]),
        ('createMapView', 'createMapView', ['world-a', {'force': True}, 2]),
        ('loadMapCatalog', 'loadMapCatalog', ['world-a', {'force': True}, 2]),
        ('toggleBestQualityMaps', 'toggleBestQualityMaps', ['world-a', {'force': True}, 2]),
    ])


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_projection_control_shows_the_worlds_presentation_and_changes_it():
    result = _run("""
      const select=control('map-projection-select');
      const calls=[];
      const catalog={views:[{id:'relief',group:'terrain',title:'Relief',available:true,
          inspectable:true,layout:'world-map',url:'/api/worlds/world-a/file/01_relief.png?projection=equal-earth',
          projection:{id:'equal-earth',label:'Equal Earth'}}],
        groups:[{id:'terrain',title:'Terrain'}],evidence_classes:[],
        presentation:{projection:'equal-earth'}};
      const lens={active:'equirectangular',setActive(id){this.active=id;}};
      const request=async(url,options={})=>{calls.push([url,options.method||'GET',options.body||null]);
        return {ok:true,status:200,text:async()=>JSON.stringify(catalog),json:async()=>({})};};
      const controller=mapCatalog.create({document,elements:{...elements,mapProjectionSelect:select},
        state:{...baseState},fetch:request,window:{AtlasMapProjection:lens},
        mapWorkspace:{catalogueSelection:(payload,layer)=>({views:payload.views,groups:payload.groups,
          selected:payload.views[0]})},
        setTimeout:(fn)=>fn(),logError(){}});
      controller.init();
      (async()=>{
        await controller.loadMapCatalog();
        const shown={value:select.value,disabled:select.disabled,lens:lens.active,src:image.src};
        catalog.presentation={projection:'robinson'};
        catalog.views[0].projection={id:'robinson'};
        select.value='robinson';
        await controller.changeProjection('robinson');
        process.stdout.write(JSON.stringify({shown,after:{value:select.value,lens:lens.active},calls}));
      })();
    """)
    assert result["shown"]["value"] == "equal-earth" and result["shown"]["disabled"] is False
    assert result["shown"]["lens"] == "equal-earth"
    assert "projection=equal-earth" in result["shown"]["src"]
    patch = next(call for call in result["calls"] if call[1] == "PATCH")
    assert patch[0] == "/api/worlds/world-a/presentation"
    assert json.loads(patch[2]) == {"projection": "robinson"}
    assert result["after"]["lens"] == "robinson"

@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
@pytest.mark.parametrize('projection,expected_status,expected_projection', [
    ('robinson', 'Saved. New worlds start in this look and projection.', 'robinson'),
    ('icosahedron-turn-p01234', 'Saved. New worlds start in this look.', 'equal-earth'),
])
def test_the_look_on_screen_becomes_the_new_world_default(projection, expected_status,
                                                          expected_projection):
    """M3: Make these my defaults under Map look keeps the look and shallows in
    the app's preferences and the projection in Create's own control; this
    world's presentation is not sent anywhere."""
    result = _run("""
      const button=control('btn-map-look-defaults'), status=control('map-look-defaults-status');
      const create=control('header-map-projection');
      create.options=['equirectangular','equal-earth','robinson'].map(value=>({value}));
      create.value='equal-earth';
      const changes=[];create.dispatchEvent=event=>changes.push([event.type,create.value]);
      Object.assign(nodes,{'btn-map-look-defaults':button,'map-look-defaults-status':status,
        'header-map-projection':create});
      const saved=[];const preferences={set:changes=>saved.push(changes)};
      const calls=[];
      const state={...baseState,mapPresentation:{projection:PROJECTION,map_style:'woodcut',shallows:'ripples',
        style_options:[{id:'natural'},{id:'woodcut'}]}};
      class Event{constructor(type){this.type=type;}}
      const controller=mapCatalog.create({document,elements,state,preferences,Event,
        fetch:async(url,options={})=>{calls.push([url,options.method||'GET']);return {ok:true};}});
      controller.init();
      button.listeners.get('click').forEach(handler=>handler({}));
      process.stdout.write(JSON.stringify({saved,changes,status:status.textContent,
        projection:create.value,sent:calls.filter(call=>call[1]!=='GET')}));
    """.replace('PROJECTION', json.dumps(projection)))
    assert result["saved"] == [{"defaults": {"mapLook": {"map_style": "woodcut", "shallows": "ripples"}}}]
    assert result["status"] == expected_status
    assert result["projection"] == expected_projection
    assert result["changes"] == ([["change", "robinson"]] if projection == "robinson" else [])
    assert result["sent"] == []


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_fixed_look_is_not_offered_as_the_new_world_default():
    """A flat, ring or torus world draws in one look with none to choose
    (world/flat_library.py's presentation has no style options). Make these
    my defaults said "Saved" there while the preferences dropped the look;
    it now waits, saying why, and saves nothing."""
    result = _run("""
      const button=control('btn-map-look-defaults'), status=control('map-look-defaults-status');
      Object.assign(nodes,{'btn-map-look-defaults':button,'map-look-defaults-status':status});
      const saved=[];const preferences={set:changes=>saved.push(changes)};
      const told=[];const interactionState={setDisabled:(node,disabled,reason)=>{
        node.disabled=disabled;told.push([disabled,reason]);}};
      const state={...baseState,mapPresentation:{projection:'flat_sheet',map_style:'flat',shallows:'ripples',
        style_options:[]}};
      const controller=mapCatalog.create({document,elements,state,preferences,interactionState,
        fetch:async()=>({ok:true})});
      controller.init();
      controller.syncProjectionControl?.();
      button.listeners.get('click').forEach(handler=>handler({}));
      process.stdout.write(JSON.stringify({saved,told,disabled:button.disabled,status:status.textContent}));
    """)
    assert result["saved"] == []
    assert result["status"] == ""
    assert result["disabled"] is True
    assert result["told"][-1] == [True, "This map draws in one fixed look. Open a planet’s map to make its look your default."]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_returning_from_scenes_reopens_the_map_the_world_was_left_on():
    # Scenes is its own page: "Back to the world" is a full page load, so the
    # map shown must come from the window's session, not the page's memory.
    result = _run("""
      const views=[{id:'relief',group:'terrain',title:'Relief',available:true,
          inspectable:true,layout:'world-map',url:'/relief.png'},
        {id:'biomes',group:'climate',title:'Biomes',available:true,
          inspectable:true,layout:'world-map',url:'/biomes.png'}];
      const catalog={views,groups:[{id:'terrain'},{id:'climate'}],evidence_classes:[]};
      const store=new Map();
      const sessionStorage={getItem:key=>store.has(key)?store.get(key):null,
        setItem:(key,value)=>store.set(key,String(value))};
      const page=state=>mapCatalog.create({document,elements,state,sessionStorage,
        fetch:async()=>({ok:true,status:200,text:async()=>JSON.stringify(catalog)}),
        mapWorkspace:{catalogueSelection:(payload,id)=>({views:payload.views,
          groups:payload.groups,selected:payload.views.find(v=>v.id===id)||payload.views[0]}),
          catalogueEntries:()=>[]},
        setTimeout:(fn)=>fn(),logError(){}});
      (async()=>{
        const first={...baseState};
        const before=page(first); before.init();
        await before.loadMapCatalog();
        const opened=first.activeLayer;
        before.selectMapView('biomes');
        const back={...baseState};
        const after=page(back); after.init();
        await after.loadMapCatalog();
        const other={...baseState,activeWorldId:'world-b'};
        const elsewhere=page(other); elsewhere.init();
        await elsewhere.loadMapCatalog();
        process.stdout.write(JSON.stringify({opened,returned:back.activeLayer,
          otherWorld:other.activeLayer}));
      })();
    """)
    assert result == {"opened": "relief", "returned": "biomes", "otherWorld": "relief"}


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_an_atlas_card_is_one_target_so_its_blank_ground_opens_the_plate():
    result = _run("""
      const views=[{id:'atlas_world_named',group:'atlas',title:'Illustrated world',available:true,
          inspectable:false,layout:'atlas-plate',url:'/api/worlds/world-a/file/plates/00-world.png'},
        {id:'atlas_world_unlabelled',group:'atlas',title:'Illustrated world',available:true,
          inspectable:false,layout:'atlas-plate',url:'/api/worlds/world-a/file/plates/00-world-unlabelled.png'}];
      const state={...baseState,activeLayer:'relief',mapCatalog:views,mapCatalogGroups:[{id:'atlas',title:'Atlas'}]};
      const selected=[];
      const controller=mapCatalog.create({document,elements,state,
        fetch:async()=>({ok:false,status:500,text:async()=>'{}'}),
        setTimeout:(fn)=>fn(),logError(){}});
      controller.init();
      const record=()=>selected.push(state.activeLayer);
      const nameButton={disabled:false,dataset:{layer:'atlas_world_named'},closest(){return null;}};
      const entry={querySelector:()=>nameButton};
      const ground={closest:selector=>selector==='.atlas-map-entry'?entry:null};
      [...layerBar.listeners.get('click')][0]({target:ground}); record();
      const chip={disabled:false,dataset:{layer:'atlas_world_unlabelled'},closest:selector=>selector.includes('data-map-atlas-variant')?chip:null};
      [...layerBar.listeners.get('click')][0]({target:chip}); record();
      const elsewhere={closest:()=>null};
      [...layerBar.listeners.get('click')][0]({target:elsewhere}); record();
      process.stdout.write(JSON.stringify(selected));
    """)
    assert result == ["atlas_world_named", "atlas_world_unlabelled", "atlas_world_unlabelled"]


def test_the_atlas_card_lights_as_one_on_hover():
    styles = (WEB / "styles.css").read_text(encoding="utf-8")
    assert ".atlas-map-entry:hover { background: var(--bg-hover); }" in styles
    assert ".atlas-map-entry:hover > .layer-btn { background: transparent" in styles
    assert ".atlas-map-entry { cursor: pointer; }" in styles


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_palette_save_keeps_filters_refreshes_controls_and_cleans_up_listeners():
    result = _run("""
      nodes['map-style-select']=control('palette');
      nodes['map-style-note']=control('note');
      nodes['map-style-swatches']=control('swatches');
      const options=[{id:'natural',label:'Natural',note:'Sage',swatches:['#123456']},
        {id:'dusk',label:'Dusk',note:'Slate',swatches:['#654321']}];
      const filter={selected:new Set(['forest']),overlays:{rivers:false}};
      const state={...baseState,mapPresentation:{projection:'robinson',
        map_style:'natural',style_options:options},dynamicMapFilters:{biomes:filter}};
      const sent=[], changed=[];
      windowTarget.CustomEvent = class {
        constructor(type, options) { this.type=type; this.detail=options.detail; }
      };
      document.dispatchEvent = event => changed.push([event.type, event.detail]);
      const controller=mapCatalog.create({document,window:windowTarget,state,elements,
        URL,origin:'http://localhost',requestAnimationFrame:()=>{},
        mapWorkspace:{catalogueSelection:()=>({views:[{id:'relief',group:'terrain',
          title:'Relief',url:'/relief.png',available:true}],
          groups:[{id:'terrain',title:'Terrain'}],selected:null}),
          catalogueEntries:()=>[]},
        fetch:async(url,config)=>{
          if(config.method==='PATCH'){sent.push(JSON.parse(config.body));return {ok:true};}
          return {ok:true,text:async()=>JSON.stringify({presentation:{projection:'robinson',
            map_style:'dusk',appearance_revision:'1-new',style_options:options}})};
        }});
      controller.init();controller.syncProjectionControl();
      controller.changeMapStyle('dusk').then(ok=>{
        controller.dispose();
        process.stdout.write(JSON.stringify({ok,sent,changed,style:nodes['map-style-select'].value,
          disabled:nodes['map-style-select'].disabled,projection:state.mapPresentation.projection,
          selected:[...filter.selected],rivers:filter.overlays.rivers,
          listeners:nodes['map-style-select'].listeners.get('change').size,
          note:nodes['map-style-note'].textContent}));
      });
    """)
    assert result['ok'] is True and result['sent'] == [{'map_style': 'dusk'}]
    assert result['changed'] == [['cartovox:map-look-changed', {'worldId': 'world-a'}]]
    assert result['style'] == 'dusk' and result['projection'] == 'robinson'
    assert result['selected'] == ['forest'] and result['rivers'] is False
    assert result['listeners'] == 0 and result['disabled'] is False
    # The look is on the map; the note carries state only.
    assert result['note'] == ''


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_rivers_aid_saves_the_choice_and_every_data_map_follows():
    """A tester: "Can we get a button to toggle rivers on and off please?"
    The aid is made by map-extras.js; the catalogue hears its clicks."""
    result = _run("""
      const rivers=control('btn-map-rivers');nodes['btn-map-rivers']=rivers;
      const clicks=[];
      document.addEventListener=(name,handler)=>{if(name==='click')clicks.push(handler);};
      document.removeEventListener=(name,handler)=>{const at=clicks.indexOf(handler);if(at>=0)clicks.splice(at,1);};
      const biomes={selected:new Set(['forest']),overlays:{rivers:true,lakes:true}};
      const koppen={selected:new Set(),overlays:{lakes:true}};
      const otherWorld={selected:new Set(),overlays:{rivers:true}};
      const options=[{id:'natural',label:'Natural',swatches:[]}];
      const state={...baseState,mapPresentation:{projection:'robinson',map_style:'natural',
          shallows:'glow',rivers:true,style_options:options},
        dynamicMapFilters:{'world-a:biomes':biomes,'world-a:koppen':koppen,'world-b:biomes':otherWorld}};
      const sent=[];
      const controller=mapCatalog.create({document,window:windowTarget,state,elements,
        URL,origin:'http://localhost',requestAnimationFrame:()=>{},
        mapWorkspace:{catalogueSelection:()=>({views:[{id:'relief',group:'terrain',
          title:'Relief',url:'/relief.png',available:true}],
          groups:[{id:'terrain',title:'Terrain'}],selected:null}),catalogueEntries:()=>[]},
        fetch:async(url,config)=>{
          if(config.method==='PATCH'){sent.push(JSON.parse(config.body));return {ok:true};}
          return {ok:true,text:async()=>JSON.stringify({presentation:{projection:'robinson',
            map_style:'natural',shallows:'glow',rivers:sent.at(-1)?.rivers ?? true,
            appearance_revision:'2-natural-glow-norivers',style_options:options}})};
        }});
      controller.init();controller.syncProjectionControl();
      const before=rivers.attrs.get('aria-pressed');
      clicks[0]({target:{closest:selector=>selector==='#btn-map-rivers'?rivers:null}});
      setTimeout(()=>{
        const after=rivers.attrs.get('aria-pressed');
        const disabled=rivers.disabled;
        const shown=controller.riversShown();
        controller.dispose();
        process.stdout.write(JSON.stringify({before,after,sent,disabled,listeners:clicks.length,
          biomes:biomes.overlays,koppen:koppen.overlays,otherWorld:otherWorld.overlays,shown}));
      },60);
    """)
    assert result["before"] == "true" and result["after"] == "false"
    assert result["sent"] == [{"rivers": False}]
    assert result["disabled"] is False and result["shown"] is False
    # Every data map of this world follows; a map without the box and a
    # different world are left alone. Lakes are not rivers.
    assert result["biomes"] == {"rivers": False, "lakes": True}
    assert result["koppen"] == {"lakes": True}
    assert result["otherWorld"] == {"rivers": True}
    assert result["listeners"] == 0


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_failed_palette_save_restores_selection_and_reports_recoverable_error():
    result = _run("""
      nodes['map-style-select']=control('palette');nodes['map-style-note']=control('note');
      const state={...baseState,mapPresentation:{projection:'robinson',map_style:'natural',
        style_options:[{id:'natural',label:'Natural',swatches:[]}]}};
      const controller=mapCatalog.create({document,window:windowTarget,state,elements,
        fetch:async()=>({ok:false,status:500})});
      controller.init();
      controller.changeMapStyle('dusk').then(ok=>process.stdout.write(JSON.stringify({
        ok,style:nodes['map-style-select'].value,disabled:nodes['map-style-select'].disabled,
        note:nodes['map-style-note'].textContent})));
    """)
    assert result['ok'] is False
    assert result['style'] == 'natural' and result['disabled'] is False
    assert 'Could not update' in result['note']


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_world_kept_as_its_picture_opens_on_it_once():
    """D-5: an author who kept their imported picture as the map sees it
    first; after that the view they pick stands through catalogue reloads."""
    result = _run("""
      const catalog={views:[{id:'relief',group:'terrain',title:'Relief',available:true},
          {id:'imported_map',group:'cartography',title:'Your map, as imported',available:true}],
        groups:[{id:'terrain',title:'Terrain'},{id:'cartography',title:'Cartography'}],
        evidence_classes:[],presentation:{projection:'equal-earth',home_view:'imported_map'}};
      const asked=[];
      const state={...baseState,activeLayer:'relief'};
      const controller=mapCatalog.create({document,elements,state,
        fetch:async()=>({ok:true,status:200,text:async()=>JSON.stringify(catalog)}),
        mapWorkspace:{catalogueSelection:(payload,layer)=>{asked.push(layer);
          return {views:payload.views,groups:payload.groups,
            selected:payload.views.find(view=>view.id===layer)||payload.views[0]};}},
        setTimeout:(fn)=>fn(),logError(){}});
      controller.init();
      (async()=>{
        await controller.loadMapCatalog();
        state.activeLayer='relief';
        await controller.loadMapCatalog();
        process.stdout.write(JSON.stringify(asked));
      })();
    """)
    assert result == ["imported_map", "relief"]


FAKE_IMAGE = """
  class FakeImage {
    constructor(){this.complete=false;this.naturalWidth=0;this.naturalHeight=0;}
    set src(value){this._src=value;Promise.resolve().then(()=>{
      this.complete=true;this.naturalWidth=100;this.naturalHeight=50;this.onload?.();});}
    get src(){return this._src;}
    decode(){return Promise.resolve();}
  }
"""


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_shown_pictures_are_held_decoded_within_a_byte_budget():
    # A held picture is what makes a return to a view instant: the browser
    # shows an address it already holds without a request or a decode.
    result = _run(FAKE_IMAGE + """
      const cache=mapCatalog.createPictureCache({Image:FakeImage,maxBytes:100*50*4*2});
      cache.keep('/a.png');                       // no revision: not one picture
      cache.keep('/b.png?rev=1');cache.keep('/c.png?rev=1');
      (async()=>{
        await Promise.resolve();await Promise.resolve();
        const early={a:cache.has('/a.png'),b:cache.has('/b.png?rev=1')};
        cache.keep('/b.png?rev=1');               // b becomes the most recent
        cache.keep('/d.png?rev=1');
        await Promise.resolve();await Promise.resolve();
        process.stdout.write(JSON.stringify({early,size:cache.size(),bytes:cache.bytes(),
          b:cache.has('/b.png?rev=1'),c:cache.has('/c.png?rev=1'),d:cache.has('/d.png?rev=1')}));
      })();
    """)
    assert result == {"early": {"a": False, "b": True}, "size": 2,
                      "bytes": 100 * 50 * 4 * 2, "b": True, "c": False, "d": True}


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_view_seen_at_its_denser_drawing_reopens_on_it_directly():
    # Before, every visit showed the plain sheet, waited for it, and only
    # then asked for the denser drawing and swapped: two loads a visit.
    result = _run(FAKE_IMAGE + """
      const state={...baseState,activeLayer:'biomes'};
      const view={id:'biomes',group:'terrain',title:'Biomes',available:true,
        url:'/dyn?view=biomes&rev=1',layout:'figure',dynamic:{endpoint:'/dyn?view=biomes&rev=1',
          categories:[],overlays:[]}};
      state.mapCatalog=[view];
      const detail='/scaled?view=biomes&scale=2&rev=1';
      const pictureCache=mapCatalog.createPictureCache({Image:FakeImage});
      const controller=mapCatalog.create({document,window:windowTarget,state,
        elements,URL,origin:'http://localhost:8125',pictureCache,
        mapDetailTarget:()=>({url:detail,scale:2,original:false}),
        mapWorkspace:{resetView:()=>({zoom:1,pan:{x:0,y:0}})}});
      controller.displayMapView(view);
      const first=image.src;
      pictureCache.keep(detail);
      (async()=>{
        await Promise.resolve();await Promise.resolve();
        controller.displayMapView(view);
        process.stdout.write(JSON.stringify({first,second:image.src,
          scale:state.mapDetailActiveScale,active:state.mapDetailActiveUrl,
          filtering:image.classes.has('is-filtering')}));
      })();
    """)
    assert result["first"].startswith("/dyn?view=biomes")
    assert result["second"] == "/scaled?view=biomes&scale=2&rev=1"
    assert result["scale"] == 2 and result["active"] == result["second"]
    assert result["filtering"] is False


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
@pytest.mark.parametrize('memory,budget_mib', [(None, 96), (2, 48), (4, 48), (8, 96), (16, 192)])
def test_picture_cache_budget_follows_memory_and_unknown_is_conservative(memory, budget_mib):
    result = _run(f"""
      class FakeImage {{
        constructor() {{ this.complete=true;this.naturalWidth=4096;this.naturalHeight=2048; }}
        set src(value) {{ this.onload(); }}
      }}
      const cache=mapCatalog.createPictureCache({{Image:FakeImage,deviceMemory:{json.dumps(memory)}}});
      for(let n=0;n<9;n++)cache.keep(`/map${{n}}?rev=one`);
      process.stdout.write(JSON.stringify({{bytes:cache.bytes(),size:cache.size()}}));
    """)
    assert result['bytes'] <= budget_mib * 1024 * 1024
    assert result['size'] == budget_mib // 32


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_an_oversized_picture_is_displayable_but_not_retained_over_budget():
    result = _run("""
      let width=512;
      class FakeImage {
        constructor(){this.complete=true;this.naturalWidth=width;this.naturalHeight=512;}
        set src(value){this.onload();}
      }
      const cache=mapCatalog.createPictureCache({Image:FakeImage,maxBytes:2*1024*1024});
      cache.keep('/small?rev=one');width=8192;
      const large=cache.keep('/large?rev=one');
      process.stdout.write(JSON.stringify({small:cache.has('/small?rev=one'),large:cache.has('/large?rev=one'),
              returned:Boolean(large),bytes:cache.bytes()}));
    """)
    assert result == {'small': True, 'large': False, 'returned': True, 'bytes': 1024 * 1024}


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_byte_pressure_evicts_large_holders_before_small_views():
    result = _run("""
      let width=2;
      class FakeImage {
        constructor(){this.complete=true;this.naturalWidth=width;this.naturalHeight=1;}
        set src(value){this.onload();}
      }
      const cache=mapCatalog.createPictureCache({Image:FakeImage,maxBytes:64});
      cache.keep('/small1?rev=one');width=8;cache.keep('/large?rev=one');
      width=2;cache.keep('/small2?rev=one');cache.keep('/small3?rev=one');
      width=4;cache.keep('/new?rev=one');
      process.stdout.write(JSON.stringify({small:cache.has('/small1?rev=one'),large:cache.has('/large?rev=one'),bytes:cache.bytes()}));
    """)
    assert result == {'small': True, 'large': False, 'bytes': 40}


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_every_category_shows_visible_and_accessible_availability_counts():
    workspace = json.dumps(str(WEB / 'map-workspace.js'))
    result = _run(f"""
      const state={{...baseState,mapCatalogGroups:[
        {{id:'terrain',title:'Terrain'}},{{id:'climate',title:'Climate'}},
        {{id:'water',title:'Water'}}
      ],mapCatalog:[
        {{id:'one',group:'terrain',title:'One',available:true}},
        {{id:'two',group:'terrain',title:'Two',available:true}},
        {{id:'three',group:'climate',title:'Three',available:true}},
        {{id:'four',group:'climate',title:'Four',available:false}},
        {{id:'five',group:'water',title:'Five',available:false}},
      ]}};
      const controller=mapCatalog.create({{document,window:windowTarget,state,elements,
        mapWorkspace:require({workspace}),requestAnimationFrame:()=>{{}}}});
      controller.renderMapCatalog();
      process.stdout.write(JSON.stringify(categoryBar.innerHTML));
    """)
    assert 'aria-label="Terrain, 2 available of 2 maps"' in result
    assert 'aria-label="Climate, 1 available of 2 maps"' in result
    assert 'aria-label="Water, 0 available of 1 maps"' in result
    assert result.count('class="map-category-count"') == 3
    assert 'aria-hidden="true">2/2</span>' in result
    assert 'aria-hidden="true">1/2</span>' in result
    assert 'aria-hidden="true">0/1</span>' in result


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_shared_season_retains_preference_across_supported_legacy_and_worlds():
    result = _run("""
      const seasons=['annual','midwinter','spring','midsummer','autumn'].map(key=>({key,label:key}));
      const natural={id:'natural_colour',title:'Natural',available:true,group:'terrain',url:'/natural',
        dynamic:{mode:'natural',endpoint:'/map?view=natural_colour',parameters:[{key:'season',default:'annual',options:seasons}]}};
      const maritime={...natural,id:'maritime_accessibility',dynamic:{...natural.dynamic,
        endpoint:'/map?view=maritime_accessibility',parameters:[{key:'origin',default:'port-a',options:[{key:'port-a'}]},
          {key:'season',default:'annual',options:seasons}]}};
      const legacy={...natural,dynamic:{...natural.dynamic,parameters:[{key:'season',default:'annual',options:seasons.slice(0,1)}]}};
      const scenario={...natural,id:'bird_migration',dynamic:{...natural.dynamic,
        parameters:[{key:'season',default:'spring',options:seasons.slice(2,3)}]}};
      const state={...baseState,mapCatalog:[natural,maritime,scenario],activeLayer:'natural_colour'};
      const controller=mapCatalog.create({document,window:windowTarget,state,elements,mapWorkspace,URL,origin:'http://local',requestAnimationFrame:()=>{}});
      controller.init();
      controller.setMapSeason('midsummer');
      const summer=controller.dynamicMapFilter(natural).parameters.season;
      const marine=controller.dynamicMapFilter(maritime);marine.parameters.origin='port-a';marine.variant='travel';
      const marineSeason=marine.parameters.season;
      const legacySeason=controller.dynamicMapFilter(legacy).parameters.season;
      const fallback=controller.mapSeason(legacy);
      const unsupported=controller.mapSeason({id:'temperature'});
      const scenarioSeason=controller.dynamicMapFilter(scenario).parameters.season;
      const rejected=controller.restoreMapSeason(scenario,'spring');
      const originalWorld=controller.mapViewUrl(natural);
      state.activeWorldId='world-b';const other=controller.dynamicMapFilter(natural).parameters.season;
      state.activeWorldId='world-a';const back=controller.dynamicMapFilter(natural).parameters.season;
      const perView={origin:marine.parameters.origin,variant:marine.variant};
      controller.dispose();controller.init();const disposed=controller.dynamicMapFilter(natural).parameters.season;
      process.stdout.write(JSON.stringify({summer,marineSeason,legacySeason,fallback,unsupported,scenarioSeason,rejected,other,back,disposed,originalWorld,perView}));
    """)
    assert result['summer'] == result['marineSeason'] == result['back'] == 'midsummer'
    assert result['legacySeason'] == result['other'] == result['disposed'] == 'annual'
    assert result['fallback']['preferred'] == 'midsummer'
    assert result['fallback']['effective'] == 'annual'
    assert 'unavailable here' in result['fallback']['note']
    # A map with no seasons says nothing about them.
    assert result['unsupported'] is None
    assert result['scenarioSeason'] == 'spring' and result['rejected'] is False
    assert 'season=midsummer' in result['originalWorld']
    assert result['perView'] == {'origin': 'port-a', 'variant': 'travel'}


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_shared_season_uses_real_saved_wind_entries_and_restores_saved_views():
    result = _run("""
      const seasons=['annual','midwinter','spring','midsummer','autumn'].map(key=>({key,label:key}));
      const natural={id:'natural_colour',title:'Natural',group:'terrain',available:true,url:'/natural',
        dynamic:{mode:'natural',endpoint:'/map?view=natural_colour',parameters:[{key:'season',default:'annual',options:seasons}]}};
      const winds=['midwinter','spring','midsummer'].map(key=>({id:'wind_'+key,title:key+' winds',
        available:true,group:'water_air',url:'/wind_'+key+'.png',layout:'world-map'}));
      const state={...baseState,mapCatalog:[natural,...winds],activeLayer:'natural_colour'};
      const controller=mapCatalog.create({document,window:windowTarget,state,elements,mapWorkspace,URL,origin:'http://local',requestAnimationFrame:()=>{}});
      controller.init();controller.setMapSeason('midsummer');controller.selectMapView('wind_midwinter');
      const followed={id:state.activeLayer,url:image.src,season:controller.mapSeason(winds[2])};
      controller.setMapSeason('spring');const spring={id:state.activeLayer,url:image.src};
      const refused=controller.setMapSeason('autumn');
      controller.restoreMapSeason(winds[0]);controller.selectMapView('wind_midwinter');
      const restored=state.activeLayer;
      controller.selectMapView('natural_colour');const returned=controller.dynamicMapFilter(natural).parameters.season;
      process.stdout.write(JSON.stringify({followed,spring,refused,restored,returned}));
    """)
    assert result['followed']['id'] == 'wind_midwinter'
    assert result['followed']['url'].endswith('/wind_midwinter.png')
    assert len(result['followed']['season']['options']) == 3
    assert result['spring']['id'] == 'wind_spring'
    assert result['spring']['url'].endswith('/wind_spring.png')
    assert result['refused'] is False
    assert result['restored'] == 'wind_midwinter'
    assert result['returned'] == 'midwinter'


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_seasonless_map_after_winds_has_no_season_in_its_key():
    """Board item 47: after Winds, Tolkien and Modern (relief in a style,
    no seasons) kept "Midsummer retained for compatible maps…" in their key.
    Switching to a seasonless map rebuilds its key without any season line,
    and the season chosen on Winds still waits for the next seasonal map."""
    result = _run("""
      const seasons=['annual','midwinter','spring','midsummer','autumn'].map(key=>({key,label:key}));
      const natural={id:'natural_colour',title:'Natural',group:'terrain',available:true,url:'/natural',
        dynamic:{mode:'natural',endpoint:'/map?view=natural_colour',parameters:[{key:'season',default:'annual',options:seasons}]}};
      const winds=['midwinter','midsummer'].map(key=>({id:'wind_'+key,title:key+' winds',
        available:true,group:'water_air',url:'/wind_'+key+'.png',layout:'world-map'}));
      const relief={id:'relief',title:'Relief',group:'terrain',available:true,url:'/relief.png',layout:'world-map'};
      const state={...baseState,mapCatalog:[relief,natural,...winds],activeLayer:'relief'};
      const controller=mapCatalog.create({document,window:windowTarget,state,elements,mapWorkspace,URL,origin:'http://local',requestAnimationFrame:()=>{}});
      controller.init();
      controller.selectMapView('wind_midsummer');
      const onWinds=controller.mapSeason(winds[1]);
      controller.selectMapView('relief');
      const onRelief=controller.mapSeason(relief);
      const tolkien=controller.mapSeason({...relief,id:'style_tolkien'});
      controller.selectMapView('natural_colour');
      const kept=controller.dynamicMapFilter(natural).parameters.season;
      process.stdout.write(JSON.stringify({onWinds:onWinds&&onWinds.effective,onRelief,tolkien,kept}));
    """)
    assert result == {'onWinds': 'midsummer', 'onRelief': None, 'tolkien': None, 'kept': 'midsummer'}


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
@pytest.mark.parametrize("departure", ["same", "projection", "world", "disabled", "sheet", "explicit", "gesture"])
def test_layer_camera_preserves_only_compatible_world_maps(departure):
    result = _run("""
      const state={...baseState};
      const keep=control('map-keep-view');keep.checked=true;nodes[keep.id]=keep;
      const first={id:'relief',available:true,title:'Relief',url:'/relief.png',
        layout:'world-map',projection:{id:'equal-earth'}};
      const second={...first,id:'temperature',url:'/temperature.png'};
      state.mapCatalog=[first,second];
      let restores=0;
      const controller=mapCatalog.create({document,window:windowTarget,state,elements,
        mapWorkspace,requestAnimationFrame:()=>{},
        captureMapCamera:()=>({zoom:3,longitude:24,latitude:15}),
        restoreMapCamera:()=>restores++});
      controller.init();controller.selectMapView('relief');
      state.mapZoom=3;state.mapPan={x:35,y:18};
      if(DEPARTURE==='projection')second.projection={id:'robinson'};
      if(DEPARTURE==='world')state.activeWorldId='world-b';
      if(DEPARTURE==='disabled')keep.checked=false;
      if(DEPARTURE==='sheet')second.layout='sheet';
      controller.selectMapView('temperature',DEPARTURE==='explicit'?{preserveCamera:false}:{});
      if(DEPARTURE==='gesture'){state.mapZoom=4;state.mapPan={x:55,y:24};}
      for(const listener of [...image.listeners.get('load')||[]])listener();
      process.stdout.write(JSON.stringify({zoom:state.mapZoom,pan:state.mapPan,restores}));
    """.replace('DEPARTURE', json.dumps(departure)))
    if departure == "same":
        assert result == {"zoom": 3, "pan": {"x": 35, "y": 18}, "restores": 1}
    elif departure == "gesture":
        assert result == {"zoom": 4, "pan": {"x": 55, "y": 24}, "restores": 0}
    else:
        assert result == {"zoom": 1, "pan": {"x": 0, "y": 0}, "restores": 0}


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_repeating_a_dynamic_detail_control_does_not_leave_a_busy_image():
    result = _run("""
      const state={...baseState,activeLayer:'temperature'};
      const view={id:'temperature',available:true,url:'/temperature.png',layout:'world-map',
        dynamic:{mode:'scalar',categories:[],parameters:[],overlays:[]}};
      state.mapCatalog=[view];
      const controller=mapCatalog.create({document,window:windowTarget,state,elements,
        mapDetailTarget:()=>({url:'/ready-detail.png',original:false}),
        cancelMapDetailRequest:()=>image.removeAttribute('aria-busy'),
        requestMapDetail:()=>{}});
      controller.refreshActiveDynamicMap();controller.refreshActiveDynamicMap();
      process.stdout.write(JSON.stringify({busy:image.getAttribute('aria-busy')}));
    """)
    assert result == {"busy": None}


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
@pytest.mark.parametrize("saved,expected", [("cividis", "cividis"), ("obsolete", "default")])
def test_palette_default_is_validated_and_applies_to_another_world(saved, expected):
    result = _run("""
      const state={...baseState};
      const controller=mapCatalog.create({document,window:windowTarget,state,elements,
        storage:{getItem:key=>key==='cartovox.mapPalette.temperature'?SAVED:null}});
      const view={id:'temperature',dynamic:{mode:'scalar',categories:[],overlays:[],
        parameters:[{key:'palette',default:'default',options:[{key:'default'},{key:'cividis'}]}]}};
      const first=controller.dynamicMapFilter(view).parameters.palette;
      state.activeWorldId='world-b';
      const second=controller.dynamicMapFilter(view).parameters.palette;
      process.stdout.write(JSON.stringify([first,second]));
    """.replace('SAVED', json.dumps(saved)))
    assert result == [expected, expected]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_revisiting_a_loading_layer_ignores_its_older_camera_callbacks():
    result = _run("""
      const state={...baseState,mapCatalog:['relief','temperature'].map(id=>({id,
        available:true,title:id,url:'/'+id+'.png',layout:'world-map'}))};
      let restored=0;
      const controller=mapCatalog.create({document,window:windowTarget,state,elements,
        mapWorkspace,requestAnimationFrame:()=>{},captureMapCamera:()=>({x:.5,y:.5,zoom:3}),
        restoreMapCamera:()=>restored++});
      controller.init();controller.selectMapView('relief');state.mapZoom=3;
      controller.selectMapView('temperature');controller.selectMapView('relief');controller.selectMapView('temperature');
      for(const listener of [...image.listeners.get('load')||[]])listener();
      process.stdout.write(JSON.stringify({restored}));
    """)
    assert result == {'restored': 1}

"""A Key sheet keeps its source filters while excluding geographic tools."""
import json
import subprocess
from pathlib import Path

from test_map_catalog_module import _run

ROOT = Path(__file__).resolve().parents[1]


def node(script):
    result = subprocess.run(['node', '-e', script], cwd=ROOT, capture_output=True, text=True, timeout=20)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def test_key_mode_is_default_off_per_world_and_does_not_mutate_source_geometry():
    result = node("""
      const Key=require('./web/map-key-view.js');
      const Interactions=require('./web/map-interactions.js');
      const Detail=require('./web/map-detail.js');
      const view={id:'biomes',title:'Biomes',available:true,layout:'world-map',inspectable:true,
        geo_frame:{left:0,top:0,width:1,height:1},dynamic:{categories:[]},
        resolution:{selector:true,mode:'saved_field_rerender',tiles:{enabled:true}}};
      const original=JSON.stringify(view);
      const state={activeWorldId:'a',activeLayer:'biomes',mapCatalog:[view],mapDetailSelections:{}};
      const interactions=Interactions.create({state});const detail=Detail.create({state});
      const before=interactions.currentMapIsInspectable();
      Key.set(state,view,true);const sheet=interactions.currentMapView();
      const keyed={inspectable:interactions.currentMapIsInspectable(),layout:sheet.layout,
        tiles:sheet.resolution.tiles,wholeSheet:Boolean(detail.capability(sheet)),key:detail.detailKey(sheet)};
      state.activeWorldId='b';const other=Key.enabled(state,view);
      state.activeWorldId='a';Key.set(state,view,false);
      console.log(JSON.stringify({before,keyed,other,after:interactions.currentMapIsInspectable(),
        literal:original===JSON.stringify(view),same:Key.display(state,view)===view}));
    """)
    assert result == {'before': True, 'keyed': {'inspectable': False, 'layout': 'legend-sheet',
                      'tiles': None, 'wholeSheet': True, 'key': 'a:biomes:key'},
                      'other': False, 'after': True, 'literal': True, 'same': True}


def test_catalog_key_toggle_keeps_filters_urls_and_normal_details_separate():
    result = _run("""
      const state={...baseState,activeLayer:'biomes',activeMapGroup:'life_society'};
      const view={id:'biomes',title:'Biomes',group:'life_society',layout:'world-map',available:true,
        url:'/api/worlds/world-a/file/02_biomes.png?rev=saved',dynamic:{mode:'categories',
          endpoint:'/api/worlds/world-a/dynamic-map/biomes?rev=saved',
          categories:[{key:'a',label:'Sea',color:'#123456'},{key:'b',label:'Forest',color:'#456789'}]}};
      state.mapCatalog=[view];const legends=[];
      const controller=mapCatalog.create({state,document,window:windowTarget,URL,
        origin:'http://localhost',elements,renderMapLayerLegend:v=>legends.push(v)});
      const filter=controller.dynamicMapFilter(view);filter.selected.delete('b');
      const normal=controller.mapViewUrl(view);
      const toggled=controller.toggleMapKey('biomes');const keyed=image.src;
      const keyHtml=controller.renderMapLibraryEntry({views:[view]});
      const globe=controller.mapViewUrl(view,{key:false});
      controller.toggleMapKey('biomes');
      const restored=image.src,normalHtml=controller.renderMapLibraryEntry({views:[view]});
      controller.toggleMapKey('biomes');controller.clearMapCatalog();
      console.log(JSON.stringify({normal,keyed,globe,toggled,
        classes:[...filter.selected],keyHtml,normalHtml,restored,
        cleared:!viewport.classList.contains('is-key-view')}));
    """)
    assert result['toggled'] and result['keyed'] == result['normal'] + '&key=1'
    assert result['globe'] == result['normal'] == result['restored']
    assert result['classes'] == ['a']
    assert result['cleared']
    assert 'data-map-key="biomes"' in result['keyHtml'] and 'aria-pressed="true"' in result['keyHtml']
    assert 'aria-pressed="false"' in result['normalHtml']


def test_key_url_keeps_projection_and_unicode_paths_and_marks_svg_download():
    result = node("""
      const Key=require('./web/map-key-view.js');const Detail=require('./web/map-detail.js');
      const detail=Detail.create({state:{activeWorldId:'w'}});
      console.log(JSON.stringify({url:Key.url('/map?projection=equal-earth&species=coffee&key=1','http://localhost',true),
        name:detail.downloadName({id:'vector_sheet',download_name:'world.svg'},1,true)}));
    """)
    assert result['url'] == '/map?projection=equal-earth&species=coffee&key=1'
    assert result['name'] == 'world_key.svg'


def test_delayed_normal_tile_fallback_and_scheduled_retry_cannot_reopen_key_or_old_world():
    result = node("""
      const Detail=require('./web/map-detail.js');
      (async()=>{
        const results=[];
        for(const mode of ['key','world','scheduled']){
          const state={activeWorldId:'a',activeLayer:'biomes',mapDetailSelections:{},mapDetailRequestToken:0};
          const view={id:'biomes',resolution:{selector:true,mode:'saved_field_rerender'}};
          let current=view,resolve,fetches=0;const timers=[];
          const select={options:[],value:''};
          const detail=Detail.create({state,currentMapView:()=>current,
            elements:{mapDetailSelect:select},setTimeout:fn=>timers.push(fn),
            mapWorkspace:{detailTarget:()=>{fetches++;return null;}},
            mapTiles:{create:()=>({eligible:()=>true,render:()=>new Promise(r=>resolve=r),clear:()=>{}})}});
          detail.request(view);
          if(mode==='scheduled'){
            resolve('unplaced');await new Promise(r=>setImmediate(r));current={...view,key_mode:true};
          }else{
            if(mode==='key')current={...view,key_mode:true};else state.activeWorldId='b';
            resolve(false);await new Promise(r=>setImmediate(r));
          }
          for(const timer of timers)timer();
          results.push({mode,fetches});
        }
        console.log(JSON.stringify(results));
      })();
    """)
    assert result == [{'mode': 'key', 'fetches': 0}, {'mode': 'world', 'fetches': 0},
                      {'mode': 'scheduled', 'fetches': 0}]


def test_editor_cannot_interpret_key_paper_as_world_coordinates():
    result = node("""
      const fs=require('fs'),source=fs.readFileSync('./web/editor.js','utf8');
      const start=source.indexOf('  mapCoordinate(event, clamp) {');
      const end=source.indexOf('  operationForActiveTool()',start);
      let keyed=false,calls=0;
      global.document={getElementById:id=>id==='map-viewport'?{classList:{contains:()=>keyed}}:{}};
      global.window={AtlasMapGeometry:{geoRectForImage:()=>({}),pointToLatLon:()=>{calls++;return {lat:10,lon:20};}}};
      global.editorAppBridge=()=>({currentGeoFrame:()=>null});
      const reader=eval('({'+source.slice(start,end)+'})').mapCoordinate;
      const normal=reader({},false);keyed=true;const key=reader({},false);
      console.log(JSON.stringify({normal,key,calls}));
    """)
    assert result == {'normal': {'lat': 10, 'lon': 20}, 'key': None, 'calls': 1}

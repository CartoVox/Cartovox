"""Saved-view orchestration preserves owner state and rejects stale handovers."""
import json
from pathlib import Path
import shutil
import subprocess
import textwrap

import pytest

WEB = Path(__file__).resolve().parents[1] / 'web'
NODE = shutil.which('node')
pytestmark = pytest.mark.skipif(not NODE, reason='Node is required')


def run(body):
    script = '''
      const assert = require('assert/strict');
      const {create} = require(MODULE);
      const layer = {id:'relief', title:'Relief', available:true,
        dynamic:{categories:[{key:'mountain'}], overlays:[{key:'rivers'}],
          variants:[{key:'terrain'}], parameters:[{key:'season',options:[{key:'winter'}]}]}};
      const state = {activeWorldId:'one', activeLayer:'relief', mapCatalog:[layer],
        mapPresentation:{projection:'equirectangular',map_style:'natural',shallows:'glow',style_options:[{id:'natural'}]},
        loreOverlayEnabled:true, loreOverlayCategories:new Set(['capitals']),
        loreMapData:{categories:[{id:'capitals'}]}, relationsRealm:'realm_one'};
      let filter = {selected:new Set(['mountain']), overlays:{rivers:true}, variant:'terrain',parameters:{season:'winter'}};
      const calls = [];
      let loading = async()=>{};
      let restoreCamera = value=>{calls.push(['camera',value]);return true;};
      let captureLandmarks;
      const controller=create({state, captureLandmarks:()=>captureLandmarks ? captureLandmarks() : {
        enabled:state.loreOverlayEnabled,categories:[...state.loreOverlayCategories],realm:state.relationsRealm},
        catalog:{dynamicMapFilter:()=>filter, selectMapView:id=>calls.push(['layer',id]),
          restoreMapSeason:(view,value)=>calls.push(['season',view.id,value]),
          changePresentation: async value=>{calls.push(['presentation',value]);Object.assign(state.mapPresentation,value);return true;}},
        interactions:{captureCamera:()=>({x:.7,y:.3,zoom:2}),restoreCamera:value=>restoreCamera(value),turnTo:value=>calls.push(['turn',value])},
        projection:{centreLongitude:()=>20,PROJECTIONS:{equirectangular:{},robinson:{}}},
        image:()=>({complete:true,naturalWidth:1000}),
        extras:()=>({captureGrid:()=>({mode:'hex',size:{square:'10',hex:'500'}}),applyGrid:value=>calls.push(['grid',value])}),
        loadLandmarks:()=>loading(),applyLandmarks:value=>calls.push(['landmarks',value]),
        pauseDrawing:()=>{calls.push(['pause']);return ()=>calls.push(['release']);},setTimeout,clearTimeout});
    '''.replace('MODULE', json.dumps(str(WEB / 'map-saved-state.js')))
    source = script + '\n(async()=>{\n' + textwrap.dedent(body) + '\n})().catch(e=>{console.error(e);process.exit(1);});'
    result = subprocess.run([NODE, '-e', source], capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr


def test_snapshot_copies_filters_and_restores_existing_owners():
    run('''
      const saved = controller.capture();
      filter.selected.clear(); filter.overlays.rivers=false; filter.parameters.season='summer';
      state.loreOverlayCategories.clear();
      assert.deepEqual(saved.filters.selected,['mountain']);
      assert.equal(saved.filters.overlays.rivers,true);
      state.mapPresentation.projection='robinson';
      await controller.restore(saved,()=>true);
      assert.deepEqual([...filter.selected],['mountain']);
      assert.equal(filter.parameters.season,'winter');
      assert.deepEqual(calls.map(row=>row[0]),['pause','presentation','season','layer','turn','camera','landmarks','grid','release']);
      assert.deepEqual(calls.find(row=>row[0]==='landmarks')[1],saved.landmarks);
    ''')


def test_snapshot_keeps_independent_lettering_without_mutable_aliases():
    run('''
      state.mapLettering={text:false,icons:true,fixedSize:true,textSize:1.4,iconSize:.8};
      const saved=controller.capture();
      state.mapLettering.text=true;state.mapLettering.iconSize=1.6;
      assert.equal(saved.landmarks.lettering.text,false);
      assert.equal(saved.landmarks.lettering.iconSize,.8);
      await controller.restore(saved,()=>true);
      assert.deepEqual(calls.find(row=>row[0]==='landmarks')[1].lettering,saved.landmarks.lettering);
    ''')


def test_snapshot_keeps_the_rivers_shown_or_hidden_and_restores_them():
    run('''
      state.mapPresentation.rivers=false;
      const saved = controller.capture();
      assert.equal(saved.presentation.rivers,false);
      state.mapPresentation.rivers=true;
      await controller.restore(saved,()=>true);
      assert.deepEqual(calls.find(row=>row[0]==='presentation')[1],{rivers:false});
      assert.equal(state.mapPresentation.rivers,false);
    ''')


def test_snapshot_uses_the_visible_maps_landmark_choices():
    run('''
      captureLandmarks=()=>({enabled:true,categories:['realm_borders','provinces','settlements'],realm:''});
      state.loreOverlayEnabled=false;
      const saved=controller.capture();
      assert.deepEqual(saved.landmarks,{enabled:true,categories:['realm_borders','provinces','settlements'],realm:''});
      assert.equal(state.loreOverlayEnabled,false);
    ''')


def test_missing_layer_or_filter_is_reported_before_map_changes():
    run('''
      const saved = controller.capture();
      saved.layer='missing';
      await assert.rejects(controller.restore(saved,()=>true), /no longer available/);
      saved.layer='relief'; saved.filters.selected=['missing'];
      await assert.rejects(controller.restore(saved,()=>true), /class filters/);
      assert.deepEqual(calls,[]);
    ''')


def test_world_switch_during_read_cannot_apply_view_to_next_world():
    run('''
      const saved=controller.capture(); let finish;
      loading=()=>new Promise(resolve=>{finish=resolve;});
      const restoring=controller.restore(saved,()=>true);
      state.activeWorldId='two'; finish();
      await assert.rejects(restoring, /cancelled/);
      assert.deepEqual(calls,[]);
    ''')


def test_failed_camera_releases_drawing_and_keeps_error():
    run('''
      restoreCamera=()=>false;
      await assert.rejects(controller.restore(controller.capture(),()=>true), /position could not/);
      assert.equal(calls.at(-1)[0],'release');
      assert.equal(calls.some(row=>row[0]==='grid'),false);
    ''')



def test_restore_applies_the_saved_season_before_selecting_and_drawing():
    run("""
      const saved=controller.capture();
      await controller.restore(saved,()=>true);
      const season=calls.findIndex(row=>row[0]==='season');
      const drawing=calls.findIndex(row=>row[0]==='layer');
      assert.equal(calls[season][2],'winter');
      assert.ok(season>=0 && season<drawing);
    """)


def test_sheet_views_use_the_native_frame_and_do_not_send_absent_appearance_settings():
    run('''
      state.mapPresentation = {projection:'flat_sheet', map_style:'flat', style_options:[]};
      const saved = controller.capture();
      await controller.restore(saved,()=>true);
      assert(!calls.some(([name]) => name === 'presentation'));
      assert.deepEqual(calls.find(([name])=>name==='camera')[1],saved.camera);
      state.mapPresentation.projection = 'equirectangular';
      await assert.rejects(controller.restore(saved,()=>true), /no longer available/);
    ''')

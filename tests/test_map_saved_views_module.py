"""The saved-view shelf ignores late replies and keeps errors actionable."""
import json
from pathlib import Path
import shutil
import subprocess

import pytest

NODE = shutil.which('node')
MODULE = Path(__file__).resolve().parents[1] / 'web/map-saved-views.js'
pytestmark = pytest.mark.skipif(not NODE, reason='Node is required')


def run(body):
    script = '''
      const assert=require('assert/strict');
      const {create}=require(MODULE);
      const nodes=new Map();
      const node=id=>{
        if(!nodes.has(id)) nodes.set(id,{id,disabled:false,hidden:false,value:'',innerHTML:'',textContent:'',open:false,
          listeners:new Map(),addEventListener(type,fn){this.listeners.set(type,fn);},
          removeEventListener(type){this.listeners.delete(type);},
          focus(){this.focused=true;},showModal(){this.open=true;},close(){this.open=false;},
          removeAttribute(){},querySelector(){return null;}});
        return nodes.get(id);
      };
      const state={activeWorldId:'one',activeLayer:'relief',mapCatalog:[{id:'relief',title:'Relief'}]};
      let request, mapCaption=null;
      const controller=create({document:{getElementById:node},state,
        fetch:(...args)=>request(...args),capture:()=>({camera:{zoom:1}}),restore:async()=>{},escapeHtml:String,
        caption:()=>mapCaption});
      controller.init();
    '''.replace('MODULE', json.dumps(str(MODULE)))
    result = subprocess.run([NODE, '-e', script + '\n(async()=>{\n' + body + '\n})().catch(e=>{console.error(e);process.exit(1);});'],
                            capture_output=True, text=True, timeout=20)
    assert result.returncode == 0, result.stderr


def test_late_old_world_read_never_replaces_new_world_shelf_and_disposes_listeners():
    run('''
      let finish;
      request=()=>new Promise(resolve=>{finish=resolve;});
      const first=controller.open();
      node('saved-map-close').listeners.get('click')();
      state.activeWorldId='two';
      request=async()=>({ok:true,json:async()=>({revision:2,views:[]})});
      await controller.open();
      const expected=node('saved-map-status').textContent;
      finish({ok:true,json:async()=>({revision:1,views:[{id:'old'}]})});await first;
      assert.equal(node('saved-map-status').textContent,expected);
      assert.equal(node('saved-map-save').disabled,false);
      controller.dispose();controller.dispose();
      assert.ok([...nodes.values()].every(row=>row.listeners.size===0));
    ''')


def test_failed_read_keeps_save_disabled_and_reload_available():
    run('''
      request=async()=>({ok:false,json:async()=>({error:'Views are damaged; recover the file.'})});
      await controller.open();
      assert.equal(node('saved-map-status').textContent,'Views are damaged; recover the file.');
      assert.equal(node('saved-map-save').disabled,true);
      assert.equal(node('saved-map-reload').disabled,false);
      node('saved-map-views').listeners.get('cancel')({preventDefault(){}});
      assert.equal(node('saved-map-views').open,false);
      assert.equal(node('btn-map-views').focused,true);
    ''')


def test_conflicting_save_preserves_name_and_offers_reload():
    run('''
      request=async()=>({ok:true,json:async()=>({revision:1,views:[]})});
      await controller.open();
      node('saved-map-name').value='The coast';
      request=async()=>({ok:false,json:async()=>({error:'Views changed in another window. Reload views.'})});
      await node('saved-map-form').listeners.get('submit')({preventDefault(){}});
      assert.match(node('saved-map-status').textContent,/Reload views/);
      assert.equal(node('saved-map-name').value,'The coast');
      assert.equal(node('saved-map-save').disabled,false);
      assert.equal(node('saved-map-reload').disabled,false);
    ''')


def test_caption_names_the_open_continent_or_region_map_not_the_world_layer():
    run('''
      request=async()=>({ok:true,json:async()=>({revision:1,views:[]})});
      await controller.open();
      assert.equal(node('saved-map-caption').textContent,'Relief');
      node('saved-map-close').listeners.get('click')();
      mapCaption='Skjoldoy · Biomes';
      await controller.open();
      assert.equal(node('saved-map-caption').textContent,'Skjoldoy · Biomes');
    ''')


def test_a_click_on_the_backdrop_over_the_dock_button_puts_the_dialog_away():
    run('''
      request=async()=>({ok:true,json:async()=>({revision:1,views:[]})});
      await controller.open();
      const panel=node('saved-map-views');
      panel.getBoundingClientRect=()=>({left:600,right:1000,top:20,bottom:700,width:400});
      node('btn-map-views').getBoundingClientRect=()=>({left:10,right:50,top:300,bottom:340,width:40});
      const click=(x,y,target=panel)=>panel.listeners.get('click')({target,clientX:x,clientY:y});
      // The backdrop elsewhere, and the dialog's own content, leave it open.
      click(300,300);click(700,300);click(20,320,{});
      assert.equal(panel.open,true);
      // Over the button that opened it: closed, the button focused again.
      click(20,320);
      assert.equal(panel.open,false);
      assert.equal(node('btn-map-views').focused,true);
    ''')


def test_saved_views_and_camera_state_load_with_the_world():
    from scripts.startup_payload_policy import source_inventory

    assets = {asset.src: asset for asset in source_inventory(MODULE.parent / 'index.html')}
    for name in ('map-saved-state.js', 'map-saved-views.js'):
        assert assets[name].deferred_workspace


def test_an_unavailable_saved_view_shelf_disables_saving_without_a_script_error():
    run('''
      request=async()=>({ok:true,json:async()=>({available:false,flat_world:true})});
      await controller.open();
      assert.equal(node('saved-map-status').textContent,'Could not reach saved views. Try Reload views.');
      assert.equal(node('saved-map-save').disabled,true);
      assert.equal(node('saved-map-reload').disabled,false);
    ''')

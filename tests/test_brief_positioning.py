"""Reviewed positioning never applies a stale response or discards area controls."""
import json
from pathlib import Path
import shutil
import subprocess

import pytest

NODE=shutil.which('node')
MODULE=Path(__file__).parents[1]/'web/brief-positioning.js'
pytestmark=pytest.mark.skipif(not NODE,reason='Node exercises the production controller')


def run(script):
    source='const {create}=require('+json.dumps(str(MODULE))+');\n'+r'''
      const assert=require('node:assert/strict');
      let areas=[{id:'first',name:'Ember',lat:0,lon:179},
        {id:'second',name:'Ember',lat:0,lon:-179},
        {id:'moving',name:'Keep',shape:'rect',lat:25,lon:60,width_km:700,
          height_km:500,enabled:false,text:'rocky hills',terrain_strength:.3}];
      let setup={radius_km:7000},writes=0,requests=[],pending=null;
      const row=()=>({applied:true,region:areas[2]});
      const controller=create({areas:()=>areas,rows:()=>areas[2]?[row()]:[],
        homelands:()=>[{name:'Ember',id:'realm',homeland:{lat:20,lon:30}}],
        inputs:()=>({brief:{region_briefs:areas},overrides:setup}),
        fetch:async (url,options)=>{requests.push({url,body:JSON.parse(options.body)});
          if(pending) return await pending;
          return {ok:true,json:async()=>({lat:0,lon:-176.5})};},
        apply:(_row,point)=>{writes++;areas[2]={...areas[2],...point};},
        trackWork:fn=>fn(),host:()=>null,render:()=>{}});
      function change(field,value){controller.change({target:{dataset:{positionField:field},value,
        closest:()=>({dataset:{placeId:'moving'}})}});}
      function click(kind){return controller.click({target:{closest:selector=>
        selector==='[data-place-id]'?{dataset:{placeId:'moving'}}:
          selector===`[data-position-${kind}]`?{}:null}});}
      (async()=>{
    '''+script+'\n})().catch(error=>{console.error(error);process.exit(1);});'
    result=subprocess.run([NODE,'-e',source],text=True,capture_output=True,timeout=30)
    assert result.returncode==0,result.stderr


def test_reference_keys_disambiguate_duplicate_names_and_markup_escapes_authored_text():
    run(r'''
      assert.deepEqual(controller.references('moving').map(r=>r.key),['area:first','area:second','realm:0:realm']);
      areas[0].name='<img src=x onerror=alert(1)>';
      const markup=controller.markup(areas[2]);
      assert(markup.includes('&lt;img'));assert(!markup.includes('<img'));
      assert.equal(controller.markup({...areas[2],shape:'polygon'}),'');
      change('origin','area:second');change('mode','at');
      await controller.calculate('moving');
      assert.deepEqual(requests[0].body.placement,{mode:'at',origin:{lat:0,lon:-179}});
    ''')


def test_calculate_is_read_only_and_apply_changes_only_coordinates():
    run(r'''
      const before=structuredClone(areas[2]);
      change('distance','300');change('unit','miles');change('bearing','75');
      await controller.calculate('moving');
      assert.equal(writes,0);assert.deepEqual(areas[2],before);
      assert.equal(requests[0].url,'/api/brief/placement');
      assert.deepEqual(requests[0].body.placement,{mode:'offset',origin:{lat:0,lon:179},distance:300,unit:'miles',bearing:75});
      click('apply');assert.equal(writes,1);
      assert.deepEqual(areas[2],{...before,lat:0,lon:-176.5});
      click('apply');assert.equal(writes,1);
    ''')


@pytest.mark.parametrize('change_script',[
    "change('bearing','180');", "areas[0].lon=170;", "setup.radius_km=3000;",
    "areas[2].terrain_strength=.9;",
])
def test_changed_fields_references_setup_or_area_controls_require_recalculation(change_script):
    run("await controller.calculate('moving');"+change_script+"click('apply');assert.equal(writes,0);")


@pytest.mark.parametrize('change_script',[
    "change('bearing','180');", "areas[0].lat=20;", "controller.dispose();",
    "areas.splice(2,1);",
])
def test_late_results_cannot_overwrite_newer_work_or_removed_areas(change_script):
    run(r'''
      let finish;
      pending=new Promise(resolve=>{finish=resolve;});
      const work=controller.calculate('moving');
    '''+change_script+r'''
      finish({ok:true,json:async()=>({lat:4,lon:5})});
      await work;
      if(areas[2])click('apply');assert.equal(writes,0);
    ''')


def test_routes_send_fraction_and_errors_remain_retryable():
    run(r'''
      change('mode','between');change('fraction','25');
      pending=Promise.resolve({ok:false,json:async()=>({error:'No unique route'})});
      await controller.calculate('moving');click('apply');assert.equal(writes,0);
      pending=null;await controller.calculate('moving');click('apply');assert.equal(writes,1);
      assert.deepEqual(requests[1].body.placement,{mode:'between',origin:{lat:0,lon:179},target:{lat:0,lon:-179},fraction:.25});
    ''')

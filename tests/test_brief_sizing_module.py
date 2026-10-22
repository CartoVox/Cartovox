"""The reviewed sizing controller never applies stale or arbitrary response data."""
import json
from pathlib import Path
import shutil
import subprocess

import pytest

NODE=shutil.which('node')
MODULE=Path(__file__).parents[1]/'web/brief-sizing.js'
pytestmark=pytest.mark.skipif(not NODE,reason='Node exercises the production controller')


def run(script):
    source='const {create}=require('+json.dumps(str(MODULE))+');\n'+r'''
      const assert=require('node:assert/strict');
      let area={id:'sized',name:'Keep',shape:'circle',lat:25,lon:179,radius_km:500,
        enabled:false,text:'rocky hills',terrain_strength:.3,effects:{climate:'wet'}};
      let setup={radius_km:7000},writes=0,requests=[],pending=null;
      const controller=create({rows:()=>area?[{applied:true,region:area}]:[],
        inputs:()=>({brief:{region_briefs:area?[area]:[]},overrides:setup}),
        fetch:async (url,options)=>{requests.push({url,body:JSON.parse(options.body)});
          return pending?await pending:{ok:true,json:async()=>({shape:area.shape,sizes:area.shape==='circle'
            ?{radius_km:300,lat:0,text:'discard'}:{lat_span_deg:4,lon_span_deg:8,lon:0}})};},
        apply:(_row,sizes)=>{writes++;area={...area,...sizes};},
        trackWork:fn=>fn(),host:()=>null,render:()=>{}});
      function change(field,value){controller.change({target:{dataset:{sizingField:field},value,
        closest:()=>({dataset:{placeId:'sized'}})}});}
      function click(kind){return controller.click({target:{closest:selector=>
        selector==='[data-place-id]'?{dataset:{placeId:'sized'}}:
          selector===`[data-sizing-${kind}]`?{}:null}});}
      (async()=>{
    '''+script+'\n})().catch(error=>{console.error(error);process.exit(1);});'
    result=subprocess.run([NODE,'-e',source],text=True,capture_output=True,timeout=30)
    assert result.returncode==0,result.stderr


@pytest.mark.parametrize('shape',['circle','rect'])
def test_calculate_is_read_only_and_apply_whitelists_only_dimensions(shape):
    run("area.shape="+json.dumps(shape)+r''';
      const before=structuredClone(area);
      click('apply');assert.equal(writes,0);
      change('measure','diameter');change('distance','600');change('unit','miles');
      await controller.calculate('sized');assert.equal(writes,0);assert.deepEqual(area,before);
      assert.equal(requests[0].url,'/api/brief/sizing');
      assert.deepEqual(requests[0].body.sizing.region,before);
      assert.equal(requests[0].body.sizing.unit,'miles');
      click('apply');assert.equal(writes,1);
      assert.deepEqual(area,{...before,...(area.shape==='circle'?{radius_km:300}:{lat_span_deg:4,lon_span_deg:8})});
      click('apply');assert.equal(writes,1);
      assert.equal(controller.markup({...area,shape:'polygon'}),'');
    ''')


@pytest.mark.parametrize('mutation',[
    "change('distance','200');",'setup.radius_km=3000;','area.lat=60;',
    'area.enabled=true;',"area.effects.climate='dry';",'area=null;',
])
def test_changed_area_controls_or_setup_require_fresh_calculations(mutation):
    run("await controller.calculate('sized');"+mutation+"click('apply');assert.equal(writes,0);")


@pytest.mark.parametrize('mutation',[
    "change('unit','km');",'setup.radius_km=3000;','area.lat=60;',
    'controller.dispose();','area=null;',
])
def test_late_results_cannot_overwrite_new_work(mutation):
    run(r'''
      let finish;pending=new Promise(resolve=>{finish=resolve;});
      const work=controller.calculate('sized');
    '''+mutation+r'''
      finish({ok:true,json:async()=>({shape:'circle',sizes:{radius_km:300}})});
      await work;click('apply');assert.equal(writes,0);
    ''')


@pytest.mark.parametrize('result',[
    {},{'shape':'rect','sizes':{'radius_km':300}},
    {'shape':'circle','sizes':{'radius_km':'300'}},
])
def test_invalid_responses_do_not_apply_and_errors_are_retryable(result):
    run('pending=Promise.resolve({ok:true,json:async()=>('+json.dumps(result)+r''')});
      await controller.calculate('sized');click('apply');assert.equal(writes,0);
      pending=null;await controller.calculate('sized');click('apply');assert.equal(writes,1);
    ''')


def test_inactive_fields_are_ignored_and_active_invalid_fields_do_not_send_requests():
    run(r'''
      change('mode','scale');change('distance','');change('height','');change('width','');
      change('percent','');await controller.calculate('sized');assert.equal(requests.length,0);
      change('percent','150');await controller.calculate('sized');
      assert.deepEqual(requests[0].body.sizing,{region:area,mode:'scale',percent:150});
      click('apply');assert.equal(writes,1);
      change('mode','set');await controller.calculate('sized');assert.equal(requests.length,1);
    ''')


@pytest.mark.parametrize('shape',['circle','rect'])
def test_surface_mode_sends_only_its_active_values_and_applies_dimensions_only(shape):
    run('area.shape='+json.dumps(shape)+r''';
      change('mode','area');change('distance','');change('height','');change('percent','');
      change('area','0.2');change('areaUnit','planet_percent');change('aspect','2');
      pending=Promise.resolve({ok:true,json:async()=>({shape:area.shape,
        sizes:area.shape==='circle'?{radius_km:300,lat:0}:{lat_span_deg:4,lon_span_deg:8,lon:0},
        surface_area_km2:500000,planet_share_percent:.2})});
      const before=structuredClone(area);await controller.calculate('sized');
      assert.equal(writes,0);assert.equal(requests[0].body.sizing.area,.2);
      assert.equal(requests[0].body.sizing.area_unit,'planet_percent');
      assert(!('distance' in requests[0].body.sizing));
      assert.equal(requests[0].body.sizing.aspect_ratio,area.shape==='rect'?2:undefined);
      click('apply');assert.deepEqual(area,{...before,...(area.shape==='circle'?{radius_km:300}:{lat_span_deg:4,lon_span_deg:8})});
      assert(!('surface_area_km2' in area));assert(!('planet_share_percent' in area));
    ''')


@pytest.mark.parametrize('mutation',[
    "change('area','');", "change('area','lots');", "area.shape='rect';change('aspect','');",
])
def test_surface_controls_that_are_not_numbers_send_nothing(mutation):
    run("change('mode','area');"+mutation+"await controller.calculate('sized');click('apply');assert.equal(requests.length,0);assert.equal(writes,0);")


@pytest.mark.parametrize('mutation',[
    "change('area','0');", "change('area','101');change('areaUnit','planet_percent');",
    "area.shape='rect';change('aspect','0.01');", "change('mode','scale');change('percent','9');",
])
def test_the_server_owns_the_limits_and_its_refusal_applies_nothing(mutation):
    # No limit is repeated here: the request goes out and the server's own
    # words come back (world/brief_sizing.py).
    run("change('mode','area');"+mutation+r'''
      pending=Promise.resolve({ok:false,json:async()=>({error:'That size is outside the limits.'})});
      await controller.calculate('sized');click('apply');
      assert.equal(requests.length,1);assert.equal(writes,0);
    ''')


@pytest.mark.parametrize('metadata',[
    {},{'surface_area_km2':'500000','planet_share_percent':.2},
    {'surface_area_km2':500000,'planet_share_percent':None},
])
def test_bad_surface_metadata_cannot_make_a_calculation_applicable(metadata):
    run('change("mode","area");pending=Promise.resolve({ok:true,json:async()=>({shape:"circle",sizes:{radius_km:300},...'+json.dumps(metadata)+r'''})});
      await controller.calculate('sized');click('apply');assert.equal(writes,0);
    ''')

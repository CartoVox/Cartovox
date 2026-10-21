"""The dynamic effect sheet preserves unrelated area settings and draft focus."""
import json
from pathlib import Path
import shutil
import subprocess

import pytest

from world.region_effects import catalog

NODE=shutil.which('node')
MODULE=Path(__file__).parents[1]/'web/brief-area-effects.js'
pytestmark=pytest.mark.skipif(not NODE,reason='Node exercises the production controller')


def run(script):
    source='const {create}=require('+json.dumps(str(MODULE))+');\n'+r'''
      const assert=require('node:assert/strict');
      let region={id:'area',shape:'polygon',lat:0,lon:179,points:[{lat:0,lon:178}],
        text:'old ruins',enabled:false,name:'Keep',terrain_amount_m:700,effects:{terrain:'hills'}};
      let writes=0,renders=0;
      const controller=create({escapeHtml:s=>String(s),catalog:()=>CATALOG,
        rows:()=>[{region,applied:true}],host:()=>null,
        save:(_row,next)=>{writes++;region=next;},render:()=>renders++});
      const target=(field,value)=>({dataset:{areaEffectField:field},value,
        closest:selector=>selector==='[data-place-id]'?{dataset:{placeId:'area'}}:null});
    '''.replace('CATALOG',json.dumps(catalog()))+script
    result=subprocess.run([NODE,'-e',source],capture_output=True,text=True,timeout=30)
    assert result.returncode==0,result.stderr


def test_add_change_and_follow_description_preserve_all_other_area_fields():
    run(r'''
      const before=structuredClone(region);
      controller.change({target:target('climate','wet')});
      assert.deepEqual(region,{...before,effects:{terrain:'hills',climate:'wet'}});
      controller.change({target:target('terrain','none')});
      assert.deepEqual(region.effects,{terrain:'none',climate:'wet'});
      controller.change({target:target('climate','')});
      controller.change({target:target('terrain','')});
      const expected={...before};delete expected.effects;
      assert.deepEqual(region,expected);assert.equal(writes,4);assert.equal(renders,0);
    ''')


def test_reset_only_removes_effect_choices_and_the_sheet_accepts_polygons():
    run(r'''
      assert(controller.markup(region,true).includes('data-area-effect-field="climate"'));
      assert(controller.markup(region,true).includes('open'));
      const before=structuredClone(region);
      controller.click({target:{closest:selector=>selector==='[data-place-id]'
        ?{dataset:{placeId:'area'}}:selector==='[data-place-effect-reset]'?{}:null}});
      const expected={...before};delete expected.effects;
      assert.deepEqual(region,expected);assert.equal(writes,1);assert.equal(renders,1);
    ''')


@pytest.mark.parametrize('field,value',[('unknown','wet'),('terrain','invalid'),('delta','true')])
def test_unrecognised_values_never_write_an_area(field,value):
    run(f"controller.change({{target:target({json.dumps(field)},{json.dumps(value)})}});assert.equal(writes,0);")

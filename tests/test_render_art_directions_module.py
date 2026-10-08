"""Portable art-direction composition matches the server catalog."""
import json
from pathlib import Path
import shutil
import subprocess

import pytest

from world import render_studio as rs


NODE = shutil.which("node")
MODULE = Path(__file__).resolve().parents[1] / "web" / "render-art-directions.js"
RECIPES = Path(__file__).resolve().parents[1] / "web" / "render-recipes.js"


@pytest.mark.skipif(not NODE, reason="node is required")
def test_browser_composes_world_and_local_directions_without_losing_authored_work():
    script = r"""
      const assert = require('assert');
      const api = require(process.argv[1]);
      const recipes = require(process.argv[2]);
      const catalog = JSON.parse(process.argv[3]);
      const defaults = JSON.parse(JSON.stringify(catalog.appearance_defaults));
      defaults.page_labels = [{text:'Keep this title',x:22,y:18,size:1.2}];
      defaults.label_edits = {world:'world-1',items:[{id:'place-1',token:'abcdef0123456789',text:'Keep place'}]};
      defaults.assets = [{id:'asset-1',name:'Imported tree',pack:'',tags:'tree',data:'data:image/png;base64,AAAA'}];
      defaults.reference = {id:'reference-1',name:'Tracing reference'};
      defaults.lighting = {enabled:true,darkness:.7,shade:'#111111',lights:[{id:'light-1',name:'Window',x:30,y:40,radius:14,intensity:.8,softness:.7,color:'#ffd58a'}]};
      defaults.objects = [
        {...catalog.object_defaults,id:'wall-1',kind:'rectangle',name:'Wall',x:24,y:36,width:8,fill:'#aa0000'},
        {...catalog.object_defaults,id:'art-1',kind:'art',name:'Imported art',asset:'asset-1',x:72,y:64,width:5}
      ];
      const settings = {base:'full',layers:['ocean','land','objects'],layer_order:catalog.layers.map(x=>x.id),
        appearance:defaults,detail:.91,resolution:'2k',textures:{land:{name:'linen.png',opacity:.4,scale:2}}};
      const original = JSON.stringify(settings);
      const directions = api.validateCatalog(catalog.art_directions);
      assert.deepEqual(directions.map(x=>x.id),api.ids);

      const engraved = api.compose(settings,directions.find(x=>x.id==='engraved'),'world',true);
      assert.equal(engraved.appearance.art_direction,'engraved');
      assert.equal(engraved.appearance.map_style,'paper');
      assert.equal(engraved.appearance.label_layout.density,'spacious');
      assert.equal(engraved.detail,.2);
      assert.deepEqual(engraved.layers,settings.layers);
      assert.deepEqual(engraved.layer_order,settings.layer_order);
      assert.deepEqual(engraved.textures,settings.textures);
      assert.deepEqual(engraved.appearance.page_labels,settings.appearance.page_labels);
      assert.deepEqual(engraved.appearance.label_edits,settings.appearance.label_edits);
      assert.deepEqual(engraved.appearance.reference,settings.appearance.reference);
      assert.equal(engraved.appearance.lighting.enabled,true);
      assert.deepEqual(engraved.appearance.lighting.lights,settings.appearance.lighting.lights);
      assert.equal(engraved.appearance.objects[0].x,24);
      assert.equal(engraved.appearance.objects[0].width,5.76);
      assert.equal(engraved.appearance.objects[0].stroke,'#4b3927');
      assert.deepEqual(engraved.appearance.objects[1],settings.appearance.objects[1]);
      assert.equal(JSON.stringify(settings),original,'compose mutated its input');

      const local = api.compose(settings,directions.find(x=>x.id==='tabletop'),'local',false);
      assert.equal(local.appearance.art_direction,'tabletop');
      assert.equal(local.appearance.scene.background,'#f3f1e8');
      assert.equal(local.appearance.scene.columns,settings.appearance.scene.columns);
      assert.equal(local.appearance.scene.canvas,settings.appearance.scene.canvas);
      assert.equal(local.appearance.lighting.enabled,true);
      assert.deepEqual(local.appearance.lighting.lights,settings.appearance.lighting.lights);
      assert.deepEqual(local.appearance.objects,settings.appearance.objects);
      assert.equal(local.detail,0);

      const recipe = {format:recipes.FORMAT,version:1,name:'Engraved test',settings:{...engraved,
        appearance:{...engraved.appearance,assets:[],reference:null,objects:[engraved.appearance.objects[0]]}}};
      assert.equal(recipes.validate(recipe,catalog).settings.appearance.art_direction,'engraved');
      assert.throws(()=>recipes.validate({...recipe,settings:{...recipe.settings,appearance:{...recipe.settings.appearance,art_direction:'bad'}}},catalog),/art direction/);
      assert.throws(()=>api.compose(settings,{id:'bad'},'world'),/supported art direction/);
      process.stdout.write('ok');
    """
    result = subprocess.run(
        [NODE, "-e", script, str(MODULE), str(RECIPES), json.dumps(rs.catalog())],
        capture_output=True, text=True, check=True)
    assert result.stdout == "ok"


@pytest.mark.skipif(not NODE, reason="node is required")
def test_browser_rejects_incomplete_or_duplicate_direction_catalogs():
    script = r"""
      const api=require(process.argv[1]),catalog=JSON.parse(process.argv[2]);
      for (const bad of [[],catalog.slice(0,2),[...catalog.slice(0,2),catalog[0]],
        catalog.map((x,i)=>i?x:{...x,swatches:['#ffffff']}),
        catalog.map((x,i)=>i?x:{...x,object_style:{...x.object_style,width_scale:0}})]) {
        let rejected=false;try{api.validateCatalog(bad);}catch(_){rejected=true;}
        if(!rejected)throw Error('accepted malformed catalog');
      }
      process.stdout.write('ok');
    """
    result = subprocess.run(
        [NODE, "-e", script, str(MODULE), json.dumps(rs.catalog()["art_directions"])],
        capture_output=True, text=True, check=True)
    assert result.stdout == "ok"


@pytest.mark.skipif(not NODE, reason="node is required")
def test_switching_preserves_hand_tuned_values_and_never_compounds_width():
    script = r"""
      const assert = require('assert/strict'), api = require(process.argv[1]);
      const catalog = JSON.parse(process.argv[2]), [adventure, engraved, tabletop] = catalog.art_directions;
      const original = {detail:0,appearance:{...structuredClone(catalog.appearance_defaults),
        scene:structuredClone(catalog.scene_defaults),objects:[{...catalog.object_defaults,id:'wall',kind:'rectangle'}]}};
      const options = {catalog,preserveOverrides:true};
      let styled = api.compose(original, engraved, 'local', true, options);
      assert.equal(styled.appearance.scene.background, '#eadfca');
      assert.ok(Math.abs(styled.appearance.objects[0].width - 1.08) < 1e-8);
      assert.deepEqual(api.compose(styled,engraved,'local',true,options),styled);
      // A tuned ink and hand-drawn width survive a different family, export/reload,
      // and a second family switch; untouched grid/lighting/paper follow the family.
      styled.appearance.scene.color = '#123456';
      styled.appearance.objects[0].stroke = '#654321';
      styled.appearance.objects[0].width = 8;
      styled.appearance.layer_styles.captions.size = 1.3;
      styled.detail = .83;
      const saved = JSON.parse(JSON.stringify(styled));
      for (const direction of [tabletop, adventure, engraved]) {
        styled = api.compose(styled,direction,'local',true,options);
        assert.equal(styled.appearance.scene.color,'#123456');
        assert.equal(styled.appearance.objects[0].stroke,'#654321');
        assert.equal(styled.appearance.objects[0].width,8);
        assert.equal(styled.appearance.layer_styles.captions.size,1.3);
        assert.equal(styled.detail,.83);
        assert.equal(styled.appearance.scene.background,direction.local.appearance.scene.background);
      }
      assert.deepEqual(saved.appearance.objects,styled.appearance.objects);
      // Explicit full replacement remains available, and applying it twice is stable.
      const forced = api.compose(saved,tabletop,'local',true,{catalog});
      assert.equal(forced.appearance.scene.color,'#4f6070');
      assert.deepEqual(api.compose(forced,tabletop,'local',true,{catalog}),forced);
      // First use also respects explicit overrides; custom ramps are always kept.
      original.appearance.layer_styles.rivers = {color:'#123456',width:2};
      original.appearance.custom_ramp = {land:[[0,'#abcdef']],sea:[[-1000,'#123456']]};
      original.appearance.objects[0].fill = '#ff00ff';
      const fresh = api.compose(original,adventure,'world',true,options);
      assert.deepEqual(fresh.appearance.layer_styles.rivers,original.appearance.layer_styles.rivers);
      assert.equal(fresh.appearance.objects[0].fill,'#ff00ff');
      assert.deepEqual(fresh.appearance.custom_ramp,original.appearance.custom_ramp);
      process.stdout.write('ok');
    """
    result = subprocess.run([NODE, "-e", script, str(MODULE), json.dumps(rs.catalog())],
                            capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert result.stdout == "ok"

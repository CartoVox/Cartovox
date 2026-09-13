"""Browser showcase composition agrees with recipes and the server catalog."""
import json
from pathlib import Path
import shutil
import subprocess

import pytest

from world import render_studio as rs


NODE = shutil.which("node")
ROOT = Path(__file__).resolve().parents[1]
MODULE = ROOT / "web" / "render-showcase-review.js"
RECIPES = ROOT / "web" / "render-recipes.js"


@pytest.mark.skipif(not NODE, reason="node is required")
def test_all_six_briefs_compose_in_every_direction_and_round_trip():
    script = r"""
      const assert=require('assert'),review=require(process.argv[1]),recipes=require(process.argv[2]);
      const catalog=JSON.parse(process.argv[3]),briefs=review.validateCatalog(
        catalog.showcase_briefs,catalog.layers.map(x=>x.id),catalog.art_directions.map(x=>x.id));
      assert.deepEqual(briefs.map(x=>x.id),review.ids);
      const base={resolution:'1k',base:'full',layers:['ocean','land'],
        layer_order:catalog.layers.map(x=>x.id),detail:.6,textures:{},
        appearance:JSON.parse(JSON.stringify(catalog.appearance_defaults))};
      base.appearance.page_labels=[{text:'Keep title',x:50,y:8,size:1}];
      base.appearance.objects=[{...catalog.object_defaults,id:'shape-1',name:'Keep geometry',kind:'rectangle',x:25,y:30}];
      const original=JSON.stringify(base);
      for(const brief of briefs)for(const direction of catalog.art_directions){
        const composed=review.compose(base,brief,direction,catalog,true);
        assert.deepEqual(composed.layers,brief.layers);
        assert.equal(composed.base,brief.base);
        assert.equal(composed.appearance.art_direction,direction.id);
        assert.equal(composed.appearance.showcase_review,null);
        assert.equal(composed.appearance.page_labels[0].text,'Keep title');
        assert.equal(composed.appearance.objects[0].x,25);
        if(brief.context==='local'){
          assert.equal(composed.appearance.scene.space,'local');
          assert.equal(composed.appearance.scene.canvas,brief.scene.canvas);
          assert.equal(composed.appearance.lighting.enabled,true);
          assert.equal(composed.appearance.lighting.lights[0].id,'showcase-'+brief.id);
        }else assert.notEqual(composed.appearance.scene.space,'local');
      }
      assert.equal(JSON.stringify(base),original,'showcase composition mutated its input');
      const value={version:1,brief:'coastal-region',direction:'engraved',verdict:'ready',
        ratings:{readability:4,coherence:5,usefulness:4},notes:'Keep this result; enlarge one harbour label.'};
      assert.deepEqual(review.validateReview(value,briefs),value);
      const v2={...value,version:2,correction_area:'lettering'};
      assert.deepEqual(review.validateReview(v2,briefs),v2);
      assert.throws(()=>review.validateReview({...v2,correction_area:'unknown'},briefs));
      assert.deepEqual(review.correctionAreaIds,
        ['composition','artwork','painting','lettering','isometric','table']);
      const composed=review.compose(base,briefs[1],catalog.art_directions[1],catalog,true);
      composed.appearance.showcase_review=value;
      const portable=recipes.validate({format:recipes.FORMAT,version:1,name:'Reviewed',settings:composed},catalog);
      assert.deepEqual(portable.settings.appearance.showcase_review,value);
      for(const bad of [{...value,brief:'bad'},{...value,ratings:{readability:4}},
        {...value,ratings:{...value.ratings,usefulness:6}},{...value,notes:''},{...value,extra:true}])
        assert.throws(()=>review.validateReview(bad,briefs));
      process.stdout.write('ok');
    """
    result = subprocess.run(
        [NODE, "-e", script, str(MODULE), str(RECIPES), json.dumps(rs.catalog())],
        capture_output=True, text=True, check=True)
    assert result.stdout == "ok"

@pytest.mark.skipif(not NODE, reason="node is required")
def test_catalog_rejects_missing_duplicate_and_unknown_briefs():
    script = r"""
      const review=require(process.argv[1]),catalog=JSON.parse(process.argv[2]);
      const layers=catalog.layers.map(x=>x.id),directions=catalog.art_directions.map(x=>x.id),briefs=catalog.showcase_briefs;
      for(const bad of [briefs.slice(0,5),[...briefs.slice(0,5),briefs[0]],
        briefs.map((x,i)=>i?x:{...x,layers:['unknown']}),
        briefs.map((x,i)=>i?x:{...x,checklist:['one']})])
        assertRejects(()=>review.validateCatalog(bad,layers,directions));
      function assertRejects(fn){let rejected=false;try{fn();}catch(_){rejected=true;}if(!rejected)throw Error('accepted bad catalog');}
      process.stdout.write('ok');
    """
    result = subprocess.run(
        [NODE, "-e", script, str(MODULE), json.dumps(rs.catalog())],
        capture_output=True, text=True, check=True)
    assert result.stdout == "ok"

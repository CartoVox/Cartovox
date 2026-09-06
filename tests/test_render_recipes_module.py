"""Portable browser recipe validation agrees with the server catalog."""
import json
from pathlib import Path
import shutil
import subprocess

import pytest
from world import render_studio as rs

NODE = shutil.which("node")
MODULE = Path(__file__).resolve().parents[1] / "web" / "render-recipes.js"


@pytest.mark.skipif(not NODE, reason="node is required")
def test_browser_accepts_builtins_and_rejects_unsafe_or_incompatible_imports():
    script = """
      const api = require(process.argv[1]);
      const catalog = JSON.parse(process.argv[2]);
      const recipes = catalog.recipes.map(r => api.validate({format:api.FORMAT,version:1,name:r.label,settings:r},catalog));
      const bad = [null, {}, {...recipes[0],version:99},
        {...recipes[0],settings:{...recipes[0].settings,layer_order:['land','land']}},
        {...recipes[0],settings:{...recipes[0].settings,appearance:{filter:'<script>'}}},
        {...recipes[0],settings:{...recipes[0].settings,appearance:{layer_styles:{labels:{color:'url(x)'}}}}},
        {...recipes[0],settings:{...recipes[0].settings,appearance:{ocean_bands:3.1}}},
        {...recipes[0],settings:{...recipes[0].settings,appearance:{layer_styles:{land:{opacity:null}}}}}];
      const rejected = bad.map(r => {try {api.validate(r,catalog);return false;}catch(e){return true;}});
      for (const appearance of [
        {page_labels: [{text: 'bad', x: -1}]}, {page_labels: [{text: '  '}]},
        {page_labels: Array(51).fill({text:'too many'})},
        {layer_styles: {labels: {font:'../../face.ttf'}}},
        {layer_styles: {settlements: {symbol:'<svg>'}}},
        {layer_styles: {compass: {x:101}}}
      ]) { try {api.validate({...recipes[0],settings:{...recipes[0].settings,appearance}},catalog);rejected.push(false);} catch (_) {rejected.push(true);} }
      const annotated = api.validate({...recipes[0],settings:{...recipes[0].settings,appearance:{
        page_labels:[{text:'The <Kingdoms>',x:25,y:40,size:1.5}],
        layer_styles:{labels:{font:'italic'},settlements:{symbol:'star'},compass:{x:75,y:20}}
      }}},catalog);
      if (annotated.settings.appearance.page_labels[0].text !== 'The <Kingdoms>') throw Error('Caption lost');
      if (annotated.settings.appearance.layer_styles.compass.x !== 75) throw Error('Position lost');
      const raw = JSON.stringify(recipes[0]);
      const normalized = api.validate(JSON.parse(raw),catalog);
      normalized.settings.layers.push('extra');
      process.stdout.write(JSON.stringify({count:recipes.length,rejected,unchanged:JSON.stringify(recipes[0])===raw}));
    """
    result = subprocess.run([NODE, "-e", script, str(MODULE), json.dumps(rs.catalog())], capture_output=True, text=True, check=True)
    output = json.loads(result.stdout)
    assert output["count"] == 8
    assert all(output["rejected"])
    assert output["unchanged"]

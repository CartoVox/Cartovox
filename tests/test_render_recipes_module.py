"""Portable browser recipe validation agrees with the server catalog."""
import json
from pathlib import Path
import shutil
import subprocess

import pytest
from world import cartography as cart, render_studio as rs

NODE = shutil.which("node")
MODULE = Path(__file__).resolve().parents[1] / "web" / "render-recipes.js"


@pytest.mark.skipif(not NODE, reason="node is required")
def test_scene_workspace_rejects_geographic_document_before_mutating_editor():
    script = """
      const api = require(process.argv[1]), catalog = JSON.parse(process.argv[2]);
      const studio = {catalog, base: 'original', layers: ['scene'], appearance: {}};
      const editor = api.create({document: {getElementById: () => null}, studio,
        state: {}, changed() {}, sceneOnly: true});
      const before = JSON.stringify(studio);
      let rejected = false;
      try {editor.loadDocument(catalog.recipes[0]);} catch (error) {
        rejected = error.message.includes('local scene recipes');
      }
      if (!rejected || JSON.stringify(studio) !== before) throw Error('Geographic recipe changed the scene');
      editor.dispose();
      process.stdout.write('ok');
    """
    result = subprocess.run([NODE, '-e', script, str(MODULE), json.dumps(rs.catalog())],
                            capture_output=True, text=True, check=True)
    assert result.stdout == 'ok'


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
    assert output["count"] == len(cart.RECIPES) == 9
    assert all(output["rejected"])
    assert output["unchanged"]


@pytest.mark.skipif(not NODE, reason="node is required")
def test_local_store_keeps_each_stamp_once_and_trims_old_compositions_first():
    script = """
      const api = require(process.argv[1]);
      const png = 'data:image/png;base64,' + 'A'.repeat(4000);
      const other = 'data:image/png;base64,' + 'B'.repeat(4000);
      const recipe = (name, data) => ({format: api.FORMAT, version: 1, name, settings: {appearance: {assets: [{id: 'a', name: 'Tree', pack: '', tags: '', data}]}}});
      const store = {recipes: [recipe('one', png), recipe('two', png)], recent: [
        {world: 'w1', recipe: recipe('Last composition', png)}, {world: 'w2', recipe: recipe('Last composition', other)}]};
      const packed = api.packStore(store, {});
      const keys = Object.keys(packed.art);
      if (keys.length !== 2) throw Error('two distinct images expected, got ' + keys.length);
      if (packed.art[api.hashText(png)] !== png) throw Error('art is keyed by content hash');
      const refs = JSON.stringify(packed.store).match(/art:[0-9a-f-]+/g);
      if (refs.length !== 4 || JSON.stringify(packed.store).includes('AAAA')) throw Error('every asset must become a reference');
      const back = api.unpackStore(packed.store, packed.art);
      if (JSON.stringify(back) !== JSON.stringify(store)) throw Error('unpack must restore the original store');
      // Shrinking the store drops the oldest recent composition first and never a named recipe.
      const bytes = api.storeBytes(packed.store, packed.art);
      const trimmed = api.trimStore(store, {}, bytes - 10);
      if (trimmed.dropped !== 1 || trimmed.store.recent[0].world !== 'w2' || trimmed.store.recipes.length !== 2) throw Error('oldest recent should go first');
      if (!trimmed.fits || Object.keys(trimmed.art).length !== 2) throw Error('trimmed store must fit and keep referenced art');
      const hopeless = api.trimStore(store, {}, 100);
      if (hopeless.fits || hopeless.store.recent.length !== 0 || hopeless.store.recipes.length !== 2) throw Error('named recipes survive even when the budget cannot be met');
      // A hash collision with different data gets its own key.
      const collide = api.packStore({recipes: [recipe('x', png)], recent: []}, {[api.hashText(png)]: other});
      if (!Object.keys(collide.art)[0].endsWith('-1')) throw Error('colliding content must not overwrite existing art');
      // A dangling reference is left in place so validation rejects that entry alone.
      const dangling = api.unpackStore({recipes: [recipe('x', 'art:missing')], recent: []}, {});
      if (dangling.recipes[0].settings.appearance.assets[0].data !== 'art:missing') throw Error('missing art must stay unresolved');
      if (api.STORE_LIMIT > 4 * 1024 * 1024 || api.RECENT_LIMIT !== 30) throw Error('storage budget changed');
      process.stdout.write('ok');
    """
    result = subprocess.run([NODE, "-e", script, str(MODULE)], capture_output=True, text=True, check=True)
    assert result.stdout == "ok"


def test_the_scene_workspace_accepts_every_layer_a_local_scene_may_hold():
    # A ready-made scene or a time of day turns on height shadows
    # (scene_relief); the browser's list must agree with the server's, or
    # Undo and reopening such a scene are refused as "not a local scene".
    import re
    source = MODULE.read_text(encoding="utf-8")
    match = re.search(r"const localLayer = id => \[([^\]]*)\]\.includes\(id\)", source)
    assert match, "localLayer list not found"
    browser = set(re.findall(r"'([a-z_]+)'", match.group(1)))
    assert browser == set(rs.LOCAL_SCENE_LAYERS)

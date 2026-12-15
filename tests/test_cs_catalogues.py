"""Names must agree before any renderer switches to a catalogue."""
import json
from pathlib import Path
import subprocess

import pytest

from world import interior_kit, map_objects, materials, scene_kit


def test_material_aliases_and_kit_painters():
    aliases = [[name, source, materials.resolve(name, source)] for source, name in materials.aliases()]
    assert len(materials.catalogue()) == 46
    assert materials.resolve('earth', 'iso') == materials.resolve('dirt', 'scene') == 'ground.earth'
    assert materials.resolve('plaster', 'city') != materials.resolve('plaster', 'iso')
    assert materials.resolve('waterlines') == 'water.shallow#lines'
    kit = scene_kit.load()
    assert set(scene_kit.aliases()) <= set(map_objects.SYMBOLS) | set(interior_kit.NAMES)
    assert scene_kit.for_purpose('taproom', 'norse') == [scene_kit.prop('table_long')]
    subprocess.run(['node', '-e', """
      const assert=require('node:assert/strict'), mat=require('./web/cartovox-materials.js'), kit=require('./web/scene-kit.js');
      for(const [id,source,expected] of JSON.parse(process.argv[1])) assert.equal(mat.resolve(id,source),expected);
      assert.equal(mat.list({family:'ground',tags:['street']})[0].id,'ground.cobbles');
      assert.throws(()=>mat.resolve('../bad'));
      assert.throws(()=>mat.register([mat.list()[0],mat.list()[0]]));
      const methods=['raster','vector','variation','iso','bake'];
      mat.install(Object.fromEntries(methods.map(name=>[name,(...args)=>args])));
      for(const name of methods)assert.deepEqual(mat[name]('cobbles',{seed:1}),['ground.cobbles',{seed:1}]);
      const rows=JSON.parse(process.argv[2]);
      kit.register(rows,{table:row=>row.variants});
      assert.equal(kit.paint('table_long'),4);
      assert.deepEqual(kit.forPurpose('taproom','norse'),[kit.prop('dining')]);
      assert.throws(()=>kit.validate({...kit.prop('dining'),height_ft:-1}));
      assert.throws(()=>kit.register(rows.concat(rows)));
    """, json.dumps(aliases), json.dumps(list(kit.values()))], cwd=Path(__file__).resolve().parents[1], check=True)


def test_invalid_catalogue_entries():
    with pytest.raises(ValueError):
        materials.resolve('roof.unknown')
    with pytest.raises(ValueError):
        materials.validate(dict(materials.catalogue()['wall.ashlar'], period_m=0))
    with pytest.raises(ValueError):
        scene_kit.validate(dict(scene_kit.prop('brazier'), light=dict(scene_kit.prop('brazier')['light'], dim_ft=1)))


def test_worker_materials_match_the_frozen_catalogue_and_look_keys():
    result = subprocess.run(['node', '--input-type=module', '-e', """
      import './web/materials/register.js';
      import {styleFor} from './web/cartovox-city-art-styles.js';
      const rows=globalThis.CartoVoxMaterials.list();
      for(const row of rows){
        const key=row.colours.base.split('.')[1];
        if(!styleFor('plan')[key])throw Error(row.id+': '+key);
      }
      console.log(JSON.stringify(rows));
    """], capture_output=True, check=True, text=True)
    assert json.loads(result.stdout) == list(materials.catalogue().values())

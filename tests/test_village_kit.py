"""Built-in artwork remains ordinary portable, independently editable objects."""
import base64
import json
import xml.etree.ElementTree as ET
import pytest
from test_map_structures import run
from world import map_objects, map_documents as docs, scene_projects as scenes


@pytest.mark.parametrize('collection',['village','interiors','terrain','fortifications'])
@pytest.mark.parametrize('palette',['clay','slate','moss'])
def test_every_piece_validates_places_and_preserves_geometry(tmp_path,palette,collection):
    result=run(tmp_path,"""
      const entries=api.starterKit(catalog,'%s','%s');
      assert.equal(entries.length,8);assert.equal(new Set(entries.map(e=>e.id)).size,8);
      for(const entry of entries){
        const spec=entry.structure,before=JSON.stringify(spec);
        assert.equal(spec.assets.length,0);
        assert(spec.objects.every(o=>o.visible&&!o.locked&&o.size>=2.5));
        for(const height of [500,1000,2000])for(const scale of [.1,1]){
          const placed=api.place(spec,[],[],{x:50,y:50,height,scale},catalog,uuid);
          assert.equal(placed.objects.length,spec.objects.length);
          assert.equal(new Set(placed.objects.map(o=>o.group)).size,1);
          for(let i=1;i<placed.objects.length;i++){
            assert(Math.abs((placed.objects[i].y-placed.objects[0].y)*height/100-
              (spec.objects[i].y-spec.objects[0].y)*10*scale)<1e-7);
          }
        }
        assert.equal(JSON.stringify(spec),before);
        const a=api.place(spec,[],[],{x:30,y:40,height:1000},catalog,uuid);
        const b=api.place(spec,a.objects,[],{x:70,y:60,height:1000},catalog,uuid);
        assert.equal(new Set(b.objects.map(o=>o.id)).size,spec.objects.length*2);
        assert.notEqual(b.objects[0].group,b.objects.at(-1).group);
        b.objects.at(-1).fill='#ffffff';assert.equal(JSON.stringify(spec),before);
      }
      assert.throws(()=>api.starterKit(catalog,'missing'),/palette/);
      assert.throws(()=>api.starterKit(catalog,'clay','missing'),/kit/);
      assert(entries.every(entry=>Object.values(api.kitCollections).some(c=>Object.hasOwn(c.categories,entry.category))));
      process.stdout.write(JSON.stringify(entries));
    """%(palette,collection))
    for entry in result:
        assert map_objects.clean_objects(entry['structure']['objects'],[])==entry['structure']['objects']


@pytest.mark.parametrize('collection',['village','interiors','terrain','fortifications'])
def test_palette_changes_only_colors_and_name_and_calls_are_independent(tmp_path,collection):
    run(tmp_path,"const collection="+json.dumps(collection)+";"+"""
      const first=api.starterKit(catalog,'clay',collection),second=api.starterKit(catalog,'slate',collection);
      const geometry=value=>value.structure.objects.map(({fill,stroke,...rest})=>rest);
      for(let i=0;i<first.length;i++){
        assert.deepEqual(geometry(first[i]),geometry(second[i]));
        assert.notEqual(first[i].structure.name,second[i].structure.name);
        assert.notDeepEqual(first[i].structure.objects,second[i].structure.objects);
      }
      const original=JSON.stringify(first);
      first[0].structure.objects[0].fill='#ffffff';
      first[0].structure.objects.find(o=>o.points.length).points[0][0]=.8;
      assert.equal(JSON.stringify(api.starterKit(catalog,'clay',collection)),original);
    """)


def test_kit_capacity_rejection_is_atomic(tmp_path):
    run(tmp_path,"""
      const kit=api.starterKit(catalog)[0].structure;
      // The scene cap is 50,000 objects since I4 (45b2b93cd).
      const existing=Array.from({length:49999},(_,i)=>({...kit.objects[0],id:'old-'+i}));
      const before=JSON.stringify(existing);
      assert.throws(()=>api.place(kit,existing,[],{x:50,y:50,height:1000},catalog,uuid),/50000|50,000/);
      assert.equal(JSON.stringify(existing),before);
    """)


@pytest.mark.parametrize('collection',['village','interiors','terrain','fortifications'])
def test_every_kit_piece_survives_saved_scene_backup_and_svg(tmp_path,monkeypatch,collection):
    entries=run(tmp_path,"process.stdout.write(JSON.stringify(api.starterKit(catalog,'clay',"+json.dumps(collection)+")));")
    monkeypatch.setattr(scenes,'data_root',lambda:tmp_path)
    scene=scenes.create('Village kit');folder=scenes.resolve(scene['id'])
    value=docs.read_document(folder,'composition')
    objects=[item for entry in entries for item in entry['structure']['objects']]
    value['settings']['appearance'].update(objects=objects,assets=[])
    saved=docs.save_document(folder,value)
    restored=scenes.import_backup(base64.b64encode(scenes.export_backup(scene['id'])).decode())
    appearance=docs.read_document(scenes.resolve(restored['id']),'composition')['settings']['appearance']
    assert appearance==saved['settings']['appearance']
    svg=ET.fromstring(map_objects.svg_document(appearance,1000,1000))
    titles=[el.text for el in svg.iter('{http://www.w3.org/2000/svg}title')]
    assert all(item['name'] in titles for item in objects)
    assert not list(svg.iter('{http://www.w3.org/2000/svg}image'))


@pytest.mark.parametrize('collection',['interiors','terrain','fortifications'])
def test_kit_png_exports_are_visible_and_identical_across_tiles(tmp_path,monkeypatch,collection):
    import numpy as np
    from world import render_studio as rs
    authored=run(tmp_path,"const collection="+json.dumps(collection)+";"+"""
      let placed=[];
      for(const [i,entry] of api.starterKit(catalog,'clay',collection).entries()){
        placed=api.place(entry.structure,placed,[],{x:20+(i%3)*30,y:20+Math.floor(i/3)*30,height:1000},catalog,uuid).objects;
      }
      process.stdout.write(JSON.stringify(placed));
    """)
    monkeypatch.setattr(scenes,'data_root',lambda:tmp_path)
    scene=scenes.create('Interior export','square');folder=scenes.resolve(scene['id'])
    settings=dict(resolution=512,layers=['objects'],appearance=dict(objects=authored,scene=dict(space='local',canvas='square')))
    images=[]
    for tile in [512,256]:
        dest=tmp_path/str(tile)
        manifest=rs.render(str(folder),str(dest),tile=tile,**settings)
        images.append(np.asarray(rs.flatten(manifest,str(dest))))
        assert manifest['appearance']['objects']==authored
    assert np.array_equal(*images)
    for i in range(8):
        x=round((.2+(i%3)*.3)*512);y=round((.2+(i//3)*.3)*512)
        assert images[0][y-45:y+45,x-45:x+45,3].max()>0

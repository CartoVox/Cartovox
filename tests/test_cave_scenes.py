"""Saved geology, connected editable floors, atomic publication and backups."""
import base64
import io
import json
import zipfile
import cv2
import numpy as np
import pytest
from world import cave_scenes as caves, lithology, scene_projects as scenes, map_documents as docs
from world.manifest import ensure_manifest, update_manifest
from test_lithology import saved as rock_fixture


@pytest.fixture
def saved(tmp_path,monkeypatch):
    monkeypatch.setenv('CARTOVOX_DATA_DIR',str(tmp_path))
    root=tmp_path/'worlds'/'cave-world';root.mkdir(parents=True)
    fields=rock_fixture(root,True)
    fields['lithology_id'][fields['land']]=lithology.INDEX['limestone']
    np.savez_compressed(root/'world_data.npz',**fields)
    ensure_manifest(str(root),world_id=root.name,name='Cave world')
    update_manifest(str(root),{'active_revision':'r0001'})
    return root


def command(**extra):return dict(lat=0,lon=-45,seed=31,rooms=10,size_m=80,ruins=2,**extra)


def publish(root):
    body=command();body.update(token=caves.preview(str(root),body)['token'],request_id='a'*32)
    return caves.publish(str(root),body),body


@pytest.mark.parametrize('kind',['karst','lava-tube'])
@pytest.mark.parametrize('rooms',[6,24])
def test_seeded_floors_remain_connected_after_polygon_simplification(kind,rooms):
    for seed in range(20):
        plan=caves.layout(kind,seed,rooms,6)
        assert plan==caves.layout(kind,seed,rooms,6)
        objects=__import__('world.map_objects',fromlist=['clean_objects']).clean_objects(plan['objects'])
        mask=np.zeros((512,512),np.uint8)
        for row in objects:
            if row['kind']=='polygon':
                points=np.rint((np.asarray(row['points'])+1)*256).astype(np.int32)
                cv2.fillPoly(mask,[points],0 if row['name']=='Rock pillar' else 255)
        assert cv2.connectedComponents(mask,connectivity=4)[0]==2
        assert mask[:,0].any() and len(plan['connections'])==rooms-1
        assert any(row['height']==3 for row in objects)
        assert all(not all(point[0]==-1 for point in row['points']) for row in objects if row['name']=='Cave boundary')
        assert len(plan['objects'])<1000


def test_saved_and_authored_rocks_select_distinct_layouts_without_source_mutation(saved):
    before=(saved/'world_data.npz').read_bytes()
    body=command();value=caves.preview(str(saved),body)
    assert value['record']['kind']=='karst' and value['record']['source']['rock_key']=='limestone'
    assert value['record']['source']['rock_source']=='Saved model candidates'
    assert caves.preview(str(saved),body)==value
    assert not scenes.root().exists()
    lithology.change(str(saved),dict(action='add',revision=0,region=dict(name='Lava',rock='basalt',lat=0,lon=-45,radius_km=500)))
    assert caves.preview(str(saved),body)['record']['kind']=='lava-tube'
    assert (saved/'world_data.npz').read_bytes()==before


@pytest.mark.parametrize('extra',[{'lat':True},{'lon':181},{'lat':float('nan')},{'rooms':25},{'seed':-1},{'ruins':7},{'size_m':39},{'name':'bad\nname'}])
def test_invalid_options_do_not_create_scenes(saved,extra):
    with pytest.raises(ValueError):caves.preview(str(saved),{**command(),**extra})
    assert not scenes.root().exists()


def test_water_unknown_rock_and_polar_date_line_coordinates(saved):
    with pytest.raises(ValueError,match='land cell'):caves.preview(str(saved),{**command(),'lon':45})
    for lat in (-90,90):
        value=caves.preview(str(saved),{**command(),'lat':lat,'lon':180})
        assert value['record']['source']['col']==0 and value['record']['source']['lon']==-180
    lithology.change(str(saved),dict(action='add',revision=0,region=dict(name='Granite',rock='granite',lat=0,lon=-45,radius_km=500)))
    with pytest.raises(ValueError,match='carbonate'):caves.preview(str(saved),command())


def test_retry_keeps_edited_scene_and_backup_keeps_provenance_and_walls(saved):
    before=(saved/'world_data.npz').read_bytes();result,body=publish(saved)
    folder=scenes.resolve(result['scene']['id']);doc=docs.read_document(folder,'composition')
    assert doc['settings']['appearance']['scene']['cell_size']==2
    assert scenes.metadata(folder)['link']['world_revision']=='r0001'
    doc['name']='My changed cave';docs.save_document(folder,doc)
    retry=caves.publish(str(saved),body)
    assert retry['reused'] and docs.read_document(folder,'composition')['name']=='My changed cave'
    from world.vtt_export import scene_features
    geometry=scene_features(doc['settings']['appearance'])
    assert geometry[0]['features']
    from world.vtt_export import foundry_scene
    native=foundry_scene(geometry[0],name='Cave',grid=geometry[2],extent=geometry[1])
    assert native['walls'] and native['grid']['distance']==2
    archive=scenes.export_backup(result['scene']['id'])
    imported=scenes.import_backup(base64.b64encode(archive).decode())
    copy=scenes.resolve(imported['id'])
    assert caves.read(copy)==caves.read(folder)
    assert docs.read_document(copy,'composition')['settings']==doc['settings']
    assert (saved/'world_data.npz').read_bytes()==before
    buffer=io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(archive)) as source,zipfile.ZipFile(buffer,'w') as target:
        for name in source.namelist():
            if name!='cave-source.json':target.writestr(name,source.read(name))
    with pytest.raises(ValueError,match='cave source'):scenes.import_backup(base64.b64encode(buffer.getvalue()).decode())


def test_source_and_review_changes_refuse_and_failed_save_leaves_no_partial(saved,monkeypatch):
    body=command();body.update(token=caves.preview(str(saved),body)['token'],request_id='b'*32)
    with pytest.raises(caves.Changed):caves.publish(str(saved),{**body,'seed':32})
    monkeypatch.setattr(docs,'save_document',lambda *_a,**_k:(_ for _ in ()).throw(OSError('disk full')))
    with pytest.raises(OSError,match='disk full'):caves.publish(str(saved),body)
    assert not list(scenes.root().glob('scene_*')) and not list(scenes.root().glob('.create-*'))
    update_manifest(str(saved),{'active_revision':'r0002'})
    with pytest.raises(caves.Changed):caves.publish(str(saved),body)


def test_routes_reject_rebuilds_and_unknown_actions(saved):
    from studio_routes.cave_scenes import post_cave_scene
    from world.jobs import REGISTRY
    identifier=saved.name
    with REGISTRY.lock:REGISTRY.jobs[identifier]={'status':'queued'}
    try:assert post_cave_scene(identifier,str(saved),{'action':'preview',**command()},{}).status==409
    finally:
        with REGISTRY.lock:REGISTRY.jobs.pop(identifier,None)
    assert post_cave_scene(identifier,str(saved),{'action':'wat'},{}).status==400
    response=post_cave_scene(identifier,str(saved),{'action':'preview',**command()}, {})
    assert response.status==200


def test_first_library_indexing_between_cave_preview_and_create(saved):
    from world.manifest import atomic_write_json, load_manifest

    body = command()
    preview = caves.preview(str(saved), body)
    # The Library attaches its first card while the scene page loads.
    manifest = load_manifest(str(saved))
    atomic_write_json(str(saved / 'world.json'), dict(manifest, collection_card_id='card_' + 'a'*32))
    assert caves.preview(str(saved), body)['token'] == preview['token']
    result = caves.publish(str(saved), dict(body, token=preview['token'], request_id='c'*32))
    assert result['scene']['cave_source']

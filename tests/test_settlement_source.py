"""Settlement interchange preserves source and never writes simulated worlds."""
import base64
import copy
import io
import json
import zipfile
from uuid import uuid4
import pytest
from PIL import Image
from world import scene_projects as scenes, map_documents as docs, settlement_source as source
from studio_routes.scenes import dispatch_scene_route

@pytest.fixture
def library(tmp_path,monkeypatch):
    monkeypatch.setattr(scenes,'data_root',lambda:str(tmp_path));return tmp_path


def payload():
    return {'format':source.FORMAT,'version':1,'svg':'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 20 10"><rect width="20" height="10" fill="#879955"/></svg>',
            'geojson':{'type':'FeatureCollection','metadata':{'schema_version':1,'generator':{'id':'cartovox-native','version':'1.0.0'},'coordinate_system':'local_metres_y_down','coordinate_units':'metres'},'features':[{'type':'Feature','id':'bld:1','properties':{'kind':'building'},'geometry':{'type':'Polygon','coordinates':[[[0,0],[4,0],[4,3],[0,0]]]}}]}}


def picture():
    data=io.BytesIO();Image.new('RGB',(2048,2048),'#879955').save(data,format='PNG');return 'data:image/png;base64,'+base64.b64encode(data.getvalue()).decode()


def create():
    return scenes.create('Ashford',settlement_source=payload(),image=picture(),request_id=uuid4().hex)


def test_source_image_backup_trash_and_reimport(library):
    item=create();folder=scenes.resolve(item['id']);assert source.read(folder)==payload()
    doc=docs.read_document(folder,'composition');assert doc['settings']['appearance']['reference']['export']
    assert doc['settings']['appearance']['scene']['grid']=='none'
    archive=scenes.export_backup(item['id']);restored=scenes.import_backup(base64.b64encode(archive).decode())
    assert source.read(scenes.resolve(restored['id']))==payload()
    scenes.move(item['id']);scenes.move(item['id'],restore=True)
    assert source.read(scenes.resolve(item['id']))==payload()
    assert not (library/'worlds').exists()
    response=dispatch_scene_route('GET',f"/api/scenes/{item['id']}/settlement-source")
    assert response.status==200


def test_retried_request_is_idempotent_and_changed_payload_rejected(library):
    request=uuid4().hex;args=dict(settlement_source=payload(),image=picture(),request_id=request)
    first=scenes.create('Ashford',**args);assert scenes.create('Ashford',**args)==first
    assert len(scenes.listing()['scenes'])==1
    with pytest.raises(ValueError,match='different content'):scenes.create('Other',**args)
    scenes.move(first['id'])
    with pytest.raises(ValueError,match='trash'):scenes.create('Ashford',**args)


@pytest.mark.parametrize('injection',['<script>alert(1)</script>','<image href="https://example.com/a.png"/>','<g onclick="alert(1)"/>','<style>@import "https://example.com/x";</style>','<rect style="fill:url(https://example.com/a.svg)"/>','<foreignObject/>','<animate/>'])
def test_active_svg_rejected_before_publication(library,injection):
    value=payload();value['svg']=value['svg'].replace('</svg>',injection+'</svg>')
    with pytest.raises(ValueError):scenes.create('Bad',settlement_source=value,image=picture(),request_id=uuid4().hex)
    assert not scenes.listing()['scenes']


def test_bad_geometry_and_limits(library,monkeypatch):
    value=payload();value['geojson']['metadata']['coordinate_system']='wgs84'
    with pytest.raises(ValueError,match='native settlement geometry'):source.clean(value)
    value=payload();value['svg']=value['svg'].replace('20 10','nan 10')
    with pytest.raises(ValueError,match='viewBox'):source.clean(value)
    monkeypatch.setattr(source,'MAX_BYTES',10)
    with pytest.raises(ValueError,match='48 MiB'):source.clean(payload())


def test_failure_never_publishes_partial_scene(library,monkeypatch):
    monkeypatch.setattr(docs,'save_document',lambda *a,**k:(_ for _ in ()).throw(OSError('disk full')))
    with pytest.raises(OSError,match='disk full'):create()
    assert not scenes.listing()['scenes'] and not list(scenes.root().glob('.create-*'))


def test_backup_missing_source_rejected(library):
    item=create();raw=scenes.export_backup(item['id']);out=io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(raw)) as original,zipfile.ZipFile(out,'w') as archive:
        for name in original.namelist():
            if name!='settlement-source.json':archive.writestr(name,original.read(name))
    with pytest.raises(ValueError,match='missing its settlement source'):scenes.import_backup(base64.b64encode(out.getvalue()).decode())


def test_imported_image_reaches_scene_render(library):
    from world import render_studio
    item=create();folder=scenes.resolve(item['id']);doc=docs.read_document(folder,'composition')
    output=library/'render';manifest=render_studio.render(str(folder),str(output),**doc['settings'])
    image=render_studio.flatten(manifest,str(output)).convert('RGB')
    assert image.getpixel((image.width//2,image.height//2))==(135,153,85)


def test_tree_package_keeps_source_and_children(library):
    from world import scene_tree
    parent=create();scenes.create('Inn interior',parent_id=parent['id'])
    package=scene_tree.export_backup(parent['id'])
    imported=scene_tree.import_backup(base64.b64encode(package).decode())
    assert source.read(scenes.resolve(imported['scene']['id']))==payload()

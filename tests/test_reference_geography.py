"""Geographic reference control points match both validators and portable output."""
import copy
import base64
import json
import xml.etree.ElementTree as ET
import pytest
from world import map_reference as ref, map_documents as docs, scene_projects as scenes, render_studio as rs, map_objects
from test_map_reference import sample, js


def controls():return dict(version=1,projection='plate-carree',points=[dict(u=.25,v=.5,lat=0,lon=-45),dict(u=.75,v=.5,lat=0,lon=45)])
def calibrated():
    value=sample();value['calibration']=controls();value.update(ref.calibrated_transform(value,value['calibration']));return ref.clean(value)


def test_exact_transform_is_independent_of_previous_placement_and_preserves_source():
    value=calibrated();assert [value[k] for k in ('x','y','width_percent','rotation')]==[50,50,50,0]
    js("""const before=JSON.stringify(value);assert.deepEqual(api.validate(value),value);
    assert.deepEqual(api.calibrate({...value,x:20,y:70,rotation:43,width_percent:31},value.calibration.points),value);
    assert.equal(JSON.stringify(value),before);
    assert.equal(api.fit(value,500).calibration,undefined);
    assert.equal(api.uncalibrated(value).width_percent,50);
    """,value)


@pytest.mark.parametrize('angle',[0,30,90,-135])
def test_geographic_rotation_and_anchor_positions_match_both_implementations(angle):
    import math
    value=sample();a=math.radians(angle)
    points=[dict(u=.25,v=.5,lat=45*math.sin(a),lon=-45*math.cos(a)),dict(u=.75,v=.5,lat=-45*math.sin(a),lon=45*math.cos(a))]
    calibration=dict(version=1,projection='plate-carree',points=points);expected=ref.calibrated_transform(value,calibration)
    value.update(expected,calibration=calibration);assert expected['rotation']==pytest.approx(angle)
    result=js("""const out=api.calibrate(value,value.calibration.points);for(const p of out.calibration.points){
    const q=api.imagePoint(out,500,{x:(p.lon+180)/360*1000,y:(90-p.lat)/180*500});
    assert.ok(Math.abs(q.x-p.u)<1e-8&&Math.abs(q.y-p.v)<1e-8);}
    process.stdout.write(JSON.stringify(out));""",value)
    for k in expected:assert result[k]==pytest.approx(expected[k])
    assert ref.clean(result)==result


@pytest.mark.parametrize('kind',['projection','nan','boolean','date_line','same_source','same_target','missing','extra','stale','outside'])
def test_invalid_calibration_is_rejected_in_both_runtimes(kind):
    value=calibrated();c=value['calibration']
    if kind=='projection':c['projection']='mercator'
    elif kind=='nan':c['points'][0]['lat']='NaN'
    elif kind=='boolean':c['points'][0]['u']=True
    elif kind=='date_line':c['points'][0]['lon']=-170;c['points'][1]['lon']=170
    elif kind=='same_source':c['points'][1]['u']=.25
    elif kind=='same_target':c['points'][1]['lon']=-45
    elif kind=='missing':c['points'].pop()
    elif kind=='extra':c['points'][0]['guess']=True
    elif kind=='stale':value['rotation']=10
    elif kind=='outside':c['points'][0]['v']=1.1
    with pytest.raises(ValueError):ref.clean(value)
    js('assert.throws(()=>api.validate(value));',value)


def test_calibration_survives_document_history_scene_backup_recipe_and_svg(tmp_path,monkeypatch):
    monkeypatch.setenv('ATLAS_STUDIO_DATA_DIR',str(tmp_path))
    scene=scenes.create('Calibration backup');folder=scenes.resolve(scene['id'])
    value=docs.read_document(folder,'composition');original=calibrated();original.update(export=True,opacity=1)
    value['settings']['appearance']['reference']=original;saved=docs.save_document(folder,value)
    value=copy.deepcopy(saved);value['settings']['appearance']['reference']=None;docs.save_document(folder,value)
    assert docs.read_document(folder,'composition',saved['revision'])['settings']['appearance']['reference']==original
    restored=scenes.import_backup(base64.b64encode(scenes.export_backup(scene['id'])).decode())
    assert docs.read_document(scenes.resolve(restored['id']),'composition',saved['revision'])['settings']['appearance']['reference']==original
    svg=ET.fromstring(map_objects.svg_document(dict(reference=original,objects=[],assets=[]),1000,500))
    assert json.loads(svg.find(".//*[@id='reference-geographic-calibration']").text)==original['calibration']
    assert svg.find(".//*[@id='reference-map']").attrib['width']=='500.0'
    js("""const recipes=require(process.argv[1].replace('render-reference.js','render-recipes.js'));const store={recipes:[{settings:{appearance:{reference:value,assets:[]}}}],recent:[]};const packed=recipes.packStore(store);assert.deepEqual(recipes.unpackStore(packed.store,packed.art),store);""",original)


def test_calibrated_render_is_identical_to_its_plain_transform():
    import numpy as np
    value=calibrated();value.update(export=True,opacity=.7)
    plain={k:v for k,v in value.items() if k!='calibration'}
    full=ref.render(value,1000,500,(1000,500),(0,0),{})
    assert np.array_equal(full,ref.render(plain,1000,500,(1000,500),(0,0),{}))
    assert np.array_equal(np.array(full)[:,500:],ref.render(value,1000,500,(500,500),(500,0),{}))


from test_map_documents import project
from test_render_studio import world


def test_world_backup_and_render_manifest_retain_geographic_controls(project,tmp_path):
    import hashlib
    from world import project_backup
    source=project/'world_data.npz';before=hashlib.sha256(source.read_bytes()).hexdigest()
    reference=calibrated();reference.update(export=True,opacity=1)
    settings=dict(base='full',resolution='1k',layers=['objects'],appearance=dict(reference=reference))
    saved=docs.save_document(project,dict(id='composition',revision=0,name='Geographic QA',settings=settings))
    bundle=tmp_path/'bundle';manifest=rs.render(str(project),str(bundle),resolution=512,layers=['objects'],appearance=saved['settings']['appearance'])
    assert manifest['appearance']['reference']['calibration']==reference['calibration']
    assert manifest['coordinates']['space']=='geographic'
    svg=ET.parse(bundle/'objects.svg');assert json.loads(svg.find(".//*[@id='reference-geographic-calibration']").text)==reference['calibration']
    archive=project_backup.export_project_backup(str(project));imports=tmp_path/'imports';imports.mkdir();restored=imports/project_backup.import_project_backup(archive,str(imports))['world_id']
    assert docs.read_document(restored,'composition')['settings']['appearance']['reference']==reference
    assert hashlib.sha256(source.read_bytes()).hexdigest()==before==hashlib.sha256((restored/'world_data.npz').read_bytes()).hexdigest()

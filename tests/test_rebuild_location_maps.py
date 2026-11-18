"""Portable map evidence never changes identity matching or saved geometry."""
import base64
import io
import json
from pathlib import Path
import subprocess
import zipfile
import numpy as np
from PIL import Image
import pytest
from tests.test_rebuild_identity import source, prepared, decide
from tests.test_rebuild_continuity import route
from tests.test_sculpt_preview import _fingerprints
from world import rebuild_location_maps as maps, rebuild_drafts as drafts
from world.rebuild_continuity import compare as correspondence
from world.rebuild_identity import project
from world.manifest import read_json, load_manifest, restore_revision_files
from world.project_backup import export_project_backup, import_project_backup


def test_backdrop_bounds_orientation_and_land_colors():
    land=np.zeros((960,1920),dtype=bool);land[:480,:960]=True
    image=Image.open(io.BytesIO(base64.b64decode(maps.backdrop(land).split(',')[1])))
    assert image.size==(960,480)
    assert image.getpixel((10,10))==(91,110,105)
    assert image.getpixel((950,470))==(27,43,59)


def write_routes(path,features): (path/'world_features.geojson').write_text(json.dumps({'features':features}))


def test_multiline_paths_keep_components_endpoints_and_disclose_sampling(tmp_path):
    lines=[[[x/10,1] for x in range(1000)],[[x/10,2] for x in range(1000)]]
    write_routes(tmp_path,[route(geometry={'type':'MultiLineString','coordinates':lines})])
    value=maps.routes(tmp_path)['records']['route:Road:road_1']
    assert value['simplified'] and value['source_points']==2000
    assert sum(map(len,value['lines']))<=512 and len(value['lines'])==2
    assert value['lines'][0][0]==[1,0] and value['lines'][0][-1]==[1,99.9]
    assert value['lines'][1][0]==[2,0] and value['lines'][1][-1]==[2,99.9]


def test_missing_ambiguous_invalid_and_total_budget_are_explicit(tmp_path,monkeypatch):
    assert not maps.routes(tmp_path)['available']
    write_routes(tmp_path,[route(),route(),route(id='bad',geometry={'type':'Point','coordinates':[0,0]}),route(id='good')])
    result=maps.routes(tmp_path);assert result['omitted']==3 and list(result['records'])==['route:Road:good']
    monkeypatch.setattr(maps,'MAX_TOTAL_POINTS',1)
    assert maps.routes(tmp_path)['records']=={} and maps.routes(tmp_path)['omitted']==4


def test_snapshot_does_not_change_keys_and_survives_pairing_acceptance_backup_revision(source,monkeypatch):
    folder,state=prepared(source,monkeypatch);before=_fingerprints(source)
    data=drafts._read(folder)['report']['continuity'];snapshot=data['location_maps']
    expected=correspondence(folder/'before',folder/'world',read_json(str(folder/'before/world_summary.json')),read_json(str(folder/'world/world_summary.json')))
    assert data['rows']==expected['rows']
    assert snapshot['before']['routes']['records']['route:Road:road_1']['lines']==[[[0,0],[0,1]]]
    decide(source,state,'C1')
    assert project(drafts._read(folder))['location_maps']==snapshot
    drafts.act(source,state['id'],'accept');target=source.parent/state['target_id']
    saved=read_json(str(target/'identity_review.json'));assert saved['report']['location_maps']==snapshot
    with zipfile.ZipFile(export_project_backup(str(target))) as archive:
        assert json.loads(archive.read('project/identity_review.json'))['report']['location_maps']==snapshot
    imported_root=source.parent/'imported';imported_root.mkdir()
    imported=imported_root/import_project_backup(export_project_backup(str(target)),str(imported_root))['world_id']
    assert read_json(str(imported/'identity_review.json'))['report']['location_maps']==snapshot
    revision=load_manifest(str(target))['active_revision'];(target/'identity_review.json').unlink();restore_revision_files(str(target),revision)
    assert read_json(str(target/'identity_review.json'))['report']['location_maps']==snapshot
    assert _fingerprints(source)==before


@pytest.mark.parametrize('points,expected_width', [([[[0,179.8],[0,-179.8]]],2), ([[[90,0]]],10), ([],360), ([[[-90,-180]]],10)])
def test_browser_projection_handles_dateline_poles_and_missing_geometry(points,expected_width):
    script="const m=require('./web/rebuild-location-maps.js');const p="+json.dumps(points)+";const f=m.fit(p);console.log(JSON.stringify({f,lines:m.project(p,f[0]+f[2]/2)}));"
    result=json.loads(subprocess.check_output(['/opt/homebrew/bin/node','-e',script],text=True,cwd=Path(__file__).resolve().parents[1]))
    x,y,w,h=result['f'];assert w==expected_width and h==w/2 and -90<=y<=90-h
    for line in result['lines']:
        for px,py in line: assert x<=px<=x+w and y<=py<=y+h


def test_long_route_fit_does_not_crop_the_continuous_path():
    script="const m=require('./web/rebuild-location-maps.js');console.log(JSON.stringify(m.fit([[[0,0],[0,170],[0,-170],[0,0]]])));"
    result=json.loads(subprocess.check_output(['/opt/homebrew/bin/node','-e',script],text=True,cwd=Path(__file__).resolve().parents[1]))
    assert result[2:]==[360,180]


def test_sheet_preview_paths_cross_only_joined_edges():
    script = """
      const {sheetPaths,fitSheet} = require('./web/rebuild-location-maps.js');
      const line = [[[88,179],[-88,-179]]];
      console.log(JSON.stringify([sheetPaths(line,false),sheetPaths(line,true),fitSheet(line)]));
    """
    open_paths, wrapped, view = json.loads(subprocess.check_output(
        ['/opt/homebrew/bin/node','-e',script], text=True, cwd=Path(__file__).resolve().parents[1]))
    assert open_paths == [[[179,-88],[-179,88]]]
    assert len(wrapped) == 4
    for (x0,y0),(x1,y1) in wrapped:
        assert (abs(x1-x0),abs(y1-y0)) == (2,4)
    assert view == [-180,-90,360,180]

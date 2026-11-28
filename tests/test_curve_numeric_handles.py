"""Authored cubic coordinates and optional tangent policy preserve native geometry."""
import copy
import json
from pathlib import Path
import subprocess

import numpy as np
import pytest
from world import map_objects, map_curves, render_studio as rs
from test_map_objects import item
from test_render_studio import world

ROOT = Path(__file__).resolve().parents[1]


def drawing(**options):
    return item(kind='path', points=[[-.8,0],[0,0],[.8,0]],
        handles=[[[-.8,0],[-.6,.2]],[[-.2,0],[.4,0]],[[.6,-.2],[.8,0]]], **options)


def node(code, value):
    script = "const api=require('./web/render-curves.js'),value=JSON.parse(require('node:fs').readFileSync(0, 'utf8'));" + code
    result = subprocess.run(['node', '-e', script], input=json.dumps(value), cwd=ROOT,
                            text=True, capture_output=True, check=True)
    return json.loads(result.stdout)


def move(value, target, side=1):
    return node(f'api.setHandle(value,1,{side},{json.dumps(target)});console.log(JSON.stringify(value));',value)


def test_independent_coordinates_retain_authored_precision_and_all_other_geometry():
    before=drawing(angle=31,aspect=1.75,flip=True,shear_x=12,shear_y=-9)
    point=[.123456789012345, -.234567890123456]
    after=move(before,point)
    expected=copy.deepcopy(before);expected['handles'][1][1]=point
    assert after==expected
    assert map_objects.clean_objects([after])[0]==after
    assert 'linked_handles' not in after


@pytest.mark.parametrize('side',[0,1])
@pytest.mark.parametrize('point',[[.3,.4],[0,.3]])
def test_linked_move_is_antiparallel_and_keeps_opposite_length(side,point):
    before=drawing(linked_handles=[False,True,False])
    after=move(before,point,side)
    opposite=np.asarray(after['handles'][1][1-side]);edited=np.asarray(point)
    assert np.dot(opposite,edited)<0
    assert opposite[0]*edited[1]-opposite[1]*edited[0]==pytest.approx(0,abs=1e-14)
    assert np.linalg.norm(opposite)==pytest.approx(np.linalg.norm(before['handles'][1][1-side]),abs=1e-14)
    assert after['handles'][1][side]==point
    assert after['points']==before['points']
    assert after['handles'][0]==before['handles'][0] and after['handles'][2]==before['handles'][2]


def test_zero_length_direction_and_zero_opposite_have_explicit_stable_behavior():
    before=drawing(linked_handles=[False,True,False])
    after=move(before,[0,0]);assert after['handles'][1][0]==before['handles'][1][0]
    before['handles'][1][0]=[0,0]
    after=move(before,[.3,.4]);assert after['handles'][1][0]==[0,0]


@pytest.mark.parametrize('target',[[2,0],['',0],[True,0],['NaN',0],[None,0]])
def test_invalid_numeric_edit_never_partly_mutates_handles(target):
    before=drawing(linked_handles=[False,True,False])
    result=node(f"let message='';try{{api.setHandle(value,1,1,{json.dumps(target)});}}catch(e){{message=e.message;}}console.log(JSON.stringify({{value,message}}));",before)
    assert result['value']==before and 'coordinates' in result['message']


def test_linked_frame_conflict_is_rejected_without_shortening_or_clamping():
    before=drawing(linked_handles=[False,True,False]);before['points'][1]=[-.8,0]
    before['handles'][1]=[[-.2,0],[-.9,0]]
    result=node("let message='';try{api.setHandle(value,1,1,[-.5,0]);}catch(e){message=e.message;}console.log(JSON.stringify({value,message}));",before)
    assert result['value']==before and 'Unlink' in result['message']


@pytest.mark.parametrize('value',[None,False,[1,False,False],[True],[True]*4])
def test_link_policy_metadata_is_strict_on_both_sides(value):
    spec=drawing(linked_handles=value)
    with pytest.raises(ValueError,match='linked tangents'):
        map_objects.clean_objects([spec])
    assert node("let failed=false;try{api.validateLinks(value.linked_handles,value.handles,value.points);}catch(e){failed=true;}console.log(JSON.stringify(failed));",spec)


def test_independent_legacy_shape_omits_policy_and_topology_edits_preserve_flag_alignment():
    original=drawing()
    assert map_objects.clean_objects([original])[0]==original
    spec=drawing(linked_handles=[False,False,False])
    assert map_objects.clean_objects([spec])[0]==original
    spec=drawing(linked_handles=[False,True,False])
    result=node("api.split(value,0);const divided=JSON.parse(JSON.stringify(value));api.remove(value,1);console.log(JSON.stringify({divided,value}));",spec)
    assert result['divided']['linked_handles']==[False,False,True,False]
    assert result['value']['linked_handles']==[False,True,False]
    assert map_objects.clean_objects([result['divided']])[0]==result['divided']


def test_cubic_transform_commutes_with_independent_bezier_evaluation():
    spec=move(drawing(angle=31,aspect=1.8,flip=True,shear_x=12,shear_y=-9,
        linked_handles=[False,True,False]),[.3,.4])
    source=list(map_curves.segments(spec['points'],spec['handles']))
    transformed=list(map_curves.segments(map_objects.transform_points(spec,spec['points'],1000,750),
        map_objects.transform_points(spec,spec['handles'],1000,750)))
    def evaluate(quad,t):
        u=1-t;return u**3*quad[0]+3*u*u*t*quad[1]+3*u*t*t*quad[2]+t**3*quad[3]
    for original,absolute in zip(source,transformed):
        for t in np.linspace(0,1,31):
            expected=map_objects.transform_points(spec,[evaluate(original,t).tolist()],1000,750)[0]
            np.testing.assert_allclose(evaluate(absolute,t),expected,atol=1e-12)
    vectors=transformed[1][1]-transformed[1][0],transformed[0][2]-transformed[0][3]
    assert vectors[0][0]*vectors[1][1]-vectors[0][1]*vectors[1][0]==pytest.approx(0,abs=1e-9)


def test_saved_render_roundtrip_keeps_link_policy_and_exact_pixels(world,tmp_path):
    spec=move(drawing(linked_handles=[False,True,False],angle=27,aspect=1.5),[.3,.4])
    manifest=rs.render(world,str(tmp_path/'first'),resolution=256,layers=['objects'],appearance={'objects':[spec]})
    restored=rs.render(world,str(tmp_path/'again'),resolution=256,layers=['objects'],appearance=manifest['appearance'])
    assert restored['appearance']['objects']==[spec]
    np.testing.assert_array_equal(rs.flatten(manifest,str(tmp_path/'first')),rs.flatten(restored,str(tmp_path/'again')))


def test_frontend_object_validation_matches_optional_backend_shape():
    catalog={'object_defaults':map_objects.DEFAULT,'object_symbols':map_objects.SYMBOLS}
    specs=[drawing(),drawing(linked_handles=[False,True,False]),drawing(linked_handles=[False]*3)]
    script="const o=require('./web/render-objects.js');console.log(JSON.stringify(o.validate(JSON.parse(process.argv[1]),JSON.parse(process.argv[2]))));"
    result=json.loads(subprocess.run(['node','-e',script,json.dumps([{**spec,'id':f'curve-{i}'} for i,spec in enumerate(specs)]),json.dumps(catalog)],
        cwd=ROOT,capture_output=True,text=True,check=True).stdout)
    assert result==map_objects.clean_objects([{**spec,'id':f'curve-{i}'} for i,spec in enumerate(specs)])
    assert 'linked_handles' not in result[0] and 'linked_handles' not in result[2]
    assert result[1]['linked_handles']==[False,True,False]

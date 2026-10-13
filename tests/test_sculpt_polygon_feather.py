"""Versioned polygon edge softness, legacy invariance, and engine parity."""
import json
import math

import numpy as np
import pytest

from world.edit_schema import normalise_overrides
from world.override import apply_elevation_nudges
from world.sculpt_stroke import (falloff, polygon_weights, stroke_weights,
    validate_stroke, woodland_from_strokes)
from world.sphere import Grid
from world.terrain_protection import polygon_mask, protection_polygon
from tests.test_sculpt_engine_parity import POLYGONS, _browser, _world

SQUARE = [{"lat":12,"lon":-12},{"lat":12,"lon":12},
          {"lat":-12,"lon":12},{"lat":-12,"lon":-12}]


def _stroke(points=SQUARE, **options):
    return dict(mode="stroke",tool="raise",fill="polygon",path=points,
        polygon_falloff="inward-v1", radius_km=500,hardness=0,
        delta_m=900,strength=1,**options)


def _weights(grid, operation):
    out=np.zeros((grid.h,grid.w))
    band,first,last=stroke_weights(grid,validate_stroke(operation))
    out[first:last+1]=band
    return out


def test_equatorial_rectangle_has_analytical_inward_profile_and_full_core():
    grid=Grid(360,180,6371)
    operation=_stroke()
    weights=_weights(grid,operation)
    # At 0.5 N and 11.5 E the nearest vertical edge is exactly 0.5
    # longitude degrees away in the explicitly specified cell-local metric.
    r=int(np.argmin(abs(grid.lat_deg-.5)))
    c=int(np.argmin(abs(grid.lon_deg-11.5)))
    distance=math.pi*grid.radius_km/180*.5*math.cos(math.radians(.5))
    expected=.5*(1-math.cos(math.pi*distance/500))
    assert weights[r,c] == pytest.approx(expected,abs=1e-14)
    assert weights[r,int(np.argmin(abs(grid.lon_deg-.5)))] == 1
    inside=polygon_mask(grid,protection_polygon({"polygon":SQUARE}))
    assert np.all(weights[~inside] == 0)


def test_hardness_narrows_rim_and_size_widens_it_without_outward_spill():
    grid=Grid(360,180,6371)
    soft=_weights(grid,_stroke())
    medium=_weights(grid,{**_stroke(),"hardness":.5})
    hard=_weights(grid,{**_stroke(),"hardness":1})
    wider=_weights(grid,{**_stroke(),"radius_km":1000})
    assert np.all(soft <= medium) and np.all(medium <= hard)
    assert np.all(wider <= soft)
    assert np.any(soft < medium) and np.any(medium < hard)
    assert np.any(wider < soft)
    assert np.all(soft[_weights(grid,{**_stroke(),"polygon_falloff":"hard"})==0] == 0)


def test_exact_boundary_cell_is_zero_and_thin_polygon_need_not_have_full_core():
    grid=Grid(360,180,6371)
    boundary=[{"lat":10.5,"lon":-10.5},{"lat":10.5,"lon":10.5},
              {"lat":-10.5,"lon":10.5},{"lat":-10.5,"lon":-10.5}]
    weights=_weights(grid,_stroke(boundary))
    c=int(np.argmin(abs(grid.lon_deg+10.5)))
    assert np.all(weights[:,c]==0)
    thin=[{"lat":10,"lon":-1},{"lat":10,"lon":1},
          {"lat":-10,"lon":1},{"lat":-10,"lon":-1}]
    narrow=_weights(grid,_stroke(thin))
    assert 0<narrow.max()<1


@pytest.mark.parametrize("shape", POLYGONS)
@pytest.mark.parametrize("hardness", [0,.35,1])
def test_concave_seam_polar_and_cell_edge_weights_agree_in_both_engines(shape,hardness):
    grid=Grid(180,90,6371)
    operation={**_stroke(POLYGONS[shape]),"hardness":hardness,"delta_m":1}
    expected=_weights(grid,operation)
    actual=_browser(grid,np.zeros((grid.h,grid.w)),[operation])
    assert np.array_equal(expected>0,actual>0)
    assert np.max(abs(expected-actual))<1e-12


@pytest.mark.parametrize("tool", ["raise","lower","smooth","flatten","noise",
    "mountains","coast","land","sea","terrace","canyon","mesa"])
def test_each_terrain_tool_feathers_identically_and_leaves_exterior_exact(tool):
    grid,base=_world()
    operation={**_stroke(POLYGONS["concave"]),"tool":tool,"target_m":700,"strength":.8}
    expected=apply_elevation_nudges(grid,base.copy(),[operation])
    actual=_browser(grid,base,[operation])
    assert np.max(abs(expected-actual))<1e-6
    inside=polygon_mask(grid,protection_polygon({"polygon":operation["path"]}))
    np.testing.assert_array_equal(expected[~inside],base[~inside])


def test_woodland_uses_same_inward_weights_and_keeps_ground_unchanged():
    grid=Grid(180,90,6371)
    weights=_weights(grid,_stroke())
    forest={**_stroke(),"tool":"forest"}
    clearing={**forest,"tool":"clearing"}
    np.testing.assert_array_equal(woodland_from_strokes(grid,[forest]),1+weights)
    np.testing.assert_array_equal(woodland_from_strokes(grid,[clearing]),1-.65*weights)
    base=np.full((grid.h,grid.w),100)
    np.testing.assert_array_equal(apply_elevation_nudges(grid,base.copy(),[forest,clearing]),base)


def test_keep_coast_and_affect_filters_remain_authoritative_under_feather():
    grid,base=_world()
    operation={**_stroke(POLYGONS["concave"]),"keep_coast":True,"delta_m":12000}
    out=apply_elevation_nudges(grid,base.copy(),[operation])
    assert np.array_equal(out>0,base>0)
    filtered={**operation,"keep_coast":False,"affect":"land"}
    land=apply_elevation_nudges(grid,base.copy(),[filtered])
    np.testing.assert_array_equal(land[base<=0],base[base<=0])


def test_saved_markers_roundtrip_without_migrating_old_operations():
    legacy=_stroke();legacy.pop("polygon_falloff")
    revised=_stroke()
    archived=normalise_overrides({"elevation_nudges":[legacy,revised]})
    reread=normalise_overrides(json.loads(json.dumps(archived)))
    assert "polygon_falloff" not in reread["elevation_nudges"][0]
    assert reread["elevation_nudges"][1]["polygon_falloff"]=="inward-v1"
    grid=Grid(180,90,6371)
    absent=_weights(grid,legacy)
    explicit=_weights(grid,{**legacy,"polygon_falloff":"hard"})
    np.testing.assert_array_equal(absent,explicit)
    assert np.all(absent[absent>0]==1)


def test_unknown_polygon_version_is_refused_instead_of_reinterpreted():
    with pytest.raises(ValueError,match="Polygon falloff"):
        validate_stroke({**_stroke(),"polygon_falloff":"inward-v2"})
    with pytest.raises(AssertionError,match="Polygon falloff"):
        _browser(Grid(16,8,6371),np.zeros((8,16)),[{**_stroke(),"polygon_falloff":"inward-v2"}])


def test_freehand_ignores_polygon_marker_and_keeps_existing_weights_exact():
    grid,base=_world()
    line={**_stroke(),"fill":"line","path":SQUARE[:2]}
    plain=dict(line);plain.pop("polygon_falloff")
    np.testing.assert_array_equal(apply_elevation_nudges(grid,base.copy(),[line]),
                                  apply_elevation_nudges(grid,base.copy(),[plain]))


def test_existing_tilted_plane_is_an_independent_analytical_authoring_reference():
    from world.reference_worlds import tilted_plane
    reference=tilted_plane(65,33)
    grid=Grid(65,33,6371)
    points=[{'lat':15,'lon':-25},{'lat':15,'lon':25},
            {'lat':-15,'lon':25},{'lat':-15,'lon':-25}]
    base=reference.fields['elevation']
    lat=np.broadcast_to(np.asarray(grid.lat_deg)[:,None],base.shape)
    lon=np.broadcast_to(np.asarray(grid.lon_deg)[None,:],base.shape)
    inside=(abs(lat)<15)&(abs(lon)<25)
    # For this rectangle, closest edge distance has a closed form; no
    # production polygon/distance/falloff helper defines the expectation.
    edge_km=np.minimum(15-abs(lat),(25-abs(lon))*np.cos(np.radians(lat))) * math.pi*grid.radius_km/180
    for hardness in (0,.35,1):
        radius=1500
        inner=.95*hardness
        u=np.clip((1-edge_km/radius-inner)/(1-inner),0,1)
        expected_weight=np.where(inside,.5*(1+np.cos(np.pi*u)),0)
        operation={**_stroke(points),'radius_km':radius,'hardness':hardness,
                   'affect':'all','keep_coast':False}
        after=apply_elevation_nudges(grid,base.copy(),[operation])
        np.testing.assert_allclose(after-base,900*expected_weight,rtol=0,atol=1e-12)
        np.testing.assert_array_equal(after[~inside],base[~inside])


def test_polygon_marker_and_hardness_invalidate_existing_rebuild_input_digest(tmp_path):
    from types import SimpleNamespace
    from world.config import PlanetConfig
    from world.stage_checkpoint import head_inputs
    ctx=SimpleNamespace(seed=7,cfg=PlanetConfig(),out_dir=str(tmp_path),name_continuity=False,
        story_seed=None,terrain_protection=None,names_before=None,previous_summary=None,
        overrides_data={})
    legacy=_stroke();legacy.pop('polygon_falloff')
    before=head_inputs(ctx,overrides={'elevation_nudges':[legacy]})
    versioned=head_inputs(ctx,overrides={'elevation_nudges':[_stroke()]})
    harder=head_inputs(ctx,overrides={'elevation_nudges':[{**_stroke(),'hardness':1}]})
    assert before['edits']!=versioned['edits']!=harder['edits']

"""Pure browser geometry for live and placed sculpt footprints."""

from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess

import numpy as np
import pytest

from world.override import _brush_detail_seed, _irregular_boundary_factor
from world.range_brush import _crest_profile, _range_seed, _width_profile
from world.sculpt_preview import pending_digest


ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")


def _run(script: str):
    module = (ROOT / "web" / "sculpt-preview.js").as_posix()
    source = f"""
      const preview = require({json.dumps(module)});
      {script}
    """
    completed = subprocess.run(
        [NODE, "-e", source], capture_output=True, text=True, timeout=30)
    if completed.returncode:
        raise AssertionError(completed.stderr)
    return json.loads(completed.stdout)


pytestmark = pytest.mark.skipif(
    NODE is None, reason="node is required for sculpt browser geometry")


def test_tool_records_match_the_authoritative_brush_shapes():
    result = _run("""
      const tools = ['mountain','ridge','plateau','river','basin','land'];
      process.stdout.write(JSON.stringify(Object.fromEntries(tools.map(tool =>
        [tool, preview.operationForTool(tool, 250, 1800, 45)]))));
    """)
    assert result["ridge"]["aspect"] == 3.5
    assert result["ridge"]["bearing_deg"] == 45
    assert result["river"]["radius_km"] == 138
    assert result["river"]["aspect"] == 5
    assert result["basin"]["delta_m"] == -1800
    assert result["plateau"]["mode"] == "plateau"
    assert result["land"]["delta_m"] == 1800
    assert result["land"]["mode"] == "island"

    shaped = _run("""
      process.stdout.write(JSON.stringify(
        preview.operationForTool('land', 250, 1800, 75, 0.8, 2.75, 0.65)));
    """)
    assert shaped["aspect"] == 2.75
    assert shaped["bearing_deg"] == 75
    assert shaped["irregularity"] == 0.65


def test_brushes_paint_one_stroke_record_the_engine_validates():
    """A painted tool makes a stroke template, not a round brush; the rebuild
    accepts exactly what the browser writes."""
    from world.sculpt_stroke import validate_stroke

    result = _run("""
      const brush = {radiusKm: 180, intensityM: 650, strength: 0.7,
        hardness: 0.4, targetM: -300, stepM: 200, scaleKm: 320,
        affect: 'land', keepCoast: true, pressure: 'both'};
      const tools = ['raise','lower','smooth','flatten','mountains','roughen',
        'terrace','cliff','forest','clearing','paint-land','paint-sea','coast',
        'mountain','ridge'];
      const templates = Object.fromEntries(tools.map(tool =>
        [tool, preview.strokeTemplate(tool, brush)]));
      templates['cliff-flipped'] = preview.strokeTemplate('cliff', {...brush, cliffFlip: true});
      process.stdout.write(JSON.stringify(templates));
    """)
    assert result["mountain"] is None and result["ridge"] is None
    engine_tools = {"raise": "raise", "lower": "lower", "smooth": "smooth",
                    "flatten": "flatten", "mountains": "mountains",
                    "roughen": "noise", "terrace": "terrace", "cliff": "cliff",
                    "forest": "forest", "clearing": "clearing",
                    "paint-land": "land", "paint-sea": "sea", "coast": "coast"}
    for tool, stroke in engine_tools.items():
        template = result[tool]
        assert template["mode"] == "stroke" and template["tool"] == stroke
        assert template["radius_km"] == 180 and template["hardness"] == 0.4
        record = dict(template, path=[{"lat": 10, "lon": 20},
                                      {"lat": 12, "lon": 24, "p": 0.5}])
        params = validate_stroke(record)
        assert params["tool"] == stroke
    # The filters travel only on the relief brushes; land and sea cross the
    # coast by definition.
    assert result["raise"]["affect"] == "land"
    assert result["raise"]["keep_coast"] is True
    assert result["paint-land"].get("keep_coast") is None
    assert result["paint-sea"]["target_m"] == -300
    assert result["terrace"]["step_m"] == 200
    # A cliff rises on the left of the line unless the author flips it.
    assert result["cliff"]["side"] == "left" and result["cliff"]["delta_m"] == 650
    assert result["cliff-flipped"]["side"] == "right"
    assert "side" not in result["raise"]
    # Forest and clearing carry no height: nothing for the engine to move.
    for wood in ("forest", "clearing"):
        assert "delta_m" not in result[wood] and result[wood]["strength"] == 0.7
    assert result["roughen"]["scale_km"] == 320
    assert result["raise"]["delta_m"] == 650
    assert result["raise"]["pressure"] == "both"


def test_tool_profiles_explain_intent_and_only_show_relevant_controls():
    result = _run("""
      const tools = ['view','select','mountain','ridge','plateau','river',
        'basin','land','raise','lower','smooth','flatten','mountains',
        'roughen','terrace','cliff','forest','clearing','paint-land','paint-sea',
        'coast','pin','region'];
      process.stdout.write(JSON.stringify(Object.fromEntries(tools.map(tool =>
        [tool, {...preview.toolProfile(tool), kind: preview.toolKind(tool)}]))));
    """)
    assert result["view"]["controls"] == []
    assert result["select"]["controls"] == []
    assert "Click a marker" in result["select"]["instruction"]
    assert result["pin"]["controls"] == []
    assert result["mountain"]["controls"] == ["radius", "intensity"]
    # 5991d15ce: an island may Overwrite the ground it lands on.
    assert result["land"]["controls"] == [
        "island-shape", "radius", "intensity", "aspect", "bearing", "irregularity", "overwrite"]
    assert "bearing" in result["ridge"]["controls"]
    assert result["roughen"]["intensityLabel"] == "Relief"
    assert "recalculated after Apply" in result["river"]["description"]
    for brush in ("raise", "lower", "smooth", "flatten", "mountains",
                  "roughen", "terrace", "cliff", "forest", "clearing",
                  "paint-land", "paint-sea", "coast"):
        assert result[brush]["kind"] == "paint"
        assert "radius" in result[brush]["controls"]
        assert "hardness" in result[brush]["controls"]
        assert "pressure" in result[brush]["controls"]
    # The relief brushes can be told to leave one side of the coast alone.
    for relief in ("raise", "lower", "smooth", "flatten", "mountains", "roughen",
                   "terrace", "cliff", "coast"):
        assert "affect" in result[relief]["controls"]
    for crossing in ("paint-land", "paint-sea"):
        assert "affect" not in result[crossing]["controls"]
        assert "target" in result[crossing]["controls"]
    assert "target" in result["flatten"]["controls"]
    assert result["raise"]["invert"] == "lower"
    assert result["paint-land"]["invert"] == "paint-sea"
    assert result["forest"]["invert"] == "clearing"
    assert result["clearing"]["invert"] == "forest"
    for wood in ("forest", "clearing"):
        assert "intensity" not in result[wood]["controls"]
        assert "Quick look" in result[wood]["instruction"]
    assert result["region"]["kind"] == "region"
    assert "drag" in result["region"]["instruction"].lower()
    for shape in ("mountain", "plateau", "basin", "land"):
        assert result[shape]["kind"] == "shape"
    for trail in ("ridge", "river"):
        assert result[trail]["kind"] == "path"


def test_browser_prepares_durable_edit_identity_and_geometry():
    result = _run("""
      const operation = preview.prepareOperation('elevation_nudges',
        {lat:12.5,lon:-40.25,mode:'island',delta_m:1800});
      const pin = preview.prepareOperation('custom_pois',
        {lat:1,lon:2,name:'Gate'});
      process.stdout.write(JSON.stringify({operation,pin}));
    """)
    assert result["operation"]["id"].startswith("edit_")
    assert result["operation"]["schema_version"] == 2
    assert result["operation"]["enabled"] is True
    assert result["operation"]["domain"] == "terrain"
    assert result["operation"]["geometry"] == {
        "type": "Point", "coordinates": [-40.25, 12.5]}
    assert result["pin"]["domain"] == "story"
    assert result["pin"]["action"] == "add"


def test_exact_feature_modes_have_truthful_preview_kinds():
    result = _run("""
      const operations = {
        remove:{mode:'footprint_target',action:'remove'},
        raise:{mode:'footprint_delta',delta_m:500},
        lower:{mode:'footprint_delta',delta_m:-500},
        smooth:{mode:'footprint_smooth'}
      };
      process.stdout.write(JSON.stringify(Object.fromEntries(
        Object.entries(operations).map(([key, value]) =>
          [key, {kind:preview.operationKind(value),
                 glyph:preview.operationGlyph(value)}]))));
    """)
    assert result == {
        "remove": {"kind": "lower", "glyph": "−"},
        "raise": {"kind": "raise", "glyph": "+"},
        "lower": {"kind": "lower", "glyph": "−"},
        "smooth": {"kind": "smooth", "glyph": "S"},
    }


def test_irregular_outline_matches_engine_phases_and_varies_the_coast_radius():
    operation = {"lat": 13.25, "lon": -47.5, "radius_km": 300,
                 "aspect": 1, "bearing_deg": 0, "irregularity": 0.8}
    result = _run(f"""
      const operation = {json.dumps(operation)};
      const geometry = require('./web/map-geometry.js');
      const seed = preview.derivedDetailSeed(operation);
      const factors = [0,0.7,1.9,3.2,5.4].map(angle =>
        preview.irregularBoundaryFactor(angle, operation.irregularity, seed));
      const points = preview.ellipsePoints(operation, 6100, 1);
      const distance = point => geometry.greatCircleDistanceKm(
        {{lat:operation.lat,lon:operation.lon}}, point, 6100);
      process.stdout.write(JSON.stringify({{
        seed, factors,
        radii:points.map(distance)
      }}));
    """)
    seed = _brush_detail_seed(operation["lat"], operation["lon"])
    expected = _irregular_boundary_factor(
        np.asarray([0, 0.7, 1.9, 3.2, 5.4]), 0.8, seed)
    assert result["seed"] == seed
    np.testing.assert_allclose(result["factors"], expected, rtol=0, atol=1e-12)
    assert max(result["radii"]) - min(result["radii"]) > 70


def test_circle_and_ellipse_use_kilometres_aspect_and_bearing():
    result = _run("""
      const geometry = require('./web/map-geometry.js');
      const radius = 6100;
      const circle = preview.ellipsePoints(
        {lat:0,lon:0,radius_km:300,aspect:1,bearing_deg:0}, radius, 1);
      const north = preview.ellipsePoints(
        {lat:0,lon:0,radius_km:300,aspect:3,bearing_deg:0}, radius, 1);
      const east = preview.ellipsePoints(
        {lat:0,lon:0,radius_km:300,aspect:3,bearing_deg:90}, radius, 1);
      const distance = point => geometry.greatCircleDistanceKm(
        {lat:0,lon:0}, point, radius);
      process.stdout.write(JSON.stringify({
        circle:[Math.min(...circle.map(distance)),Math.max(...circle.map(distance))],
        north0:north[0], east0:east[0],
        northDistance:distance(north[0]), eastDistance:distance(east[0])
      }));
    """)
    assert result["circle"][0] == pytest.approx(300, abs=1e-6)
    assert result["circle"][1] == pytest.approx(300, abs=1e-6)
    assert result["northDistance"] == pytest.approx(900, abs=1e-6)
    assert result["eastDistance"] == pytest.approx(900, abs=1e-6)
    assert result["north0"]["lat"] > 0
    assert abs(result["east0"]["lon"]) > abs(result["east0"]["lat"])


def test_high_latitude_and_antimeridian_footprints_split_cleanly():
    result = _run("""
      const geometry = require('./web/map-geometry.js');
      const op = {lat:72,lon:179,radius_km:500,aspect:2.4,bearing_deg:85};
      const points = preview.ellipsePoints(op, 6100, 1);
      const segments = preview.footprintSegments(op, 6100, 1);
      const jumps = segments.flatMap(segment => segment.slice(1).map((point,i) =>
        Math.abs(point.lon-segment[i].lon)));
      process.stdout.write(JSON.stringify({
        segments:segments.length, maxJump:Math.max(...jumps),
        latSpan:Math.max(...points.map(p=>p.lat))-Math.min(...points.map(p=>p.lat)),
        lonSpan:Math.max(...points.map(p=>p.lon))-Math.min(...points.map(p=>p.lon))
      }));
    """)
    assert result["segments"] >= 2
    assert result["maxJump"] <= 180
    assert result["latSpan"] > 0
    assert result["lonSpan"] > 300


def test_the_pointer_grammar_matches_what_each_tool_can_be_told():
    result = _run("""
      const tools = ['view','select','mountain','ridge','river','plateau',
        'coast','protect','pin','settlement'];
      process.stdout.write(JSON.stringify(Object.fromEntries(tools.map(tool =>
        [tool, {gesture: preview.toolGesture(tool),
                hint: preview.gestureHint(tool)}]))));
    """)
    # Nothing to place means nothing to drag.
    for quiet in ("view", "select", "pin", "settlement"):
        assert result[quiet]["gesture"] == {
            "size": False, "height": False, "direction": False, "path": False}
        assert result[quiet]["hint"] == ""
    assert result["mountain"]["gesture"] == {
        "size": True, "height": True, "direction": False, "path": False}
    assert "hold and drag for size" in result["mountain"]["hint"]
    assert "then move for height" in result["mountain"]["hint"]
    assert result["plateau"]["gesture"]["direction"] is True
    assert "size and direction" in result["plateau"]["hint"]
    # A protected boundary has a size and no height, so the drag ends it.
    assert result["protect"]["gesture"]["height"] is False
    assert "then move for height" not in result["protect"]["hint"]
    for trail in ("ridge", "river"):
        assert result[trail]["gesture"]["path"] is True
        # A trail states its own direction; a bearing slider cannot add one.
        assert result[trail]["gesture"]["direction"] is False
        assert "Click each point" in result[trail]["hint"]
        assert "Enter finishes" in result[trail]["hint"]


def test_a_dragged_footprint_sets_the_slider_that_produces_it():
    result = _run("""
      const river = preview.operationForTool('river', 400, 2000, 45);
      const narrower = preview.brushRadiusForFootprint('river', 220);
      const deeper = preview.brushIntensityForChange('river', 900);
      process.stdout.write(JSON.stringify({
        river, narrower, deeper,
        plain: preview.brushRadiusForFootprint('mountain', 220),
        rebuilt: preview.operationForTool('river', narrower, deeper, 45),
      }));
    """)
    # Dragging 220 km on a tool that derives a narrower record has to set the
    # brush to whatever produces a 220 km corridor, not to 220 itself.
    assert result["river"]["radius_km"] == 220
    assert result["plain"] == 220
    assert result["rebuilt"]["radius_km"] == pytest.approx(220, abs=1)
    assert result["rebuilt"]["delta_m"] == pytest.approx(-900, abs=1)


def test_a_drawn_range_record_carries_the_whole_crest():
    result = _run("""
      const template = preview.operationForTool('ridge', 250, 1800, 45);
      const nodes = [{lat:10,lon:-20},{lat:18,lon:-8},
                     {lat:26,lon:2,height_m:3600}];
      const range = preview.rangeOperationFromPath(template, nodes,
        {roughness: 0.45});
      process.stdout.write(JSON.stringify({
        range,
        solo: preview.rangeOperationFromPath(template, nodes.slice(0, 1)),
        kind: preview.operationKind(range),
        glyph: preview.operationGlyph(range),
        isRange: preview.isRange(range),
        notRange: preview.isRange(template),
        valley: preview.rangeOperationFromPath(
          preview.operationForTool('river', 250, 1800, 45), nodes).label,
        // The editor carries an unset height as null, and Number(null) is 0:
        // a peak that followed the range would have become a sea-level one.
        unset: preview.rangeOperationFromPath(template, [
          {lat:1,lon:2,height_m:null},{lat:3,lon:4,height_m:undefined},
          {lat:5,lon:6,height_m:0}]).path,
        heights: [null, undefined, '', 0, 2100, 'x'].map(preview.nodeHeight),
      }));
    """)
    range_record = result["range"]
    assert range_record["mode"] == "range"
    assert range_record["radius_km"] == 250
    assert range_record["delta_m"] == 1800
    assert range_record["label"] == "mountain range"
    assert result["valley"] == "valley course"
    # The record keeps a point so every consumer that reads one still works.
    assert (range_record["lat"], range_record["lon"]) == (10, -20)
    assert [node.get("height_m") for node in range_record["path"]] == [
        None, None, 3600]
    assert result["kind"] == "raise" and result["glyph"] == "+"
    assert result["isRange"] is True and result["notRange"] is False
    assert result["solo"] is None, "one peak is not a range"
    assert [node.get("height_m") for node in result["unset"]] == [None, None, 0]
    assert result["heights"] == [None, None, None, 0, 2100, None]


def test_the_drawn_belt_matches_the_engine_that_raises_it():
    nodes = [{"lat": 10.0, "lon": -20.0}, {"lat": 18.0, "lon": -8.0},
             {"lat": 26.0, "lon": 2.0}]
    operation = {"mode": "range", "radius_km": 180, "delta_m": 2400,
                 "roughness": 0.45, "lat": 10.0, "lon": -20.0, "path": nodes}
    result = _run(f"""
      const geometry = require('./web/map-geometry.js');
      const operation = {json.dumps(operation)};
      const seed = preview.rangeSeed(preview.rangeNodes(operation));
      const belt = preview.rangeSegments(operation, 6371, 1);
      const crest = preview.crestSegments(operation);
      const along = preview.crestSamples(operation, 6371).map(s => s.point);
      const distance = point => Math.min(...along.map(sample =>
        geometry.greatCircleDistanceKm(sample, point, 6371)));
      process.stdout.write(JSON.stringify({{
        seed,
        widths: [0, 400, 1200].map(km =>
          preview.crestWidthFactor(km, 180, 0.45, seed)),
        heights: [0, 400, 1200].map(km =>
          preview.crestHeightFactor(km, 180, 0.45, seed)),
        lengthKm: preview.rangeLengthKm(operation, 6371),
        beltSegments: belt.length,
        crestSegments: crest.length,
        beltReach: Math.max(...belt.flat().map(distance)),
      }}));
    """)
    nodes_for_seed = [(10.0, -20.0, None), (18.0, -8.0, None), (26.0, 2.0, None)]
    seed = _range_seed(nodes_for_seed)
    assert result["seed"] == seed
    np.testing.assert_allclose(
        result["widths"],
        _width_profile(np.asarray([0.0, 400.0, 1200.0]), 180, 0.45, seed),
        rtol=0, atol=1e-12)
    np.testing.assert_allclose(
        result["heights"],
        _crest_profile(np.asarray([0.0, 400.0, 1200.0]), 180, 0.45, seed),
        rtol=0, atol=1e-12)
    assert result["lengthKm"] == pytest.approx(2930, abs=40)
    assert result["crestSegments"] >= 1
    # The outline is a belt around the crest, not a circle around one point.
    assert result["beltSegments"] >= 1
    assert 150 < result["beltReach"] < 260


def test_a_drawn_belt_across_the_seam_splits_into_drawable_segments():
    operation = {"mode": "range", "radius_km": 300, "delta_m": 2000,
                 "roughness": 0.4, "lat": -5.0, "lon": 172.0,
                 "path": [{"lat": -5.0, "lon": 172.0},
                          {"lat": 4.0, "lon": -178.0},
                          {"lat": 12.0, "lon": -170.0}]}
    result = _run(f"""
      const operation = {json.dumps(operation)};
      const belt = preview.rangeSegments(operation, 6371, 2);
      const crest = preview.crestSegments(operation);
      const jumps = [...belt, ...crest].flatMap(segment =>
        segment.slice(1).map((point, index) =>
          Math.abs(point.lon - segment[index].lon)));
      process.stdout.write(JSON.stringify({{
        belt: belt.length, crest: crest.length, maxJump: Math.max(...jumps),
      }}));
    """)
    assert result["belt"] >= 2 and result["crest"] >= 2
    assert result["maxJump"] <= 180, "no segment may draw straight across the sheet"


def test_request_identity_rejects_stale_world_revision_and_edit_stack():
    operations = [{"lat": 1, "lon": 2, "radius_km": 300,
                   "mode": "delta", "delta_m": 800}]
    result = _run(f"""
      const operations = {json.dumps(operations)};
      const response = {{world_id:'w1',active_revision:'r2',
        pending_digest:preview.pendingDigest(operations)}};
      process.stdout.write(JSON.stringify({{
        digest:preview.pendingDigest(operations),
        current:preview.responseMatches(response,'w1','r2',operations),
        world:preview.responseMatches(response,'w2','r2',operations),
        revision:preview.responseMatches(response,'w1','r3',operations),
        edits:preview.responseMatches(response,'w1','r2',[...operations,{{lat:0}}]),
        projection:preview.responseMatches(response,'w1','r2',operations,'gott'),
        distinctKey:preview.previewKey('w1','r2',operations,'gott') !==
          preview.previewKey('w1','r2',operations)
      }}));
    """)
    assert result["digest"] == pending_digest(operations)
    assert result["current"] is True
    assert result["world"] is False
    assert result["revision"] is False
    assert result["edits"] is False
    assert result["projection"] is False
    assert result["distinctKey"] is True


def test_replacement_payload_preserves_unknown_keys_and_operation_state():
    result = _run("""
      const baseline = [
        {bucket:'elevation_nudges',id:'edit_peak_1234',lat:1,lon:2,
         radius_km:100,mode:'delta',delta_m:500,enabled:false},
        {bucket:'feature_removals',id:'edit_river_123456',lat:2,lon:3,
         domain:'hydrology',feature_type:'river'},
        {bucket:'custom_pois',id:'edit_pin_123456',lat:3,lon:4,name:'Gate'},
        {bucket:'region_briefs',id:'edit_region_123456',lat:4,lon:5,
         shape:'circle',radius_km:80,text:'cave system'}
      ];
      const draft = [baseline[0], baseline[1], baseline[3]];
      const payload = preview.replacementOverrides(
        {future_key:{preserved:true},schema_version:2}, draft,
        {elevation_nudges:[{id:'edit_new_12345678',lat:5,lon:6}],
         feature_removals:[],custom_pois:[],region_briefs:[]});
      process.stdout.write(JSON.stringify({
        unchanged:preview.appliedEditsChanged(baseline, baseline),
        changed:preview.appliedEditsChanged(baseline, draft),
        payload
      }));
    """)
    assert result["unchanged"] is False
    assert result["changed"] is True
    assert result["payload"]["future_key"] == {"preserved": True}
    assert result["payload"]["elevation_nudges"][0]["enabled"] is False
    assert "bucket" not in result["payload"]["elevation_nudges"][0]
    assert len(result["payload"]["elevation_nudges"]) == 2
    assert result["payload"]["feature_removals"][0]["feature_type"] == "river"
    assert result["payload"]["custom_pois"] == []
    assert result["payload"]["region_briefs"][0]["text"] == "cave system"


def test_sheet_cursor_bounds_and_paths_use_chart_km_and_split_only_at_real_joins():
    rows = _run("""
      const geometry = globalThis.AtlasMapGeometry || require('./web/map-geometry.js');
      const sheet = globalThis.AtlasFlatSheet = {width_km:12000, height_km:2000, wraps:true, wraps_y:false, edge:'ring'};
      const boxes = [0, 63].map(lat => {
        const paths = preview.footprintSegments({lat, lon:0, radius_km:150}, 6100, 1);
        const points = paths.flat().map(p=>geometry.sheetPointKm(p));
        return ['x','y'].map(key=>Math.max(...points.map(p=>p[key])) - Math.min(...points.map(p=>p[key])));
      });
      const across = [{lat:65,lon:175}, {lat:65,lon:-175}];
      const north = [{lat:84,lon:15}, {lat:-84,lon:15}];
      const belt = geometry.greatCircleSegments(across,1);
      const wall = geometry.greatCircleSegments(north,1);
      sheet.edge='torus'; sheet.wraps_y=true;
      const tube = geometry.greatCircleSegments(north,1);
      sheet.edge='sea'; sheet.wraps=sheet.wraps_y=false;
      const open = geometry.greatCircleSegments(across,1);
      console.log(JSON.stringify({boxes,belt,wall,tube,open}));
    """)
    for width, height in rows['boxes']:
        assert width == pytest.approx(300)
        assert height == pytest.approx(300)
    assert len(rows['belt']) == len(rows['tube']) == 2
    assert len(rows['wall']) == len(rows['open']) == 1
    assert all(p['lat'] == 65 for segment in rows['belt'] for p in segment)
    assert all(p['lon'] == 15 for segment in rows['tube'] for p in segment)

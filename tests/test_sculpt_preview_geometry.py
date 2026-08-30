"""Pure browser geometry for live and placed sculpt footprints."""

from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess

import numpy as np
import pytest

from world.override import _brush_detail_seed, _irregular_boundary_factor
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
      const tools = ['mountain','ridge','plateau','valley','river','basin',
        'land','ocean','coast','flatten','smooth','roughen'];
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
    assert result["ocean"]["delta_m"] == -1800

    shaped = _run("""
      process.stdout.write(JSON.stringify(
        preview.operationForTool('land', 250, 1800, 75, 0.8, 2.75, 0.65)));
    """)
    assert shaped["aspect"] == 2.75
    assert shaped["bearing_deg"] == 75
    assert shaped["irregularity"] == 0.65


def test_tool_profiles_explain_intent_and_only_show_relevant_controls():
    result = _run("""
      const tools = ['view','select','mountain','ridge','plateau','valley','river',
        'basin','land','ocean','coast','flatten','smooth','roughen','pin'];
      process.stdout.write(JSON.stringify(Object.fromEntries(tools.map(tool =>
        [tool, preview.toolProfile(tool)]))));
    """)
    assert result["view"]["controls"] == []
    assert result["select"]["controls"] == []
    assert "exact feature" in result["select"]["instruction"]
    assert result["pin"]["controls"] == []
    assert result["mountain"]["controls"] == ["radius", "intensity"]
    assert result["land"]["controls"] == [
        "radius", "intensity", "aspect", "bearing", "irregularity"]
    assert "bearing" in result["ridge"]["controls"]
    assert result["valley"]["intensityLabel"] == "Depth"
    assert result["roughen"]["intensityLabel"] == "Detail"
    assert "recalculated after Apply" in result["river"]["description"]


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
        edits:preview.responseMatches(response,'w1','r2',[...operations,{{lat:0}}])
      }}));
    """)
    assert result["digest"] == pending_digest(operations)
    assert result["current"] is True
    assert result["world"] is False
    assert result["revision"] is False
    assert result["edits"] is False


def test_replacement_payload_preserves_unknown_keys_and_operation_state():
    result = _run("""
      const baseline = [
        {bucket:'elevation_nudges',id:'edit_peak_1234',lat:1,lon:2,
         radius_km:100,mode:'delta',delta_m:500,enabled:false},
        {bucket:'feature_removals',id:'edit_river_123456',lat:2,lon:3,
         domain:'hydrology',feature_type:'river'},
        {bucket:'custom_pois',id:'edit_pin_123456',lat:3,lon:4,name:'Gate'}
      ];
      const draft = [baseline[0], baseline[1]];
      const payload = preview.replacementOverrides(
        {future_key:{preserved:true},schema_version:2}, draft,
        {elevation_nudges:[{id:'edit_new_12345678',lat:5,lon:6}],
         feature_removals:[],custom_pois:[]});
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

"""The editor's Mountain guide tool (web/sculpt-mountain-guide.js), run under
node: one record holds the whole layer, and what it writes is a record the
rebuild accepts (world/mountain_guide.py ``validate``)."""

from functools import partial
from pathlib import Path

from node_helpers import run_commonjs
from world import mountain_guide as mg

ROOT = Path(__file__).resolve().parents[1]
guide = partial(run_commonjs, (ROOT / "web" / "sculpt-mountain-guide.js").as_posix())


def test_strokes_join_one_record_the_rebuild_accepts():
    first, second, only_on = guide("""
      const one = api.withStroke(null, {points: [{lat: 10.12345, lon: 20}, {lat: 12, lon: 26}],
        width_km: 5000, strength: 'volcano'}, false);
      const two = api.withStroke(one, {points: [{lat: 0, lon: 0}], width_km: 90, strength: 'high'}, true);
      const strokes = api.strokesOf([two, {...one, enabled: false}, {mode: 'raise'}]);
      return [one, two, strokes.length];""")
    assert first["mode"] == mg.MODE and len(first["strokes"]) == 1
    assert first["strokes"][0]["width_km"] == mg.WIDTH_KM[1]
    assert first["strokes"][0]["strength"] == "mountains"
    assert first["strokes"][0]["points"][0] == {"lat": 10.123, "lon": 20}
    assert second["own_ranges"] is True and second["feature_action_label"] == "Mountain guide · 2 strokes"
    assert only_on == 2
    assert [row["strength"] for row in mg.validate(second)] == ["mountains", "high"]


def test_the_limits_match_the_rebuilds():
    limits = guide("return [api.STRENGTHS, api.WIDTH_KM, api.MAX_STROKES, api.MAX_POINTS];")
    assert tuple(limits[0]) == mg.STRENGTHS
    assert (limits[1]["min"], limits[1]["max"], limits[1]["default"]) == (
        mg.WIDTH_KM[0], mg.WIDTH_KM[1], mg.DEFAULT_WIDTH_KM)
    assert (limits[2], limits[3]) == (mg.MAX_STROKES, mg.MAX_POINTS)


def test_strokes_are_drawn_at_their_width_and_break_at_the_seam():
    paths = guide("""
      const project = point => ({x: (Number(point.lon) + 180) * 2, y: (90 - Number(point.lat)) * 2});
      project.width = 720;
      return api.markup([{points: [{lat: 0, lon: 170}, {lat: 0, lon: -170}], width_km: 220,
        strength: 'hills'}], project, 55);""")
    assert paths.count("<path") == 2
    assert 'stroke-width="4.0"' in paths and 'data-mountain-guide-strength="hills"' in paths

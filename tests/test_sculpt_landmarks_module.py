"""The Sculptor's landmark targets (web/sculpt-landmarks.js), run under node.

What a drawn marker stands for, how a pointer reaches it at any zoom and
across a turned sheet's seam, which staged edits it shows and where, and what
the fit picture says under a dragged town.
"""

from functools import partial
from node_helpers import run_commonjs
import json
import shutil
from pathlib import Path

import pytest

from world.lore_map import build_lore_overlay


ROOT = Path(__file__).resolve().parents[1]
MODULE = (ROOT / "web" / "sculpt-landmarks.js").as_posix()
NODE = shutil.which("node")

pytestmark = pytest.mark.skipif(
    not NODE, reason="node is required to exercise browser modules")


run = partial(run_commonjs, MODULE, binding='api')


LORE = {
    "features": [
        {"id": "C1", "name": "Westhaven", "category": "capitals", "lat": -3.75, "lon": -116.25},
        {"id": "s1", "name": "Eastmere", "category": "ports", "lat": -3.75, "lon": 33.75},
        {"id": "t4", "name": "Ashford", "category": "settlements", "lat": 10, "lon": 5},
        {"id": "P1", "name": "Parthelas' Chase", "category": "wonders", "lat": 20, "lon": 40},
        {"id": "edit_9", "name": "The Citadel", "category": "story_pins", "lat": 1, "lon": 2},
        {"id": "drawn_city_1", "name": "Home", "category": "drawn_cities", "lat": 3, "lon": 4},
        {"id": "province_1", "name": "Old March", "category": "provinces", "lat": 5, "lon": 6},
        {"id": "bad", "name": "Nowhere", "category": "capitals", "lat": None, "lon": 6},
    ],
}


def test_only_markers_that_stand_for_an_editable_place_are_targets():
    result = run(f"""
      const all = api.targets({json.dumps(LORE)},
        new Set(['capitals', 'ports', 'wonders', 'story_pins', 'drawn_cities', 'provinces']));
      return all.map(t => [t.id, t.featureId, t.draggable, t.radius]);
    """)
    # Towns are not ticked, a province's name is not a place to edit, and a
    # marker with no position is not a target at all.
    assert result == [
        ["C1", "civilization:settlement:C1", True, 6.2],
        ["s1", "civilization:settlement:s1", True, 4.6],
        ["P1", None, False, 6.2],
        ["edit_9", None, False, 4.6],
        ["drawn_city_1", None, False, 4.6],
    ]


def test_a_marker_chooses_the_feature_it_names_among_the_candidates():
    result = run("""
      const town = {id: 's1', name: 'Eastmere', category: 'ports',
        featureId: 'civilization:settlement:s1'};
      const power = {id: 'P1', name: "Parthelas' Chase", category: 'wonders', featureId: null};
      const pin = {id: 'edit_9', name: 'The Citadel', category: 'story_pins', featureId: null};
      const drawn = {id: 'drawn_city_1', name: 'Home', category: 'drawn_cities', featureId: null};
      const cell = [
        {id: 'civilization:settlement:t2', domain: 'civilization', type: 'settlement', name: 'Nearer'},
        {id: 'civilization:settlement:s1', domain: 'civilization', type: 'settlement', name: 'Eastmere'},
        {id: 'fantasy:magical_region:3', domain: 'fantasy', type: 'magical_region', name: "Parthelas' Chase"},
        {id: 'story:story_pin:edit_9', domain: 'story', type: 'story_pin', name: 'Citadel (renamed)'},
        {id: 'ecology:biome:4', domain: 'ecology', type: 'biome', name: 'Steppe'},
      ];
      return [
        api.matchCandidate(town, cell).id,
        api.matchCandidate(power, cell).id,
        api.matchCandidate(pin, cell).id,
        // A placed city is the author's ask; the town seated there is meant.
        api.matchCandidate(drawn, cell).id,
        api.matchCandidate(town, [cell[4]]).id,
        api.matchCandidate(town, []),
      ];
    """)
    assert result == [
        "civilization:settlement:s1", "fantasy:magical_region:3",
        "story:story_pin:edit_9", "civilization:settlement:t2",
        "ecology:biome:4", None,
    ]


def test_reach_keeps_its_size_on_screen_and_crosses_the_seam_of_a_turned_sheet():
    """The marker keeps its size on screen at any zoom (a .plate-mark), so
    the reach does too: once it grew with the zoom, and deep in a click
    meant for the ground beside a town picked the town."""
    result = run("""
      const town = {radius: 4.6};
      const capital = {radius: 6.2};
      const points = [
        {x: 100, y: 100, reach: api.reachPx(town), target: 'a'},
        {x: 112, y: 100, reach: api.reachPx(town), target: 'b'},
        {x: 998, y: 300, reach: api.reachPx(town), target: 'edge'},
      ];
      return {
        reach: [api.reachPx(town), api.reachPx(capital), api.reachPx({radius: 9})],
        nearest: api.hitTest(points, {x: 108, y: 101}, 1000)?.target,
        miss: api.hitTest(points, {x: 140, y: 140}, 1000),
        seam: api.hitTest(points, {x: 3, y: 301}, 1000)?.target,
        // Off a plain sheet the far edge is somewhere else entirely.
        noSeam: api.hitTest(points, {x: 3, y: 301}, 0),
        aside: api.hitTest([{x: 0, y: 0, reach: api.reachPx(town)}], {x: 20, y: 0}),
      };
    """)
    assert result["reach"] == [12, 12, 14]
    assert result["nearest"] == "b"
    assert result["miss"] is None
    assert result["seam"] == "edge"
    assert result["noSeam"] is None
    assert result["aside"] is None


def test_staged_edits_become_places_on_the_overlay():
    edits = {
        "feature_removals": [
            {"id": "m", "domain": "civilization", "action": "move", "feature_name": "Eastmere",
             "feature_id": "civilization:settlement:s1", "lat": -3.75, "lon": 33.75,
             "target_lat": 3.75, "target_lon": 18.75},
            {"id": "a", "domain": "civilization", "action": "add", "feature_name": "New town",
             "feature_id": "civilization:settlement:author", "lat": 1, "lon": 1,
             "target_lat": 1, "target_lon": 1},
            {"id": "r", "domain": "civilization", "action": "remove", "feature_name": "Westhaven",
             "feature_id": "civilization:settlement:C1", "lat": -3.75, "lon": -116.25},
            {"id": "k", "domain": "civilization", "action": "keep", "feature_name": "Ashford",
             "lat": 10, "lon": 5},
            # Roads and realms are drawn by their own previews, not as places.
            {"id": "road", "domain": "settlement", "action": "remove", "feature_type": "road",
             "feature_name": "A road", "lat": 0, "lon": 0},
            {"id": "off", "domain": "civilization", "action": "remove", "enabled": False,
             "feature_name": "Hidden", "lat": 0, "lon": 0},
        ],
        "custom_pois": [{"id": "p", "name": "The Citadel", "lat": 2, "lon": 3}],
        "elevation_nudges": [{"lat": 0, "lon": 0}],
    }
    result = run(f"""
      const marks = api.pendingMarks({json.dumps(edits)});
      const targets = api.targets({json.dumps(LORE)}, ['capitals', 'ports', 'settlements']);
      return {{
        marks: marks.map(m => [m.kind, m.name, m.from, m.to, m.index]),
        away: [...api.ghostedTargets(marks, targets)].sort(),
      }};
    """)
    assert result["marks"] == [
        ["move", "Eastmere", {"lat": -3.75, "lon": 33.75}, {"lat": 3.75, "lon": 18.75}, 0],
        ["add", "New town", None, {"lat": 1, "lon": 1}, 1],
        ["remove", "Westhaven", {"lat": -3.75, "lon": -116.25}, None, 2],
        ["keep", "Ashford", {"lat": 10, "lon": 5}, None, 3],
        ["pin", "The Citadel", None, {"lat": 2, "lon": 3}, 0],
    ]
    # The moved and the removed town fade where they stand; the kept one
    # does not.
    assert result["away"] == ["C1", "s1"]


def test_the_fit_picture_answers_under_a_dragged_town():
    # A 4 x 2 picture: green passes, dark fails, clear is sea.
    result = run("""
      const px = (r, g, b, a) => [r, g, b, a];
      const data = Uint8ClampedArray.from([
        ...px(102, 214, 142, 110), ...px(24, 18, 16, 120), ...px(0, 0, 0, 0), ...px(102, 214, 142, 110),
        ...px(0, 0, 0, 0), ...px(0, 0, 0, 0), ...px(0, 0, 0, 0), ...px(24, 18, 16, 120),
      ]);
      const pixels = {data, width: 4, height: 2};
      return [
        api.fitAt(pixels, 45, -135), api.fitAt(pixels, 45, -45), api.fitAt(pixels, 45, 45),
        api.fitAt(pixels, 45, 225 - 360), api.fitAt(pixels, -45, 135),
        api.fitAt(pixels, 44, -130, {lat: 50, lon: -170}),
        api.fitAt(null, 0, 0),
      ];
    """)
    assert result == ["fits", "poor", "none", "fits", "poor", "here", None]


def test_the_editing_layer_escapes_names_and_keeps_its_rings_screen_sized():
    """Rings and names are point marks drawn round their place in screen
    pixels (.plate-mark), the same size at any zoom without a redraw."""
    result = run("""
      const project = (lat, lon) => ({x: lon + 180, y: 90 - lat});
      const zoomedOut = api.markup({project, width: 360,
        hover: {name: '<b>Eastmere</b>', lat: 0, lon: 0, radius: 4.6, draggable: true,
          hint: 'drag to move'}});
      const small = api.markup({project, width: 360,
        hover: {name: 'Eastmere', lat: 0, lon: 0, radius: 1}});
      const removed = api.markup({project, width: 360, marks: [
        {kind: 'remove', name: 'Ashford', from: {lat: 10, lon: 5}}]});
      const drag = api.markup({project, width: 360,
        hover: {name: 'Eastmere', lat: 0, lon: 0},
        drag: {name: 'Eastmere', from: {lat: 0, lon: 0}, to: {lat: 5, lon: 5}, fit: 'poor'}});
      return {zoomedOut, small, removed, drag};
    """)
    assert "&lt;b&gt;Eastmere&lt;/b&gt; · drag to move" in result["zoomedOut"]
    assert "<b>" not in result["zoomedOut"]
    assert 'is-draggable' in result["zoomedOut"]
    assert 'r="9.100"' in result["zoomedOut"]
    # Drawn round its place, which the overlay's translation carries.
    assert '<g transform="translate(180.00 90.00)"><g class="plate-mark"><circle class="sculpt-landmark-halo"' \
        in result["zoomedOut"]
    assert 'x="9" y="-9" style="font-size:11px"' in result["zoomedOut"]
    # A small marker's halo is its own size and a margin, in screen pixels.
    assert 'r="5.500"' in result["small"]
    # A removed place's cross is drawn round it in screen pixels too.
    assert '<g transform="translate(185.00 80.00)"><g class="plate-mark"><path class="sculpt-landmark-cross" ' \
        'd="M-7 -7L7 7M7 -7L-7 7">' in result["removed"]
    # A drag replaces the hover and says why a place will be refused.
    assert "sculpt-landmark-hover" not in result["drag"]
    assert "Move Eastmere · too poor to settle" in result["drag"]
    assert "is-unfit" in result["drag"]


def test_the_landmarks_number_towns_as_the_sculptor_does(tmp_path):
    """A town is t<n> by its place in the summary, the numbering the names
    and the Sculptor's feature ids use, even when the overlay's suitability
    limit reorders the towns it keeps."""
    summary = {
        "cradles": [{"row": 1, "col": 1, "lat": 10, "lon": 10, "kind": "capital"}],
        "towns": [
            {"row": 2, "col": 2, "lat": 20, "lon": 20, "suitability": 0.3},
            {"row": 3, "col": 3, "lat": 30, "lon": 30, "suitability": 0.9},
        ],
        "names": {"cities": {"C1": "Crown", "t1": "Lowfield", "t2": "Highcliff"}},
    }
    (tmp_path / "world_summary.json").write_text(json.dumps(summary), encoding="utf-8")
    overlay = build_lore_overlay(str(tmp_path))
    towns = {row["id"]: (row["name"], row["lat"]) for row in overlay["features"]
             if row["category"] == "settlements"}
    assert towns == {"t1": ("Lowfield", 20.0), "t2": ("Highcliff", 30.0)}

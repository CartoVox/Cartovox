"""Create's Mark your mountains: the brief's guide record, the cards that
honour it, and the world it becomes (world/mountain_guide.py, "Marked in
Create"; web/create-mountain-sketch.js).

The marks are one brief field. Every card's plates build them and the
search ranks a card lower for each share of them its land leaves at sea;
the build installs them as the Sculptor's own guide record and holds the
frame they were drawn in. A brief that marks nothing is the brief it always
was: same inputs hash, same world name, same cards.
"""
from functools import partial
from pathlib import Path

import numpy as np
import pytest

from node_helpers import run_commonjs
from world import mountain_guide as mg
from world.brief import normalize_brief, read_brief

ROOT = Path(__file__).resolve().parents[1]
sketch = partial(run_commonjs, (ROOT / "web" / "create-mountain-sketch.js").as_posix())

BELT = {"strokes": [{"points": [{"lat": 20, "lon": -20}, {"lat": 30, "lon": 20}],
                     "width_km": 400, "strength": "mountains"}]}


# ---------------------------------------------------------------------------
# The brief record
# ---------------------------------------------------------------------------

def test_the_brief_holds_one_guide_record_or_none():
    brief = normalize_brief({"mountain_guide": BELT})
    guide = brief["mountain_guide"]
    assert guide == {"strokes": [{"points": [{"lat": 20.0, "lon": -20.0}, {"lat": 30.0, "lon": 20.0}],
                                  "width_km": 400.0, "strength": "mountains"}],
                     "own_ranges": False}
    # Read again it is itself, and the rebuild accepts it.
    assert normalize_brief(brief)["mountain_guide"] == guide
    assert len(mg.validate(guide)) == 1
    assert normalize_brief({"mountain_guide": {**BELT, "own_ranges": True}})["mountain_guide"]["own_ranges"]
    for empty in (None, {}, {"strokes": []}, {"own_ranges": True}):
        assert normalize_brief({"mountain_guide": empty})["mountain_guide"] == {}
    assert normalize_brief({})["mountain_guide"] == {}


def test_marks_no_build_could_replay_are_refused_with_a_note():
    for bad in ("hills", {"strokes": [{"points": []}]},
                {"strokes": [{"points": [{"lat": 99, "lon": 0}]}]},
                {"strokes": [{"points": [{"lat": 0, "lon": 0}], "strength": "volcano"}]}):
        brief, notes = read_brief({"mountain_guide": bad})
        assert brief["mountain_guide"] == {}
        assert [note["field"] for note in notes] == ["mountain_guide"]


def test_nothing_marked_names_the_inputs_and_the_world_as_before():
    from world.config import PlanetConfig
    from world.creation_names import recipe_key
    from world.generation_inputs import inputs_hash
    plain = normalize_brief({})
    without = {key: value for key, value in plain.items() if key != "mountain_guide"}
    assert inputs_hash({"brief": plain}) == inputs_hash({"brief": without})
    assert inputs_hash({"brief": {**plain, "mountain_guide": BELT}}) != inputs_hash({"brief": plain})
    cfg = PlanetConfig()
    assert recipe_key(cfg, brief=plain) == recipe_key(cfg, brief=without)
    marked = normalize_brief({"mountain_guide": BELT})
    assert recipe_key(cfg, brief=marked) != recipe_key(cfg, brief=plain)


# ---------------------------------------------------------------------------
# The cards
# ---------------------------------------------------------------------------

def test_a_card_builds_the_marks_holds_its_frame_and_measures_its_cover():
    from world.preview import generate_preview, structure_for_config
    from world.presets import get_preset_config
    import dataclasses
    guide = normalize_brief({"mountain_guide": BELT})["mountain_guide"]
    plain = generate_preview(4242, width=120, height=60, include_image=False)
    again = generate_preview(4242, width=120, height=60, include_image=False, mountain_guide={})
    assert "mountain_guide" not in plain
    assert plain["metrics"] == again["metrics"] and plain["stats"] == again["stats"]
    card = generate_preview(4242, width=120, height=60, include_image=False, mountain_guide=guide)
    cover = card["mountain_guide"]
    assert 0.0 <= cover["land_share"] <= 1.0 and cover["marked_km2"] > 0
    assert cover["land_km2"] == pytest.approx(cover["land_share"] * cover["marked_km2"], rel=0.01)
    # The plates raised them: the card's marked land stands far higher than
    # the same land without the guide.
    cfg = dataclasses.replace(get_preset_config("balanced"), seed=4242, width=120, height=60)
    grid, tec, elev, land = structure_for_config(cfg, 4242, mountain_guide=guide)
    assert tec.seam_shift_cells == 0
    _grid, _tec, plain_elev, plain_land = structure_for_config(
        cfg, 4242, hold_frame=True)
    level = tec.mountain_guide_level
    both = (level > 0) & land & plain_land
    assert both.any()
    assert float(np.median(elev[both])) > float(np.median(plain_elev[both])) + 500.0


def test_described_mountains_hold_a_cards_frame_too():
    region = {"id": "edit_create_range_one", "shape": "rect", "name": "Range",
              "text": "a range of mountains", "lat": 10, "lon": 0,
              "lat_span_deg": 6, "lon_span_deg": 24}
    assert mg.holds_frame(None, [region])
    assert not mg.holds_frame(None, [{**region, "text": "a quiet forest"}])
    assert not mg.holds_frame({}, None)
    assert mg.holds_frame(BELT)


def test_the_search_ranks_cards_that_bury_the_marks_at_sea_lower():
    from world.search import _quality, search_candidates
    base = {"contract": {"score": 100.0, "checks": []}}
    assert _quality({**base, "mountain_guide": {"land_share": 1.0}}) == 100.0
    assert _quality({**base, "mountain_guide": {"land_share": 0.5}}) == pytest.approx(
        100.0 - mg.UNCOVERED_POINTS / 2)
    assert _quality({**base, "mountain_guide": {"land_share": 0.0}}) == pytest.approx(
        100.0 - mg.UNCOVERED_POINTS)
    assert _quality(base) == 100.0
    result = search_candidates({"mountain_guide": BELT}, count=4, budget=8,
                               width=96, height=48)
    covers = [row["mountain_guide"]["land_share"] for row in result["results"]]
    assert len(covers) == 4
    # The pool's best cover leads the shortlist, which only spreads for
    # variety after it.
    passing = [row for row in result["results"] if row["contract"]["passed"]]
    if passing:
        assert passing[0]["mountain_guide"]["land_share"] == max(
            row["mountain_guide"]["land_share"] for row in passing)
    from world.search import wire_candidate
    assert wire_candidate(result["results"][0])["mountain_guide"] == result["results"][0]["mountain_guide"]


# ---------------------------------------------------------------------------
# The build
# ---------------------------------------------------------------------------

def test_a_new_world_holds_the_marks_as_the_sculptors_record(tmp_path, monkeypatch):
    from world.override import get_world_overrides
    from world.sphere import Grid
    world = tmp_path / "world"
    world.mkdir()
    brief = normalize_brief({"mountain_guide": {**BELT, "own_ranges": True}})
    assert mg.materialise(str(world), brief) is True
    saved = get_world_overrides(str(world))["elevation_nudges"]
    assert len(saved) == 1
    record = saved[0]
    assert record["id"] == mg.BRIEF_RECORD_ID and record["mode"] == mg.MODE
    assert record["from_brief"] is True and record["own_ranges"] is True
    assert record["feature_action_label"] == "Mountain guide · 1 stroke"
    # Once: the saved edit is the author's from now on.
    assert mg.materialise(str(world), brief) is False
    assert len(get_world_overrides(str(world))["elevation_nudges"]) == 1
    assert mg.materialise(str(world), normalize_brief({})) is False
    # The rebuild reads it as a painted guide, with the author's choice
    # about the generator's own ranges.
    built = mg.build_guide(Grid(120, 60, 6371.0), saved)
    assert built.sources == ["painted"] and built.own_ranges is True and built.level.any()


def test_a_first_build_with_marks_holds_the_frame_and_rebuilds_reuse_it():
    from world.frame import resolve_seam_shift
    from world.config import PlanetConfig
    from world.sphere import Grid
    grid = Grid(120, 60, 6371.0)
    land = np.zeros((60, 120), dtype=bool)
    land[20:40, 50:70] = True
    cfg = PlanetConfig()
    free, record = resolve_seam_shift(grid, land, cfg, None, None)
    assert free != 0 and record["held"] is False
    held, record = resolve_seam_shift(grid, land, cfg, None, None, mountain_marks=True)
    assert held == 0 and record["held"] is True and record["seam_shift_cells"] == 0
    # A rebuild reuses the recorded frame, marks or not.
    again, _ = resolve_seam_shift(grid, land, cfg, None, record, mountain_marks=True)
    assert again == 0
    kept, _ = resolve_seam_shift(grid, land, cfg, None, {"seam_shift_cells": 7, "grid_width": 120},
                                 mountain_marks=True)
    assert kept == 7


# ---------------------------------------------------------------------------
# The sheet (web/create-mountain-sketch.js, under node)
# ---------------------------------------------------------------------------

def test_the_sheet_writes_a_record_the_brief_accepts():
    empty, marked, spaced = sketch("""
      const empty = api.record([], true);
      const marked = api.record([{points: [{lat: 10.12345, lon: 20}, {lat: 12, lon: 26}],
        width_km: 9000, strength: 'volcano'}], true);
      const points = [];
      api.extend(points, {lat: 0, lon: 0}, 320);
      api.extend(points, {lat: 0, lon: 0.1}, 320);
      api.extend(points, {lat: 0, lon: 1}, 320);
      return [empty, marked, points.length];""")
    assert empty == {}
    assert marked["own_ranges"] is True
    stroke = marked["strokes"][0]
    assert stroke["strength"] == "mountains" and stroke["width_km"] == 1200
    assert stroke["points"][0] == {"lat": 10.123, "lon": 20}
    assert normalize_brief({"mountain_guide": marked})["mountain_guide"]["strokes"][0]["width_km"] == 1200
    # A point joins once it is a quarter of the belt's width away (80 km).
    assert spaced == 2


def test_a_card_shows_the_marks_and_their_share_on_land():
    overlay, none = sketch("""
      const guide = {strokes: [{points: [{lat: 0, lon: 170}, {lat: 0, lon: -170}],
        width_km: 400, strength: 'high'}]};
      return [api.cardOverlay(guide, {land_share: 0.724}), api.cardOverlay({}, {land_share: 1})];""")
    assert none == ""
    # Broken at the seam, not drawn across the map.
    assert overlay.count("<path") == 2
    assert 'data-guide-share="72"' in overlay and "72% on land" in overlay

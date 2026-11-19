"""The v0.9.1 tester round answered in Delta V2.

Settlements refused on the shore, a thesis that read "single continent with
an inland sea" as a clash, phrases that could not be clicked, and a cell
inspector that refused worlds whose bytes had not changed.
"""

from __future__ import annotations

import base64
import io
import json
import os

import numpy as np
import pytest
from PIL import Image

from world import cell_data
from world.brief import INNER_SEA_RULE, read_thesis
from world.feature_civilization import (
    build_settlement_feature_operation, settlement_fit_grid,
    settlement_fit_overlay)
from world.feature_edits import (MIN_AUTHOR_SUITABILITY, author_site_fit,
                                 apply_civilization_feature_changes)
from world.sphere import Grid


def _coast_world(tmp_path):
    """Sea on the west, land on the east; the shore reads low, inland high."""
    shape = (6, 10)
    land = np.zeros(shape, dtype=bool)
    land[:, 4:] = True
    suitability = np.zeros(shape)
    suitability[:, 4] = 0.12   # the shore, diluted by the sea
    suitability[:, 5] = 0.45   # one cell inland
    suitability[:, 6:] = 0.05  # poor interior
    np.savez_compressed(tmp_path / "world_data.npz", land=land,
                        suitability=suitability, elevation=np.zeros(shape))
    (tmp_path / "world.json").write_text(json.dumps({"active_revision": "r0001"}))
    (tmp_path / "world_summary.json").write_text(json.dumps({
        "cradles": [{"row": 0, "col": 5}], "secondary_centres": [], "towns": [],
    }))
    return land, suitability


def _lat_lon(row, col, shape):
    height, width = shape
    return (90.0 - (row + 0.5) * 180.0 / height,
            -180.0 + (col + 0.5) * 360.0 / width)


def test_a_shore_cell_is_judged_by_the_ground_behind_it(tmp_path):
    land, suitability = _coast_world(tmp_path)
    assert author_site_fit(suitability, land, 3, 4) == pytest.approx(0.45)
    lat, lon = _lat_lon(3, 4, land.shape)
    result = build_settlement_feature_operation(
        str(tmp_path), None, "add", settlement_tier="town",
        target_latitude=lat, target_longitude=lon)
    assert (result["operation"]["target_row"],
            result["operation"]["target_col"]) == (3, 4)
    assert result["summary"]["target_suitability"] == pytest.approx(0.45)


def test_an_inland_cell_keeps_its_own_score(tmp_path):
    land, suitability = _coast_world(tmp_path)
    # Column 7 has no water beside it; its better neighbour does not lift it.
    assert author_site_fit(suitability, land, 3, 6) == pytest.approx(0.05)
    lat, lon = _lat_lon(3, 7, land.shape)
    suitability[3, 7] = 0.19999
    np.savez_compressed(tmp_path / "world_data.npz", land=land, suitability=suitability)
    with pytest.raises(ValueError, match=r"at least 20%.*19\.9%.*Show where settlements fit"):
        build_settlement_feature_operation(
            str(tmp_path), None, "add", settlement_tier="town",
            target_latitude=lat, target_longitude=lon)


def test_the_rebuild_accepts_what_the_preview_accepted(tmp_path):
    land, suitability = _coast_world(tmp_path)

    class Civilization:
        def __init__(self):
            self.land, self.suitability = land, suitability
            self.cradles, self.secondary, self.towns = [], [], []

        def _describe(self, index, primary):
            row, col = divmod(index, land.shape[1])
            return {"row": row, "col": col, "primary": primary}

        def _mark_ports(self):
            pass

    civilization = Civilization()
    lat, lon = _lat_lon(3, 4, land.shape)
    reports = apply_civilization_feature_changes(
        Grid(land.shape[1], land.shape[0], 1000.0), civilization, [{
            "domain": "civilization", "action": "add",
            "feature_type": "settlement", "feature_role": "t",
            "feature_id": "civilization:settlement:author",
            "target_lat": lat, "target_lon": lon,
        }])
    assert reports[0]["status"] != "destination_below_suitability"
    assert [(row["row"], row["col"]) for row in civilization.towns] == [(3, 4)]


def test_the_fit_grid_is_the_placement_check_everywhere():
    rng = np.random.default_rng(3)
    land = rng.random((9, 14)) > 0.4
    suitability = rng.random((9, 14))
    grid = settlement_fit_grid(suitability, land)
    for row in range(9):
        for col in range(14):
            if land[row, col]:
                assert grid[row, col] == pytest.approx(
                    author_site_fit(suitability, land, row, col))
            else:
                assert np.isnan(grid[row, col])


def test_show_where_settlements_fit_tints_only_qualifying_free_land(tmp_path):
    land, _suitability = _coast_world(tmp_path)
    data = settlement_fit_overlay(str(tmp_path))
    assert data["threshold"] == MIN_AUTHOR_SUITABILITY
    header, payload = data["overlay"].split(",", 1)
    assert header == "data:image/png;base64"
    pixels = np.asarray(Image.open(io.BytesIO(base64.b64decode(payload))))
    assert pixels.shape[:2] == land.shape
    green = pixels[:, :, 1] > 150
    # Shore and first inland column qualify; the occupied cradle does not.
    assert green[3, 4] and green[3, 5] and not green[0, 5]
    assert not green[3, 7] and pixels[3, 7, 3] > 0
    assert not pixels[3, 0, 3]


def test_single_continent_with_an_inland_sea_is_not_a_clash():
    for thesis in ("A single continent with an inland sea at its heart.",
                   "An inland sea ringed by one great continent."):
        reading = read_thesis(thesis)
        fields = {cue["field"]: cue for cue in reading["cues"]}
        assert fields["topology.archetype"]["value"] == "pangaea"
        sea = fields["must_have.inland_sea"]
        assert sea["rule"] == INNER_SEA_RULE
        assert not any(echo["field"] == "topology.archetype"
                       and not echo["same"] for echo in reading["echoes"])
    alone = read_thesis("A warm inland sea binds rival shores.")
    assert {cue["field"]: cue["value"] for cue in alone["cues"]
            }["topology.archetype"] == "inland_sea"
    held = read_thesis("One great continent around an inner sea.",
                       {"must_have": ["an inland sea"]})
    assert next(cue for cue in held["cues"]
                if cue["field"] == "must_have.inland_sea")["agrees"]


@pytest.mark.parametrize("thesis", [
    "A single continent with an inland sea at its heart.",
    "A single continent with a great inland sea at its centre.",
    "A single continent with a vast inland sea at its core.",
    "A single continent with an inland sea at the heart of the world.",
    "A single continent with a sea in the middle.",
    "A single continent with a central sea.",
    # Placed at the map's centre as a reviewable area, and still searched for.
    "A single continent with a central inland sea.",
    "A single continent with an inland sea in the middle.",
])
def test_a_sea_in_the_middle_of_one_continent_is_the_worlds_shape(thesis):
    """Where the sea sits in the land is the world's shape, not a place.

    The place reader took "at its heart" for an anchor nobody had named, and
    the words it claimed took the inland sea with them: a single continent
    was searched for with no sea at all, and nothing said so.
    """
    reading = read_thesis(thesis)
    fields = {cue["field"]: cue for cue in reading["cues"]}
    assert fields["topology.archetype"]["value"] == "pangaea"
    assert fields["must_have.inland_sea"]["rule"] == INNER_SEA_RULE
    assert not any("anchor" in row["reason"]
                   for row in reading["places"]["leftovers"])


def test_a_lake_or_sea_that_is_placed_stays_placed():
    north = read_thesis("A great lake in the north.")
    assert [(row["feature"], row["where"]) for row in north["places"]["proposals"]
            ] == [("lake", "north")]
    sea = read_thesis("An inland sea in the north.")
    assert [row["where"] for row in sea["places"]["proposals"]] == ["north"]
    assert not any(cue["field"].startswith(("topology.", "must_have."))
                   for cue in sea["cues"])
    # A lake at the heart of the land has no must-have; it is reported, not lost.
    heart = read_thesis("A single continent with a lake at its heart.")
    assert any("lake at its heart" in row["text"]
               for row in heart["places"]["leftovers"])
    # "The sea in the middle of the world" is the ocean, not an inner sea.
    assert not read_thesis("Islands scattered across the sea in the middle "
                           "of the world.")["cues"]
    # A negated placed sea asks for nothing.
    held = read_thesis("A single continent, no inland sea in the north.")
    assert "must_have.inland_sea" not in {cue["field"] for cue in held["cues"]}


@pytest.mark.parametrize("thesis,kept", [
    ("No inland sea, just one great continent.", "pangaea"),
    ("A world without an inner sea.", None),
    ("A world with no archipelago.", None),
])
def test_a_refused_land_shape_asks_for_nothing_and_says_so(thesis, kept):
    """"No inland sea" used to become a must-have for the sea it refused."""
    reading = read_thesis(thesis)
    fields = {cue["field"]: cue["value"] for cue in reading["cues"]}
    assert "must_have.inland_sea" not in fields
    assert fields.get("topology.archetype") == kept
    assert any("refuses a land shape" in note for note in reading["unsupported"])


def test_a_little_inland_sea_is_still_a_sea():
    reading = read_thesis(
        "A single continent with a little inland sea at its heart.")
    assert "must_have.inland_sea" in {cue["field"] for cue in reading["cues"]}
    assert not reading["unsupported"]


def test_the_inner_sea_rule_is_one_the_contract_measures():
    from world.metrics import RULE_PHRASES
    assert any(any(phrase in INNER_SEA_RULE for phrase in phrases)
               and spec[0] == "inland_sea_area_mkm2"
               for phrases, spec, _remedy in RULE_PHRASES)


def test_a_phrase_on_its_own_changes_the_shape_or_says_it_cannot():
    from world.brief import THESIS_CUES
    from world.keyword_preview import keyword_preview

    archipelago = next(index for index, row in enumerate(THESIS_CUES)
                       if row[2] == "archipelago")
    shaped = keyword_preview("brief", archipelago, seed=5)
    assert shaped["changes_shape"]
    assert shaped["changed"]
    assert shaped["before"]["image"].startswith("data:image/jpeg;base64,")
    assert shaped["before"]["image"] != shaped["after"]["image"]

    warm = next(index for index, row in enumerate(THESIS_CUES)
                if row[1] == "magic.prevalence")
    story = keyword_preview("brief", warm, seed=5)
    assert not story["changes_shape"]
    assert "the land stays as it is" in story["note"]

    with pytest.raises(ValueError):
        keyword_preview("brief", 10_000)
    with pytest.raises(ValueError):
        keyword_preview("rules", 0)


def test_keyword_preview_route_is_registered():
    from studio_routes.registry import EXACT_ROUTES
    assert any(route.method == "POST"
               and route.path == "/api/brief/keyword-preview"
               for route in EXACT_ROUTES)


def _archive(path):
    np.savez(path, elevation=np.arange(64, dtype=float).reshape(8, 8))
    (path.parent / "world.json").write_text(json.dumps({"active_revision": "r1"}))


def test_metadata_alone_does_not_refuse_a_cell_read(tmp_path):
    path = tmp_path / "world_data.npz"
    _archive(path)
    with cell_data.open_cell_data(path) as data:
        value = data["elevation"][2, 3]
        # A permission change moves st_ctime and nothing else, the way an
        # extended attribute or a sync client marking the file does.
        os.chmod(path, 0o600)
    assert value == 19.0


def test_a_refused_read_says_which_check_failed(tmp_path):
    path = tmp_path / "world_data.npz"
    _archive(path)
    with pytest.raises(cell_data.WorldChangedError) as caught:
        with cell_data.open_cell_data(path) as data:
            data["elevation"][0, 0]
            (tmp_path / "world.json").write_text('{"active_revision":"r2"}')
    assert caught.value.reason == "world revision changed during the read"
    assert "(world revision changed during the read)" in str(caught.value)


def test_settlement_messages_have_their_own_line_over_the_map():
    from pathlib import Path
    web = Path(__file__).resolve().parents[1] / "web"
    html = (web / "index.html").read_text(encoding="utf-8")
    editor = (web / "editor.js").read_text(encoding="utf-8")
    assert 'id="map-editor-feedback"' in html
    assert 'id="settlement-fit-overlay"' in html
    assert 'id="editor-settlement-fit"' in html
    body = editor[editor.index("  flashFeedback(msg"):]
    body = body[:body.index("\n  }\n")]
    # The coordinate chip is rewritten by every pointer movement.
    assert "map-mouse-coords" not in body
    styles = (web / "styles.css").read_text(encoding="utf-8")
    block = styles[styles.index(".map-editor-feedback {"):]
    block = block[:block.index("}")]
    assert "white-space: normal" in block


def test_the_atlas_plate_can_grow_past_fit():
    from pathlib import Path
    styles = (Path(__file__).resolve().parents[1] / "web" / "styles.css"
              ).read_text(encoding="utf-8")
    rule = styles[styles.index("#atlas-plate-img {"):]
    rule = rule[:rule.index("}")]
    assert "max-width: none" in rule

"""Draw a shape on the map and say what belongs there.

    "I think it would be really neat to be able to draw a circle or square on
    the map and then sort of describe what needs to go there, like for
    example, if I put a circle to the north of a town and said that there
    needs to be a cave system there or put a circle on one of my islands and
    say that it's volcanic"

Two things have to be true at once, and they pull against each other. It has
to *do* something -- "there needs to be a cave system there" is an
instruction, not a sticky note. And it has to be honest about the rest: an
author who writes a sentence and watches half of it take effect should be
told which half, not left guessing whether the other half was understood,
ignored, or misread.

So these tests hold both: that the words CartoVox knows reach the map and the
ground, and that the words it does not know are kept verbatim and reported as
unread rather than guessed at.

Measured end to end on a real world, the same seed re-simulated with the brief
on and off: +907 m at the centre of a circle that said "volcanic" (the recipe
is +900), +390 m across the circle, +0 m outside it, and 1,289 cells painted.
"""
from __future__ import annotations

import numpy as np
import pytest

from world.region_briefs import (
    SHAPES, describe_regions, explain, normalise_region, paint_fantasy,
    read_description, region_mask, report, terrain_operations,
)
from world.sphere import Grid


@pytest.fixture(scope="module")
def grid():
    return Grid(360, 180, 6371.0)


# --------------------------------------------------------------------------
# Reading a description
# --------------------------------------------------------------------------

def test_the_two_things_the_author_actually_asked_for():
    """Their words, verbatim, are the first test this has to pass."""
    caves = read_description("there needs to be a cave system there")
    assert caves["kind"] == "Cave system"
    assert caves["terrain"] == "rough"

    volcanic = read_description("it's volcanic")
    assert volcanic["kind"] == "Volcanic country"
    assert volcanic["fantasy"] == ""
    assert volcanic["terrain"] == "raise"


def test_volcanic_is_geology_unless_fire_or_magic_is_named():
    """"Volcanic islands" are volcanoes and their islands, raised and rough,
    not the Firelands: a place of power needs fire or magic in the words.
    Magic alone, away from a volcano, does not make one either."""
    islands = read_description("volcanic islands")
    assert (islands["kind"], islands["fantasy"], islands["terrain"]) == (
        "Volcanic country", "", "raise")
    for words in ("a volcanic land of fire", "volcanic and burning",
                  "magical volcanoes", "volcanic, its fire magic alive"):
        reading = read_description(words)
        assert reading["fantasy"] == "firelands", words
        assert reading["terrain"] == "raise", words
        assert reading["kind"] == "Volcanic country", words
        assert not {"fire", "burning", "magical", "magic"} & set(reading["unread"]), words
    assert read_description("the firelands")["fantasy"] == "firelands"
    assert read_description("a magic forest")["fantasy"] == ""


def test_a_phrase_is_read_before_the_words_inside_it():
    """"cave system" is caves, not the word "system"; "floating island" is
    one thing, not a verb and a noun."""
    assert read_description("a cave system")["kind"] == "Cave system"
    assert read_description("the floating islands")["kind"] == "Floating isles"
    # And a word inside a matched phrase is not also reported as unread.
    assert "system" not in read_description("a cave system")["unread"]


def test_the_first_thing_named_is_what_the_region_is():
    """An author who writes "a volcanic island with caves" is describing
    volcanic country that happens to have caves, not a cave system."""
    reading = read_description("a volcanic island with caves on the north shore")
    assert reading["kind"] == "Volcanic country"
    assert [row["kind"] for row in reading["understood"]] == [
        "Volcanic country", "Cave system"]


def test_nothing_is_guessed_at():
    """There is no attempt to infer that "a place of old sorrow" means a
    blighted waste. Unrecognised prose is the author's, kept as written."""
    reading = read_description("a place of old sorrow where the birds will not sing")
    assert reading["kind"] == "" and reading["fantasy"] == "" and reading["terrain"] == ""
    assert reading["understood"] == []
    assert "sorrow" in reading["unread"] and "birds" in reading["unread"]
    assert "stays as written" in explain(reading)


def test_it_says_which_words_it_did_not_act_on():
    """The honesty half. Applying a sentence and leaving the author to work
    out which part took effect is the one outcome worth avoiding."""
    said = explain(read_description("this island is volcanic"))
    assert "volcanic country" in said
    assert "not acted on: island" in said


def test_ordinary_grammar_is_not_reported_as_unread():
    """Reporting "and", "the" and "needs" as unread would bury the words
    that actually went unheard."""
    unread = read_description("there needs to be a cave system in this area")["unread"]
    for word in ("there", "needs", "the", "this", "area", "in"):
        assert word not in unread


def test_a_long_description_still_reports_a_readable_list():
    """A page of prose must not print a page of unread words back."""
    prose = ("volcanic country where the smiths keep furnaces burning through "
             "winter nights, trading iron southward along wagon roads worn "
             "deep by generations hauling ore between valleys")
    reading = read_description(prose)
    said = explain(reading)
    assert len(reading["unread"]) > 8
    assert "more." in said and said.count(",") < len(reading["unread"])


# --------------------------------------------------------------------------
# The shapes
# --------------------------------------------------------------------------

def test_a_circle_is_measured_on_the_ground_not_in_degrees(grid):
    """A circle drawn near a pole must be the same size as one drawn at the
    equator, not a sliver of it."""
    equator = region_mask(grid, {"shape": "circle", "lat": 0.0, "lon": 0.0,
                                 "radius_km": 800.0})
    polar = region_mask(grid, {"shape": "circle", "lat": 75.0, "lon": 0.0,
                               "radius_km": 800.0})
    area = np.asarray(grid.cell_area_km2)
    assert area[equator].sum() == pytest.approx(area[polar].sum(), rel=0.15)


def test_a_shape_drawn_over_the_seam_is_one_shape(grid):
    """Longitude wraps. A square straddling 180° is one square, not two."""
    box = region_mask(grid, {"shape": "rect", "lat": 0.0, "lon": 179.0,
                             "lat_span_deg": 10.0, "lon_span_deg": 20.0})
    assert box[:, :5].any() and box[:, -5:].any()
    circle = region_mask(grid, {"shape": "circle", "lat": 0.0, "lon": -179.0,
                                "radius_km": 700.0})
    assert circle[:, :5].any() and circle[:, -5:].any()


def test_a_shape_that_is_not_a_shape_is_refused():
    """A region nobody can draw is a region nobody can find again."""
    assert normalise_region({"shape": "blob", "lat": 0, "lon": 0}) is None
    assert normalise_region({"shape": "circle", "lat": 0, "lon": 0,
                            "radius_km": 0}) is None
    assert normalise_region({"shape": "circle", "lat": "north", "lon": 0,
                            "radius_km": 10}) is None
    assert normalise_region({"shape": "rect", "lat": 0, "lon": 0,
                            "lat_span_deg": 4, "lon_span_deg": 0}) is None
    corners = [{"lat": 0, "lon": 0}, {"lat": 5, "lon": 0}]
    assert normalise_region({"shape": "polygon", "lat": 0, "lon": 0, "points": corners}) is None
    round_a_pole = [{"lat": 80, "lon": lon} for lon in (0, 120, -120)]
    assert normalise_region({"shape": "polygon", "lat": 0, "lon": 0, "points": round_a_pole}) is None
    assert set(SHAPES) == {"circle", "rect", "polygon"}


def test_a_brief_keeps_a_link_to_a_drawn_region_only_when_it_names_one():
    """A brief saved before the link has no own_region, and a bad id is
    dropped rather than stored."""
    base = {"shape": "circle", "lat": 1.0, "lon": 2.0, "radius_km": 40, "text": "hills"}
    assert "own_region" not in normalise_region(base)
    linked = normalise_region({**base, "own_region": "own_0001"})
    assert linked["own_region"] == "own_0001"
    assert "own_region" not in normalise_region({**base, "own_region": "nope"})
    assert "own_region" not in normalise_region({**base, "own_region": "own_12"})


# --------------------------------------------------------------------------
# What it does to the world
# --------------------------------------------------------------------------

def test_the_ground_moves_the_way_the_sentence_says():
    ops = {op["from_region_brief"]: op for op in terrain_operations([
        {"id": "a", "shape": "circle", "lat": 0, "lon": 0, "radius_km": 300,
         "text": "this island is volcanic"},
        {"id": "b", "shape": "circle", "lat": 0, "lon": 40, "radius_km": 300,
         "text": "the drowned ruins of an older kingdom"},
        {"id": "c", "shape": "circle", "lat": 0, "lon": 80, "radius_km": 300,
         "text": "a cave system"},
        {"id": "d", "shape": "circle", "lat": 0, "lon": 120, "radius_km": 300,
         "text": "a place of old sorrow"},
    ])}
    assert ops["a"]["delta_m"] > 0, "volcanic country should stand higher"
    assert ops["b"]["delta_m"] < 0, "drowned country should not"
    assert ops["c"]["mode"] == "roughen"
    assert "d" not in ops, "a sentence naming nothing must not move ground"


def test_the_ground_is_moved_by_an_ordinary_sculpt_edit():
    """Not a second way of moving terrain: the same record a brush writes, so
    it re-applies on regeneration and sits in the author's edit list where
    they can see and disable it."""
    from world.override import apply_elevation_nudges

    grid = Grid(180, 90, 6371.0)
    ops = terrain_operations([
        {"id": "a", "shape": "circle", "lat": 10.0, "lon": -30.0,
         "radius_km": 600.0, "text": "this island is volcanic"}])
    assert ops and ops[0]["domain"] == "terrain" and ops[0]["enabled"] is True
    out = apply_elevation_nudges(grid, np.zeros((90, 180)), ops)
    inside = region_mask(grid, {"shape": "circle", "lat": 10.0, "lon": -30.0,
                                "radius_km": 600.0})
    assert out[inside].mean() > 100
    assert out[~inside].max() < out[inside].max()


def test_a_rectangle_does_not_move_ground_outside_the_square_drawn():
    """The brush is radial, so a rectangle's terrain effect uses a circle
    that fits inside it rather than one that swallows the corners."""
    ops = terrain_operations([
        {"id": "r", "shape": "rect", "lat": 0.0, "lon": 0.0,
         "lat_span_deg": 10.0, "lon_span_deg": 30.0,
         "text": "volcanic"}])
    # Half the *shorter* side, in km: 10 degrees of latitude is about 1,110 km.
    assert ops[0]["radius_km"] == pytest.approx(555.0, rel=0.05)


def test_a_described_region_becomes_a_place_with_the_author_s_own_words(grid):
    regions = describe_regions(grid, [
        {"id": "a", "shape": "circle", "lat": 12.0, "lon": -30.0,
         "radius_km": 600.0, "name": "The Emberhold",
         "text": "this island is volcanic"}])
    assert len(regions) == 1
    region = regions[0]
    assert region["name"] == "The Emberhold"
    assert region["kind"] == "Volcanic country"
    assert region["custom_lore"] == "this island is volcanic"
    # Volcanic geology, not a place of power.
    assert "fantasy_key" not in region
    assert region["area_km2"] > 0
    # The reading travels with it, so the studio and the codex can show what
    # was understood without reading the sentence again.
    assert "not acted on: island" in region["region_brief"]["reading"]


def test_an_unnamed_region_is_called_what_it_was_read_as(grid):
    regions = describe_regions(grid, [
        {"id": "a", "shape": "circle", "lat": 0.0, "lon": 0.0,
         "radius_km": 400.0, "text": "there needs to be a cave system here"}])
    assert regions[0]["name"] == "Cave system"


def test_a_region_naming_nothing_is_still_kept_as_canon(grid):
    """The author wrote it. It does not get thrown away for being prose."""
    regions = describe_regions(grid, [
        {"id": "a", "shape": "circle", "lat": 0.0, "lon": 0.0,
         "radius_km": 400.0, "text": "a place of old sorrow"}])
    assert len(regions) == 1
    assert regions[0]["custom_lore"] == "a place of old sorrow"
    assert regions[0]["kind"] == "Author's region"


def test_a_disabled_region_does_nothing_at_all(grid):
    briefs = [{"id": "a", "shape": "circle", "lat": 0.0, "lon": 0.0,
               "radius_km": 400.0, "enabled": False,
               "text": "this island is volcanic"}]
    assert terrain_operations(briefs) == []
    assert describe_regions(grid, briefs) == []
    fantasy = np.zeros((180, 360), dtype=np.int32)
    assert paint_fantasy(grid, fantasy, briefs)["cells"] == 0
    # But it is still reported, so an author can see what it would do.
    assert report(briefs)["regions"][0]["enabled"] is False


def test_a_sea_kind_stays_in_the_sea_and_a_land_kind_on_the_land(grid):
    """A circle dropped over a coastline must not paint firelands across the
    water it happens to overlap, nor a maelstrom over the shore."""
    land = np.zeros((180, 360), dtype=bool)
    land[:, :180] = True
    fantasy = np.zeros((180, 360), dtype=np.int32)
    paint_fantasy(grid, fantasy, [
        {"id": "a", "shape": "circle", "lat": 0.0, "lon": 0.0,
         "radius_km": 1500.0, "text": "volcanic fire"},
        {"id": "b", "shape": "circle", "lat": 0.0, "lon": 0.0,
         "radius_km": 1500.0, "text": "a maelstrom"}],
        land=land)
    from world.fantasy import FANTASY_INDEX

    fire = fantasy == FANTASY_INDEX["firelands"]
    swirl = fantasy == FANTASY_INDEX["maelstrom"]
    assert fire.any() and swirl.any()
    assert not fire[~land].any(), "firelands painted over open water"
    assert not swirl[land].any(), "a maelstrom painted over dry land"


def test_the_report_counts_what_was_acted_on_and_what_was_only_kept():
    rows = report([
        {"id": "a", "shape": "circle", "lat": 0, "lon": 0, "radius_km": 100,
         "text": "volcanic"},
        {"id": "b", "shape": "circle", "lat": 0, "lon": 0, "radius_km": 100,
         "text": "a place of old sorrow"},
    ])
    assert rows["acted_on"] == 1
    assert rows["kept_as_written"] == 1


# --------------------------------------------------------------------------
# Wiring
# --------------------------------------------------------------------------

def test_a_region_brief_is_an_author_edit_like_any_other():
    """Listed, disableable and durable, with the same identity scheme -- not
    a bucket with rules of its own."""
    from world.edit_schema import EDIT_BUCKETS, normalise_overrides

    assert "region_briefs" in EDIT_BUCKETS
    saved = normalise_overrides({"region_briefs": [
        {"shape": "circle", "lat": 1, "lon": 2, "radius_km": 10,
         "text": "volcanic"}]})["region_briefs"][0]
    assert saved["enabled"] is True
    assert saved["id"].startswith("edit_")
    assert saved["domain"] == "story" and saved["action"] == "describe"


def test_the_pipeline_reads_regions_and_says_what_it_read():
    from pathlib import Path

    source = (Path(__file__).resolve().parents[1] / "world" / "override.py"
              ).read_text(encoding="utf-8")
    assert 'overrides_data.get("region_briefs"' in source
    # The terrain it asks for joins the author's own edits rather than being
    # applied by a second path that could disagree with them.
    assert "region_terrain" in source and "+ region_terrain" in source
    assert "describe_regions" in source and "paint_fantasy" in source
    assert 'stats["region_briefs"] = region_report' in source
    # And the reading reaches the build log, where the author can see it.
    assert "row['reading']" in source


def test_the_browser_reads_a_description_through_the_server():
    """One vocabulary. Two copies drift, and the half that drifts is always
    the half nobody tested."""
    from pathlib import Path

    web = Path(__file__).resolve().parents[1] / "web"
    editor = (web / "editor.js").read_text(encoding="utf-8")
    assert "/api/region-brief/reading" in editor
    assert "promptDescribedRegion" in editor
    assert "region_briefs: this.pendingEdits.region_briefs" in editor
    assert "described region" in editor
    # No second word list in the browser.
    assert "firelands" not in editor and "frostbound" not in editor
    registry = (Path(__file__).resolve().parents[1] / "studio_routes"
                / "registry.py").read_text(encoding="utf-8")
    assert '"/api/region-brief/reading"' in registry
    markup = (web / "index.html").read_text(encoding="utf-8")
    assert 'data-tool="region"' in markup
    assert 'id="editor-region-shape"' in markup
    panel_markup = markup.split('id="regions-panel"', 1)[1].split('id="map-measure-panel"', 1)[0]
    assert 'id="editor-region-shape"' in panel_markup
    assert 'id="regions-describe"' in panel_markup
    grid = markup.split('id="sculpt-control-grid"', 1)[1].split('id="regions-panel"', 1)[0]
    assert "editor-region-shape" not in grid
    assert "cartovox:sculpt-tool" in editor
    assert "cartovox:region-described" in editor
    assert "AtlasRegionBriefPhrases" in editor
    assert "delete copy.own_region" in editor
    assert "described.text || '').slice(0, 80)" not in editor
    panel = (web / "regions-panel.js").read_text(encoding="utf-8")
    assert 'data-regions-field="description"' in panel
    assert "Not acted on here: {words}." in panel
    assert "AtlasRegionBriefPhrases" in panel
    assert "openKeepingSculptor" in panel


def test_the_reading_route_refuses_what_it_cannot_read():
    from studio_routes.create import post_described_region_reading as route

    assert route({"text": 12}).status == 400
    assert route({"text": "x" * 5000}).status == 400
    body = route({"text": "this island is volcanic"}).body
    assert body["kind"] == "Volcanic country"
    assert "island" in body["unread"]
    assert body["vocabulary"], "the author should be able to see what it knows"


def test_a_description_s_ground_words_make_one_brush_for_the_fine_maps():
    """Describe on a continent or region map paints the brush its ground
    words stand for, with the amounts the World map's described regions
    use; words with no ground (climate, story) make none."""
    from studio_routes.create import post_described_region_reading
    from world import region_briefs as rb

    def brush(text):
        return rb.brush_for(rb.read_description(text))

    assert brush("volcanic hills") == {"tool": "mountains", "delta_m": 900.0, "strength": 0.75,
                                       "terrain": "raise"}
    assert brush("a drowned valley")["tool"] == "lower"
    assert brush("a drowned valley")["delta_m"] > 0
    assert brush("rolling hills") == {"tool": "raise", "delta_m": rb.HILL_RELIEF_M, "strength": 0.75,
                                      "terrain": "hills"}
    assert brush("a strait")["target_m"] == rb.STRAIT_FLOOR_M
    assert brush("a crater lake") == {"tool": "crater", "crater_kind": "caldera", "keep_lake": True,
                                      "terrain": "crater_lake"}
    assert brush("caves")["tool"] == "weather"
    assert brush("a place of old sorrow") is None
    answer = post_described_region_reading({"text": "a deep lake"}).body
    assert answer["brush"]["tool"] == "lower" and answer["brush"]["delta_m"] == rb.DEEP_LAKE_CUT_M


def test_every_ground_word_makes_its_brush_on_the_fine_maps_in_order():
    """On a continent or region map a description paints every ground word
    it names, in the order written; a crater is the landform itself, so the
    volcanic words it was read with paint nothing of their own."""
    from studio_routes.create import post_described_region_reading
    from world import region_briefs as rb

    def tools(text):
        return [(b["terrain"], b["tool"]) for b in rb.brushes_for(rb.read_description(text))]

    assert tools("volcanic hills round a deep lake") == [
        ("raise", "mountains"), ("hills", "raise"), ("deep_lake", "lower")]
    assert tools("a lake among rolling hills") == [("lake", "lower"), ("hills", "raise")]
    assert tools("a volcanic caldera with caves") == [("caldera", "crater")]
    assert tools("a place of old sorrow") == []
    answer = post_described_region_reading({"text": "hills by a strait"}).body
    assert [b["terrain"] for b in answer["brushes"]] == ["hills", "strait"]
    assert answer["brush"] == answer["brushes"][0]


def test_a_place_described_on_a_fine_map_is_a_place_of_its_magic():
    """A story pin a continent or region map's Describe keeps is a place on
    the map with the author's words as its lore; a kind of magic its words
    named makes it a place of power of that kind, as a World map described
    region is. An ordinary story pin is the landmark it always was."""
    from world import region_briefs as rb
    from world.fantasy import FANTASY_INDEX
    words = "firelands over volcanic hills"
    reading = rb.read_description(words)
    place = rb.pin_place({"name": reading["kind"], "lat": 10.0, "lon": 20.0,
                          "kind": reading["kind"], "description": words,
                          "fantasy_key": reading["fantasy"], "area_km2": 120.0,
                          "described": True})
    assert place["fantasy_key"] == "firelands"
    assert place["fantasy_id"] == FANTASY_INDEX["firelands"]
    assert place["magical"] and place["custom_lore"] == words and place["area_set"]
    assert place["why"] != "an author-placed story pin"
    pin = rb.pin_place({"name": "Old mill", "lat": 1.0, "lon": 2.0})
    assert pin["why"] == "an author-placed story pin" and not pin["magical"]
    assert "fantasy_key" not in pin and not pin["area_set"]

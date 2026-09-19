"""What the author placed, against what the world adds on top of it.

A tester drew thirty towns on their map, generated, and got thirty more.
Their words: "I wanted what I created to take precedence over what was
simulated."

Cradles and second-tier centres already worked that way -- an anchor fills a
slot rather than adding one, and the code says so in a comment. The third
tier did not: `n_towns` was taken whole, however many places the author had
already put on the map. These tests hold the rule for all three tiers, and
hold the control that lets an author say "these are all of them".
"""
from __future__ import annotations

from dataclasses import replace
from types import SimpleNamespace

import numpy as np
import pytest

from world.biomes import BIOME_INDEX
from world.civilization import Civilization
from world.config import CONFIG
from world.sphere import Grid


def world(width=48, height=24, **overrides):
    """A flat, uniformly habitable world, so placement is about the rules."""
    grid = Grid(width, height, CONFIG.radius_km)
    shape = (height, width)
    seasons = {str(i): {"temperature": np.full(shape, v)}
               for i, v in enumerate((9.0, 16.0, 23.0, 15.0))}
    climate = SimpleNamespace(
        temp_annual=np.full(shape, 16.0), temp_coldest=np.full(shape, 5.0),
        temp_warmest=np.full(shape, 25.0), precip_annual=np.full(shape, 850.0),
        precip_wettest=np.full(shape, 1000.0),
        precip_driest=np.full(shape, 700.0), seasons=seasons)
    hydro = SimpleNamespace(
        max_slope=np.full(shape, 0.006), discharge_m3yr=np.full(shape, 2.0e8),
        drainage_km2=np.full(shape, 4000.0), water=np.zeros(shape, bool),
        tides=None)
    surface = SimpleNamespace(
        fertility=np.full(shape, 0.62), rockiness=np.full(shape, 0.18),
        drainage=np.full(shape, 0.70), soil_depth_m=np.full(shape, 1.8))
    config = replace(CONFIG, width=width, height=height, **overrides)
    return grid, config, shape, climate, hydro, surface


def run(anchors=(), **overrides):
    grid, config, shape, climate, hydro, surface = world(**overrides)
    civilization = Civilization(
        grid, config, np.full(shape, 250.0), np.ones(shape, bool), climate,
        hydro, np.full(shape, BIOME_INDEX["temperate_grass"], np.int16),
        np.zeros(shape), np.full(shape, 1.0), surface=surface,
        resources=SimpleNamespace(
            development_potential=np.zeros(shape),
            prospectivity=np.zeros(shape),
            primary_id=np.zeros(shape, np.int16)),
        anchors=list(anchors))
    return civilization.run()


def town_anchors(count, width=48, stride=7):
    """Places the author put on the map, as the canvas hands them over."""
    return [{"index": (3 + (i * stride) // width) * width + (i * stride) % width,
             "tier": "secondary", "name": f"Ours {i}", "pinned": True}
            for i in range(count)]


def settlements(result):
    return (len(result.cradles), len(result.secondary), len(result.towns))


def test_placing_towns_does_not_add_to_the_worlds_own_count():
    """The bug the tester hit. Thirty drawn towns earned thirty more.

    A pinned town already filled a second-tier slot rather than adding one.
    The third tier took `n_towns` whole regardless, so every place the author
    put on the map was a place the world then built beside.
    """
    plain = run(n_cradles=3, n_secondary=8, n_towns=40)
    placed = run(anchors=town_anchors(12), n_cradles=3, n_secondary=8, n_towns=40)
    total_plain = sum(settlements(plain))
    total_placed = sum(settlements(placed))
    assert total_placed <= total_plain, (
        f"placing 12 towns grew the world from {total_plain} settlements to "
        f"{total_placed}; the author asked for where, not for more")


def test_every_town_the_author_placed_is_in_the_world():
    """Displacing the world's own is only half of it; theirs have to be kept."""
    anchors = town_anchors(10)
    result = run(anchors=anchors, n_cradles=3, n_secondary=8, n_towns=40)
    kept = {row.get("pinned_name") for row in result.secondary}
    for anchor in anchors:
        assert anchor["name"] in kept, anchor["name"]


def test_the_counts_can_be_taken_down_to_only_what_was_placed():
    """"These are all the towns" has to be sayable.

    Setting the three tiers to nothing leaves the anchors, because they are
    added before any budget is spent -- so a world of exactly the author's
    own places is reachable through ordinary settings.
    """
    anchors = town_anchors(6)
    result = run(anchors=anchors, n_cradles=1, n_secondary=0, n_towns=0,
                 settled_landmass_min_km2=5.0e7)
    cradles, secondary, towns = settlements(result)
    assert towns == 0
    assert secondary == len(anchors), (
        f"{secondary} second-tier centres for {len(anchors)} placed towns")
    assert cradles <= 1


def test_an_unplaced_world_is_untouched_by_the_rule():
    """No anchors, no change: the fix must not quietly thin every world that
    never placed anything."""
    before = settlements(run(n_cradles=4, n_secondary=10, n_towns=50))
    assert before[0] >= 1 and before[1] >= 1 and before[2] >= 1


# ---------------------------------------------------------------------------
# Saying "these are all of them" without hunting through 329 settings
# ---------------------------------------------------------------------------

def test_the_import_interview_offers_the_choice_in_words():
    """The three counts were always settings. Finding them was the problem.

    A tester asked whether the simulated places could be turned off at all,
    which they could -- on the Advanced sheet, among hundreds of fields, by
    an author who already knew the three names to look for.
    """
    from world import import_interview as ii

    interview = ii.build_interview("land-water", {"readable": False})
    question = next(row for row in interview["questions"]
                    if row["id"] == "settlement_fill")
    options = {row["id"]: row["settings"] for row in question["options"]}
    assert options["keep"] == {}, "the default still changes nothing"
    # Fewer, and none, as ordinary settings -- so they show on the Advanced
    # sheet, ride in a recipe, and can be edited by hand afterwards.
    assert options["sparse"]["n_towns"] < CONFIG.n_towns
    assert options["mine_only"]["n_towns"] == 0
    assert options["mine_only"]["n_secondary"] == 0
    # And the one centre per substantial landmass goes with them, or "none"
    # would still scatter a city across every continent.
    assert options["mine_only"]["settled_landmass_min_km2"] > CONFIG.settled_landmass_min_km2

    resolved = ii.resolve_answers({"settlement_fill": "mine_only"}, interview)
    assert resolved["settings"]["n_towns"] == 0
    assert "Only the places I placed" in resolved["lines"][0]


def test_choosing_none_leaves_a_world_of_exactly_the_authors_places():
    """The question's promise, measured against the simulation it drives."""
    from world import import_interview as ii

    interview = ii.build_interview("land-water", {"readable": False})
    settings = ii.resolve_answers(
        {"settlement_fill": "mine_only"}, interview)["settings"]
    anchors = town_anchors(8)
    result = run(anchors=anchors, n_cradles=1, **settings)
    assert len(result.towns) == 0
    assert len(result.secondary) == len(anchors)
    assert {row.get("pinned_name") for row in result.secondary} == {
        anchor["name"] for anchor in anchors}

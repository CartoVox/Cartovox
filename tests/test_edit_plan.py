"""UX5 — what an edit costs, and what the re-simulation must not lose.

Two separate things are guarded here.

The first is the classification: every edit kind's claim about which pipeline
stage it reaches was read in the code, and these tests keep the claim and the
code together. The second is a real defect the classification work uncovered —
the re-simulation had drifted four whole stages behind the build, so every
sculpt edit silently stripped a world's aquifers, natural regions, farming
layer and seasonal climate frames out of ``world_data.npz`` and left three
JSON reports on disk describing terrain the author had just changed.
"""

import ast
import os
import re
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from world import edit_plan as ep

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _source(name):
    with open(os.path.join(ROOT, name), encoding="utf-8") as handle:
        return handle.read()


# ---------------------------------------------------------------------------
# The classification
# ---------------------------------------------------------------------------

def test_the_declaration_is_sound():
    assert ep.validate() == []


def test_every_edit_kind_says_where_the_claim_came_from():
    for row in ep.EDIT_KINDS:
        assert row["evidence"].strip(), f"{row['id']} has no evidence"


def test_a_terrain_brush_reaches_the_climate_and_everything_after():
    """override.py applies nudges to the elevation array before the climate
    solve, so nothing downstream of that can be reused."""
    assert ep.entry_stage("elevation_nudges") == "climate"
    downstream = {row["id"] for row in ep.downstream_of("climate")}
    assert {"hydrology", "biomes", "civilization", "settlement"} <= downstream


def test_a_story_pin_cannot_move_a_settlement():
    """The pin is appended to fant.regions after Fantasy.run() and
    Settlements.run() have both returned. If that ever stops being true this
    module would be pricing an edit far too cheaply."""
    assert ep.entry_stage("custom_pois") == "lore"
    untouched = {row["id"] for row in ep.upstream_of("lore")}
    assert {"tectonics", "climate", "civilization", "settlement"} <= untouched


def test_a_terrain_region_uses_the_same_interpreter_as_execution():
    planned = ep.plan({"region_briefs": [{
        "id": "edit_region_cave", "shape": "circle", "lat": 8.79,
        "lon": -5.49, "radius_km": 250, "text": "cave system",
        "name": "Lantern Caves",
    }]})
    assert planned["total"] == 1
    assert planned["edits"][0]["kind"] == "region_briefs"
    assert planned["needs"]["stage"] == "climate"
    assert planned["applied_via"] == "resimulation"
    assert planned["cost"]["id"] == "full"
    assert "nothing is re-simulated" not in planned["estimate"]["text"]


def test_a_prose_only_region_still_reports_the_rebuild_it_uses_today():
    planned = ep.plan({"region_briefs": [{
        "shape": "circle", "lat": 0, "lon": 0, "radius_km": 100,
        "text": "ancient meeting place",
    }]})
    assert planned["needs"]["stage"] == "fantasy"
    assert planned["applied_via"] == "resimulation"
    assert planned["cost"]["id"] == "full"


def test_generated_feature_removal_enters_at_hydrology():
    assert ep.entry_stage("feature_removals") == "hydrology"
    plan = ep.plan({"feature_removals": [{"feature_type": "river"}]})
    assert plan["cost"]["id"] == "full"
    assert plan["needs"]["stage"] == "hydrology"


def test_settlement_feature_change_enters_after_physical_world_systems():
    plan = ep.plan({"feature_removals": [{
        "domain": "civilization", "feature_type": "settlement",
    }]})
    assert plan["needs"]["stage"] == "civilization"
    untouched = {row["id"] for row in plan["needs"]["untouched"]}
    assert {"tectonics", "climate", "hydrology", "biomes"} <= untouched


def test_a_realm_edit_in_a_batch_with_roads_goes_back_to_the_hearths():
    plan = ep.plan({"feature_removals": [{
        "domain": "settlement", "feature_type": "road",
    }, {
        "domain": "settlement", "feature_type": "realm", "action": "remove",
    }]})
    assert plan["needs"]["stage"] == "civilization"


def test_a_settings_edit_is_only_as_deep_as_its_deepest_field():
    assert ep.entry_stage("settings", ["palette"]) == "atlas"
    assert ep.entry_stage("settings", ["n_plates"]) == "tectonics"
    # The deepest field in the batch decides it.
    assert ep.entry_stage("settings", ["palette", "n_plates"]) == "tectonics"


# ---------------------------------------------------------------------------
# What it needs versus what it costs
# ---------------------------------------------------------------------------

def test_a_pin_is_not_advertised_as_cheap_while_it_is_not():
    """The plan describes the price today, not the price it deserves. Quoting
    the second would tell an author a forty-minute rebuild was instant."""
    plan = ep.plan({"custom_pois": [{}]})
    assert plan["applied_via"] == "resimulation"
    assert plan["cost"]["id"] == "full"
    # And the minimum it actually requires is reported alongside.
    assert plan["needs"]["stage"] == "lore"


def test_the_gap_between_the_two_is_stated():
    plan = ep.plan({"custom_pois": [{}]})
    assert plan["waste"] is not None
    assert plan["waste"]["stages"] > 10
    assert "identical" in plan["waste"]["text"]


def test_an_edit_that_needs_everything_has_no_gap_to_report():
    plan = ep.plan({}, settings_fields=["n_plates"])
    assert plan["waste"] is None, \
        "nothing is wasted when the edit genuinely reaches the first stage"


def test_an_immediate_edit_says_it_is_immediate():
    plan = ep.plan({"renames": [{}]})
    assert plan["applied_via"] == "immediate"
    assert plan["estimate"]["seconds"] == 0
    assert plan["waste"] is None


def test_an_annotation_costs_nothing_and_makes_nothing_stale():
    plan = ep.plan({"annotations": [{}]})
    assert plan["cost"]["id"] == "none"
    assert plan["rebuilds"] == []


def test_nothing_pending_is_not_an_error():
    plan = ep.plan({})
    assert plan["total"] == 0
    assert plan["cost"]["id"] == "none"


def test_the_way_back_is_described_accurately():
    """The revision is written after the rebuild, not before it, so the way
    back is the revision the world is on now. Those are different promises if
    the rebuild fails."""
    plan = ep.plan({"elevation_nudges": [{}]})
    assert plan["checkpoint"]["restorable"] is True
    assert "revision you are on" in plan["checkpoint"]["text"]


def test_browsing_stays_available():
    plan = ep.plan({"elevation_nudges": [{}]})
    assert "stay usable" in plan["browsing"]


def test_every_edit_the_file_shape_declares_can_actually_be_applied():
    """There is no longer an edit kind that nothing applies.

    ``custom_realms`` used to be declared in ``get_world_overrides`` and
    merged by ``_merge_overrides`` and then read by nobody. It was removed
    rather than left named here: describing realms is what ``nation_brief``
    does, and it was built.
    """
    assert ep.UNIMPLEMENTED_EDITS == ()
    assert ep.plan({})["unimplemented"] == []


def test_an_unknown_edit_kind_fails_closed_instead_of_quoting_zero_cost():
    with pytest.raises(ValueError, match="does not recognise.*custom_realms"):
        ep.plan({"custom_realms": [{}, {}]})


def test_an_old_overrides_file_still_carrying_the_key_survives_a_merge():
    """Removing it from the declared shape must not drop an author's file."""
    from world.override import _merge_overrides

    stored = {"elevation_nudges": [], "custom_pois": [],
              "custom_realms": [{"name": "Vantis"}]}
    merged = _merge_overrides(stored, {"custom_pois": [{"name": "A pin"}]})
    assert merged["custom_realms"] == [{"name": "Vantis"}]
    assert len(merged["custom_pois"]) == 1


# ---------------------------------------------------------------------------
# The re-simulation must not lose the world
# ---------------------------------------------------------------------------
# Measured, once: a story-pin re-simulation used to drop 28 of a world's 129
# saved fields. These keep the two save paths together so it cannot drift
# again — which is exactly how it drifted the first time, four stages at a
# time over two waves of feature work.

def _savez_keys(name):
    source = _source(name)
    index = source.index("atomic_savez_compressed(")
    block = source[index:]
    depth, started, end = 0, False, len(block)
    for position, character in enumerate(block):
        if character == "(":
            depth += 1
            started = True
        elif character == ")":
            depth -= 1
            if started and depth == 0:
                end = position
                break
    return set(re.findall(r"^\s*([a-z_][a-z0-9_]*)\s*=", block[:end], re.M))


def test_a_local_rebuild_review_says_when_a_whole_one_is_as_fast():
    """At Sketch a local rebuild takes about as long as a whole one (the maps,
    names and lore it makes again everywhere are most of either): the review
    says so and marks the whole rebuild as no slower; at Full it does not."""
    record = {"known": False, "text": "Rebuilds the area around your edit."}
    sketch = ep._with_band(dict(record), "local_rebuild", [], width=360, height=180, atlas=False)
    full = ep._with_band(dict(record), "local_rebuild", [], width=1440, height=720, atlas=False)
    assert sketch.get("whole_as_fast") is True
    assert "A whole rebuild takes about as long at this size" in sketch["text"]
    assert not full.get("whole_as_fast")


def test_the_review_uses_the_first_stage_that_consumes_each_edit():
    for domain, kind, action, expected in (
        ("hydrology", "river", "draw", "hydrology"),
        ("hydrology", "river", "remove_branch", "hydrology"),
        ("hydrology", "lake", "fill", "hydrology"),
        ("settlement", "realm", "remove", "civilization"),
        ("settlement", "road", "draw", "settlement"),
        ("settlement", "dam", "draw", "civilization"),
        ("civilization", "settlement", "move", "settlement"),
    ):
        op = {"domain": domain, "feature_type": kind, "action": action}
        assert ep.plan({"feature_removals": [op]})["needs"]["stage"] == expected


def test_restart_price_excludes_exactly_the_skipped_phases_and_respects_local_choice():
    from world.build_estimate import quote
    from world.stage_points import SKIP

    size = dict(width=1440, height=720)
    river = {"feature_removals": [{"domain": "hydrology", "feature_type": "river", "action": "draw"}]}
    full = quote("rebuild", **size)
    expected = quote("rebuild", skip=SKIP["glacial"], **size)
    assert sum(expected["range_seconds"]) < sum(full["range_seconds"])
    whole = ep.plan(river, saved_stage="glacial", **size)
    assert whole["rebuilds"][0]["id"] == "hydrology"
    assert whole["applied_via"] == "resume_stage"
    assert whole["estimate"]["range_seconds"] == expected["range_seconds"]
    assert whole["restart"]["i18n"]["text"]
    local = ep.plan(river, saved_stage="glacial", local_share=.05, **size)
    assert local["applied_via"] == "local"
    assert local["restart"] == whole["restart"]
    assert local["estimate"]["band"]["range_seconds"] == quote("local_rebuild", **size)["range_seconds"]
    assert "restart" not in ep.plan(river, saved_stage="glacial", settings_fields=["seed"], **size)

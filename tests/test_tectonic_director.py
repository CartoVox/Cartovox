"""The Tectonic Director: constrain causes, then measure what happened.

The line this suite defends is the one the item itself draws — *author-supplied
inputs to existing machinery, not a constraint solver*. So:

* margin requests resolve by arithmetic, and where two of them disagree that
  disagreement is reported rather than silently resolved;
* the conflict report is a measurement of the finished world's saved fields,
  and every verdict here is checked against fields built to produce it; and
* a world with no intent is bit-identical to one built before any of this
  existed, which is checked by hashing rather than by reading.
"""

import json
import math
import os

import numpy as np
import pytest

from world import tectonic_director as td
from world import tectonic_intent as ti


# ---------------------------------------------------------------------------
# Bearings
# ---------------------------------------------------------------------------

def test_a_bearing_is_a_compass_bearing_not_a_maths_angle():
    """Zero is north and ninety is east — what an author reading a map means."""
    assert ti.initial_bearing(0.0, 0.0, 0.0, 10.0) == pytest.approx(90.0)
    assert ti.initial_bearing(0.0, 0.0, 10.0, 0.0) == pytest.approx(0.0)
    assert ti.initial_bearing(0.0, 0.0, 0.0, -10.0) == pytest.approx(270.0)
    assert ti.initial_bearing(10.0, 0.0, 0.0, 0.0) == pytest.approx(180.0)


def test_a_bearing_crosses_the_seam_the_short_way():
    """179E to 179W is two degrees east, not three hundred and fifty-eight."""
    assert ti.initial_bearing(0.0, 179.0, 0.0, -179.0) == pytest.approx(90.0)


def test_a_bearing_to_the_same_point_is_not_a_crash():
    assert ti.initial_bearing(12.0, 34.0, 12.0, 34.0) == 0.0


# ---------------------------------------------------------------------------
# Margins resolve by arithmetic
# ---------------------------------------------------------------------------

WEST = {"id": "west", "name": "Westrim", "lat": 0.0, "lon": -20.0}
EAST = {"id": "east", "name": "Eastrim", "lat": 0.0, "lon": 20.0}


def _plates(*rows):
    return [ti._normalise_plate(row) for row in rows]


def test_converge_sends_each_plate_at_the_other():
    resolved = ti.resolve_margins(
        _plates(WEST, EAST),
        [{"id": "m", "between": ["west", "east"], "kind": "converge"}])
    assert resolved["bearings"]["west"] == pytest.approx(90.0, abs=0.5)
    assert resolved["bearings"]["east"] == pytest.approx(270.0, abs=0.5)
    assert resolved["problems"] == []


def test_diverge_is_converge_reversed():
    resolved = ti.resolve_margins(
        _plates(WEST, EAST),
        [{"id": "m", "between": ["west", "east"], "kind": "diverge"}])
    assert resolved["bearings"]["west"] == pytest.approx(270.0, abs=0.5)
    assert resolved["bearings"]["east"] == pytest.approx(90.0, abs=0.5)


def test_sliding_past_sends_them_along_the_margin_in_opposite_senses():
    resolved = ti.resolve_margins(
        _plates(WEST, EAST),
        [{"id": "m", "between": ["west", "east"], "kind": "transform"}])
    west = resolved["bearings"]["west"]
    east = resolved["bearings"]["east"]
    # The margin runs north-south between them, so they run north and south.
    assert ti._bearing_delta(west, 180.0) < 1.0
    assert ti._bearing_delta(east, 0.0) < 1.0
    assert ti._bearing_delta(west, east) == pytest.approx(180.0, abs=1.0)


def test_two_margins_on_one_plate_are_summed_and_the_residual_reported():
    """Picking one silently would hide that the author asked for two things."""
    south = {"id": "south", "name": "Southrim", "lat": -40.0, "lon": -20.0}
    resolved = ti.resolve_margins(
        _plates(WEST, EAST, south),
        [{"id": "m1", "between": ["west", "east"], "kind": "converge"},
         {"id": "m2", "between": ["west", "south"], "kind": "converge"}])
    # West is pulled east by one and south by the other; it ends up between.
    assert 90.0 < resolved["bearings"]["west"] < 180.0
    off = {row["margin"]: row["off_by_deg"]
           for row in resolved["requests"] if row["plate"] == "west"}
    assert off["m1"] > 0 and off["m2"] > 0
    assert off["m1"] == pytest.approx(off["m2"], abs=5.0), (
        "a symmetric pair of requests should be compromised symmetrically")


def test_exactly_opposed_requests_are_refused_rather_than_averaged_to_nothing():
    far = {"id": "far", "name": "Farrim", "lat": 0.0, "lon": 160.0}
    resolved = ti.resolve_margins(
        _plates(WEST, EAST, far),
        [{"id": "m1", "between": ["west", "east"], "kind": "converge"},
         {"id": "m2", "between": ["west", "east"], "kind": "diverge"}])
    assert "west" not in resolved["bearings"]
    problems = [row for row in resolved["problems"]
                if row.get("plate") == "west"]
    assert problems and problems[0]["severity"] == "impossible"
    assert "cancels" in problems[0]["message"]


def test_a_bearing_set_by_hand_overrules_a_margin_and_the_margin_is_told():
    plates = _plates({**WEST, "drift_bearing_deg": 270.0}, EAST)
    resolved = ti.resolve_margins(
        plates, [{"id": "m", "between": ["west", "east"], "kind": "converge"}])
    assert resolved["bearings"]["west"] == pytest.approx(270.0)
    clash = [row for row in resolved["problems"] if row.get("plate") == "west"]
    assert clash and clash[0]["off_by_deg"] == pytest.approx(180.0, abs=1.0)
    assert "set by hand" in clash[0]["message"]


def test_a_margin_naming_a_plate_that_is_not_placed_is_impossible():
    resolved = ti.resolve_margins(
        _plates(WEST), [{"id": "m", "between": ["west", "ghost"],
                         "kind": "converge"}])
    assert resolved["problems"][0]["severity"] == "impossible"
    assert "ghost" in resolved["problems"][0]["message"]


# ---------------------------------------------------------------------------
# The document
# ---------------------------------------------------------------------------

def test_normalising_derives_the_bearings_a_margin_implies():
    intent = ti.normalise({
        "plates": [WEST, EAST],
        "margins": [{"id": "m", "between": ["west", "east"],
                     "kind": "converge"}]})
    by_id = {plate["id"]: plate for plate in intent["plates"]}
    assert by_id["west"]["drift_bearing_deg"] == pytest.approx(90.0, abs=0.5)
    assert by_id["west"]["bearing_from_margins"] is True
    assert by_id["west"]["bearing_is_authored"] is False


def test_a_malformed_margin_loses_itself_not_the_document():
    intent = ti.normalise({
        "plates": [WEST, EAST],
        "margins": [
            {"id": "good", "between": ["west", "east"], "kind": "converge"},
            {"id": "same", "between": ["west", "west"], "kind": "converge"},
            {"id": "nonsense", "between": ["west", "east"], "kind": "wobble"},
            {"id": "short", "between": ["west"], "kind": "converge"},
        ]})
    assert [row["id"] for row in intent["margins"]] == ["good"]
    assert intent["skipped_records"] == 3
    assert intent["plates"], "the plates must survive a bad margin"


def test_hotspots_are_carried_and_bounded():
    intent = ti.normalise({
        "hotspots": [{"id": "h", "name": "Forge", "lat": -20, "lon": 60,
                      "chain_length": 400},
                     {"id": "i", "lat": 5, "lon": 5}]})
    assert intent["hotspots"][0]["chain_length"] == 24
    assert intent["hotspots"][1]["chain_length"] is None
    assert not ti.is_empty(intent), "a pinned hotspot is a real constraint"


def test_the_summary_counts_every_kind_and_names_the_clashes():
    intent = ti.normalise({
        "name": "Trial",
        "plates": [WEST, EAST, {"id": "s", "lat": -40, "lon": -70}],
        "cratons": [{"id": "c", "lat": 1, "lon": -19}],
        "margins": [{"id": "m1", "between": ["west", "east"], "kind": "converge"},
                    {"id": "m2", "between": ["west", "s"], "kind": "converge"}],
        "hotspots": [{"id": "h", "lat": 0, "lon": 100}]})
    summary = ti.describe(intent)
    assert "3 plate seeds" in summary
    assert "1 craton nucleus" in summary
    assert "2 margins" in summary
    assert "1 hotspot" in summary
    assert "could not be met as asked" in summary


# ---------------------------------------------------------------------------
# Before the run
# ---------------------------------------------------------------------------

def test_preflight_refuses_more_seeds_than_the_world_has_slots():
    """An author should not run a ten-minute simulation to learn this."""
    report = td.preflight(
        {"plates": [WEST, EAST, {"id": "third", "lat": 40, "lon": 100}]},
        n_plates=2)
    problems = [row for row in report["problems"]
                if "slot" in row.get("message", "")]
    assert problems and problems[0]["severity"] == "impossible"
    assert "3 plate seeds" in problems[0]["message"]
    assert "the last 1 would be dropped" in problems[0]["message"]


def test_preflight_warns_about_seeds_on_top_of_each_other():
    report = td.preflight({"plates": [
        {"id": "a", "lat": 0.0, "lon": 0.0},
        {"id": "b", "lat": 0.5, "lon": 0.5}]})
    problem = next(row for row in report["problems"]
                   if "swallow" in row["message"])
    assert problem["subjects"] == [
        {"kind": "plates", "id": "a"},
        {"kind": "plates", "id": "b"},
    ]


def test_preflight_names_map_subjects_for_margin_and_slot_conflicts():
    report = td.preflight({
        "plates": [WEST, EAST],
        "margins": [{"id": "close", "between": ["west", "missing"],
                     "kind": "converge"}],
    }, n_plates=1)
    by_message = report["problems"]
    margin = next(row for row in by_message if row.get("margin") == "close")
    slots = next(row for row in by_message if "only 1 slot" in row["message"])
    assert {(subject["kind"], subject["id"])
            for subject in margin["subjects"]} == {
        ("margins", "close")}
    assert slots["subjects"] == [{"kind": "plates", "id": "east"}]


def test_preflight_on_nothing_is_empty_and_quiet():
    report = td.preflight({})
    assert report["empty"] is True
    assert report["problems"] == []


def test_the_catalog_names_the_six_stages_the_item_sets_out():
    catalog = td.catalog()
    assert [stage["step"] for stage in catalog["stages"]] == [1, 2, 3, 4, 5, 6]
    assert [stage["id"] for stage in catalog["stages"]] == list(td.STAGE_IDS)
    for stage in catalog["stages"]:
        assert stage["honest_limit"], "every stage must state its own limit"
    assert {kind["id"] for kind in catalog["margin_kinds"]} == set(ti.MARGIN_KINDS)


# ---------------------------------------------------------------------------
# The conflict report, against fields built to produce each verdict
# ---------------------------------------------------------------------------

COLUMNS, ROWS = 64, 32
NONE, COLLIDE, SUBDUCT, ARC, RIFT, RIDGE, TRANSFORM = range(7)


def _synthetic_world(tmp_path, *, intent=None):
    """Four plates in vertical bands, so 0 and 2 provably never touch."""
    directory = tmp_path / "world_dir"
    directory.mkdir(exist_ok=True)
    plate_id = np.zeros((ROWS, COLUMNS), dtype=np.int16)
    for index, start in enumerate((0, 16, 32, 48)):
        plate_id[:, start:start + 16] = index

    boundary = np.zeros((ROWS, COLUMNS), dtype=np.int8)
    boundary[:, 15] = COLLIDE      # plate 0 against plate 1
    boundary[:, 31] = RIDGE        # plate 1 against plate 2
    boundary[:, 47] = TRANSFORM    # plate 2 against plate 3

    elevation = np.full((ROWS, COLUMNS), -3000.0, dtype=np.float32)
    continental = np.zeros((ROWS, COLUMNS), dtype=bool)
    # A shield that works: continental and above the datum.
    elevation[8:12, 4:8] = 600.0
    continental[6:14, 2:10] = True
    # A shield that drowned: continental but below the datum.
    elevation[20:24, 4:8] = -50.0
    continental[18:26, 2:10] = True
    # A volcanic edifice for a hotspot that took.
    elevation[16, 40] = 1400.0

    np.savez_compressed(
        str(directory / "world_data.npz"),
        elevation=elevation, plate_id=plate_id, boundary_type=boundary,
        continental_crust=continental, land=elevation > 0)
    if intent is not None:
        with open(directory / "tectonic_intent.json", "w", encoding="utf-8") as h:
            json.dump(intent, h)
    return str(directory)


def _at(row, column):
    """The lat/lon whose cell is exactly (row, column) on the synthetic grid."""
    return (90.0 - (row + 0.5) * 180.0 / ROWS,
            -180.0 + (column + 0.5) * 360.0 / COLUMNS)


def _find(report, subject, subject_id):
    for finding in report["findings"]:
        if finding["subject"] == subject and finding["id"] == subject_id:
            return finding
    raise AssertionError(
        f"no {subject} finding for {subject_id}: "
        f"{[(f['subject'], f['id']) for f in report['findings']]}")


def test_an_undirected_world_has_nothing_to_have_broken(tmp_path):
    report = td.audit(_synthetic_world(tmp_path))
    assert report["directed"] is False
    assert report["findings"] == []
    assert "not directed" in report["summary"]
    saved = report["tectonics"]
    assert saved["available"]
    assert saved["source"] == "saved_fields"
    assert [row["id"] for row in saved["plates"]] == [0, 1, 2, 3]
    assert sum(row["cells"] for row in saved["boundaries"]) > 0


def test_generated_tectonics_uses_recorded_motion_and_settings(tmp_path):
    world = _synthetic_world(tmp_path)
    provenance = {"plates": [{"id": 7, "angular_speed_deg_per_myr": 0.123}],
                  "boundaries": [{"type": "ridge", "cells": 12}],
                  "model_scope": {"kind": "single kinematic snapshot"}}
    (tmp_path / "world_dir" / "tectonic_provenance.json").write_text(json.dumps(provenance))
    (tmp_path / "world_dir" / "world_config.json").write_text('{"seed":42,"n_hotspots":3}')
    result = td.audit(world)["tectonics"]
    assert result["source"] == "provenance"
    assert result["plates"] == provenance["plates"]
    assert result["boundaries"] == provenance["boundaries"]
    assert result["settings"] == {"seed": 42, "n_hotspots": 3}


def test_no_saved_tectonics_does_not_invent_generated_plates(tmp_path):
    report = td.audit(str(tmp_path))["tectonics"]
    assert not report["available"]
    assert report["plates"] == report["boundaries"] == []


def test_a_craton_on_continental_land_is_satisfied(tmp_path):
    lat, lon = _at(10, 6)
    world = _synthetic_world(tmp_path)
    report = td.audit(world, ti.normalise(
        {"cratons": [{"id": "shield", "name": "The Old Shield",
                      "lat": lat, "lon": lon}]}))
    finding = _find(report, "craton", "shield")
    assert finding["verdict"] == "satisfied"
    assert finding["measured"]["continental_crust"] is True
    assert finding["measured"]["elevation_m"] == pytest.approx(600.0)


def test_a_drowned_craton_is_compromised_not_satisfied(tmp_path):
    """Continental crust under water is a shelf, not a shield."""
    lat, lon = _at(22, 6)
    report = td.audit(_synthetic_world(tmp_path), ti.normalise(
        {"cratons": [{"id": "sunk", "name": "Sunkshield",
                      "lat": lat, "lon": lon}]}))
    finding = _find(report, "craton", "sunk")
    assert finding["verdict"] == "compromised"
    assert "below sea level" in finding["message"]
    assert finding["remedy"]


def test_a_craton_that_landed_on_ocean_crust_is_impossible(tmp_path):
    lat, lon = _at(2, 40)
    report = td.audit(_synthetic_world(tmp_path), ti.normalise(
        {"cratons": [{"id": "lost", "name": "Lostshield",
                      "lat": lat, "lon": lon}]}))
    finding = _find(report, "craton", "lost")
    assert finding["verdict"] == "impossible"
    assert "oceanic crust" in finding["message"]
    assert "rescaled" in finding["message"], (
        "the report must name the mechanism that took it")


def test_a_plate_that_owns_its_own_seed_cell_is_satisfied(tmp_path):
    lat, lon = _at(10, 4)     # inside plate 0's band
    report = td.audit(_synthetic_world(tmp_path), ti.normalise(
        {"plates": [{"id": "first", "name": "Firstrim", "lat": lat, "lon": lon}]}))
    finding = _find(report, "plate", "first")
    assert finding["verdict"] == "satisfied"
    assert finding["measured"] == {"expected_plate": 0, "actual_plate": 0}


def test_a_plate_whose_ground_another_plate_took_is_compromised(tmp_path):
    lat, lon = _at(10, 40)    # inside plate 2's band, but pinned first
    report = td.audit(_synthetic_world(tmp_path), ti.normalise(
        {"plates": [{"id": "first", "name": "Firstrim", "lat": lat, "lon": lon}]}))
    finding = _find(report, "plate", "first")
    assert finding["verdict"] == "compromised"
    assert finding["measured"]["actual_plate"] == 2
    assert "Voronoi" in finding["message"]


def _two_plate_intent(kind, between=("a", "b")):
    """Three seeds, one per band, so intent order matches the plate ids.

    A pinned plate takes the id of its position in the intent, so the audit
    reads plate 0 for the first seed and plate 2 for the third. The margin can
    then name any pair — including one the bands keep apart.
    """
    names = ("a", "b", "c")
    plates = []
    for index, column in enumerate((4, 20, 36)):
        latitude, longitude = _at(10, column)
        plates.append({"id": names[index], "name": names[index].upper() + "rim",
                       "lat": latitude, "lon": longitude})
    return ti.normalise({
        "plates": plates,
        "margins": [{"id": "m", "name": "The Margin",
                     "between": list(between), "kind": kind}]})


def test_a_margin_that_came_out_as_asked_is_satisfied(tmp_path):
    """Plates 0 and 1 meet along a boundary the fields class as collision."""
    report = td.audit(_synthetic_world(tmp_path), _two_plate_intent("converge"))
    finding = _find(report, "margin", "m")
    assert finding["verdict"] == "satisfied"
    assert finding["measured"]["by_boundary"] == {"collide": ROWS}
    assert finding["measured"]["wanted_share"] == pytest.approx(1.0)


def test_a_margin_that_came_out_the_other_way_is_impossible(tmp_path):
    """The same contact, asked to diverge, is a collision — and says so."""
    report = td.audit(_synthetic_world(tmp_path), _two_plate_intent("diverge"))
    finding = _find(report, "margin", "m")
    assert finding["verdict"] == "impossible"
    assert "classified that boundary as collide" in finding["message"]
    assert finding["measured"]["wanted_share"] == pytest.approx(0.0)


def test_two_plates_that_never_meet_cannot_have_a_margin(tmp_path):
    """Plate 0 and plate 2 have plate 1 between them, by construction."""
    report = td.audit(_synthetic_world(tmp_path),
                      _two_plate_intent("converge", ("a", "c")))
    finding = _find(report, "margin", "m")
    assert finding["verdict"] == "impossible"
    assert "never meet" in finding["message"]
    assert finding["measured"]["contact_cells"] == 0


def test_a_margin_finding_supersedes_the_bearing_complaint_about_it(tmp_path):
    """When two plates never met, how far off their bearings were is noise."""
    intent = _two_plate_intent("converge", ("a", "c"))
    # Give one plate a hand-set bearing so a request problem definitely exists.
    intent["plates"][0]["drift_bearing_deg"] = 0.0
    intent["plates"][0]["bearing_is_authored"] = True
    intent["margin_report"] = ti.resolve_margins(
        intent["plates"], intent["margins"])
    report = td.audit(_synthetic_world(tmp_path), intent)
    assert any(f["subject"] == "margin" and f["verdict"] == "impossible"
               for f in report["findings"])
    assert not any(f["subject"] == "request" for f in report["findings"])


def test_an_outcome_that_arrived_anyway_settles_the_request(tmp_path):
    """"Your instruction was overruled" and "it happened regardless" are both
    true, and printing them side by side unreconciled reads as a contradiction."""
    intent = _two_plate_intent("converge")
    intent["plates"][0]["drift_bearing_deg"] = 270.0
    intent["plates"][0]["bearing_is_authored"] = True
    intent["margin_report"] = ti.resolve_margins(
        intent["plates"], intent["margins"])
    assert intent["margin_report"]["problems"], "the clash must exist first"

    report = td.audit(_synthetic_world(tmp_path), intent)
    request = _find(report, "request", "m")
    assert request["verdict"] == "satisfied"
    assert "came out as asked regardless" in request["message"]
    assert "remedy" not in request


def test_a_hotspot_that_built_something_is_satisfied(tmp_path):
    lat, lon = _at(16, 40)
    report = td.audit(_synthetic_world(tmp_path), ti.normalise(
        {"hotspots": [{"id": "h", "name": "The Forge", "lat": lat, "lon": lon}]}))
    finding = _find(report, "hotspot", "h")
    assert finding["verdict"] == "satisfied"
    assert finding["measured"]["relief_m"] > 4000.0


def test_a_hotspot_that_left_no_trace_is_impossible(tmp_path):
    lat, lon = _at(4, 56)     # flat abyssal plain
    report = td.audit(_synthetic_world(tmp_path), ti.normalise(
        {"hotspots": [{"id": "h", "name": "The Dud", "lat": lat, "lon": lon}]}))
    finding = _find(report, "hotspot", "h")
    assert finding["verdict"] == "impossible"
    assert "no trace" in finding["message"]


def test_findings_are_ordered_worst_first(tmp_path):
    lat_ok, lon_ok = _at(10, 6)
    lat_bad, lon_bad = _at(2, 40)
    report = td.audit(_synthetic_world(tmp_path), ti.normalise(
        {"cratons": [{"id": "ok", "lat": lat_ok, "lon": lon_ok},
                     {"id": "bad", "lat": lat_bad, "lon": lon_bad}]}))
    verdicts = [finding["verdict"] for finding in report["findings"]]
    assert verdicts[0] == "impossible"
    assert verdicts[-1] == "satisfied"


def test_the_summary_counts_and_refuses_to_call_an_unmet_request_a_fault(tmp_path):
    lat, lon = _at(2, 40)
    report = td.audit(_synthetic_world(tmp_path), ti.normalise(
        {"cratons": [{"id": "bad", "lat": lat, "lon": lon}]}))
    assert report["counts"] == {"satisfied": 0, "compromised": 0, "impossible": 1}
    assert "not a fault" in report["summary"]


def test_an_intent_saved_beside_the_world_is_found_without_being_passed(tmp_path):
    lat, lon = _at(10, 6)
    document = {"name": "Saved", "cratons": [{"id": "shield", "lat": lat,
                                              "lon": lon}]}
    world = _synthetic_world(tmp_path, intent=document)
    report = td.audit(world)
    assert report["directed"] is True
    assert report["name"] == "Saved"
    assert _find(report, "craton", "shield")["verdict"] == "satisfied"


def test_a_directed_world_with_no_archive_says_what_it_needs(tmp_path):
    bare = tmp_path / "bare"
    bare.mkdir()
    with pytest.raises(FileNotFoundError, match="world_data.npz"):
        td.audit(str(bare), ti.normalise({"cratons": [{"id": "c", "lat": 0,
                                                       "lon": 0}]}))


def test_boundary_names_match_the_solvers_own_codes():
    """`tectonics.py` owns these numbers; this suite must not guess them."""
    from world.tectonics import (NONE, COLLIDE, SUBDUCT, ARC, RIFT, RIDGE,
                                 TRANSFORM)
    for code, name in enumerate(td.BOUNDARY_NAMES):
        assert code == {"none": NONE, "collide": COLLIDE, "subduct": SUBDUCT,
                        "arc": ARC, "rift": RIFT, "ridge": RIDGE,
                        "transform": TRANSFORM}[name]


def test_every_margin_kind_names_boundaries_the_solver_can_produce():
    for kind, entry in ti.MARGIN_KINDS.items():
        assert entry["boundaries"], kind
        for name in entry["boundaries"]:
            assert name in td.BOUNDARY_NAMES, f"{kind} wants a boundary that "\
                "the solver never emits"


def test_contact_wraps_in_longitude_but_not_over_the_pole():
    plate_id = np.zeros((4, 8), dtype=np.int64)
    plate_id[:, 0] = 1          # a band at the seam
    plate_id[:, 7] = 2          # its neighbour on the far side of the seam
    contact = td._contact(plate_id, 1, 2)
    assert contact.sum() == 4, "longitude wraps, so these two touch"

    polar = np.zeros((4, 8), dtype=np.int64)
    polar[0] = 1                # the top row
    polar[3] = 2                # the bottom row
    assert td._contact(polar, 1, 2).sum() == 0, (
        "the north and south rows are not neighbours")


def test_a_clash_message_names_the_margin_it_is_about():
    """Two clashing margins produced two identical sentences.

    "this margin" is unambiguous when there is one; with two, an author reads
    the same line twice and cannot tell which is which.
    """
    south = {"id": "south", "name": "Southrim", "lat": -45.0, "lon": -75.0}
    resolved = ti.resolve_margins(
        _plates(WEST, EAST, south),
        [{"id": "m1", "name": "The Closing Sea",
          "between": ["west", "east"], "kind": "converge"},
         {"id": "m2", "name": "The Southern Reach",
          "between": ["west", "south"], "kind": "converge"}])
    messages = [row["message"] for row in resolved["problems"]]
    assert len(messages) == len(set(messages)), messages
    assert any("The Closing Sea" in row for row in messages)
    assert any("The Southern Reach" in row for row in messages)

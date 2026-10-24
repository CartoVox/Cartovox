"""The Build step's account of a brief, and the built world's report of it.

Before a build, one account says what the description will make, which of
the author's own values beat a phrase of it, and what will not be applied.
The finished world's report must agree: what the account used is not "Not
built", and what it said an earlier choice beats, or left unapplied, is.
"""
import json
from dataclasses import asdict

import pytest

from world.brief import compile_brief, read_thesis
from world.manifest import MANIFEST_NAME
from world.thesis_ledger import account, saved_ledger, saved_planet_profile

#: The tester's brief, in short: an ocean world of island chains and
#: seafaring cities, on a greenhouse planet, with Land coverage set by hand
#: on an earlier sheet, and two things CartoVox cannot or did not read.
TEXT = ("A hot greenhouse ocean world of scattered island chains, where seafaring "
        "cities feud under a monsoon sky. Two moons rise over the volcanic arc. "
        "The old songs of the people are proud and long.")
BRIEF = {"thesis": TEXT,
         "topology": {"archetype": "archipelago", "land_fraction": [0.26, 0.36]}}
PLANET = "greenhouse"


def _reading(**extra):
    return read_thesis(TEXT, BRIEF, touched=["brief-land"], planet_profile=PLANET, **extra)


def _items(ledger):
    return [item for row in ledger["rows"] for item in row["items"]]


def test_the_account_says_what_is_used_what_your_choices_beat_and_what_is_left():
    parts = _reading()["account"]
    assert set(parts) == {"used", "yours", "unresolved"}
    used = {item["field"]: item for item in parts["used"]}
    # The planet the description names is the one chosen: in place.
    assert used["planet.profile"]["state"] == "set"
    # Land coverage chosen by hand beats "ocean world": the author's own
    # value, said with the words it beats.
    land, = [item for item in parts["yours"] if item["field"] == "topology.land_fraction"]
    assert land["state"] == "manual"
    assert land["overrides"] == {"by": "brief", "current": "Balanced"}
    assert "ocean world" in land["clause"]
    states = {item["state"] for item in parts["unresolved"]}
    # Seafaring is offered and not applied; two moons are not modelled; the
    # last sentence is not understood.
    assert {"pending", "unsupported", "unread"} <= states
    assert any(item["field"] == "civilisation.maritime" for item in parts["unresolved"]
               if item["state"] == "pending")
    unread, = [item for item in parts["unresolved"] if item["state"] == "unread"]
    assert unread["clause"].startswith("The old songs")


def test_every_ledger_item_is_in_exactly_one_part():
    reading = _reading()
    items = _items(reading["ledger"])
    parts = account(reading["ledger"])
    assert sum(len(rows) for rows in parts.values()) == len(items)
    assert [item["state"] for item in parts["yours"]] == ["manual"] * len(parts["yours"])


def test_the_built_report_agrees_with_the_account_on_what_was_built():
    parts = _reading()["account"]
    # The build: the brief compiled with the planet, saved with its config.
    cfg, saved_brief, _messages = compile_brief(BRIEF, seed=7, expert_overrides={},
                                                planet_profile=PLANET)
    report = saved_ledger(saved_brief, [], asdict(cfg), PLANET)
    built = {(item.get("field"), item["label"]): item["state"] for item in _items(report)}
    for item in parts["used"]:
        assert built[(item["field"], item["label"])] in {"set", "checked", "approximate"}, item
    beaten = parts["yours"] + [item for item in parts["unresolved"] if item["state"] == "pending"]
    assert beaten
    for item in beaten:
        assert built[(item["field"], item["label"])] == "not_built", item
    # The planet the build was made on is part of the report's reading: read
    # without it, the planet Create showed as set read "Not built".
    assert built[("planet.profile", next(item["label"] for item in parts["used"]
                                          if item["field"] == "planet.profile"))] == "set"


def test_a_saved_world_names_the_planet_it_was_built_as(tmp_path):
    assert saved_planet_profile(str(tmp_path)) is None
    (tmp_path / MANIFEST_NAME).write_text(json.dumps({"revisions": [
        {"kind": "generation", "metadata": {"planet_profile": PLANET}},
        {"kind": "sculpt", "metadata": {}}]}))
    assert saved_planet_profile(str(tmp_path)) == PLANET
    # A chosen card records the planet it was searched under.
    (tmp_path / "candidate_promise.json").write_text(json.dumps(
        {"contract": {"planet_profile": "ice_age"}}))
    assert saved_planet_profile(str(tmp_path)) == "ice_age"


@pytest.mark.parametrize("profile", [None, PLANET])
def test_a_report_read_as_built_keeps_the_planet_cue_honest(profile):
    cfg, saved_brief, _messages = compile_brief(BRIEF, seed=7, planet_profile=profile)
    report = saved_ledger(saved_brief, [], asdict(cfg), profile)
    planet, = [item for item in _items(report) if item.get("field") == "planet.profile"]
    assert planet["state"] == ("set" if profile else "not_built")

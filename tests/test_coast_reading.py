"""One town, one distance to the sea, said the same way in every view.

A hands-on report (24 October 2026): Jarlefjordr was 106.5 km from the sea
with no port in Find places, "on the coast" with quays and surf in its
dossier, a 106.5 km approach in Travel and "Coast 29 km south" in
Settlement Studio. The 106.5 km is between cell centres (the town's cell and
the nearest sea cell's); the town's cell touches the sea. Every view now
states the one reading (world/coast_reading.py) with its basis.
"""

from __future__ import annotations

import json
from pathlib import Path

from tests.test_gazetteer import build_world
from world.coast_reading import cell_km, coast_reading
from world.gazetteer import build_gazetteer_entry


def test_the_reading_says_what_it_was_read_on():
    cell = cell_km(180, 6100.0)
    assert round(cell) == 106
    town = {"shore_distance_km": 0.0, "coast_distance_km": 106.5, "port": False}
    reading = coast_reading(town, cell)
    assert reading["text"] == "on the coast" and reading["distance_km"] == 0.0
    assert reading["summary"] == "on the coast, not a port"
    assert "cells are about 106 km across" in reading["basis"]
    inland = coast_reading({"shore_distance_km": 212.4, "port": False}, cell)
    assert inland["text"] == "212 km" and inland["summary"] == "212 km from the sea, not a port"
    assert coast_reading({"coast_distance_km": 106.5}, cell) is None


def _coastal_town(tmp_path: Path) -> Path:
    world = build_world(tmp_path)
    summary = json.loads((world / "world_summary.json").read_text())
    summary["towns"][0].update(port=False, coast_distance_km=106.5, shore_distance_km=0.0)
    (world / "world_summary.json").write_text(json.dumps(summary))
    return world


def test_the_dossier_find_places_travel_and_world_facts_agree(tmp_path):
    from world import place_finder
    from world.travel_inputs import travel_places
    from world.world_facts import world_facts

    world = _coastal_town(tmp_path)
    dossier = build_gazetteer_entry(str(world), "cities:t1")
    facts = {row["label"]: row for row in next(
        row for row in dossier["sections"] if row["id"] == "place")["facts"]}
    assert facts["To the sea"]["value"] == "on the coast"
    assert "the sea touches the town's cell" in facts["To the sea"]["note"]
    assert facts["Harbour"]["value"] == "no sheltered harbour of its own; not a port"
    # Not a port, so no quays, halyards or surf: the sea is near, not a waterfront.
    senses = " ".join(text for rows in dossier["senses"].values() for text in rows)
    assert "quay" not in senses.replace("no quay of its own", "") and "halyards" not in senses
    assert "salt on the wind" in senses

    finder = next(row for row in place_finder.catalog(str(world))["entries"] if row["id"] == "cities:t1")
    assert finder["facts"]["coast"] == 0.0 and finder["readings"]["coast"] == "on the coast"
    assert finder["facts"]["port"] is False

    place = next(row for row in travel_places(str(world))["places"] if row["id"] == "t1")
    assert place["coast"]["summary"] == "on the coast, not a port"

    table = next(table for section in world_facts(str(world))["sections"]
                 for table in section.get("tables") or [] if table["key"] == "settlements")
    row = next(row for row in table["rows"] if row["name"] == "Vale's End")
    assert row["coast_km"] == 0


def test_settlement_studio_is_given_the_same_reading_to_set_its_shore_beside(tmp_path):
    from professionalization_world import build_professionalization_world
    from world.settlement_context import settlement_context
    world = build_professionalization_world(tmp_path)
    summary = json.loads((world / "world_summary.json").read_text())
    summary["cradles"][0].update(port=False, shore_distance_km=0.0)
    (world / "world_summary.json").write_text(json.dumps(summary))
    evidence = settlement_context(str(world), world.name, "C1")["context"]["evidence"]
    assert evidence["world_coast"]["summary"] == "on the coast, not a port"
    assert evidence["world_coast"]["cell_km"] == round(evidence["grid_cell_km"]["north_south"])


def test_a_port_on_the_coast_keeps_its_waterfront(tmp_path):
    world = build_world(tmp_path)
    senses = build_gazetteer_entry(str(world), "cities:C1")["senses"]
    assert "gulls, surf, halyards" in senses["sound"]

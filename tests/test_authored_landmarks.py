"""A story pin is the author's place, in their words, and magic only if they say so.

A hands-on report (24 October 2026) placed a story pin "Lantern Observatory",
kind Observatory, with the author's own prose. Its dossier called it a
Place of power, read "Observatory (None theme)" and "150k km², about —
across", showed the prose twice (Origin and What happens) tagged Suggested,
and suggested a magical source and cost nobody had written.
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

from tests.test_gazetteer import build_world, _lat, _lon
from world.gazetteer import build_gazetteer_entry, build_gazetteer_index
from world.lore import LoreForge

PROSE = ("A stone observatory above the cloud forest. Navigators bring brass "
         "instruments here to compare lunar sightings before the monsoon voyages.")


def _pin(**extra):
    """A story pin as world/override.py adds it to the fantasy layer."""
    return {"name": "Lantern Observatory", "kind": "Observatory", "lat": _lat(20), "lon": _lon(24),
            "area_km2": 150000.0, "area_set": False, "magical": False,
            "why": "an author-placed story pin", "custom_lore": PROSE, **extra}


def _places(regions):
    forge = LoreForge(7, {}, SimpleNamespace(cradles=[]), None, SimpleNamespace(regions=regions),
                      None, {"planet": {"radius_km": 6371.0},
                             "generation_intent": {"magic_source": "biological", "magic_cost": "moderate"}})
    return forge._generate_places_of_power_lore()


def test_an_ordinary_pin_is_a_landmark_in_the_authors_words_once():
    generated = {"kind": "firelands", "name": "Firelands", "lat": -27.5, "lon": -14.5,
                 "area_km2": 100000.0, "radius_km": 178.0, "why": "open lava", "theme": "volcanic"}
    landmark, magic, power = _places([_pin(), _pin(name="The Ninth Lamp", magical=True), generated])

    assert landmark["magical"] is False and landmark["kind"] == "Observatory"
    assert landmark["origin_legend"] == PROSE
    assert landmark["field_status"]["origin_legend"] == "author"
    # Said once, and a size nobody chose is not a measurement.
    assert landmark["supernatural_phenomenon"] is None and landmark["extent_km2"] is None
    assert not any(value for key, value in landmark["system"].items() if key != "field_status")

    # A place of magic the author marked takes the world's magic, as suggestions.
    assert magic["magical"] is True and magic["origin_legend"] == PROSE
    assert magic["system"]["source"] == "biological: Observatory"
    assert magic["system"]["field_status"]["cost"] == "generated_suggestion"
    assert magic["supernatural_phenomenon"] is None

    # A generated place of power is as it was.
    assert power["extent_km2"] == 100000 and power["system"]["source"] == "biological: volcanic"
    assert power["origin_legend"] == power["supernatural_phenomenon"] == "open lava"


def _world_with_pin(tmp_path: Path, pin) -> Path:
    world = build_world(tmp_path)
    summary = json.loads((world / "world_summary.json").read_text())
    summary["places_of_power"] = [*summary["places_of_power"], pin]
    (world / "world_summary.json").write_text(json.dumps(summary))
    lore = json.loads((world / "world_lore.json").read_text())
    lore["places_of_power"] = [*lore["places_of_power"], _places([pin])[0]]
    (world / "world_lore.json").write_text(json.dumps(lore))
    return world


def test_the_dossier_reads_an_ordinary_landmark_cleanly(tmp_path):
    world = _world_with_pin(tmp_path, _pin())
    entry = next(row for row in build_gazetteer_index(str(world))["entries"]
                 if row["name"] == "Lantern Observatory")
    assert entry["kind_label"] == "Landmark"

    dossier = build_gazetteer_entry(str(world), entry["id"])
    assert dossier["kind_label"] == "Landmark"
    section = next(row for row in dossier["sections"] if row["id"] == "power")
    assert section["title"] == "The landmark"
    facts = {row["label"]: row for row in section["facts"]}
    values = [row["value"] for row in section["facts"]]
    assert facts["Kind"] == {"label": "Kind", "value": "Observatory", "status": "authored"}
    assert values.count(PROSE) == 1 and facts["In your words"]["status"] == "authored"
    assert "Footprint" not in facts
    assert not any("None" in value or "—" in value for value in values)
    assert not {"Source of power", "Cost", "Limit", "Magic in this world", "What happens"} & set(facts)
    # Nor does the story material ask a faith question of it.
    assert all(item.get("kind") != "faith" or "Lantern" not in str(item)
               for row in dossier["sections"] for item in row.get("items") or [])


def test_a_pin_marked_magical_keeps_the_worlds_magic_as_suggestions(tmp_path):
    world = _world_with_pin(tmp_path, _pin(magical=True))
    dossier = build_gazetteer_entry(str(world), "powers:P2")
    assert dossier["kind_label"] == "Place of power"
    facts = {row["label"]: row for row in next(row for row in dossier["sections"] if row["id"] == "power")["facts"]}
    assert facts["In your words"]["status"] == "authored"
    assert facts["Cost"]["status"] == "suggestion"
    assert "Footprint" not in facts


def test_a_generated_power_without_a_theme_or_radius_reads_cleanly(tmp_path):
    world = build_world(tmp_path)
    summary = json.loads((world / "world_summary.json").read_text())
    del summary["places_of_power"][0]["theme"], summary["places_of_power"][0]["radius_km"]
    (world / "world_summary.json").write_text(json.dumps(summary))
    facts = {row["label"]: row["value"] for row in
             next(row for row in build_gazetteer_entry(str(world), "powers:P1")["sections"]
                  if row["id"] == "power")["facts"]}
    assert facts["Kind"] == "feywood"
    # 8,000 km² is a circle about 101 km across.
    assert facts["Footprint"] == "8,000 km², about 101 km across"


def test_the_codex_page_of_a_landmark_asks_nothing_about_anomalies(tmp_path):
    from world.codex import _write_poi_file
    place = _places([_pin()])[0]
    _write_poi_file(str(tmp_path), place)
    page = (tmp_path / "Lantern Observatory.md").read_text()
    assert "**Landmark**: `Observatory`" in page and PROSE in page
    assert "Supernatural" not in page and "Estimated Span" not in page and "None" not in page

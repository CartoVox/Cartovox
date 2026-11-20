"""Phase 1.4 regressions for the generated Lands vault graph."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
import zipfile

import numpy as np

from world.codex import build_codex_vault, pack_codex_vault
from world.handbook import (measure_natural_region_links,
                            measure_realm_geography)
from world.sphere import Grid


def _region(identity: str, name: str, neighbours: list[str]) -> dict:
    return {
        "id": identity,
        "name": name,
        "label": "temperate plain",
        "landform": "plain",
        "character": "temperate",
        "naming_kind": "region",
        "area_km2": 12_500.0,
        "area_share": 0.25,
        "cells": 4,
        "centroid": {"latitude_deg": 12.0, "longitude_deg": -25.0},
        "elevation_m": {"min": 40.0, "median": 220.0, "max": 640.0},
        "relief_m": 180.0,
        "coast_distance_km": 90.0,
        "temperature_c": 17.5,
        "moisture_index": 0.7,
        "neighbours": neighbours,
        "isolated": False,
    }


def _lore() -> dict:
    realms = []
    for index in range(2):
        number = index + 1
        realms.append({
            "id": f"realm_{number}",
            "name": f"Realm {number}",
            "capital": f"Capital {number}",
            "culture_id": f"culture_{number}",
            "culture_name": f"Culture {number}",
            "government_type": "Council",
            "government_desc": "A measured suggestion.",
            "government_alternatives": [],
            "provenance": {"realm_owner_id": index},
            "ruler": {"name": None, "personality": None,
                      "secret_motive": None},
            "motto": None,
            "strategic_strength": "Holds its settled core.",
            "strategic_vulnerability": "Its frontier remains open.",
            "allies": [], "rivals": [], "disputes": [],
        })
    cultures = [{
        "id": f"culture_{index}", "name": f"Culture {index}",
        "archetype": "settlers", "primary_hearth": f"Capital {index}",
        "environment": "open country", "philosophy": "Attend to place.",
        "architecture": None, "attire": None, "diet": None,
        "taboos": None, "military": None, "burial": None,
    } for index in range(1, 3)]
    return {
        "world_name": "Linkworld", "realms": realms, "cultures": cultures,
        "religions": [], "places_of_power": [],
        "timeline": [{"era": "Present", "summary": "", "events": []}],
        "story_hooks": [], "trade": {}, "author_questions": [],
    }


def test_realm_measurement_reuses_the_mask_for_natural_region_overlap():
    grid = Grid(4, 2, 6100.0)
    land = np.ones((2, 4), dtype=bool)
    realm = np.array([[0, 0, 1, 1], [0, 1, 1, -1]], dtype=np.int16)
    region_map = np.array([[0, 0, 1, 1], [0, 0, 1, 1]], dtype=np.int16)
    regions = [
        _region("phys_0000", "Green Vale", ["phys_0001"]),
        _region("phys_0001", "High Scar", ["phys_0000"]),
    ]
    cradles = [{"row": 0, "col": 0}]
    secondary = [{"row": 0, "col": 2}]
    civ = SimpleNamespace(cradles=cradles, secondary=secondary)
    settle = SimpleNamespace(realm=realm, realm_seats=[*cradles, *secondary])
    hydro = SimpleNamespace(lake=np.zeros_like(land), rivers=[])

    geography = measure_realm_geography(
        grid, land, np.zeros_like(land, dtype=float), hydro, civ, settle,
        None, np.zeros_like(realm), {},
        physiographic_region=region_map, physiographic_regions=regions)

    assert set(geography) == {"C1", "C2"}
    assert [row["id"] for row in geography["C1"]["natural_regions"]] == [
        "phys_0000"]
    assert [row["id"] for row in geography["C2"]["natural_regions"]] == [
        "phys_0001", "phys_0000"]
    assert geography["C1"]["natural_regions"][0]["overlap_km2"] > 0

    links = measure_natural_region_links(
        region_map, regions, geography, cradles, secondary)
    assert [row["realm_id"] for row in links["phys_0000"]["realms"]] == [
        "C1", "C2"]
    assert links["phys_0000"]["settlements"] == [
        {"id": "C1", "kind": "capital"}]
    assert links["phys_0001"]["settlements"] == [
        {"id": "s1", "kind": "secondary_centre"}]


def test_codex_writes_a_bidirectional_lands_graph_and_preserves_author_notes(
        tmp_path: Path):
    regions = [
        _region("phys_0000", "Green Vale", ["phys_0001"]),
        _region("phys_0001", "High Scar", ["phys_0000"]),
    ]
    (tmp_path / "physiography.json").write_text(json.dumps({
        "schema_version": 1, "regions": regions,
    }), encoding="utf-8")
    author_page = tmp_path / "codex" / "notes" / "chapter-one.md"
    author_page.parent.mkdir(parents=True)
    author_page.write_text("Irreplaceable author prose.", encoding="utf-8")
    stats = {
        "names": {"cities": {"C1": "Capital 1", "C2": "Capital 2",
                              "s1": "Crossing"}},
        "cradles": [{"row": 0, "col": 0}, {"row": 0, "col": 1}],
        "secondary_centres": [{"row": 0, "col": 2}],
        "realm_geography": {
            "C1": {"natural_regions": [{"id": "phys_0000"}]},
            "C2": {"natural_regions": [{"id": "phys_0001"}]},
        },
        "natural_region_links": {
            "phys_0000": {
                "realms": [{"realm_id": "C1"}],
                "settlements": [{"id": "C1", "kind": "capital"}],
            },
            "phys_0001": {
                "realms": [{"realm_id": "C2"}],
                "settlements": [{"id": "s1", "kind": "secondary_centre"}],
            },
        },
    }

    build_codex_vault(str(tmp_path), _lore(), stats)
    build_codex_vault(str(tmp_path), _lore(), stats)
    zip_path = Path(pack_codex_vault(str(tmp_path)))

    lands = tmp_path / "codex" / "_generated" / "lands"
    pages = sorted(lands.glob("*.md"))
    assert len(pages) == len(regions)
    green = (lands / "Green Vale (phys_0000).md").read_text(encoding="utf-8")
    assert "[[lands/High Scar (phys_0001)|High Scar]]" in green
    assert "[[Realm 1]]" in green
    assert "[[Capital 1]]" in green

    realm = (tmp_path / "codex" / "_generated" / "realms" /
             "Realm 1.md").read_text(encoding="utf-8")
    capital = (tmp_path / "codex" / "_generated" / "cities" /
               "Capital 1.md").read_text(encoding="utf-8")
    overview = (tmp_path / "codex" / "_generated" /
                "Overview.md").read_text(encoding="utf-8")
    assert "[[lands/Green Vale (phys_0000)|Green Vale]]" in realm
    assert "[[lands/Green Vale (phys_0000)|Green Vale]]" in capital
    assert "**[[Lands]]**: 2 natural regions" in overview
    assert author_page.read_text(encoding="utf-8") == "Irreplaceable author prose."

    with zipfile.ZipFile(zip_path) as archive:
        names = set(archive.namelist())
    assert "Compendium/_generated/lands/Green Vale (phys_0000).md" in names
    assert "Compendium/notes/chapter-one.md" in names


def test_lore_only_rebuild_recovers_links_from_an_existing_saved_world(
        tmp_path: Path):
    regions = [
        _region("phys_0000", "Green Vale", ["phys_0001"]),
        _region("phys_0001", "High Scar", ["phys_0000"]),
    ]
    (tmp_path / "physiography.json").write_text(
        json.dumps({"regions": regions}), encoding="utf-8")
    np.savez_compressed(
        tmp_path / "world_data.npz",
        realm=np.array([[0, 1]], dtype=np.int16),
        physiographic_region=np.array([[0, 1]], dtype=np.int16),
    )
    stats = {
        "names": {"cities": {"C1": "Capital 1", "C2": "Capital 2"}},
        "cradles": [{"row": 0, "col": 0}, {"row": 0, "col": 1}],
        "secondary_centres": [],
        # This is the shape of a summary saved before Phase 1.4.
        "realm_geography": {
            "C1": {"biomes": []}, "C2": {"biomes": []},
        },
    }

    build_codex_vault(str(tmp_path), _lore(), stats)

    green = (tmp_path / "codex" / "_generated" / "lands" /
             "Green Vale (phys_0000).md").read_text(encoding="utf-8")
    realm = (tmp_path / "codex" / "_generated" / "realms" /
             "Realm 1.md").read_text(encoding="utf-8")
    capital = (tmp_path / "codex" / "_generated" / "cities" /
               "Capital 1.md").read_text(encoding="utf-8")
    assert "[[Realm 1]]" in green
    assert "[[Capital 1]]" in green
    assert "[[lands/Green Vale (phys_0000)|Green Vale]]" in realm
    assert "[[lands/Green Vale (phys_0000)|Green Vale]]" in capital


def test_compendium_land_reuses_bodies_but_follows_external_link_changes(tmp_path, monkeypatch):
    from world import codex

    regions = [
        _region("phys_0000", "Green Vale", ["phys_0001"]),
        _region("phys_0001", "High Scar", ["phys_0000"]),
        _region("phys_0002", "Quiet Wood", []),
    ]
    lore = _lore()
    stats = {"names": {"cities": {"C1": "Capital 1"}}}
    links = {"phys_0000": {"settlements": [{"id": "C1", "kind": "capital"}]}}
    presentation = {"detailed_realms": lore["realms"]}
    drawn = []
    original = codex._land_page_body

    def body(identity, *inputs):
        drawn.append(identity)
        return original(identity, *inputs)

    monkeypatch.setattr(codex, "_land_page_body", body)

    def draw(folder, cache):
        folder.mkdir(exist_ok=True)
        codex._write_land_files(str(folder), regions, codex._land_page_targets(regions),
                                lore, stats, presentation, links, publication_dir=cache)
        return {path.name: path.read_bytes() for path in folder.glob("*.md")}

    folder = tmp_path / "memo"
    before = draw(folder, tmp_path)
    assert drawn == ["phys_0000", "phys_0001", "phys_0002"]
    drawn.clear()
    assert draw(folder, tmp_path) == before
    assert drawn == []
    (folder / "High Scar (phys_0001).md").unlink()
    assert draw(folder, tmp_path) == before
    assert drawn == []

    regions[2]["area_km2"] = 600
    after = draw(folder, tmp_path)
    assert drawn == ["phys_0002"]
    assert after["Quiet Wood (phys_0002).md"] != before["Quiet Wood (phys_0002).md"]

    drawn.clear()
    stats["names"]["cities"]["C1"] = "Harbour Gate"
    regions[0]["name"] = "New Vale"
    after = draw(folder, tmp_path)
    assert drawn == ["phys_0000", "phys_0001"]
    assert b"[[Harbour Gate]]" in after["New Vale (phys_0000).md"]
    assert b"[[lands/New Vale (phys_0000)|New Vale]]" in after["High Scar (phys_0001).md"]
    expected = draw(tmp_path / "ordinary", None)
    assert {name: after[name] for name in expected} == expected

"""The writer's gazetteer answers for every named thing and never writes."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

import numpy as np
import pytest

from professionalization_world import build_professionalization_world
from studio_routes.world_read import dispatch_world_read_route
from world.endpoint_contract import endpoint_contracts
from world.gazetteer import (
    KIND_LABELS, STATUS_LABELS, build_gazetteer_entry, build_gazetteer_index,
    find_gazetteer_id, search_gazetteer,
)


WORLD_ID = "world_gazetteer"
H, W = 36, 72


def _lat(row: int) -> float:
    return 90.0 - (row + 0.5) * 180.0 / H


def _lon(col: int) -> float:
    return -180.0 + (col + 0.5) * 360.0 / W


def _write(path: Path, payload) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload), encoding="utf-8")


def _hashes(root: Path) -> dict[str, str]:
    """Every saved file but the derived caches (world/storage.py CACHE_DIRS), which a
    read may fill: the gazetteer keeps the world's measured geosites there."""
    from world.storage import classify_path
    return {
        path.relative_to(root).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in root.rglob("*")
        if path.is_file() and classify_path(path.relative_to(root).as_posix()) != "derived_cache"
    }


def _settlement(row: int, col: int, **extra) -> dict:
    base = {
        "row": row, "col": col, "lat": _lat(row), "lon": _lon(col), "port": False,
        "kind": "rain-fed agrarian heartland", "suitability": 0.9, "elevation_m": 120.0,
        "biome": "Temperate broadleaf forest", "temp_annual_c": 12.0, "temp_coldest_c": -2.0,
        "temp_warmest_c": 24.0, "precip_mm": 800.0, "aridity": 1.2, "drainage_km2": 5000.0,
        "coast_distance_km": 40.0, "shore_distance_km": 26.0, "coastal": True,
        "soil_fertility": 0.8, "primary_resource_id": 5,
    }
    base.update(extra)
    return base


def build_world(root: Path) -> Path:
    """A small world with one of everything the gazetteer reads."""
    world = root / WORLD_ID
    world.mkdir(parents=True)
    land = np.zeros((H, W), dtype=bool)
    land[6:30, 10:60] = True
    elevation = np.where(land, 300.0, -3000.0).astype(np.float32)
    elevation[12:16, 30:34] = 3200.0
    realm = np.full((H, W), -1, dtype=np.int32)
    realm[6:30, 10:35] = 0
    realm[6:30, 35:60] = 1
    fields = {
        "land": land, "elevation": elevation, "realm": realm,
        "biome_id": np.where(land, 12, 0).astype(np.int32),
        "temp_annual": np.full((H, W), 12.0, np.float32),
        "temp_coldest": np.full((H, W), -2.0, np.float32),
        "temp_warmest": np.full((H, W), 24.0, np.float32),
        "precip_annual": np.full((H, W), 800.0, np.float32),
        "aridity": np.full((H, W), 1.2, np.float32),
        "drainage_km2": np.full((H, W), 5000.0, np.float32),
        "suitability": np.where(land, 0.9, 0.0).astype(np.float32),
        "is_river": np.zeros((H, W), dtype=bool),
        "lake": np.zeros((H, W), dtype=bool),
        "wind_u": np.full((H, W), -4.0, np.float32),
        "wind_v": np.full((H, W), 1.0, np.float32),
        "tidal_range_m": np.full((H, W), 2.5, np.float32),
        "coastal_tidal_range_m": np.full((H, W), 2.5, np.float32),
        "physiographic_region": np.where(land, 0, -1).astype(np.int32),
    }
    half = (H // 2, W // 2)
    for season, temp, rain in (("midwinter", 1.0, 3.0), ("spring", 11.0, 2.0),
                               ("midsummer", 23.0, 1.0), ("autumn", 12.0, 2.0)):
        fields[f"season_{season}_temperature"] = np.full(half, temp, np.float32)
        fields[f"season_{season}_precip_raw"] = np.full(half, rain, np.float32)
        fields[f"season_{season}_wind_u"] = np.full(half, -4.0, np.float32)
        fields[f"season_{season}_wind_v"] = np.full(half, 1.0, np.float32)
    fields["lake_id"] = np.full((H, W), -1, dtype=np.int32)
    fields["lake_id"][18, 40] = 0
    fields["lake"][18, 40] = True
    np.savez_compressed(world / "world_data.npz", **fields)
    _write(world / "world_config.json", {
        "config_schema_version": 12, "seed": 7, "width": W, "height": H,
        "radius_km": 6371.0, "axial_tilt_deg": 23.4, "day_length_hours": 24.0,
        "year_length_days": 365.0, "moon_mass_lunar": 1.0, "moon_distance_km": 384400.0,
        "moon_orbital_period_days": 27.3, "moon_inclination_deg": 5.1,
        "biome_vocabulary": "terran", "seasons": ["midwinter", "spring", "midsummer", "autumn"],
    })
    capital = _settlement(10, 20, port=True, coast_distance_km=12.0, shore_distance_km=0.0, primary=True)
    second = _settlement(10, 45, port=True, coast_distance_km=20.0, shore_distance_km=0.0)
    town = _settlement(20, 22)
    summary = {
        "world_name": "Testland",
        "planet": {"radius_km": 6371.0, "axial_tilt_deg": 23.4, "day_length_hours": 24.0,
                   "year_length_local_days": 365.0, "land_fraction": 0.3, "land_area_km2": 1.5e8,
                   "gravity_ms2": 9.8, "tides": {"enabled": True, "semidiurnal_period_hours": 12.4,
                                                 "spring_to_neap_range_ratio": 1.3}},
        "classification": {"name": "Habitable terrestrial", "summary": "Rocky, wet, breathable."},
        "landmasses": [{"rank": 1, "area_km2": 4.0e7, "centroid": "0.0°N 5.0°W",
                        "lat_range": [-60.0, 60.0], "extent_km": 9000.0, "max_elev_m": 3200.0,
                        "mean_elev_m": 400.0, "mean_temp_c": 12.0, "mean_precip_mm": 800.0}],
        "mountain_ranges": [{"rank": 1, "length_km": 900.0, "area_km2": 200000.0,
                             "max_elev_m": 3200.0, "mean_elev_m": 2100.0,
                             "centroid": "20.0°N 20.0°W", "origin": "continental collision"}],
        "rivers": [{"rank": 1, "length_km": 1200.0, "basin_km2": 300000.0,
                    "discharge_m3s": 4200.0, "mouth": "37.5°N 77.5°W"}],
        "deserts": [{"rank": 1, "area_km2": 500000.0, "centroid": "10.0°S 60.0°E",
                     "cause": "rain shadow — 2,000 m of upwind relief", "precip_mm": 90.0}],
        "water_bodies": [{"row": 4, "col": 20, "kind": "sea", "area_km2": 2.5e7,
                          "length_km": 4000.0, "lat": _lat(4), "lon": _lon(20)}],
        "biome_areas": [{"biome": "Open ocean", "area_km2": 3.0e8},
                        {"biome": "Temperate broadleaf forest", "area_km2": 1.2e8}],
        "cradles": [capital], "secondary_centres": [second], "towns": [town],
        "passes": [{"row": 13, "col": 31, "elev_m": 2400.0, "climb_m": 1900.0, "realm": 0,
                    "range": "M1", "crossing": "dearer alternative",
                    "bypass_extra_cost": 0.42, "bypass_extra_length": 0.2},
                   {"row": 14, "col": 32, "elev_m": 1900.0, "climb_m": 900.0, "realm": 0,
                    "range": None}],
        "places_of_power": [{"kind": "feywood", "fantasy_id": 3, "name": "The Hollow",
                             "lat": _lat(22), "lon": _lon(40), "area_km2": 8000.0,
                             "radius_km": 50.0, "why": "old forest on old rock", "theme": "fey"}],
        "standing_water": {"nodes": [{"id": 0, "regime": "open_freshwater", "area_km2": 900.0,
                                      "hydrologically_open": True, "volume_km3": 40.0,
                                      "maximum_depth_m": 120.0, "residence_time_years": 3.5}]},
        "realm_geography": {
            "C1": {"rivers": ["The Long Water"], "ranges": ["The Teeth"], "deserts": [],
                   "lakes": 12, "powers": [], "biomes": [{"biome": "Temperate broadleaf forest", "share_pct": 70.0}],
                   "natural_regions": [{"id": "phys_0000", "name": "The Green Vale", "label": "temperate hills",
                                        "share_of_realm_pct": 80.0}]},
            "C2": {"rivers": [], "ranges": [], "deserts": ["The Dry"], "lakes": 0, "powers": ["The Hollow"],
                   "biomes": [], "natural_regions": []},
        },
        "natural_region_links": {"phys_0000": {"realms": [{"realm_id": "C1", "overlap_km2": 1.0e6}],
                                               "settlements": ["C1", "t1"]}},
        "generation_intent": {"magic_source": "geological", "magic_cost": "high"},
        "names": {
            "world": "Testland",
            "languages": {"C1": "oldtongue", "C2": "seatongue"},
            "continents": {"L1": "Greatland"},
            "waters": {"W1": "The Grey Sea"},
            "ranges": {"M1": "The Teeth"},
            "rivers": {"R1": "The Long Water"},
            "lakes": {"K1": "Stillmere"},
            "deserts": {"D1": "The Dry"},
            "cities": {"C1": "Highport", "s1": "Eastwatch", "t1": "Vale's End"},
            "realms": {"C1": "Kingdom of the Vale", "C2": "The Sea Compact"},
            "powers": {"P1": "The Hollow"},
            "demonyms": {"C1": "Valer", "C2": "Compactman"},
            "peoples": {"C1": "the Valers", "C2": "the Compact"},
            "cultures": {"C1": "The Valers", "C2": "The Compact"},
            "tongues": {"oldtongue": {"blurb": "Hard consonants.", "stress": "initial",
                                      "hearth_ids": ["C1"], "hearth_names": ["Highport"], "loans": []},
                        "seatongue": {"blurb": "Long vowels.", "stress": "final",
                                      "hearth_ids": ["s1"], "hearth_names": ["Eastwatch"], "loans": ["oldtongue"]}},
            "lake_sites": [{"row": 18, "col": 40, "name": "Stillmere", "area_km2": 900.0}],
            "water_sites": [{"row": 4, "col": 20, "name": "The Grey Sea", "kind": "sea",
                             "area_km2": 2.5e7, "lat": _lat(4), "lon": _lon(20)}],
            "ocean_sites": [],
            "etymology": {
                "cities": {"C1": {"name": "Highport", "kind": "city", "lang": "oldtongue",
                                  "roots": [{"form": "High", "meaning": "above"}, {"form": "Port", "meaning": "harbour"}],
                                  "gloss": "harbour above", "say": "HIGH-port", "ipa": "/haɪpɔːt/", "exonym": "Hyport"}},
                "ranges": {"M1": {"name": "The Teeth", "kind": "range", "lang": "oldtongue",
                                  "roots": [{"form": "Teeth", "meaning": "sharp stones"}], "gloss": "sharp stones"}},
                "physiography": {"phys_0000": {"name": "The Green Vale", "lang": "oldtongue",
                                               "roots": [{"form": "Vale", "meaning": "valley"}], "gloss": "green valley"}},
            },
        },
        "name_registry": {"records": [
            {"id": "cities:C1", "canonical": "Highport", "generated": "Highport", "status": "generated",
             "alternatives": [{"name": "Highwater"}, {"name": "Portmark"}],
             "conflicts": [{"name": "Hyport", "severity": "high"}]},
        ]},
    }
    _write(world / "world_summary.json", summary)
    _write(world / "world.json", {"id": WORLD_ID, "name": "Testland", "schema_version": 1})
    _write(world / "physiography.json", {"schema_version": 1, "regions": [
        {"id": "phys_0000", "name": "The Green Vale", "label": "temperate hills", "landform": "hills",
         "character": "temperate", "area_km2": 2.0e6, "area_share": 0.05, "landmass_km2": 4.0e7,
         "centroid": {"latitude_deg": _lat(15), "longitude_deg": _lon(22)}, "coast_distance_km": 120.0,
         "elevation_m": {"median": 300.0, "min": 10.0, "max": 900.0}, "relief_m": 600.0,
         "moisture_index": 1.1, "temperature_c": 12.0, "dominant_biome_id": 12, "dominant_bedrock_id": 1,
         "neighbours": ["phys_0001"], "isolated": False},
        {"id": "phys_0001", "name": "The Teeth Foot", "label": "temperate mountains", "landform": "mountains",
         "character": "temperate", "area_km2": 3.0e5, "area_share": 0.01, "landmass_km2": 4.0e7,
         "centroid": {"latitude_deg": _lat(14), "longitude_deg": _lon(32)}, "coast_distance_km": 300.0,
         "elevation_m": {"median": 2100.0, "min": 500.0, "max": 3200.0}, "relief_m": 2500.0,
         "moisture_index": 0.9, "temperature_c": 4.0, "dominant_biome_id": 8, "dominant_bedrock_id": 2,
         "neighbours": ["phys_0000"], "isolated": False},
    ]})
    _write(world / "aquifers.json", {"schema_version": 1, "aquifers": [
        {"id": "aq_0000", "area_km2": 400000.0, "centroid": {"latitude_deg": -10.0, "longitude_deg": 60.0},
         "depth_to_water_m": {"median": 40.0}, "renewable": False, "supports_arid_settlement": True},
    ]})
    _write(world / "domestication.json", {"schema_version": 1, "crops": [], "centres": []})
    _write(world / "city_plans" / "city_plans.json", {"schema_version": 1, "plans": [
        {"key": "C1", "name": "Highport", "file": "C1-highport.png", "path": "city_plans/C1-highport.png",
         "style": "rings", "radius_km": 2.5, "quarters": ["The Quay", "The Hill"], "why": "a harbour on a hill"},
    ]})
    (world / "city_plans" / "C1-highport.png").write_bytes(b"\x89PNG\r\n\x1a\n")
    _write(world / "world_features.geojson", {"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {"id": "road_1", "name": "The Vale Road", "type": "Road",
                                           "route_class": "trunk", "endpoints": ["C1", "t1"], "length_km": 640.0},
         "geometry": {"type": "LineString", "coordinates": [[_lon(20), _lat(10)], [_lon(22), _lat(20)]]}},
        {"type": "Feature", "properties": {"id": "sea_lane_1", "name": "The Grey Passage", "type": "Sea Lane",
                                           "route_class": "sea_lane", "endpoints": ["C1", "s1"], "length_km": 2600.0},
         "geometry": {"type": "LineString", "coordinates": [[_lon(20), _lat(10)], [_lon(20), _lat(6)], [_lon(45), _lat(10)]]}},
    ]})
    # Since 9c133580 the first map, search or history read of a world without
    # saved divisions fills them in and redraws its Compendium, so the lore
    # carries the fields every generated world gives codex.py: a resource's
    # use, and a place of power's location and extent.
    lore = {
        "schema_version": 3, "world_name": "Testland",
        "realms": [
            {"id": "realm_1", "name": "Kingdom of the Vale", "capital": "Highport", "culture_id": "culture_1",
             "culture_name": "The Valers", "government_type": "Kingdom", "government_desc": "Old law.",
             "ruler": {"name": "Queen Ash", "title": "Queen"}, "territory_share_pct": 4.0,
             "strategic_strength": "Holds [[Highport]].", "strategic_vulnerability": "One road.",
             "allies": [], "rivals": ["The Sea Compact"], "disputes": ["The Sea Compact: the strait"],
             "pressures": {"settlement_pattern": "rain-fed agrarian heartland", "annual_rainfall_mm": 800,
                           "coast_distance_km": 12},
             "government_alternatives": [{"type": "Harbour Compact", "description": "The quay rules.",
                                          "ruler_title": "First Harbourer"}],
             "provenance": {"realm_owner_id": 0, "seat": {"lat": _lat(10), "lon": _lon(20)}}},
            {"id": "realm_2", "name": "The Sea Compact", "capital": "Eastwatch", "culture_id": "culture_2",
             "culture_name": "The Compact", "government_type": "Compact", "government_desc": "Ships vote.",
             "allies": [], "rivals": ["Kingdom of the Vale"], "disputes": [],
             "provenance": {"realm_owner_id": 1, "seat": {"lat": _lat(10), "lon": _lon(45)}}},
        ],
        "cultures": [
            {"id": "culture_1", "name": "The Valers", "demonym": "Valer", "environment": "rain-fed agrarian heartland",
             "archetype": "hill farmers", "philosophy": "Keep the terraces.", "architecture": None,
             "attire": "wool", "diet": None, "taboos": None, "military": None, "burial": None,
             "primary_hearth": "Highport",
             "field_status": {"attire": "author_canon", "philosophy": "generated_suggestion"}},
            {"id": "culture_2", "name": "The Compact", "demonym": "Compactman", "environment": "trade port",
             "archetype": "sailors", "philosophy": "The sea decides.", "primary_hearth": "Eastwatch"},
        ],
        "religions": [{"id": "religion_1", "name": "Faith question for Kingdom of the Vale",
                       "sacred_site": "The Hollow", "author_question": "Who keeps the Hollow?"}],
        "trade": {"resources": [{"id": "r1", "name": "grain and wool", "category": "Staples", "location": "Highport",
                                 "use": "bread and cloth"}],
                  "routes": [{"id": "tr1", "name": "The Vale Road", "origin": "Highport", "destination": "Vale's End",
                              "goods_traded": "grain for timber", "major_hazard": "spring floods"}]},
        "timeline": [{"era": "Founding", "events": [
            {"year": "Year 1", "id": "e1", "event": "[[Highport]] is founded.", "participants": ["Highport"],
             "location": "Highport", "persistent_consequence": "The quay is older than the crown.",
             "canon_status": "author_canon"}]}],
        "story_hooks": [{"title": "The claim on Highport", "category": "Hearth", "synopsis": "Who holds [[Highport]]?",
                         "key_location": "Highport", "author_question": "Who?", "canon_status": "generated_suggestion"}],
        "places_of_power": [{"id": "poi_1", "name": "The Hollow", "kind": "feywood", "origin_legend": "old forest",
                             "location": "22.5°S, 22.5°E", "extent_km2": 8000,
                             "system": {"source": "geological: fey", "cost": "a memory"}}],
        "author_questions": [{"id": "q1", "realm_id": "realm_1", "realm_name": "Kingdom of the Vale",
                              "question": "Who shares the water at Highport?", "why_now": "Rain is 800 mm.",
                              "measured_evidence": [{"label": "Rain", "value": "800 mm"}],
                              "map_focus": {"name": "Highport"}, "related_entities": []}],
        "interpretation_alternatives": [],
    }
    _write(world / "world_lore.json", lore)
    codex = world / "codex" / "_generated"
    (codex / "cities").mkdir(parents=True)
    (codex / "cities" / "Highport.md").write_text("# Highport\n\nA quay on a hill.\n", encoding="utf-8")
    (codex / "realms").mkdir()
    (codex / "realms" / "Kingdom of the Vale.md").write_text("# Kingdom of the Vale\n", encoding="utf-8")
    (codex / "lands").mkdir()
    (codex / "lands" / "The Green Vale (phys_0000).md").write_text("# The Green Vale\n", encoding="utf-8")
    (codex / "Tongues.md").write_text("# Tongues\n", encoding="utf-8")
    (world / "handbooks").mkdir()
    (world / "handbooks" / "Kingdom of the Vale.md").write_text("# Handbook\n", encoding="utf-8")
    return world


@pytest.fixture
def world(tmp_path: Path) -> Path:
    return build_world(tmp_path)


def _dispatch(root: Path, suffix: str, query=None):
    return dispatch_world_read_route(
        f"/api/worlds/{WORLD_ID}/{suffix}", query=query or {}, worlds_root=str(root))


# --------------------------------------------------------------------------
# Index and search
# --------------------------------------------------------------------------

def test_index_lists_one_entry_per_named_thing_with_kinds_and_pages(world: Path):
    index = build_gazetteer_index(str(world))
    by_id = {row["id"]: row for row in index["entries"]}
    assert index["world"] == "Testland"
    assert {row["id"] for row in index["kinds"]} == {
        "world", "extremes", "cities", "realms", "cultures", "religions", "tongues", "continents", "lands",
        "ranges", "deserts", "biomes", "species", "rivers", "lakes", "waters", "powers",
        # The night sky's constellations (world/sky_lore.py).
        "sky",
    }
    assert by_id["cities:C1"]["subtitle"] == "Capital · Kingdom of the Vale · Temperate broadleaf forest"
    assert by_id["cities:C1"]["page"] == "codex/_generated/cities/Highport.md"
    assert by_id["cities:C1"]["rank"] == 0 and by_id["cities:t1"]["rank"] == 2
    # The town's realm comes from the saved realm field, not the summary.
    assert by_id["cities:t1"]["subtitle"].startswith("Town · Kingdom of the Vale")
    assert by_id["cities:s1"]["subtitle"].startswith("Regional centre · The Sea Compact")
    assert by_id["lands:phys_0000"]["page"] == "codex/_generated/lands/The Green Vale (phys_0000).md"
    assert by_id["realms:C1"]["lat"] == pytest.approx(_lat(10))
    assert by_id["ranges:M1"]["lat"] == pytest.approx(20.0) and by_id["ranges:M1"]["lon"] == pytest.approx(-20.0)
    assert by_id["biomes:12"]["name"] == "Temperate broadleaf forest"
    assert "hyport" in by_id["cities:C1"]["search"]
    assert index["statuses"] == STATUS_LABELS
    # Each entry is labelled by its kind, except a faith question the author
    # has not answered: the index and hover card name it as its page does;
    # and the night sky's own page among the constellations.
    assert all(row["kind_label"] == KIND_LABELS[row["kind"]] for row in index["entries"]
               if row["id"] not in ("religions:religion_1", "sky:overview"))
    assert by_id["religions:religion_1"]["kind_label"] == "Faith question"
    assert by_id["sky:overview"]["kind_label"] == "Night sky"


def test_author_species_links_its_dossier_to_the_map_and_host(world: Path):
    from world.search_index import build_index, search

    settings = world / "world_config.json"
    config = json.loads(settings.read_text())
    config["custom_species"] = [{
        "id": "author_tide_mistletoe", "name": "Tide mistletoe", "kind": "parasite", "domain": "land",
        "envelope": {"temp_annual": [8, 30]}, "note": "A blue plant of brackish ground.",
        "links": [{"relation": "host", "target": "mangrove"}],
    }]
    _write(settings, config)
    key = "species:author_tide_mistletoe"
    index = build_gazetteer_index(str(world))
    assert any(row["id"] == key and "brackish" in row["search"] for row in index["entries"])
    dossier = build_gazetteer_entry(str(world), key)
    assert dossier["name"] == "Tide mistletoe"
    assert dossier["species_map"] == "author_tide_mistletoe"
    assert any(row["id"] == "species:mangrove" for row in dossier["related"])
    host = build_gazetteer_entry(str(world), "species:mangrove")
    assert any(row["id"] == key for row in host["related"])
    hits = search(build_index(str(world.parent)), "tide mistletoe", kinds=["species"])
    assert hits["results"][0]["reference"] == key


def test_a_generated_faith_question_has_its_own_page(world: Path):
    index = build_gazetteer_index(str(world))
    entry = next(row for row in index["entries"] if row["id"] == "religions:religion_1")
    assert entry["subtitle"] == "faith question · unwritten"
    faith = build_gazetteer_entry(str(world), "religions:religion_1")
    assert faith["kind_label"] == "Faith question"
    # It stands at its holy site, the place of power of the same name.
    assert faith["location"] is not None
    assert _facts(faith, "faith")["The question"]["status"] == "prompt"
    tenets = _facts(faith, "tenets")
    assert tenets["Unwritten"]["status"] == "prompt" and "doctrine" in tenets["Unwritten"]["value"]
    assert set(_facts(faith, "sites")) == {"The Hollow"}
    followers = _facts(faith, "followers")
    assert set(followers) == {"Kingdom of the Vale"}
    assert followers["Kingdom of the Vale"]["value"].startswith("asked of this realm")
    related = {row["id"]: row for row in faith["related"]}
    assert {"powers:P1", "realms:C1"} <= set(related)
    # And the realm and the holy site link back to it.
    realm = build_gazetteer_entry(str(world), "realms:C1")
    assert "religions:religion_1" in {row["id"] for row in realm["related"]}
    power = build_gazetteer_entry(str(world), "powers:P1")
    assert "religions:religion_1" in {row["id"] for row in power["related"]}


def test_pointer_cards_come_with_the_index_without_building_dossiers(world: Path, monkeypatch):
    from world import gazetteer
    # A card is read from the summary and lore alone: no cell, no dossier.
    monkeypatch.setattr(gazetteer._World, "cell", lambda *args: pytest.fail("a card read a cell"))
    cards = gazetteer.build_gazetteer_cards(str(world))["cards"]
    realm = {row["label"]: row["value"] for row in cards["realms:C1"]["facts"]}
    assert set(realm) >= {"Territory"}
    assert "cities:C1" in cards and "cultures:culture_1" in cards
    faith = {row["label"]: row["value"] for row in cards["religions:religion_1"]["facts"]}
    assert faith == {"Asked of": "Kingdom of the Vale", "Holy site": "The Hollow"}
    # Kept as long as the index is.
    assert gazetteer.build_gazetteer_cards(str(world)) is gazetteer.build_gazetteer_cards(str(world))


def test_search_puts_prefix_matches_capitals_and_familiar_kinds_first(world: Path):
    index = build_gazetteer_index(str(world))
    names = [row["name"] for row in search_gazetteer(index, "the")["entries"]]
    assert names[:4] == ["The Sea Compact", "The Hollow", "The Long Water", "The Teeth"]
    assert names.index("The Teeth Foot") > names.index("The Teeth")  # natural regions come last among ties
    ports = search_gazetteer(index, "", kind="cities")
    assert [row["name"] for row in ports["entries"]] == ["Highport", "Eastwatch", "Vale's End"]
    assert search_gazetteer(index, "hyport")["entries"][0]["id"] == "cities:C1"
    waters = [row["id"] for row in search_gazetteer(index, "", group="waters")["entries"]]
    assert waters[0] == "rivers:R1" and {"waters:W1", "lakes:K1"} <= set(waters)
    limited = search_gazetteer(index, "", limit=2)
    assert limited["truncated"] is True and limited["total"] > 2


def test_bare_names_resolve_to_ids_and_phys_pages_to_lands(world: Path):
    assert find_gazetteer_id(str(world), "Highport") == "cities:C1"
    assert find_gazetteer_id(str(world), "kingdom of the vale") == "realms:C1"
    assert find_gazetteer_id(str(world), "The Green Vale (phys_0000)") == "lands:phys_0000"
    assert find_gazetteer_id(str(world), "Nowhere") is None
    assert find_gazetteer_id(str(world), "") is None


def test_index_cache_follows_the_saved_files(world: Path):
    first = build_gazetteer_index(str(world))
    assert build_gazetteer_index(str(world)) is first
    summary = json.loads((world / "world_summary.json").read_text(encoding="utf-8"))
    summary["names"]["cities"]["C1"] = "Renamed"
    (world / "world_summary.json").write_text(json.dumps(summary), encoding="utf-8")
    os.utime(world / "world_summary.json", ns=(1, 1))
    second = build_gazetteer_index(str(world))
    assert second is not first
    assert next(row for row in second["entries"] if row["id"] == "cities:C1")["name"] == "Renamed"


def test_index_cache_keeps_recently_reopened_worlds(tmp_path, monkeypatch):
    from collections import OrderedDict
    from world import gazetteer

    monkeypatch.setattr(gazetteer, "_INDEX_CACHE", OrderedDict())
    monkeypatch.setattr(gazetteer, "_INDEX_WORLDS", 2)
    first, second, third = [
        str(build_world(tmp_path / name).resolve()) for name in ("first", "second", "third")
    ]
    index = build_gazetteer_index(first)
    previous = build_gazetteer_index(second)
    assert build_gazetteer_index(first) is index
    build_gazetteer_index(third)
    assert list(gazetteer._INDEX_CACHE) == [first, third]
    assert build_gazetteer_index(second) == previous


# --------------------------------------------------------------------------
# Dossiers
# --------------------------------------------------------------------------

def _facts(dossier: dict, section_id: str) -> dict[str, dict]:
    section = next(row for row in dossier["sections"] if row["id"] == section_id)
    return {row["label"]: row for row in section["facts"]}


def test_settlement_faith_survives_authoring_and_inherits_again_when_cleared(world: Path):
    from world.codex import _write_city_files
    from world.lore_override import apply_lore_overrides, get_lore_overrides, save_lore_overrides
    from world.manuscript.characters import create_character, list_characters
    from world.search_index import build_index, search
    from world.vault_sync import plan_generated

    lore_path = world / "world_lore.json"
    base = json.loads(lore_path.read_text())
    summary = json.loads((world / "world_summary.json").read_text())
    base["realm_settlements"] = {"realm_1": [{"id": "C1", "name": "Highport"}]}
    base["religions"].append({"id": "religion_2", "name": "The Lantern Choir",
                              "follower_realm_ids": ["realm_1"]})
    generated = world / "codex" / "_generated" / "cities"
    page_path = generated / "Highport.md"

    def publish(faith):
        overrides = {"settlements": {"C1": {"faith": faith}}}
        save_lore_overrides(str(world), overrides)
        lore = apply_lore_overrides(base, get_lore_overrides(str(world)), summary["names"])
        _write(lore_path, lore)
        _write_city_files(str(generated), lore, summary, {"by_id": {}})
        dossier = build_gazetteer_entry(str(world), "cities:C1")
        index = build_index(str(world.parent), [WORLD_ID])
        return lore, dossier, index, page_path.read_text()

    def town_matches(index, faith):
        matches = search(index, faith)
        return any(row["title"] == "Highport" and row["kind"] == "settlement"
                   for row in matches["results"])

    inherited, dossier, index, page = publish("")
    faith = _facts(dossier, "place")["Faith"]
    assert (faith["value"], faith["status"]) == ("The Lantern Choir", "derived")
    assert town_matches(index, "Lantern Choir")
    assert not town_matches(index, "Faith question")
    assert "## Faith\n\nThe Lantern Choir" in page
    assert not inherited.get("settlements")
    assert not plan_generated("codex/cities/Highport.md", page, page, inherited, summary)["changes"]
    edited = page.replace("The Lantern Choir", "The Tide Mother")
    changes = plan_generated("codex/cities/Highport.md", page, edited, inherited, summary)["changes"]
    assert [(row["bucket"], row["key"], row["field"], row["new"]) for row in changes] == [
        ("settlements", "C1", "faith", "The Tide Mother")]

    _, dossier, index, page = publish(changes[0]["new"])
    faith = _facts(dossier, "written")["Faith"]
    assert (faith["value"], faith["status"]) == ("The Tide Mother", "authored")
    assert "Faith" not in _facts(dossier, "place")
    assert town_matches(index, "Tide Mother")
    assert not town_matches(index, "Lantern Choir")
    assert "## Faith\n\nThe Tide Mother" in page
    assert create_character(str(world), "Mara", {"home": "cities:C1"})["fields"]["faith"] == "The Tide Mother"

    base["religions"][-1]["name"] = "The Morning Choir"
    cleared, dossier, index, page = publish(" ")
    assert not cleared.get("settlements")
    assert _facts(dossier, "place")["Faith"]["value"] == "The Morning Choir"
    assert town_matches(index, "Morning Choir")
    assert not town_matches(index, "Tide Mother")
    assert "## Faith\n\nThe Morning Choir" in page
    assert create_character(str(world), "Tara", {"home": "highport"})["fields"]["faith"] == "The Morning Choir"
    assert create_character(
        str(world), "Eira", {"home": "Highport", "faith": "The Wind Court"},
    )["fields"]["faith"] == "The Wind Court"
    assert next(row for row in list_characters(str(world)) if row["id"] == "Mara")[
        "fields"]["faith"] == "The Tide Mother"


def test_settlement_dossier_gathers_place_name_people_roads_and_story(world: Path):
    before = _hashes(world)
    dossier = build_gazetteer_entry(str(world), "cities:C1")
    assert _hashes(world) == before
    assert dossier["name"] == "Highport" and dossier["kind_label"] == "Settlement"
    assert dossier["location"] == {"lat": round(_lat(10), 3), "lon": round(_lon(20), 3)}
    assert [row["id"] for row in dossier["sections"]][:2] == ["place", "name"]
    place = _facts(dossier, "place")
    assert place["Harbour"]["status"] == "derived"
    assert place["Quarters"]["value"] == "The Quay, The Hill" and place["Quarters"]["status"] == "suggestion"
    name = _facts(dossier, "name")
    assert name["Said"]["value"] == "HIGH-port · /haɪpɔːt/"
    assert name["Roots"]["value"] == "High “above” + Port “harbour”"
    assert name["Names it nearly had"]["value"] == "Highwater, Portmark"
    assert name["Sounds like"]["value"] == "Hyport (high)"
    assert dossier["pronunciation"]["gloss"] == "harbour above"
    people = _facts(dossier, "people")
    assert people["Realm"]["value"] == "Kingdom of the Vale"
    assert people["Ruler"]["value"] == "Queen Ash (Queen)" and people["Ruler"]["status"] == "suggestion"
    assert people["The people"]["value"] == "the Valers; one of them is a Valer"
    assert people["Tongue"]["value"].startswith("Oldtongue — Hard consonants.")
    assert people["Rivals"]["value"] == "The Sea Compact"
    # Roads first, then nearest; a road carries its measured length and pace.
    road = dossier["neighbours"][0]
    assert road["name"] == "Vale's End" and road["route"]["kind"] == "road"
    assert road["travel"][0] == {"mode": "foot", "label": "on foot", "days": 24, "distance_km": 640}
    lane = dossier["neighbours"][1]
    assert lane["name"] == "Eastwatch" and lane["route"]["kind"] == "sea lane"
    assert any(row["mode"] == "ship" and row["distance_km"] == 2600 for row in lane["travel"])
    assert all(row["mode"] != "ship" for row in road["travel"])
    kinds = {row["kind"]: row for row in dossier["landmarks"]}
    assert "ranges" in kinds and kinds["ranges"]["name"] == "The Teeth"
    story = next(row for row in dossier["sections"] if row["id"] == "story")
    by_kind = {}
    for item in story["items"]:
        by_kind.setdefault(item["kind"], []).append(item)
    assert by_kind["hook"][0]["title"] == "The claim on Highport"
    assert by_kind["question"][0]["evidence"] == "Rain: 800 mm"
    assert by_kind["event"][0]["status"] == "authored" and "Highport is founded." in by_kind["event"][0]["title"]
    assert by_kind["trade"][0]["text"] == "grain for timber; hazard: spring floods"
    assert by_kind["produce"][0]["title"] == "Suggested produce: grain and wool"
    assert {row["form"] for row in dossier["lexicon"]} == {"High", "Port", "Teeth", "Vale"}
    assert [row["path"] for row in dossier["pages"]] == [
        "codex/_generated/cities/Highport.md", "handbooks/Kingdom of the Vale.md"]
    assert dossier["figures"] == [{"path": "city_plans/C1-highport.png", "label": "Plan of Highport", "kind": "city plan"}]
    related = {row["id"]: row["relation"] for row in dossier["related"]}
    assert related["realms:C1"] == "held by" and related["tongues:oldtongue"] == "tongue"
    assert related["biomes:12"] == "biome"
    assert dossier["brief_markdown"].startswith("## Highport — settlement")
    assert "### Roads out" in dossier["brief_markdown"]
    assert dossier["caveats"]


def test_seasons_follow_the_saved_fields_and_the_local_hemisphere(world: Path):
    north = build_gazetteer_entry(str(world), "cities:C1")["seasons"]
    assert [row["id"] for row in north] == ["midwinter", "spring", "midsummer", "autumn"]
    assert north[0]["temperature_c"] == 1.0 and north[2]["temperature_c"] == 23.0
    assert north[0]["rain_mm"] == 300 and north[2]["rain_mm"] == 100  # 800 mm split 3:2:1:2
    assert north[2]["daylight_hours"] > north[0]["daylight_hours"]
    assert north[0]["local_label"] == "midwinter" and north[0]["wind_from"] == "ESE"
    assert "the rainy season" not in north[2]["notes"]
    south = build_gazetteer_entry(str(world), "deserts:D1")["seasons"]
    assert south[0]["local_label"] == "high summer" and south[2]["local_label"] == "deep winter"


def test_realm_dossier_lists_its_settlements_geography_and_alternatives(world: Path, monkeypatch):
    from world import hazard_maps
    monkeypatch.setattr(hazard_maps, "cell_hazards",
                        lambda *_: pytest.fail("Realm pages do not display a hazard reading"))
    dossier = build_gazetteer_entry(str(world), "realms:C1")
    realm = _facts(dossier, "realm")
    assert realm["Territory"]["value"] == "4.0% of the world's land outside lakes"
    assert realm["Strength"]["value"] == "Holds Highport."
    assert realm["Could be a Harbour Compact"]["status"] == "suggestion"
    geography = _facts(dossier, "geography")
    assert geography["Mountains"]["value"] == "The Teeth" and geography["Rivers"]["value"] == "The Long Water"
    settlements = _facts(dossier, "settlements")
    assert settlements["Recorded"]["value"] == "2 settlements, 1 of them ports"
    related = {row["id"]: row["relation"] for row in dossier["related"]}
    assert related["cities:C1"] == "capital · port" and related["cities:t1"] == "town"
    assert "cities:s1" not in related
    assert related["ranges:M1"] == "within reach" and related["lands:phys_0000"] == "80% of the realm"
    assert [row["path"] for row in dossier["pages"]] == [
        "codex/_generated/realms/Kingdom of the Vale.md", "handbooks/Kingdom of the Vale.md"]
    assert dossier["neighbours"][0]["name"] == "Vale's End"
    assert any(row["id"] == "story-capital" for row in dossier["sections"])
    # The capital's story material does not repeat what the realm's lists.
    stories = {row["id"]: {(item["kind"], str(item["title"])) for item in row["items"]}
               for row in dossier["sections"] if row["id"] in ("story", "story-capital")}
    assert not stories.get("story", set()) & stories["story-capital"]


def test_a_realm_page_carries_its_flag_and_asks_about_an_unwritten_ruler(world: Path):
    path = world / "world_summary.json"
    summary = json.loads(path.read_text())
    summary["flags"] = [{"id": "realm_1", "name": "Kingdom of the Vale",
                         "path": "flags/realm_1.svg", "png": "flags/realm_1.png"}]
    path.write_text(json.dumps(summary))
    (world / "flags").mkdir()
    (world / "flags" / "realm_1.svg").write_text('<svg xmlns="http://www.w3.org/2000/svg"/>')
    (world / "flags" / "realm_1.png").write_bytes(b"\x89PNG\r\n\x1a\n")
    dossier = build_gazetteer_entry(str(world), "realms:C1")
    flag = next(row for row in dossier["figures"] if row["kind"] == "flag")
    assert flag["path"] == "flags/realm_1.svg"
    assert flag["insert_path"] == "flags/realm_1.png"
    assert str(flag["label"]) == "Flag of Kingdom of the Vale"
    people = _facts(dossier, "people")
    assert people["Author prompt:"]["status"] == "prompt"
    assert people["Author prompt:"]["value"] == "What demeanor and private aim should this ruler carry?"


def test_realm_lake_area_is_saved_area_and_legacy_counts_are_not_guessed(world: Path):
    legacy = _facts(build_gazetteer_entry(str(world), "realms:C1"), "geography")
    assert legacy["Lakes"]["value"] == "12 mapped cells of standing water (area not recorded)"
    path = world / "world_summary.json"
    summary = json.loads(path.read_text())
    summary["realm_geography"]["C1"]["lake_area_km2"] = 1234.0
    path.write_text(json.dumps(summary))
    current = _facts(build_gazetteer_entry(str(world), "realms:C1"), "geography")
    assert current["Lakes"]["value"] == "1,234 km² of standing water"


def test_every_other_kind_answers_with_its_own_first_section(world: Path):
    expected = {
        "cultures:culture_1": ("culture", "The Valers"),
        "tongues:oldtongue": ("tongue", "Oldtongue"),
        "continents:L1": ("landmass", "Greatland"),
        "lands:phys_0000": ("region", "The Green Vale"),
        "ranges:M1": ("range", "The Teeth"),
        "deserts:D1": ("desert", "The Dry"),
        "biomes:12": ("biome", "Temperate broadleaf forest"),
        "rivers:R1": ("river", "The Long Water"),
        "lakes:K1": ("lake", "Stillmere"),
        "waters:W1": ("sea", "The Grey Sea"),
        "powers:P1": ("power", "The Hollow"),
        "world:world": ("planet", "Testland"),
    }
    for entry_id, (first, name) in expected.items():
        dossier = build_gazetteer_entry(str(world), entry_id)
        assert dossier["id"] == entry_id and dossier["name"] == name, entry_id
        assert dossier["sections"][0]["id"] == first, entry_id
        assert dossier["brief_markdown"].startswith(f"## {name} — "), entry_id
        assert set(dossier) >= {"seasons", "senses", "neighbours", "landmarks", "related", "pages", "caveats"}

    culture = _facts(build_gazetteer_entry(str(world), "cultures:culture_1"), "culture")
    assert culture["Attire"]["status"] == "authored" and culture["Outlook"]["status"] == "suggestion"
    assert culture["Unwritten"]["status"] == "prompt" and "architecture" in culture["Unwritten"]["value"]

    tongue = build_gazetteer_entry(str(world), "tongues:seatongue")
    assert _facts(tongue, "tongue")["Borrows from"]["value"] == "Oldtongue"
    assert _facts(tongue, "tongue")["Realms that speak it"]["value"] == "The Sea Compact"

    rng = build_gazetteer_entry(str(world), "ranges:M1")
    facts = _facts(rng, "range")
    assert facts["Origin"]["value"].startswith("continental collision — two continents")
    assert facts["Passes"]["value"].startswith("2,400 m pass (1,900 m climb)")
    # Whether another route avoids it is read from the saved pass, as measured.
    assert facts["Passes"]["value"].endswith(", an alternative crossing costs 42% more")
    assert "cheapest overland route round it" in facts["Passes"]["note"]
    assert facts["Snowline"]["status"] == "derived"
    assert {row["id"] for row in rng["related"]} >= {"realms:C1"}

    desert = _facts(build_gazetteer_entry(str(world), "deserts:D1"), "desert")
    assert desert["Water under it"]["value"].startswith("1 aquifers, 1 of them fossil water")
    assert desert["Oases"]["value"] == "groundwater here can carry a town"

    lake = _facts(build_gazetteer_entry(str(world), "lakes:K1"), "lake")
    assert lake["Kind"]["value"] == "open freshwater; has a recorded outlet"
    assert lake["Scenario residence estimate"]["value"] == "3.5 years"

    sea = build_gazetteer_entry(str(world), "waters:W1")
    assert _facts(sea, "sea")["Harbours on it"]["value"] == "Highport"
    assert _facts(sea, "sea")["Sea lanes"]["value"] == "The Grey Passage"

    power = _facts(build_gazetteer_entry(str(world), "powers:P1"), "power")
    assert power["Origin"]["value"] == "old forest" and power["Cost"]["value"] == "a memory"
    assert power["Magic in this world"]["status"] == "authored"

    continent = _facts(build_gazetteer_entry(str(world), "continents:L1"), "landmass")
    assert continent["Natural regions"]["value"].startswith("2: The Green Vale (temperate hills)")
    assert continent["Realms"]["value"] == "Kingdom of the Vale"

    biome = build_gazetteer_entry(str(world), "biomes:12")
    assert _facts(biome, "biome")["Trade goods"]["value"] == "timber and woodland herbs"
    assert _facts(biome, "biome")["Realms built on it"]["value"] == "Kingdom of the Vale (70%)"
    assert biome["senses"]["sight"]

    planet = build_gazetteer_entry(str(world), "world:world")
    assert _facts(planet, "counts")["Tongues"]["value"] == "Oldtongue, Seatongue"
    assert _facts(planet, "sky")["A month"]["status"] == "derived"


def test_a_moonless_world_dossier_keeps_no_lunar_months(world: Path):
    with_moon = _facts(build_gazetteer_entry(str(world), "world:world"), "sky")
    assert with_moon["Tides turn"]["value"] == "twice in 12.4 hours; spring tides 1.30× the neaps"
    config = json.loads((world / "world_config.json").read_text(encoding="utf-8"))
    config["moon_mass_lunar"] = 0.0
    _write(world / "world_config.json", config)
    # What the tide model saves for a moonless world: half a solar day, no ratio.
    summary = json.loads((world / "world_summary.json").read_text(encoding="utf-8"))
    summary["planet"]["tides"].update(semidiurnal_period_hours=12.0, spring_to_neap_range_ratio=None)
    _write(world / "world_summary.json", summary)
    sky = _facts(build_gazetteer_entry(str(world), "world:world"), "sky")
    assert "no moon" in sky["A month"]["value"] and "full moon" not in sky["A month"]["value"]
    assert sky["A month"]["status"] == "derived"
    for label in ("A week", "Calendar drift", "The moon", "Eclipses"):
        assert label not in sky, label
    assert sky["A day"] and sky["A year"]
    assert sky["Tides turn"]["value"] == \
        "twice in 12.0 hours, raised by the star alone, with no spring or neap tides"


def test_senses_are_prompts_that_follow_the_measurements(world: Path):
    senses = build_gazetteer_entry(str(world), "cities:C1")["senses"]
    assert "salt, weed and fish on the wind" in senses["smell"]
    assert any("frosts in the cold months" in text for text in senses["touch"])
    assert any("from the E" in text for text in senses["touch"])
    assert senses["living"]


def test_unknown_ids_are_refused_without_guessing(world: Path):
    for bad in ("", "cities", "cities:C9", "ranges:M2", "moons:1", "lands:../x", "biomes:99"):
        with pytest.raises(KeyError):
            build_gazetteer_entry(str(world), bad)


def test_the_compact_fixture_world_still_answers(tmp_path: Path):
    world = build_professionalization_world(tmp_path)
    index = build_gazetteer_index(str(world))
    assert {row["id"] for row in index["entries"]} >= {"world:world", "cities:C1", "realms:C1", "lands:land_0"}
    for row in index["entries"]:
        dossier = build_gazetteer_entry(str(world), row["id"])
        assert dossier["name"] and dossier["sections"], row["id"]


# --------------------------------------------------------------------------
# Routes
# --------------------------------------------------------------------------

def test_routes_serve_the_index_search_resolution_and_dossiers(tmp_path: Path):
    world = build_world(tmp_path)
    before = _hashes(world)
    index = _dispatch(tmp_path, "gazetteer")
    assert index.status == 200 and index.body["schema_version"] == 1
    assert any(row["id"] == "cities:C1" for row in index.body["entries"])
    search = _dispatch(tmp_path, "gazetteer", {"q": ["high"], "limit": ["5"]})
    assert search.status == 200 and search.body["entries"][0]["id"] == "cities:C1"
    group = _dispatch(tmp_path, "gazetteer", {"group": ["peoples"]})
    assert {row["group"] for row in group.body["entries"]} == {"peoples"}
    resolve = _dispatch(tmp_path, "gazetteer", {"resolve": ["Highport"]})
    assert resolve.body == {"name": "Highport", "id": "cities:C1"}
    entry = _dispatch(tmp_path, "gazetteer/entry", {"id": ["cities:C1"]})
    assert entry.status == 200 and entry.body["name"] == "Highport"
    assert entry.body["statuses"] == STATUS_LABELS
    missing = _dispatch(tmp_path, "gazetteer/entry", {"id": ["cities:C9"]})
    assert missing.status == 404 and "C9" in missing.body["error"]
    malformed = _dispatch(tmp_path, "gazetteer/entry", {"id": ["nope"]})
    assert malformed.status == 404
    empty = _dispatch(tmp_path, "gazetteer/entry")
    assert empty.status == 400
    assert _hashes(world) == before


def test_a_realm_page_parses_the_world_summary_once(tmp_path: Path, monkeypatch):
    """Its readers asked for world_summary.json five times, each parsing it
    again (a third of a page's time at Sketch); the route shares one."""
    from world import manifest
    build_world(tmp_path)
    plain = build_gazetteer_entry(str(tmp_path / WORLD_ID), "realms:C1")
    # The test world's summary is small; share it as a Sketch world's is.
    monkeypatch.setattr(manifest, "SHARED_READ_MIN_BYTES", 0)
    manifest._documents.clear()
    reads = []
    original = manifest.read_text
    monkeypatch.setattr(manifest, "read_text", lambda path, *args, **kwargs: (
        reads.append(os.path.basename(path)), original(path, *args, **kwargs))[1])
    entry = _dispatch(tmp_path, "gazetteer/entry", {"id": ["realms:C1"]})
    assert entry.status == 200 and entry.body["name"] == plain["name"]
    assert reads.count("world_summary.json") == 1
    manifest._documents.clear()


def test_gazetteer_routes_are_governed_read_only_contracts():
    rows = {row["id"]: row for row in endpoint_contracts()}
    for identity in ("GET /api/worlds/{world_id}/gazetteer",
                     "GET /api/worlds/{world_id}/gazetteer/entry"):
        assert rows[identity]["owner"]["service"] == "world.gazetteer"
        assert rows[identity]["side_effect"] in ("none", "read-only", "local-read")


def test_a_sea_crossed_by_a_lane_saved_in_parts_still_opens(world: Path):
    # A lane that crosses the seam is saved as a MultiLineString. Its middle
    # used to be read as a point, and every sea dossier on such a world failed.
    path = world / "world_features.geojson"
    features = json.loads(path.read_text(encoding="utf-8"))
    lane = next(f for f in features["features"] if f["properties"]["type"] == "Sea Lane")
    points = lane["geometry"]["coordinates"]
    lane["geometry"] = {"type": "MultiLineString", "coordinates": [points[:2], points[1:]]}
    path.write_text(json.dumps(features), encoding="utf-8")
    sea = build_gazetteer_entry(str(world), "waters:W1")
    assert _facts(sea, "sea")["Sea lanes"]["value"] == "The Grey Passage"


def test_a_tongue_offers_names_for_a_character_and_passes_over_taken_ones(world: Path):
    from world import gazetteer as gz
    from world.manuscript.characters import create_character
    names, label = gz._person_names(gz._World(str(world)), "vahlen")
    assert label == "Vahlen" and len(names) == 8
    assert all(row["name"] and row["say"] and row["meaning"] for row in names)
    assert len({row["name"] for row in names}) == 8
    # The same world gives the same names; one made a character page is not offered again.
    assert gz._person_names(gz._World(str(world)), "vahlen")[0] == names
    create_character(str(world), names[0]["name"], {"tongue": "Vahlen"})
    again, _ = gz._person_names(gz._World(str(world)), "vahlen")
    assert names[0]["name"] not in {row["name"] for row in again} and again[0] == names[1]
    # A tongue the naming engine does not know offers none.
    tongue = build_gazetteer_entry(str(world), "tongues:seatongue")
    assert tongue["person_names"] == [] and tongue["tongue_label"] == ""
    assert tongue["person_names_by_form"] is None
    # Its page shows a few names in each form, none of them another's.
    by_form = gz._person_names_by_form(gz._World(str(world)), "vahlen", again)
    assert by_form["marks"] and set(by_form["names"]) == {"feminine", "masculine", "neutral"}
    shown = [row["name"] for rows in by_form["names"].values() for row in rows]
    assert len(shown) == 12 and len(set(shown)) == 12
    assert not set(shown) & {row["name"] for row in again}
    assert all(by_form["endings"][form] for form in ("feminine", "masculine"))


def test_atlas_summary_bookkeeping_reuses_the_canonical_gazetteer_index(world):
    path = world / 'world_summary.json'
    summary = json.loads(path.read_text())
    before = build_gazetteer_index(str(world))
    summary['atlas_render'] = {'completed': 2}
    path.write_text(json.dumps(summary, indent=2))
    assert build_gazetteer_index(str(world)) is before
    summary['names']['world'] = 'Changed name'
    path.write_text(json.dumps(summary))
    assert build_gazetteer_index(str(world)) is not before


@pytest.mark.parametrize('identity', [7, None])
def test_lake_dossier_uses_identity_not_matching_area(world, identity):
    # Two equally large lakes: only the raster identity identifies this anchor.
    with np.load(world / 'world_data.npz') as archive:
        fields = {key: archive[key] for key in archive.files}
    fields['lake_id'] = np.full((H, W), -1, dtype=np.int32)
    if identity is not None:
        fields['lake_id'][18, 40] = identity
        fields['lake'][18, 40] = True
    np.savez_compressed(world / 'world_data.npz', **fields)
    summary = json.loads((world / 'world_summary.json').read_text())
    wrong = summary['standing_water']['nodes'][0]
    wrong.update(regime='closed_saline', maximum_depth_m=9999.)
    summary['standing_water']['nodes'].append(dict(
        wrong, id=7, regime='closed_fresh', maximum_depth_m=42.,
        hydrologically_open=False))
    _write(world / 'world_summary.json', summary)
    dossier = build_gazetteer_entry(str(world), 'lakes:K1')
    facts = _facts(dossier, 'lake')
    if identity is not None:
        assert '42' in facts['Depth']['value']
        assert 'closed fresh' in facts['Kind']['value']
        assert 'salt gathers' not in facts['Kind']['value']
        assert 'drains to the sea' not in facts['Kind']['value']
    else:
        assert 'Depth' not in facts and 'Kind' not in facts
        assert any('no unique saved lake identity' in text for text in dossier['caveats'])
    assert '9,999' not in json.dumps(dossier)


def test_current_description_uses_relative_strength_and_omits_missing_current():
    from types import SimpleNamespace
    from world.gazetteer import _climate_sections
    world = SimpleNamespace()
    cell = {'climate': {'current_east': .3, 'current_north': .4, 'current_speed': .5}}
    sections = _climate_sections(world, cell, None, None)
    text = json.dumps(sections)
    assert 'relative strength 0.50' in text
    assert 'not a measured speed' in text
    assert 'm/s' not in text
    empty = json.dumps(_climate_sections(world, {'climate': {}}, None, None))
    assert 'relative strength' not in empty


def test_an_ocean_reports_its_distance_from_land_and_a_sea_its_extent(world: Path, monkeypatch):
    from world import marine

    # The article needs the saved ice reading, never the global habitat map.
    monkeypatch.setattr(marine, "habitats_saved_world", lambda *_: pytest.fail("unused habitat map"))
    path = world / "world_summary.json"
    summary = json.loads(path.read_text(encoding="utf-8"))
    summary["names"]["oceans"] = {"O1": "The Cold Deep"}
    summary["names"]["ocean_sites"] = [{"row": 30, "col": 60, "name": "The Cold Deep",
                                        "shore_distance_km": 1820.0}]
    summary["water_bodies"] = [{"kind": "sea", "area_km2": 2.5e7, "length_km": 6784.0}]
    _write(path, summary)
    ocean = build_gazetteer_entry(str(world), "oceans:O1")
    facts = _facts(ocean, "sea")
    assert "Area" not in facts
    assert facts["Farthest from land"]["value"] == "1,820 km at its centre"
    assert "km²" not in ocean["brief_markdown"].split("\n")[0]
    sea = _facts(build_gazetteer_entry(str(world), "waters:W1"), "sea")
    assert sea["Greatest extent"]["value"] == "6,784 km" and "Shoreline" not in sea


def test_a_sea_lane_end_without_a_harbour_says_where_its_ships_load(world: Path):
    path = world / "world_summary.json"
    summary = json.loads(path.read_text(encoding="utf-8"))
    summary["secondary_centres"][0].update(port=False, coast_distance_km=93.0, shore_distance_km=79.0)
    _write(path, summary)
    place = _facts(build_gazetteer_entry(str(world), "cities:s1"), "place")
    # From the town's centre to the sea's edge, not to the nearest sea cell's centre.
    assert place["Harbour"]["value"] == (
        "no sheltered harbour of its own; its sea lane leaves from the coast about 79 km away")
    assert place["To the sea"]["value"] == "79 km"


def test_only_a_port_a_sea_lane_reaches_says_ships_call(world: Path):
    path = world / "world_summary.json"
    summary = json.loads(path.read_text(encoding="utf-8"))
    summary["towns"][0].update(port=True, coast_distance_km=30.0, shore_distance_km=0.0)
    _write(path, summary)
    # C1 ends the Grey Passage; the town is a port no lane reaches.
    assert _facts(build_gazetteer_entry(str(world), "cities:C1"), "place")["Harbour"]["value"] == (
        "a working port; ships call here")
    assert _facts(build_gazetteer_entry(str(world), "cities:t1"), "place")["Harbour"]["value"] == (
        "a sheltered harbour, but no recorded sea lane calls here")


def test_a_town_on_a_cell_that_touches_the_sea_is_on_the_coast(world: Path):
    """Cell centres put every port 33-69 km "to the sea"."""
    place = _facts(build_gazetteer_entry(str(world), "cities:C1"), "place")
    assert place["To the sea"]["value"] == "on the coast"


def test_a_biome_across_the_polar_line_from_its_own_climate_says_so():
    """Tundra drawn on a cell at 10.6 °C (an author's guide, or a world saved
    when biome smoothing still crossed the line); the dossier said Tundra
    beside a farming town's warmest month."""
    from world.gazetteer import _polar_line_note
    assert "past the 10 °C polar line" in _polar_line_note("Tundra", 10.6)
    assert _polar_line_note("Tundra", 10.6).startswith("drawn as tundra, though")
    assert "read as too cold to farm" in _polar_line_note("Tundra", 10.6)
    assert "no month here reaches 10 °C" in _polar_line_note("Temperate broadleaf forest", 9.9)
    assert _polar_line_note("Tundra", 6.0) == _polar_line_note("Boreal forest", 14.0) == ""
    assert _polar_line_note("Tundra", None) == ""


def test_the_founder_crops_are_the_cradles_package_not_the_towns_fields(world: Path):
    """A dossier listed a farming cradle's founder package as the town's
    "Crops": "fibre plant" at towns whose market had no fibre."""
    _write(world / "domestication.json", {
        "schema_version": 1,
        "crops": [{"id": "winter_cereal", "name": "Winter cereal"}, {"id": "fibre", "name": "Fibre plant"}],
        "centres": [{"id": "cradle_00", "row": 30, "column": 60,
                     "founder_crops": ["winter_cereal", "fibre"], "roles": ["staple", "fibre"]}]})
    archive = world / "world_data.npz"
    with np.load(archive) as saved:
        fields = {key: saved[key] for key in saved.files}
    fields["farming_potential"] = np.full((H, W), 0.5, np.float32)
    fields["farming_origin"] = np.zeros((H, W), np.int16)
    np.savez_compressed(archive, **fields)
    facts = _facts(build_gazetteer_entry(str(world), "cities:C1"), "livelihood")
    assert "Crops" not in facts
    assert facts["Founder crops"]["value"] == "winter cereal, fibre plant"
    assert "market" in facts["Founder crops"]["note"]
    # Where it is too cold to farm, the dossier says none of them ripens.
    path = world / "world_summary.json"
    summary = json.loads(path.read_text(encoding="utf-8"))
    summary["cradles"][0].update(temp_warmest_c=6.5, biome="Tundra")
    _write(path, summary)
    facts = _facts(build_gazetteer_entry(str(world), "cities:C1"), "livelihood")
    assert facts["Founder crops"]["value"] == "winter cereal, fibre plant — none ripens here; too cold to farm"
    # Past the line, but its only wet seasons are under 10 °C: the verdict
    # its kind was chosen on, which its market reads too.
    summary["cradles"][0].update(temp_warmest_c=12.5, biome="Temperate broadleaf forest",
                                 too_cold_to_farm=True)
    _write(path, summary)
    facts = _facts(build_gazetteer_entry(str(world), "cities:C1"), "livelihood")
    assert facts["Founder crops"]["value"] == ("winter cereal, fibre plant — none ripens here; "
                                               "too cold to farm in the seasons wet enough to grow in")
    summary["cradles"][0]["too_cold_to_farm"] = False
    _write(path, summary)
    facts = _facts(build_gazetteer_entry(str(world), "cities:C1"), "livelihood")
    assert facts["Founder crops"]["value"] == "winter cereal, fibre plant"
    # Too dry for a window, with no river or lake within reach to water
    # fields: the verdict its kind and market read.
    summary["cradles"][0]["too_dry_to_farm"] = True
    _write(path, summary)
    facts = _facts(build_gazetteer_entry(str(world), "cities:C1"), "livelihood")
    assert facts["Founder crops"]["value"] == (
        "winter cereal, fibre plant — none ripens here; too dry to farm, "
        "with no river, lake, oasis or spring near enough to water fields")


def test_summit_snow_comes_from_the_saved_climate_at_the_summit(world: Path):
    path = world / "world_summary.json"
    summary = json.loads(path.read_text(encoding="utf-8"))
    summary["mountain_ranges"][0]["summit"] = {"row": 14, "col": 32}
    _write(path, summary)
    facts = _facts(build_gazetteer_entry(str(world), "ranges:M1"), "range")
    assert "Snowline" not in facts
    assert facts["Summit snow"]["value"] == "the summit thaws in summer (warmest month 24.0 °C)"

    archive = world / "world_data.npz"
    with np.load(archive) as saved:
        fields = {key: saved[key] for key in saved.files}
    fields["temp_warmest"] = fields["temp_warmest"].copy()
    fields["temp_warmest"][14, 32] = -3.5
    np.savez_compressed(archive, **fields)
    facts = _facts(build_gazetteer_entry(str(world), "ranges:M1"), "range")
    assert facts["Summit snow"]["value"].startswith("snow and ice lie on the summit all year")


def test_a_river_ending_in_a_lake_names_the_lake_instead_of_a_mouth(world: Path):
    path = world / "world_summary.json"
    summary = json.loads(path.read_text(encoding="utf-8"))
    summary["rivers"][0].update(ends_in="lake", end_lake_id=12)
    summary["names"]["lake_sites"][0]["lake_id"] = 12
    _write(path, summary)
    facts = _facts(build_gazetteer_entry(str(world), "rivers:R1"), "river")
    assert "Mouth" not in facts and "Flow at the mouth" not in facts
    assert facts["Ends in"]["value"].startswith("Stillmere at ")
    assert facts["Flow into the lake"]["status"] == "derived"


def test_a_town_on_built_ground_says_what_its_drains_do(world: Path):
    """Described built ground (world/built_ground.py): the river under it in
    culverts and whether its drains overflow, on the town and on the river."""
    path = world / "world_summary.json"
    summary = json.loads(path.read_text(encoding="utf-8"))
    summary["built_ground"] = [{
        "id": 0, "cells": [20 * W + 23], "area_km2": 900.0, "capacity_m3s": 5600.0,
        "wettest_season": "midsummer", "wettest_load_m3s": 5720.0, "overflow_m3s": 120.0,
        "overflow_seasons": ["spring", "midsummer"], "urban_loss_m3yr": 1.0e8,
        "culverts": 1, "culvert_km": 12.0, "rivers": ["R1"]}]
    _write(path, summary)
    facts = _facts(build_gazetteer_entry(str(world), "cities:t1"), "place")
    assert facts["Drains"]["value"] == (
        "The Long Water runs under the town in culverts for about 12 km; its drains "
        "overflow in autumn and deep winter, by about 120 m³/s at the worst, and what "
        "they cannot carry runs along the streets down to its culvert")  # southern seasons
    assert facts["Drains"]["status"] == "derived"
    assert "Drains" not in _facts(build_gazetteer_entry(str(world), "cities:C1"), "place")
    river = _facts(build_gazetteer_entry(str(world), "rivers:R1"), "river")
    assert river["Under built ground"]["value"].startswith(
        "The Long Water runs under Vale's End in culverts")
    summary["built_ground"][0].update(rivers=[], culverts=0, drained_rivers=["R1"], mean_load_m3s=600.0)
    _write(path, summary)
    facts = _facts(build_gazetteer_entry(str(world), "cities:t1"), "place")
    assert facts["Drains"]["value"].startswith(
        "The Long Water sends part of its water through the drains of the town, about 600 m³/s on average; ")
    assert facts["Drains"]["value"].endswith("runs along the streets down to the river")
    summary["built_ground"][0].update(overflow_m3s=0.0, overflow_seasons=[], drained_rivers=[])
    _write(path, summary)
    facts = _facts(build_gazetteer_entry(str(world), "cities:t1"), "place")
    assert facts["Drains"]["value"] == (
        "Rain on the town runs off its streets into drains; its drains keep up even in deep winter")


def test_a_river_through_lakes_is_one_river_from_its_farthest_source(world: Path):
    """The saved row of a river that runs through a lake (world/river_courses):
    one name, its source, the lakes it crosses, and a tributary that ends in a
    lake says which river its water runs on as."""
    path = world / "world_summary.json"
    summary = json.loads(path.read_text(encoding="utf-8"))
    summary["names"]["lake_sites"][0]["lake_id"] = 12
    summary["names"]["rivers"]["R2"] = "Little Reed"
    summary["rivers"][0].update(source="12.0°N 4.0°E", through_lake_ids=[12, 40], traced_rivers=2)
    summary["rivers"].append({"rank": 2, "length_km": 300.0, "basin_km2": 20000.0,
                              "discharge_m3s": 40.0, "mouth": summary["rivers"][0]["mouth"],
                              "ends_in": "lake", "end_lake_id": 12, "flows_into": "R1"})
    _write(path, summary)
    entry = build_gazetteer_entry(str(world), "rivers:R1")
    facts = _facts(entry, "river")
    assert facts["Length"]["note"] == "from its farthest source, through the lakes it crosses"
    assert facts["Rises"]["value"].startswith("12.0")
    assert facts["Runs through"]["value"] == "Stillmere and 1 smaller lake"
    assert {"id": "lakes:K1", "name": "Stillmere", "kind": "lakes", "relation": "runs through"} \
        in entry["related"]
    tributary = build_gazetteer_entry(str(world), "rivers:R2")
    facts = _facts(tributary, "river")
    assert facts["Ends in"]["value"].startswith("Stillmere at ")
    assert facts["Drains on as"]["value"] == "The Long Water, of which it is a tributary"
    assert {"id": "rivers:R1", "name": "The Long Water", "kind": "rivers",
            "relation": "drains on as"} in tributary["related"]


def test_dossier_seasons_share_one_temperature_grid_until_the_archive_changes(world, monkeypatch):
    from world import seasonal_temperature
    from world.gazetteer import _World

    reader = _World(str(world))
    loads = []
    original = seasonal_temperature.season_temperature_grids

    def counted(data):
        loads.append(1)
        return original(data)

    monkeypatch.setattr(seasonal_temperature, "season_temperature_grids", counted)
    first = reader.seasonal(15, 0)
    assert first and reader.seasonal(15, 0) == first
    assert reader.seasonal(-15, 0)
    assert loads == [1]
    archive = world / "world_data.npz"
    other = world / "replacement.npz"
    other.write_bytes(archive.read_bytes())
    other.replace(archive)
    assert reader.seasonal(15, 0) == first
    assert loads == [1, 1]


def test_southern_rivers_and_senses_use_the_local_season_names(world: Path):
    from world.gazetteer import _World, _climate_sections, _senses
    cell = {"coordinates": {"cell_center_latitude": -30.0},
            "hydrology": {"river": True, "mean_discharge_m3s": 40.0,
                          "seasonal_discharge_m3s": {"midwinter": 90.0, "spring": 30.0,
                                                     "midsummer": 10.0, "autumn": 20.0}}}
    sections = _climate_sections(_World(str(world)), cell, -30.0, 10.0)
    flow = next(fact for section in sections for fact in section["facts"] if fact["label"] == "Flow")
    assert "highest in high summer" in flow["value"] and "lowest in deep winter" in flow["value"]
    sound = _senses(_World(str(world)), cell, {})["sound"]
    assert any("roars in high summer" in line for line in sound)


def test_travel_rows_use_each_recorded_way_and_never_an_impossible_one():
    from world.gazetteer import _travel_estimates
    road = {"kind": "road", "length_km": 3512.0}
    lane = {"kind": "sea lane", "length_km": 2945.0}
    both = {row["mode"]: row for row in _travel_estimates(2800.0, [lane, road])}
    assert both["foot"]["distance_km"] == 3512 and both["ship"]["distance_km"] == 2945
    assert "ship" not in {row["mode"] for row in _travel_estimates(500.0, [])}
    assert _travel_estimates(900.0, [], across_sea=True) == []
    assert {row["mode"] for row in _travel_estimates(900.0, [lane], across_sea=True)} == {"ship"}


def test_the_wild_crop_package_is_not_called_the_farming_a_place_can_do(world: Path):
    """The saved "farming potential" is the founder-crop package strength. As
    "Farming 5% potential — herding and gathering more than ploughing" it
    called rain-fed farming towns with good growing seasons herders."""
    archive = world / "world_data.npz"
    with np.load(archive) as saved:
        fields = {key: saved[key] for key in saved.files}
    fields["farming_potential"] = np.full((H, W), 0.05, np.float32)
    np.savez_compressed(archive, **fields)
    facts = _facts(build_gazetteer_entry(str(world), "cities:C1"), "livelihood")
    assert "Farming" not in facts
    assert facts["Wild crop package"]["value"] == "5% strength — few wild crops worth domesticating"
    assert "not how well fields grow" in facts["Wild crop package"]["note"]
    assert "herding" not in json.dumps(facts)


def test_a_realm_seated_in_other_country_than_its_culture_says_how_it_lives():
    """A frontier realm borrows a founding hearth's culture: a tundra realm of a
    river-valley people read only "river-valley farmers"."""
    from types import SimpleNamespace
    from world.gazetteer import _people_section
    culture = {"id": "culture_3", "name": "The Nurudari", "environment": "river-valley irrigation",
               "archetype": "river-valley farmers"}

    def culture_line(seat):
        world = SimpleNamespace(
            names={"realms": {"C9": "Suqunakhla"}},
            lore_realm_by_fid={"C9": {"culture_id": "culture_3",
                                      "pressures": {"settlement_pattern": seat}}},
            culture_by_id={"culture_3": culture})
        section, _related, _language = _people_section(world, "C9")
        return next(fact["value"] for fact in section["facts"] if fact["label"] == "Culture")

    assert culture_line("cold margin / hunting and herding") == (
        "The Nurudari — river-valley farmers; in this realm they live as "
        "hunters and herders of the cold margin")
    assert culture_line("river-valley irrigation") == "The Nurudari — river-valley farmers"


def test_a_tongue_page_holds_its_phrasebook_and_says_its_sound_changes(world: Path):
    """The tongue's page carries the phrasebook the dictionary export has,
    each phrase a message in the reader's language with the hearth named,
    and a daughter's sound changes as sentences whose "a vowel" is a
    message of its own rather than English inside a translated sentence."""
    from world.ui_text import sidecars
    path = world / "world_summary.json"
    summary = json.loads(path.read_text())
    summary["names"]["tongues"]["vahlen"] = {
        "label": "Low Vahlen", "blurb": "Soft.", "stress": "penultimate", "hearth_ids": ["C1"], "hearth_names": ["Highport"],
        "loans": [], "parent": "Oldtongue", "changes": ["s > z / V_V", "k > ch / _VC"]}
    path.write_text(json.dumps(summary))
    tongue = build_gazetteer_entry(str(world), "tongues:vahlen")
    assert tongue["name"] == "Low Vahlen"
    assert _facts(tongue, "tongue")["Descends from"]["value"] == "Oldtongue"
    changes = next(row for row in tongue["sections"] if row["id"] == "changes")
    assert changes["items"] == ["s becomes z between a vowel and a vowel.",
                                "k becomes ch before a vowel + a consonant."]
    said = sidecars(changes)["i18n"]["items"][1]
    assert said["key"] == "{from} becomes {to} before {before}."
    assert said["values"]["before"]["join"] == [{"key": "a vowel", "values": {}},
                                                {"key": "a consonant", "values": {}}]
    phrases = _facts(tongue, "phrasebook")
    assert "Welcome to Highport." in phrases and phrases["Hello."]["status"] == "suggestion"
    assert phrases["Welcome to Highport."]["value"].endswith("Highport.")
    welcome = next(row for row in sidecars(tongue)["sections"] if row["id"] == "phrasebook")
    keys = [row["i18n"]["label"]["key"] for row in welcome["facts"]]
    assert "Welcome to {place}." in keys and "Where is the road?" in keys


def test_page_edits_replace_displayed_fields_and_leave_other_entries_alone(world):
    from world.lore_override import get_lore_overrides, save_lore_overrides
    original = build_gazetteer_entry(str(world), "cities:C1")
    edit = build_gazetteer_entry(str(world), "cities:C1", editing=True)
    fields = edit["page_fields"]
    # Derived fields have semantic keys, independent of the interface language
    # and the position of other sections or facts.
    where = next(f for f in fields if f["group"] == "place" and f["label"] == "Where")
    sense = next(f for f in fields if f["group"] == "senses" and f["label"] == "sight")
    temperature = next(f for f in fields if f["group"] == "year" and "Temperature" in f["label"])
    overrides = get_lore_overrides(str(world))
    assert "dossier_pages" not in overrides
    overrides["dossier_pages"] = {"cities:C1": {
        "fields": {where["path"][-1]: "Under the cliffs", sense["path"][-1]: "Lamps at noon",
                   temperature["path"][-1]: -12.5},
        "connections": {original["related"][0]["id"]: None, "realms:C2": "Port of call"},
    }}
    save_lore_overrides(str(world), overrides)
    shown = build_gazetteer_entry(str(world), "cities:C1")
    assert "page_fields" not in shown
    facts = next(s["facts"] for s in shown["sections"] if s["id"] == "place")
    assert next(f for f in facts if f["label"] == "Where") == {
        "label": "Where", "value": "Under the cliffs", "status": "authored"}
    assert shown["senses"]["sight"][0] == "Lamps at noon"
    assert shown["seasons"][0]["temperature_c"] == -12.5
    assert original["related"][0]["id"] not in {r["id"] for r in shown["related"]}
    assert next(r for r in shown["related"] if r["id"] == "realms:C2")["relation"] == "Port of call"
    assert "Under the cliffs" in shown["brief_markdown"]
    assert "Under the cliffs" not in build_gazetteer_entry(str(world), "cities:s1")["brief_markdown"]
    overrides.pop("dossier_pages")
    save_lore_overrides(str(world), overrides)
    assert build_gazetteer_entry(str(world), "cities:C1") == original


def test_tongue_name_keeps_its_stable_id_and_reaches_the_speaking_realm(world):
    from world.lore_override import get_lore_overrides, reapply_to_world, save_lore_overrides
    mine = get_lore_overrides(str(world))
    mine["renames"]["tongues"] = {"oldtongue": "Harbour speech"}
    save_lore_overrides(str(world), mine)
    reapply_to_world(str(world))
    assert build_gazetteer_entry(str(world), "tongues:oldtongue")["name"] == "Harbour speech"
    assert next(r for r in build_gazetteer_index(str(world))["entries"]
                if r["id"] == "tongues:oldtongue")["name"] == "Harbour speech"
    realm = build_gazetteer_entry(str(world), "realms:C1")
    assert next(r for r in realm["related"] if r["id"] == "tongues:oldtongue")["name"] == "Harbour speech"


def test_invalid_page_fields_cannot_break_a_saved_dossier(world):
    from world.lore_override import save_lore_overrides
    for value in ([], {"cities:C1": {"fields": []}}, {"cities:C1": {"fields": {"a": []}}},
                  {"cities:C1": {"connections": {"realms:C1": False}}}):
        with pytest.raises(ValueError):
            save_lore_overrides(str(world), {"dossier_pages": value})


def test_edit_controls_have_messages_in_every_interface_language(world):
    from world.ui_text import keys, sidecars
    catalogs = Path(__file__).resolve().parents[1] / "web" / "locales"
    labels = set()
    for entry in ("cities:C1", "realms:C1", "tongues:oldtongue"):
        fields = build_gazetteer_entry(str(world), entry, editing=True)["page_fields"]
        labels.update(keys(sidecars([{k: row[k] for k in ("heading", "label")} for row in fields])))
    for code in ("en", "de", "es", "fr", "pl", "pt"):
        catalog = json.loads((catalogs / f"{code}.json").read_text())["messages"]
        assert not (labels - set(catalog)), sorted(labels - set(catalog))


def test_a_region_worlds_index_counts_what_its_region_holds(tmp_path):
    """The Compendium home page of a region world showed the hidden planet's
    map and its counts, 2,304 towns for a region of 60 (QA116S turn 5).
    Every located host entry says whether it lies in the region's window,
    each shelf counts what the region holds, and the planet's entries stay
    in the index for "Show the planet"."""
    from world import region_peoples as rp
    from world import region_worlds as rw
    from world.manifest import ensure_manifest, update_manifest
    world = build_world(tmp_path)
    ensure_manifest(str(world), world_id=WORLD_ID, seed=1, name="Test")
    update_manifest(str(world), {rw.MANIFEST_KEY: {
        "stage": "region", "region": "r559eb2f084", "level": "standard", "centre": [37.5, -77.5],
        "size": {"width_km": 400.0, "height_km": 400.0}}})
    path = rp.peoples_path(str(world), "r559eb2f084", "standard")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        json.dump({"name": "Vale March", "realms": [], "divisions": [],
                   "places": [{"id": "rt1", "name": "Highport", "class": "town", "realm": {"id": "C1", "index": 0},
                               "lat": 37.5, "lon": -77.5, "population": 900, "lore": ""}]}, handle)
    index = build_gazetteer_index(str(world))
    assert index["region"]["picture"] == f"/api/worlds/{WORLD_ID}/region-world/picture"
    kinds = {row["id"]: row for row in index["kinds"]}
    assert kinds["cities"]["count"] == 3 and kinds["cities"]["region_count"] == 1
    assert kinds["deserts"]["region_count"] == 0
    shown = {row["name"] for row in index["entries"] if row["kind"] in ("cities", "realms", "deserts")
             and row.get("in_region") is not False}
    assert shown == {"Highport", "Kingdom of the Vale"}


def test_dossier_route_lookup_keeps_legacy_endpoint_metadata_after_an_edit(tmp_path):
    from world.gazetteer import _World

    # An old feature may name its ends without recording a line geometry.
    props = {"type": "Road", "endpoints": ["C1", "s1"], "name": "First road"}
    path = tmp_path / "world_features.geojson"
    for name in ("First road", "Changed road"):
        props["name"] = name
        path.write_text(json.dumps({"features": [{"properties": props}]}))
        assert _World(str(tmp_path)).routes_by_endpoint["C1"][0]["name"] == name


def test_surface_dossiers_do_not_generate_the_underworld(world: Path, monkeypatch):
    from world import feature_routes, gazetteer

    calls = []
    monkeypatch.setattr(feature_routes, "routes_at_cell", lambda *a: calls.append(a) or [])
    monkeypatch.setattr(gazetteer, "_underworld_rows", lambda *a, **kw: calls.append(a) or [])
    for entry in ("realms:C1", "cities:C1"):
        build_gazetteer_entry(str(world), entry)
    assert not calls


def test_missing_geosites_are_read_alongside_the_first_place(world, monkeypatch):
    from threading import Event
    from world import gazetteer
    from world.geosite_specs import CACHE_DIR, CACHE_FILE

    started, reading_cell = Event(), Event()
    original = gazetteer._World.cell

    def sites(folder):
        started.set()
        assert reading_cell.wait(timeout=5)
        return []

    def cell(self, *a, **kw):
        reading_cell.set()
        assert started.wait(timeout=2)
        return original(self, *a, **kw)

    (world / CACHE_DIR / CACHE_FILE).unlink(missing_ok=True)
    monkeypatch.setattr(gazetteer, "_geosite_entries", sites)
    monkeypatch.setattr(gazetteer._World, "cell", cell)
    build_gazetteer_entry(str(world), "cities:C1")


def test_dossier_routes_and_faith_names_reuse_the_open_documents(tmp_path, monkeypatch):
    from test_transport_facts import example
    from world import gazetteer, manifest
    from world.lore_scope import world_faith_names
    from world.transport_facts import write_transport_source

    forge, _ = example()
    write_transport_source(tmp_path, forge.settle, forge.settle.g, forge.names)
    _write(tmp_path / "world_summary.json", {"names": forge.names})
    _write(tmp_path / "world_lore.json", {"religions": [{"name": "The Tide"}]})
    monkeypatch.setattr(manifest, "SHARED_READ_MIN_BYTES", 0)
    world = gazetteer._World(str(tmp_path))
    assert world.summary and world.lore
    original = manifest.read_text
    reads = []

    def record(path, *args, **kwargs):
        reads.append(os.path.basename(path))
        return original(path, *args, **kwargs)

    monkeypatch.setattr(manifest, "read_text", record)
    assert world.features == []
    assert world_faith_names(str(tmp_path)) == ["The Tide"]
    assert "world_summary.json" not in reads and "world_lore.json" not in reads


def test_a_world_whose_sun_never_moves_is_given_no_seasons(world: Path):
    path = world / "world_config.json"
    config = json.loads(path.read_text()) if path.exists() else {}
    path.write_text(json.dumps({**config, "illumination_mode": "fixed", "year_length_days": 1.0}))
    summary = json.loads((world / "world_summary.json").read_text())
    summary.setdefault("planet", {}).update(axial_tilt_deg=24.5, year_length_local_days=1.0)
    (world / "world_summary.json").write_text(json.dumps(summary))
    page = build_gazetteer_entry(str(world), "world:world")
    assert _facts(page, "planet")["Tilt"]["value"] == "24.5° — no seasons, as the sun never moves in the sky"
    sky = _facts(page, "sky")
    assert sky["A year"]["value"] == "1 local day" and "Sun at noon" not in sky


def test_a_place_under_a_sun_that_never_moves_has_one_year_and_no_summer(world: Path):
    """Its page listed a spring and an autumn of the same warmth and light,
    a river "highest in high summer" by the solver's rounding, and leaf-fall."""
    from world.gazetteer import _World, _climate_sections, _seasons, _senses
    path = world / "world_config.json"
    config = json.loads(path.read_text()) if path.is_file() else {}
    path.write_text(json.dumps({**config, "illumination_mode": "fixed"}))
    reader = _World(str(world))
    assert reader.still_sun
    cell = {"coordinates": {"cell_center_latitude": 15.0},
            "climate": {"temperature_coldest_c": 22.9, "temperature_warmest_c": 31.0},
            "ecology": {"biome": "Temperate broadleaf forest"},
            "hydrology": {"river": True, "mean_discharge_m3s": 40.0, "permafrost_fraction": 0.2,
                          "seasonal_discharge_m3s": {"midwinter": 41.0, "spring": 39.0,
                                                     "midsummer": 40.0, "autumn": 40.0}}}
    rows = _seasons(reader, 15.0, 0.0, cell)
    assert [(row["id"], row["label"]) for row in rows] == [("year", "All year")]
    facts = {fact["label"]: str(fact["value"]) for section in _climate_sections(reader, cell, 15.0, 0.0)
             for fact in section["facts"]}
    assert facts["Flow"] == "40 m³/s all year" and "Coldest and warmest months" not in facts
    said = " ".join(str(line) for lines in _senses(reader, cell, {}).values() for line in lines)
    assert "summer" not in said and "autumn" not in said and "oak and beech" in said


def test_a_flat_worlds_continent_states_only_what_its_record_holds(world: Path):
    """"from 0°N to 0°N" and "—, — of rain a year" stood on every continent."""
    from world.gazetteer import build_gazetteer_entry
    path = world / "world_summary.json"
    summary = json.loads(path.read_text())
    for key in ("lat_range", "mean_temp_c", "mean_precip_mm"):
        summary["landmasses"][0].pop(key, None)
    path.write_text(json.dumps(summary))
    facts = {fact["label"]: str(fact["value"]) for section in build_gazetteer_entry(str(world), "continents:L1")["sections"]
             for fact in section["facts"]}
    assert facts["Reach"] == "9,000 km across" and "Mean climate" not in facts


def test_a_month_shorter_than_two_long_days_is_told_in_hours(world: Path, monkeypatch):
    """A locked world's page said "A month: 1.0 days; 1 in a year", "A week: 1 days"."""
    from world.gazetteer import _World, _sky
    reader = _World(str(world))
    reader.summary["planet"] = {**(reader.summary.get("planet") or {}), "day_length_hours": 900.0,
                                "year_length_local_days": 1.0}
    reader.__dict__["calendar"] = {"month": {"synodic_days": 1.04, "whole_months_in_a_year": 1},
                                   "week": {"whole_days": 1}, "intercalation": {"note": "1 months fall short"}}
    facts = {fact["label"]: str(fact["value"]) for fact in _sky(reader, None, None)["facts"]}
    assert facts["A month"] == "936.0 hours from full moon to full moon"
    assert "A week" not in facts and "Calendar drift" not in facts

"""The author's creatures: their ranges on the world, their pages and their encounters."""
import json

import numpy as np
import pytest

from world import bestiary, roll_tables


@pytest.fixture
def world(tmp_path):
    """Cold mountains in the north-east, warm lowland with a marsh in the south, sea to the west."""
    height, width = 45, 90
    lat = 90.0 - (np.arange(height) + 0.5) * 4.0
    lon = -180.0 + (np.arange(width) + 0.5) * 4.0
    lon2, lat2 = np.meshgrid(lon, lat)
    land = lon2 > 0
    cold = land & (lat2 > 40)
    temp = np.where(cold, -4.0, 22.0).astype(np.float32)
    elevation = np.where(cold, 3200.0, np.where(land, 200.0, -3000.0))
    biome = np.where(land, np.where(cold, 10, 14), 0)
    np.savez(tmp_path / "world_data.npz", elevation=elevation, land=land, temp_annual=temp,
             temp_warmest=temp + 8, temp_coldest=temp - 8, precip_annual=np.where(land, 900.0, 0.0),
             canopy=np.where(land & ~cold, .7, .05), is_river=np.zeros_like(land), lake=np.zeros_like(land),
             biome_id=biome, realm=np.where(land, np.where(cold, 0, 1), -1))
    (tmp_path / "world_config.json").write_text(json.dumps({"radius_km": 6371.0}))
    (tmp_path / "world_summary.json").write_text(json.dumps({"names": {"realms": {"C1": "Frostmark", "C2": "Greenvale"}}}))
    return tmp_path


def save(world, creature, revision=0):
    return bestiary.update(str(world), {"revision": revision, "action": "save", "creature": creature})


def test_a_creature_lives_where_its_limits_allow_and_has_a_page(world):
    saved = save(world, {"name": "Frost griffin", "description": "Nests on the coldest crags.\nHunts goats.",
                         "temp_max": 0, "elevation_min": 2000, "lair": "crag", "danger": 4})
    griffin = saved["creatures"][0]
    page = bestiary.describe(str(world))["creatures"][0]
    assert 0.1 < page["range_share"] < 0.3 and page["realms"] == ["Frostmark"]
    assert page["lairs"]  # its highest crag, at least
    fit = bestiary.suitability(bestiary.World(str(world)), griffin)
    assert fit[2, 60] == 1.0 and fit[40, 60] == 0.0 and fit[2, 10] == 0.0  # crag, lowland, sea
    assert bestiary.range_png(str(world), griffin["id"])[:4] == b"\x89PNG"
    with pytest.raises(ValueError):
        save(world, {"name": "Backwards", "temp_min": 10, "temp_max": 0}, saved["revision"])
    with pytest.raises(bestiary.Conflict):
        save(world, {"name": "Late"}, 0)


def test_creatures_join_the_encounter_tables_where_their_range_reaches(world, monkeypatch):
    save(world, {"name": "Frost griffin", "description": "Nests on the coldest crags.", "temp_max": 0, "danger": 4})
    monkeypatch.setattr(roll_tables, "source_stamp", lambda root: ())
    monkeypatch.setattr("world.gazetteer.build_gazetteer_index", lambda root: {"entries": []})
    monkeypatch.setattr("world.regional_projects.load_regional_projects", lambda root, decorate=False: {"projects": []})
    tables = {}
    for scope in ("realm:0", "realm:1"):
        value = roll_tables.update(str(world), {"action": "generate", "revision": len(tables), "scope": scope,
                                                "kind": "encounters"})
        tables[scope] = value["tables"][-1]["entries"]
    assert tables["realm:0"][0]["text"].startswith("Frost griffin (dangerous): Nests")
    assert not any("griffin" in row["text"] for row in tables["realm:1"])


def test_bestiary_lists_world_species_beside_its_own_creatures(world):
    save(world, {"name": "Frost griffin"})
    before = bestiary.describe(str(world))
    assert "species" not in before
    (world / "world_config.json").write_text(json.dumps({"radius_km": 6371.0, "custom_species": [
        {"id": "author_badger", "name": "Cloud badger", "kind": "animal", "domain": "land"},
    ]}))
    after = bestiary.describe(str(world))
    assert after.pop("species") == [{"id": "author_badger", "name": "Cloud badger"}]
    assert after == before


@pytest.mark.parametrize("edge,joins", [("sea", False), ("wrap", True)])
def test_flat_ranges_measure_the_sheet_and_obey_both_edges(world, edge, joins):
    from io import BytesIO
    from PIL import Image

    config = {"world_shape": "flat", "flat_width_km": 9000,
              "flat_height_km": 4500, "flat_edge": edge}
    (world / "world_config.json").write_text(json.dumps(config))
    reader = bestiary.World(str(world))
    mask = np.zeros(reader.shape, dtype=bool)
    mask[0, 0] = True
    reached = reader.within(mask, 145)
    assert reached[1, 1] and not reached[2, 0]
    assert bool(reached[-1, -1]) == joins
    assert reader.cell(90, 180) == (0, 0 if joins else 89)
    cold = save(world, {"name": "Ice cat", "temp_max": 0, "lair": "crag"})["creatures"][0]
    entry = bestiary.page(reader, cold)
    assert entry["range_share"] == round(12 / 45, 4)
    assert entry["lairs"][0].endswith(" km")
    # A square saved sheet fills the whole range picture.
    with np.load(world / "world_data.npz") as data:
        square = {name: data[name][:, 45:] for name in data.files}
    square["flat_inside"] = np.ones((45, 45), dtype=bool)
    square["flat_inside"][0, 0] = False
    np.savez(world / "world_data.npz", **square)
    config["flat_width_km"] = 4500
    (world / "world_config.json").write_text(json.dumps(config))
    image = Image.open(BytesIO(bestiary.range_png(str(world), cold["id"], width=90)))
    assert image.size == (90, 90)
    from world.flat_world import VOID_RGB
    assert image.getpixel((0, 0)) == VOID_RGB


def test_saved_profiles_print_distinct_silhouettes(world):
    silhouettes = set()
    for revision, profile in enumerate(bestiary.PROFILES):
        creature = save(world, {"name": profile, "profile": profile}, revision)["creatures"]
        record = next(item for item in creature if item["name"] == profile)
        assert record["profile"] == profile
        silhouettes.add(bestiary.profile_picture(record, (30, 24, 14), 96).tobytes())
    assert len(silhouettes) == len(bestiary.PROFILES)

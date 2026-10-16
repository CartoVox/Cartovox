"""Realms of wild life: parted by deep sea, mountain and desert, joined by
shallow shelves, dated by a Deep Time history (world/biogeography.py)."""
import numpy as np
import pytest

from world import biogeography as bio
from world import domestication as dom
from world import species_ranges as sr
from world.biomes import BIOME_INDEX
from world.sphere import Grid

H, W = 90, 180  # two-degree cells
R = 6100.0


def _world():
    """Two continents across a wide deep ocean, an island on the first's
    shelf, and a far archipelago."""
    land = np.zeros((H, W), bool)
    land[20:70, 10:60] = True            # west continent
    land[20:70, 110:160] = True          # east continent, ~5,000 km away
    land[40:44, 63:66] = True            # island on the west continent's shelf
    land[10:12, 85:87] = True            # far islands, together
    land[13:15, 88:90] = True
    elevation = np.where(land, 300.0, -4000.0)
    elevation[38:46, 60:63] = -60.0      # the shelf: dry at a low stand
    return land, elevation


def test_a_wide_deep_ocean_parts_two_realms_and_a_shelf_joins_its_island():
    land, elevation = _world()
    result = bio.build_realms(land, elevation, radius_km=R)
    realm = result["realm_map"]
    west, east = realm[45, 30], realm[45, 130]
    assert west >= 0 and east >= 0 and west != east
    assert realm[42, 64] == west, "the island on the shelf is part of the west"
    assert (realm[~land] == -1).all()
    rows = {row["id"]: row for row in result["realms"]}
    # Isolation from the width of the sea, and endemism with it.
    gap = result["gap_km"][west][east]
    assert gap > 4000
    assert result["isolation_myr"][west][east] == pytest.approx(gap / bio.OPENING_KM_PER_MYR, rel=0.01)
    assert rows[east]["endemism"] > 0.9
    assert "open sea" in rows[east]["text"] and "nowhere else" in rows[east]["text"]
    assert result["basis"] == "present_geography"


def test_far_islands_that_lie_together_form_an_island_realm():
    land, elevation = _world()
    result = bio.build_realms(land, elevation, radius_km=R)
    realm = result["realm_map"]
    assert realm[10, 85] == realm[13, 88] >= 0
    row = result["realms"][int(realm[10, 85])]
    assert row["island"] and "island" in row["name"]
    assert realm[10, 85] not in (realm[45, 30], realm[45, 130])


def test_a_desert_band_splits_a_continent_into_realms_joined_by_land():
    land = np.zeros((H, W), bool)
    land[10:80, 40:140] = True
    elevation = np.where(land, 300.0, -4000.0)
    aridity = np.where(land, 1.5, 0.0)
    aridity[42:48, 40:140] = 0.05        # a Sahara across the whole continent
    result = bio.build_realms(land, elevation, radius_km=R, aridity=aridity)
    realm = result["realm_map"]
    north, south = realm[20, 90], realm[70, 90]
    assert north != south
    assert result["linked"][north][south] == 1
    assert result["isolation_myr"][north][south] == 0
    row = result["realms"][int(north)]
    assert row["land_links"][0]["barrier"] == "deep desert"
    assert row["endemism"] == pytest.approx(bio.FILTER_ENDEMISM)
    assert "joined by land" in row["text"] and "deep desert" in row["text"]


def test_an_ice_sheet_and_mountains_are_barriers_too():
    land = np.zeros((H, W), bool)
    land[10:80, 40:140] = True
    elevation = np.where(land, 300.0, -4000.0)
    elevation[10:80, 88:92] = 4000.0     # a range from coast to coast
    result = bio.build_realms(land, elevation, radius_km=R)
    realm = result["realm_map"]
    assert realm[45, 60] != realm[45, 120]
    assert result["realms"][int(realm[45, 60])]["land_links"][0]["barrier"] == "high mountains"
    biome = np.where(land, BIOME_INDEX["temperate_forest"], BIOME_INDEX["ocean"])
    biome[10:80, 88:92] = BIOME_INDEX["ice_cap"]
    flat = np.where(land, 300.0, -4000.0)
    iced = bio.build_realms(land, flat, radius_km=R, biome_id=biome)["realm_map"]
    assert iced[45, 60] != iced[45, 120]


def test_one_continent_is_one_realm_and_says_so():
    land = np.zeros((H, W), bool)
    land[20:70, 40:140] = True
    result = bio.build_realms(land, np.where(land, 300.0, -4000.0), radius_km=R)
    assert len(result["realms"]) == 1
    assert result["realms"][0]["isolation_myr"] is None
    assert "only realm" in result["realms"][0]["text"]


def test_no_land_no_realms():
    land = np.zeros((H, W), bool)
    result = bio.build_realms(land, np.full((H, W), -4000.0), radius_km=R)
    assert result["realms"] == [] and (result["realm_map"] == -1).all()


# ---------------------------------------------------------------- Deep Time

def _lineage(joined_until):
    """Blocks 0 (west) and 1 (east) shared a landmass until ``joined_until``
    Myr into a 200 Myr run, and have been apart since."""
    return {"schema_version": 1, "selected_age_myr": 200.0, "n_plates": 2, "n_terranes": 1,
            "snapshots": [{"age_myr": float(age), "component": [0, 0] if age <= joined_until else [0, 1]}
                          for age in range(0, 201, 20)]}


def test_deep_time_dates_isolation_from_the_last_era_the_crust_lay_together():
    land, elevation = _world()
    units = np.where(np.arange(W)[None, :] < 90, 0, 1) * np.ones((H, 1), int)
    lineage = _lineage(joined_until=120)
    result = bio.build_realms(land, elevation, radius_km=R, units=units, lineage=lineage)
    realm = result["realm_map"]
    west, east = int(realm[45, 30]), int(realm[45, 130])
    assert result["basis"] == "deep_time"
    assert result["isolation_myr"][west][east] == pytest.approx(80.0)
    row = result["realms"][east]
    assert row["isolation_basis"] == "deep_time"
    assert row["text"].startswith(f"Part of the {row['name']}, isolated for 80 million years")


def test_deep_time_splits_a_continent_along_a_recent_suture():
    land = np.zeros((H, W), bool)
    land[10:80, 40:140] = True
    elevation = np.where(land, 300.0, -4000.0)
    units = np.where(np.arange(W)[None, :] < 90, 0, 1) * np.ones((H, 1), int)
    # 30 Myr before the present the two halves lay in different landmasses;
    # they have collided since.
    lineage = {"schema_version": 1, "selected_age_myr": 200.0, "n_plates": 2, "n_terranes": 1,
               "snapshots": [{"age_myr": 0.0, "component": [0, 0]},
                             {"age_myr": 160.0, "component": [0, 1]},
                             {"age_myr": 200.0, "component": [0, 0]}]}
    split = bio.build_realms(land, elevation, radius_km=R, units=units, lineage=lineage)["realm_map"]
    assert split[45, 60] != split[45, 120]
    plain = bio.build_realms(land, elevation, radius_km=R)["realm_map"]
    assert plain[45, 60] == plain[45, 120]


def test_lineage_is_read_from_a_saved_history(tmp_path):
    import dataclasses
    from world.geologic_history import CycleConfig, GeologicCycle, save_history
    cfg = dataclasses.replace(CycleConfig(), width=60, height=30, duration_myr=60.0,
                              snapshot_interval_myr=20.0).validate()
    manifest = save_history(GeologicCycle(cfg).run(), str(tmp_path), selected_age_myr=40.0,
                            render_frames=False)
    (tmp_path / "world").mkdir()
    lineage = bio.write_lineage(str(tmp_path / "selected_foundation.json"), str(tmp_path / "world"),
                                manifest["selected_foundation"]["selected_age_myr"])
    assert lineage["selected_age_myr"] == 40.0
    assert [row["age_myr"] for row in lineage["snapshots"]] == [0.0, 20.0, 40.0]
    units = lineage["n_plates"] * lineage["n_terranes"]
    assert all(len(row["component"]) == units for row in lineage["snapshots"])
    # The assembled supercontinent: every block in one landmass.
    first = {c for c in lineage["snapshots"][0]["component"] if c >= 0}
    assert len(first) == 1
    assert bio.read_lineage(str(tmp_path / "world")) == lineage


# ---------------------------------------------------------------- species

def _species_fields():
    land, elevation = _world()
    rows = np.indices((H, W))[0]
    lat = 90.0 - (rows + 0.5) * 180.0 / H
    temp = (28.0 - np.abs(lat) * 0.4).astype(np.float32)
    return {
        "elevation": elevation.astype(np.float32), "land": land,
        "temp_annual": temp, "temp_warmest": temp + 6, "temp_coldest": temp - 6,
        "precip_annual": np.full((H, W), 900.0, np.float32),
        "canopy": np.full((H, W), 0.5, np.float32),
        "soil_fertility": np.full((H, W), 0.6, np.float32),
        "soil_drainage": np.full((H, W), 0.6, np.float32),
        "is_river": np.zeros((H, W), bool), "lake": np.zeros((H, W), bool),
        "biome_id": np.where(land, BIOME_INDEX["temperate_forest"], BIOME_INDEX["ocean"]).astype(np.int16),
    }


def test_a_walker_stays_in_its_realm_and_a_flier_crosses_the_sea():
    fields = _species_fields()
    result = bio.build_realms(fields["land"], fields["elevation"], radius_km=R)
    fields["bio_realm"] = result["realm_map"]
    table = bio.summarise(result)
    habitat = sr.Habitat(fields, radius_km=R, realms=table)
    realm = fields["bio_realm"]
    west, east = realm[45, 30], realm[45, 130]
    deer = sr.species("deer")
    envelope = habitat.suitability(deer)
    native = habitat.native(deer)
    assert envelope[30, 30] > 0.3 and envelope[30, 130] > 0.3, "both continents suit deer"
    home = habitat.native_realms(deer)[0]
    other = east if home == west else west
    assert (native[realm == other] == 0).all(), "deer never crossed the ocean"
    assert np.array_equal(native[realm == home], envelope[realm == home])
    # Berries ride in birds; cattle are carried by people.
    for kind in ("berries", "cattle"):
        assert np.array_equal(habitat.native(sr.species(kind)), habitat.suitability(sr.species(kind)))
    # Without saved realms nothing changes.
    plain = sr.Habitat({k: v for k, v in fields.items() if k != "bio_realm"}, radius_km=R, realms=table)
    assert np.array_equal(plain.native(deer), envelope)


def test_an_old_lineage_spans_realms_parted_after_it_spread():
    fields = _species_fields()
    result = bio.build_realms(fields["land"], fields["elevation"], radius_km=R)
    fields["bio_realm"] = result["realm_map"]
    table = bio.summarise(result)
    west, east = int(result["realm_map"][45, 30]), int(result["realm_map"][45, 130])
    isolation = table["isolation_myr"][west][east]
    assert east in bio.reachable(table, west, isolation + 1)
    # Island realms between are stepping stones: the gap to cross is the widest step.
    steps = min(max(table["isolation_myr"][west][k], table["isolation_myr"][k][east])
                for k in range(len(table["realms"])) if k not in (west, east))
    assert east not in bio.reachable(table, west, min(isolation, steps) - 1)


def test_the_species_map_draws_the_native_range(tmp_path):
    fields = _species_fields()
    result = bio.build_realms(fields["land"], fields["elevation"], radius_km=R)
    fields["bio_realm"] = result["realm_map"]
    table = bio.summarise(result)
    drawn = sr.suitability_fields(fields, "deer", radius_km=R, realms=table)["species_suitability"]
    envelope = sr.Habitat(fields, radius_km=R).suitability(sr.species("deer"))
    assert drawn.sum() < envelope.sum()


# ---------------------------------------------------------------- farming

def test_farming_spreads_within_its_realm_and_never_across_an_ocean():
    from test_domestication import varied_world
    grid, land, fields = varied_world()
    realm_map = np.where(land, np.where(np.arange(120)[None, :] < 60, 0, 1), -1).astype(np.int16)
    biogeography = {"realm_map": realm_map, "realms": [{"id": 0}, {"id": 1}],
                    "gap_km": [[0, 3000], [3000, 0]], "linked": [[0, 0], [0, 0]]}
    plain = dom.build_domestication(grid, land, **fields)
    realmed = dom.build_domestication(grid, land, biogeography=biogeography, **fields)
    assert realmed["centre_count"] == plain["centre_count"] > 0
    centre_realm = [int(realm_map[c["row"], c["column"]]) for c in realmed["centres"]]
    origin = realmed["farming_origin"]
    for index, own in enumerate(centre_realm):
        assert (realm_map[origin == index] == own).all()
    # A narrow sea is crossed.
    biogeography["gap_km"] = [[0, 200], [200, 0]]
    crossing = dom.build_domestication(grid, land, biogeography=biogeography, **fields)
    assert crossing["farmed"].sum() >= realmed["farmed"].sum()


# ---------------------------------------------------------------- readers

def test_the_map_view_and_the_inspector_read_the_saved_table(tmp_path):
    import json
    from world import environment_maps
    from world.cell_inspector import _bio_realm_reading
    land, elevation = _world()
    result = bio.build_realms(land, elevation, radius_km=R)
    (tmp_path / bio.REALM_FILE).write_text(json.dumps(bio.summarise(result)))
    table = bio.read_table(str(tmp_path))
    categories = environment_maps.categories("biogeographic_regions", None, str(tmp_path))
    assert [row["label"] for row in categories] == [row["name"] for row in table["realms"]]
    drawn = environment_maps.calculate(
        "biogeographic_regions", {"land": land, "elevation": elevation, "bio_realm": result["realm_map"]},
        str(tmp_path), R)["biogeographic_regions_class"]
    assert (drawn[~land] == 0).all() and drawn[45, 30] == result["realm_map"][45, 30] + 1
    reading = _bio_realm_reading(table, result["realm_map"][45, 130])
    assert reading["name"] == table["realms"][int(result["realm_map"][45, 130])]["name"]
    assert "nowhere else" in reading["text"]
    assert _bio_realm_reading(table, -1) is None and _bio_realm_reading({}, 0) is None


def test_the_gazetteer_states_the_realm_in_the_ground_section():
    from world.gazetteer import _climate_sections
    cell = {"ecology": {"biome": "Temperate forest", "biogeographic_realm": {
        "text": "Part of the Southern realm, isolated for 80 million years: most of its beasts live nowhere else."}}}
    sections = _climate_sections(None, cell, 0.0, 0.0)
    facts = [fact for section in sections for fact in section["facts"]]
    assert any(fact["label"] == "Wild life" and "80 million years" in fact["value"] for fact in facts)


def test_names_follow_latitude_and_longitude():
    rows = [{"centroid": {"latitude_deg": 40.0, "longitude_deg": lon}, "island": False}
            for lon in (-100.0, 10.0, 120.0)]
    rows.append({"centroid": {"latitude_deg": -5.0, "longitude_deg": 0.0}, "island": False})
    rows.append({"centroid": {"latitude_deg": -5.0, "longitude_deg": 150.0}, "island": True})
    assert bio._names(rows) == ["North-western realm", "North-central realm", "North-eastern realm",
                                "Tropical realm", "Tropical island realm"]


def test_a_herd_animal_is_kept_only_where_a_cradle_could_tame_it():
    fields = _species_fields()
    result = bio.build_realms(fields["land"], fields["elevation"], radius_km=R)
    fields["bio_realm"] = result["realm_map"]
    habitat = sr.Habitat(fields, radius_km=R, realms=bio.summarise(result))
    realm = result["realm_map"]
    cattle = sr.species("cattle")
    envelope = habitat.suitability(cattle)
    west_only = habitat.native(cattle, domestic=True, cradles=[(30, 30)])
    assert envelope[30, 130] > 0.15 and west_only[30, 130] == 0, "no cradle tamed cattle in the east"
    assert west_only[30, 30] == envelope[30, 30]
    both = habitat.native(cattle, domestic=True, cradles=[(30, 30), (30, 130)])
    assert np.array_equal(both[realm >= 0], envelope[realm >= 0])
    # The species map itself still shows livestock wherever it could live.
    assert np.array_equal(habitat.native(cattle), envelope)

"""The resource families a modern-day map is read for (Delta V14).

A tester planning modern-day worldbuilding asked for more deposits. Seven
families joined the resource model (uranium, lithium, rare earths, bauxite,
phosphate, diamonds and offshore oil and gas) and five minerals joined the
deposits (uranium, lithium, rare earths, bauxite and geothermal fields). These
tests hold that each sits in the geology that makes it, that the nine older
families keep their numbers and potentials, and that nothing modern moves a
world's towns.
"""
from __future__ import annotations

import re
from pathlib import Path
from types import SimpleNamespace

import numpy as np

import test_deposits as deposit_world
from test_resources import synthetic_resource_world
from world import deposits, gazetteer
from world.continent_surface import RESOURCE_KEYS as CONTINENT_KEYS
from world.continent_surface import _resources as continent_resources
from world.resources import (LEAD_SHARE, OFFSHORE_KEYS, PHOSPHATE_UPWELLING_C,
                             PREINDUSTRIAL_KEYS, RESOURCE_INDEX, RESOURCE_KEYS, RESOURCES,
                             STRATEGIC_CORES, GeologicalResources, primary_classes)
from world.surface import BEDROCK_INDEX
from world.tectonics import RIFT

REPO = Path(__file__).resolve().parents[1]
MODERN = ("uranium", "lithium", "rare_earths", "bauxite", "phosphate", "diamonds",
          "offshore_hydrocarbons")
OLDER = ("hydrocarbons", "coal", "iron", "banded_iron", "copper", "precious",
         "evaporites", "strategic", "geothermal")


def _world(**changes):
    args = list(synthetic_resource_world())
    grid, cfg, elevation, land, tectonics, climate, hydrology, surface = args[:8]
    for name, value in changes.items():
        setattr(surface if hasattr(surface, name) else tectonics, name, value)
    return args, GeologicalResources(grid, cfg, elevation, land, tectonics, climate,
                                     hydrology, surface, glaciation=args[8]).run()


def test_the_older_families_keep_their_numbers_and_the_modern_ones_follow():
    assert tuple(RESOURCE_KEYS[:9]) == OLDER == PREINDUSTRIAL_KEYS
    assert tuple(RESOURCE_KEYS[9:]) == MODERN
    assert [RESOURCE_INDEX[key] for key in OLDER] == list(range(1, 10))
    assert OFFSHORE_KEYS == ("offshore_hydrocarbons",)
    # A continent reads every family the world saves.
    assert tuple(CONTINENT_KEYS) == tuple(RESOURCE_KEYS)
    colours = [row[2] for row in RESOURCES]
    assert len(set(colours)) == len(colours), "every family needs its own key colour"


def test_modern_families_do_not_change_the_older_potentials_or_the_towns(monkeypatch):
    _args, full = _world()
    monkeypatch.setattr(GeologicalResources, "_modern",
                        lambda self, **_: {key: np.zeros(self.land.shape) for key in MODERN})
    _args, without = _world()
    for key in OLDER:
        np.testing.assert_array_equal(full.potentials[key], without.potentials[key])
    # Settlement reads development potential: the modern families never move it.
    np.testing.assert_array_equal(full.development_potential, without.development_potential)
    # Where no modern family leads, the readable class is the older one.
    keep = np.isin(full.primary_id, [RESOURCE_INDEX[key] for key in ("none",) + OLDER])
    np.testing.assert_array_equal(full.primary_id[keep], without.primary_id[keep])


def test_each_modern_family_sits_in_its_geology():
    args, res = _world()
    grid, land = args[0], args[3]
    sedimentary, shield, volcanic = args[9:]
    lat = grid.lat2d_deg
    for key in MODERN[:-1]:
        value = res.potentials[key]
        assert np.all((value >= 0.0) & (value <= 1.0)) and not value[~land].any(), key
    # Diamonds: only the oldest shield, never young basin or arc rock; the
    # synthetic shield's 2.4 Ga is at the edge of kimberlite country.
    _args, archean = _world(crust_age_myr=np.where(
        shield, 2750.0, np.where(sedimentary, 180.0, 45.0)))
    assert archean.diamonds_potential[shield].max() > 0.3
    assert res.diamonds_potential[shield].max() < archean.diamonds_potential[shield].max()
    assert not res.diamonds_potential[sedimentary | volcanic].any()
    # Bauxite: hot, wet ground only (the synthetic south is wet below 10 N).
    hot_wet = land & (lat < 10.0) & (np.abs(lat) < 21.0)
    assert res.bauxite_potential[hot_wet].max() > 0.1
    assert not res.bauxite_potential[land & (lat > 10.0)].any()
    # Rare earths need thick old crust: none in the young basin or arc.
    assert not res.rare_earths_potential[sedimentary | volcanic].any()
    # Uranium: granite crust and the basin beside it, more than the arc lava.
    assert res.uranium_potential[shield].mean() > res.uranium_potential[volcanic].mean()
    # Lithium brine: the dry salt flats of the basin.
    pans = args[6].salt_pan & land
    assert res.lithium_potential[pans].mean() > res.lithium_potential[sedimentary & ~pans].mean()


def test_rare_earths_follow_a_rift_into_old_crust():
    args, quiet = _world()
    shield = args[10]
    btype = args[4].btype.copy()
    btype[:, 40] = RIFT
    _args, rifted = _world(btype=btype)
    assert rifted.rare_earths_potential[shield].max() > quiet.rare_earths_potential[shield].max()


def test_offshore_oil_and_gas_lies_only_on_the_shelf_beside_a_basin():
    args = list(synthetic_resource_world())
    grid, land, sedimentary = args[0], args[3], args[9]
    elevation = args[2].copy()
    near = np.zeros(land.shape, dtype=bool)
    near[:, 1:] |= sedimentary[:, :-1]
    near[:, :-1] |= sedimentary[:, 1:]
    shelf = (~land) & np.roll(np.roll(land, 2, axis=1) | np.roll(land, -2, axis=1), 0, axis=0)
    elevation = np.where(shelf, -120.0, elevation)
    args[2] = elevation
    res = GeologicalResources(*args[:8], glaciation=args[8]).run()
    offshore = res.offshore_hydrocarbons_potential
    assert not offshore[land].any()
    assert not offshore[(~land) & (elevation <= -350.0)].any()
    assert offshore[shelf].max() > 0.2
    sea_class = res.primary_id[~land]
    assert set(np.unique(sea_class)) <= {RESOURCE_INDEX["none"],
                                         RESOURCE_INDEX["offshore_hydrocarbons"]}
    assert (sea_class == RESOURCE_INDEX["offshore_hydrocarbons"]).any()
    assert res.summary["offshore_prospect_km2"] > 0


def test_the_readable_class_ties_go_to_the_older_family():
    land = np.array([[True, True, False]])
    potentials = {key: np.zeros((1, 3)) for key in RESOURCE_KEYS}
    potentials["iron"][:] = 0.5
    potentials["uranium"][:] = [[0.5, 0.6, 0.0]]
    potentials["offshore_hydrocarbons"][:] = [[0.0, 0.0, 0.5]]
    primary, strongest, count = primary_classes(potentials, land, 0.3)
    assert primary.tolist() == [[RESOURCE_INDEX["iron"], RESOURCE_INDEX["uranium"],
                                 RESOURCE_INDEX["offshore_hydrocarbons"]]]
    assert strongest.tolist() == [[0.5, 0.6, 0.0]] and count.tolist() == [[2, 2, 0]]


def test_lithium_and_rare_earths_lead_their_cores_and_only_their_cores():
    """A salar's brine and a carbonatite name their ground where they are
    strong; below their core floor they compete as themselves, and a far
    stronger older family keeps the cell."""
    land = np.ones((1, 5), dtype=bool)
    potentials = {key: np.zeros((1, 5)) for key in RESOURCE_KEYS}
    core = STRATEGIC_CORES["rare_earths"]
    potentials["copper"][0, :3] = 0.8
    potentials["rare_earths"][:] = [[core, core - 0.01, core, 0.0, 0.0]]
    potentials["copper"][0, 2] = core / LEAD_SHARE + 0.01
    potentials["evaporites"][0, 3:] = 0.6
    potentials["lithium"][0, 3:] = [STRATEGIC_CORES["lithium"], STRATEGIC_CORES["lithium"] - 0.01]
    primary, strongest, count = primary_classes(potentials, land, 0.3)
    assert primary.tolist() == [[RESOURCE_INDEX["rare_earths"], RESOURCE_INDEX["copper"],
                                 RESOURCE_INDEX["copper"], RESOURCE_INDEX["lithium"],
                                 RESOURCE_INDEX["evaporites"]]]
    # The strongest potential and the family count are the plain readings.
    assert strongest[0, 0] == 0.8 and count[0, 0] == 2
    # A town's early market never sees them.
    early, _, _ = primary_classes(potentials, land, 0.3, PREINDUSTRIAL_KEYS)
    assert RESOURCE_INDEX["rare_earths"] not in early and RESOURCE_INDEX["lithium"] not in early


def test_phosphate_needs_a_strongly_upwelling_coast():
    # Fine enough that the coast's land cells lie within phosphate's reach.
    args = list(synthetic_resource_world(480, 240))
    land = args[3]
    coast_sea = (~land) & (np.roll(land, 1, axis=1) | np.roll(land, -1, axis=1))
    args[2] = np.where(coast_sea, -200.0, args[2])
    found = []
    for anomaly in (PHOSPHATE_UPWELLING_C + 2.0, PHOSPHATE_UPWELLING_C - 0.5):
        args[5].sst_anomaly = np.where(coast_sea, anomaly, 0.0)
        res = GeologicalResources(*args[:8], glaciation=args[8]).run()
        found.append(float(res.phosphate_potential.max()))
    # A merely upwelled coast lays none; the strongest cold coasts do.
    assert found[0] == 0.0 and found[1] > 0.1


def test_a_continent_uses_the_same_rule_on_its_fine_ground():
    land = np.array([[True, False, False]])
    shelf = np.array([[False, True, False]])
    values = {f"resource_{key}": np.zeros((1, 3)) for key in RESOURCE_KEYS}
    values["resource_bauxite"][:] = 0.7
    values["resource_offshore_hydrocarbons"][:] = 0.6
    cfg = SimpleNamespace(resource_min_prospectivity=0.32, resource_model_enabled=True)
    out = continent_resources(cfg, land, lambda name: values[name], np.zeros((1, 3)),
                              sea_smooth=lambda name: values[name], shelf=shelf)
    assert out["resource_primary_id"].tolist() == [[RESOURCE_INDEX["bauxite"],
                                                    RESOURCE_INDEX["offshore_hydrocarbons"],
                                                    RESOURCE_INDEX["none"]]]
    # Bauxite drew nobody before industry.
    assert out["resource_development_potential"].tolist() == [[0.0, 0.0, 0.0]]


# ---------------------------------------------------------------- deposits

def _deposit_fields():
    fields = deposit_world._fields()
    land = fields["land"]
    rows, cols = np.mgrid[:deposit_world.ROWS, :deposit_world.COLS]
    craton = land & (cols < deposit_world.CRATON[1])
    basin = land & (cols >= deposit_world.BASIN[0])
    fields["resource_uranium"] = np.where(craton, 0.7, 0.0).astype(np.float32)
    fields["resource_rare_earths"] = np.where(craton & (rows > 45), 0.6, 0.0).astype(np.float32)
    fields["resource_lithium"] = np.where(basin, 0.65, 0.0).astype(np.float32)
    fields["resource_bauxite"] = np.where(craton & (rows < 45), 0.6, 0.0).astype(np.float32)
    return fields


def test_new_minerals_are_appended_with_reasons_names_and_colours():
    added = ("uranium", "lithium", "rare_earths", "bauxite", "geothermal")
    start = deposits.MINERAL_IDS.index(added[0])
    assert deposits.MINERAL_IDS[start:start + len(added)] == added
    # Only the rest of a modern economy's minerals came after them.
    assert deposits.MINERAL_IDS[start + len(added)] == "nickel"
    for mineral in added:
        spec = deposits.MINERALS_BY_ID[mineral]
        assert spec["settings"] and spec["generics"] and re.fullmatch(r"#[0-9a-f]{6}", spec["colour"])
    assert not deposits.MINERALS_BY_ID["bauxite"].get("mountain", True)
    rows = {row["id"]: row for row in deposits.catalogue()}
    assert rows["geothermal"]["group"] == "other" and rows["uranium"]["group"] == "metals"


def test_new_minerals_follow_their_saved_family_and_name_the_host():
    records = deposits.place(_deposit_fields(), seed=991)
    by = {}
    for row in records:
        by.setdefault(row["mineral"], []).append(row)
    for mineral, province in (("uranium", "craton"), ("rare_earths", "craton"),
                              ("lithium", "basin"), ("bauxite", "craton"),
                              ("geothermal", "arc")):
        assert by.get(mineral), mineral
        assert {deposit_world._province(row["col"]) for row in by[mineral]} == {province}, mineral
    # The basin's sites on the salt flats are brine; the craton's are granite.
    assert {row["setting"] for row in by["uranium"]} == {"granite"}
    assert "salar" in {row["setting"] for row in by["lithium"]}


def test_a_world_that_did_not_save_a_family_has_none_of_its_minerals():
    records = deposits.place(deposit_world._fields(), seed=991)
    assert not {"uranium", "lithium", "rare_earths", "bauxite"} & {row["mineral"] for row in records}


def test_older_minerals_away_from_the_new_settings_keep_their_sites():
    fields = deposit_world._fields()
    # The five modern minerals, and everything appended after them.
    later = deposits.MINERAL_IDS[deposits.MINERAL_IDS.index("uranium"):]
    before = [row for row in deposits.place(fields, seed=7) if row["mineral"] not in later]
    after = [row for row in deposits.place(_deposit_fields(), seed=7) if row["mineral"] not in later]
    assert before == after


# ---------------------------------------------------------------- dossier

def test_the_dossier_gives_a_line_for_each_modern_prospect():
    keys = set(gazetteer.MODERN_PROSPECTS)
    assert keys == {"uranium", "lithium", "rare_earths", "bauxite", "phosphate", "diamonds",
                    "offshore_oil_and_gas"}
    catalog = (REPO / "tools/localisation/messages.tsv").read_text(encoding="utf-8")
    for line in list(gazetteer.MODERN_PROSPECTS.values()) + ["Modern prospect"]:
        assert f"\n{line}\t" in catalog, line
    for _key, name, _rgb, _note in RESOURCES[10:]:
        assert f"\n{name}\t" in catalog, name


def test_a_cell_with_modern_prospects_gets_their_dossier_lines():
    cell = {"geological_resources": {
        "primary_id": RESOURCE_INDEX["uranium"], "primary": "Uranium province",
        "prospectivity": 0.71,
        "potentials": {"iron": 0.4, "uranium": 0.71, "diamonds": 0.5, "bauxite": 0.1},
    }}
    facts = [fact for section in gazetteer._climate_sections(None, cell, 0.0, 0.0)
             for fact in section.get("facts") or []]
    modern = [str(fact["value"]) for fact in facts if str(fact["label"]) == "Modern prospect"]
    assert modern == [gazetteer.MODERN_PROSPECTS["uranium"].format(share="71%"),
                      gazetteer.MODERN_PROSPECTS["diamonds"].format(share="50%")]
    also = [str(fact["value"]) for fact in facts if str(fact["label"]) == "Also possible"]
    assert also == ["iron 40%"], "modern families have their own lines, not a share in this one"


def test_continent_maps_draw_and_key_the_modern_classes():
    from world import continent_views
    classes = np.array([[RESOURCE_INDEX["uranium"], RESOURCE_INDEX["offshore_hydrocarbons"],
                         RESOURCE_INDEX["none"]]])
    land = np.array([[True, False, False]])
    values = {"resource_primary_id": classes, "land": land}
    rgb = continent_views.colour("resources", values, land, np.full((1, 3), 0.8))
    # The shelf's offshore field is tinted; the open sea beside it is not.
    assert not np.allclose(rgb[0, 1], rgb[0, 2])
    key = continent_views.native_key("resources", None, values)
    names = [entry[1] for entry in key["entries"]]
    assert {"Uranium province", "Offshore oil and gas"} <= set(names)

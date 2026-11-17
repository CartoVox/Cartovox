"""The atlas's regional names: every named region the plate can show, in one
category the label editor controls, largest first."""

import dataclasses
import json
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import numpy as np

from world import atlas, atlas_regions, atlas_label_edits as edits
from world import labels as atlas_labels
from world.biomes import BIOME_INDEX
from world.config import CONFIG
from world.sphere import Grid

HEIGHT, WIDTH = 24, 48


def _world(tmp_path):
    """A saved world with natural regions of every kind on one landmass."""
    world = Path(tmp_path) / "world"
    world.mkdir(parents=True)
    land = np.zeros((HEIGHT, WIDTH), dtype=bool)
    land[4:20, 6:42] = True
    regions = np.full((HEIGHT, WIDTH), -1, dtype=np.int16)
    regions[4:20, 6:22] = 0           # a wide wood
    regions[4:12, 22:32] = 1          # a marsh
    regions[12:20, 22:32] = 2         # mountains: named by their range
    regions[4:20, 32:42] = 3          # a sand sea
    regions[19, 40:42] = 4            # two cells: too small to read
    np.savez(world / "world_data.npz", land=land, elevation=np.where(land, 300.0, -2000.0),
             physiographic_region=regions)
    rows = [
        {"id": "phys_0000", "name": "The Greenwood", "naming_kind": "forest", "area_km2": 9.0e6},
        {"id": "phys_0001", "name": "The Reedmere", "naming_kind": "marsh", "area_km2": 3.0e6},
        {"id": "phys_0002", "name": "The Crags", "naming_kind": "range", "area_km2": 3.0e6},
        {"id": "phys_0003", "name": "The Amber Erg", "naming_kind": "desert", "sand_sea": True,
         "area_km2": 5.0e6},
        {"id": "phys_0004", "name": "The Speck", "naming_kind": "continent", "area_km2": 1.0e5},
    ]
    for row in rows:
        row["centroid"] = {"latitude_deg": 0.0, "longitude_deg": 0.0}
    (world / "physiography.json").write_text(json.dumps({"regions": rows}))
    (world / "name_registry.json").write_text(json.dumps({"records": [
        {"type": "regions", "feature_id": "phys_0001", "canonical": "The Sighing Fen"}]}))
    return world, land, regions


def test_natural_regions_letter_every_named_kind_but_those_named_elsewhere(tmp_path):
    world, _land, _regions = _world(tmp_path)
    rows, region_map = atlas_regions.natural_regions(str(world), (HEIGHT, WIDTH))
    assert region_map.shape == (HEIGHT, WIDTH)
    by_id = {row["id"]: row for row in rows}
    # A mountain region is its range's to name; a sand sea is named though
    # it is desert ground.
    assert set(by_id) == {"phys_0000", "phys_0001", "phys_0003", "phys_0004"}
    assert by_id["phys_0000"]["style"] == "forest"
    assert by_id["phys_0001"]["style"] == "wetland"
    assert by_id["phys_0003"]["style"] == "sand"
    assert by_id["phys_0004"]["style"] == "land"
    # The author's rename, as the name registry holds it.
    assert by_id["phys_0001"]["name"] == "The Sighing Fen"
    # A finer map than the saved one (a continent's) has none.
    assert atlas_regions.natural_regions(str(world), (HEIGHT * 2, WIDTH * 2)) == ([], None)
    assert atlas_regions.natural_regions(str(tmp_path / "missing"), (HEIGHT, WIDTH)) == ([], None)


def test_ranked_sets_the_largest_ground_first_and_keeps_ties_in_order():
    assert atlas_regions.ranked([(2.0, "b"), (9.0, "a"), (2.0, "c"), (0.0, "wall")]) == \
        ["a", "b", "c", "wall"]


def test_region_buckets_are_one_category_and_take_per_name_edits():
    for ref in ("lands:phys_0003", "deserts:D2", "own_regions:own_1", "ranges:M1",
                "powers:P1", "walls:Long Wall", "built:B1"):
        assert edits.valid_ref(ref)
        assert edits.REF_CATEGORIES[ref.split(":", 1)[0]] == ("region",)


def test_priority_widens_or_narrows_the_category_share_of_the_sheet():
    limits = {"region": 6, "range": 4, "power": 0, "realm": 3, "capital": 7}
    raised = edits.PlateEdits({"categories": {"region": {"priority": "higher"}}}).shares(limits)
    assert raised == {"region": 9, "range": 6, "power": 0, "realm": 3, "capital": 7}
    lowered = edits.PlateEdits({"categories": {"region": {"priority": "lower"}}}).shares(limits)
    assert lowered["region"] == 4 and lowered["range"] == 2 and lowered["realm"] == 3
    assert edits.PlateEdits({}).shares(limits) == limits


def _plate(tmp_path, *, label_edits=None, region_limit=None):
    world, land, _regions = _world(tmp_path)
    grid = Grid(WIDTH, HEIGHT, 6371.0)
    elevation = np.where(land, 300.0, -2000.0)
    biome = np.zeros((HEIGHT, WIDTH), dtype=np.int16)
    biome[4:20, 32:42] = BIOME_INDEX["hot_desert"]
    hydrology = SimpleNamespace(
        is_river=np.zeros_like(land), drainage_km2=np.zeros_like(elevation),
        lake=np.zeros_like(land), salt_pan=np.zeros_like(land),
        rivers=[], river_reaches=[], deltas=[])
    names = {"world": "Audit World", "continents": {}, "realms": {}, "cities": {},
             "ocean_sites": [], "water_sites": [], "lake_sites": [],
             "ranges": {}, "rivers": {}, "powers": {}, "deserts": {"D1": "The Burning Waste"}}
    cfg = dataclasses.replace(CONFIG, atlas_supersample=1, atlas_memory_guard=False,
                              atlas_label_profile="reference", atlas_margin=False,
                              out_dir=str(world))
    contract = atlas_labels.label_budget_contract

    def budget(*args, **kwargs):
        resolved = contract(*args, **kwargs)
        if region_limit is not None:
            resolved["limits"] = dict(resolved["limits"], region=region_limit)
        return resolved

    output = Path(tmp_path) / "02-audit.png"
    with mock.patch.object(atlas_labels, "label_budget_contract", budget):
        atlas.render_atlas(grid, cfg, elevation, land, hydrology, biome,
                           np.zeros_like(elevation), str(output), names=names, width_px=900,
                           title="Audit", mode="continent", seed=7, label_edits=label_edits)
    return atlas.PLATE_AUDITS[str(output)]


def _offered(audit):
    return {row["ref"] for row in audit["labels"] + audit["unplaced_labels"]
            if row["category"] == "region"}


def test_a_plate_offers_every_regional_name_it_can_show(tmp_path):
    audit = _plate(tmp_path)
    # The wood, the fen, the sand sea and the desert; not the mountain
    # region (its range's) nor the two-cell speck the plate cannot show.
    assert _offered(audit) == {"lands:phys_0000", "lands:phys_0001", "lands:phys_0003",
                               "deserts:D1"}
    texts = {row["ref"]: row["text"] for row in audit["labels"]}
    assert texts.get("lands:phys_0001") == "The Sighing Fen"
    json.dumps(audit)


def test_the_largest_region_claims_the_sheet_first(tmp_path):
    audit = _plate(tmp_path, region_limit=1)
    placed = [row["ref"] for row in audit["labels"] if row["category"] == "region"]
    assert placed == ["lands:phys_0000"]
    assert audit["by_class"]["region"]["budget_dropped"] == 3


def test_the_category_controls_and_per_name_edits_reach_the_new_names(tmp_path):
    hidden = _plate(tmp_path, label_edits={"categories": {"region": {"hidden": True}}})
    assert not _offered(hidden)
    one = _plate(tmp_path / "one", label_edits={
        "plates": {"02-audit": {"labels": {"lands:phys_0003": {"hidden": True}}}}})
    assert [row["ref"] for row in one["hidden_labels"]] == ["lands:phys_0003"]
    assert "lands:phys_0003" not in _offered(one)

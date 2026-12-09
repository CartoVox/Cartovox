import json

import pytest

from world.lore_override import apply_lore_overrides, get_lore_overrides, save_lore_overrides
from world.name_continuity import carry_author_data
from world.planar_grid import Sheet


def test_moved_power_follows_original_place_through_rank_swaps(tmp_path):
    marker = {"map_position": [20, -10], "origin_legend": "At the old meeting place"}
    gone = {"map_position": [33, 11]}
    overrides = {"places_of_power": {"poi_1": marker, "P2": gone}}
    save_lore_overrides(str(tmp_path), overrides)
    before = {"sites": {"powers": {"P1": [10, 12], "P2": [40, 45]}},
              "names": {"powers": {"P1": "Bell", "P2": "Well"}}}
    report = carry_author_data(str(tmp_path), {"powers": {"P3": "P1"}}, before)
    assert report["released_entries"][0]["entry"] == gone
    assert report["released_entries"][0]["site"] == [40, 45]
    carried = get_lore_overrides(str(tmp_path))
    assert carried["places_of_power"] == {"P3": marker}
    generated = {"places_of_power": [
        {"id": "poi_1", "lat": 36, "lon": 42},
        {"id": "poi_3", "lat": 10, "lon": 12},
    ]}
    result = apply_lore_overrides(generated, carried)["places_of_power"]
    assert (result[0]["lat"], result[0]["lon"]) == (36, 42)
    assert (result[1]["lat"], result[1]["lon"], result[1]["location"]) == (-10, 20, "10.0°S, 20.0°E")
    assert result[1]["origin_legend"] == marker["origin_legend"]
    assert generated["places_of_power"][1]["lon"] == 12


def test_authored_magic_region_follows_its_region_id(tmp_path):
    saved = {"places_of_power": {"poi_1": {"map_position": [45, -18]}}}
    save_lore_overrides(str(tmp_path), saved)
    old = [{"name": "First name", "custom_lore": "", "region_brief": {"id": "violet"}}]
    new = [{}, {"name": "Second name", "custom_lore": "", "region_brief": {"id": "violet"}}]
    carry_author_data(str(tmp_path), {"powers": {}}, {"sites": {}, "names": {}}, power_rows=(old, new))
    assert get_lore_overrides(str(tmp_path))["places_of_power"] == {"P2": {"map_position": [45, -18]}}


def test_map_position_is_validated_and_flat_worlds_read_it_in_km(tmp_path):
    lore = {"places_of_power": [{"id": "poi_1", "lat": 0, "lon": 0}]}
    choices = {"places_of_power": {"P1": {"map_position": [-90, 45]}}}
    result = apply_lore_overrides(lore, choices, power_sheet=Sheet(400, 300))["places_of_power"][0]
    assert result["location"] == "100 km west, 75 km north of the middle"
    with pytest.raises(ValueError, match="valid map position"):
        save_lore_overrides(str(tmp_path), {"places_of_power": {"P1": {"map_position": [float("inf"), 0]}}})
    assert not (tmp_path / "lore_overrides.json").exists()

"""The compact professionalization world exercises its intended surfaces."""

from __future__ import annotations

import json

import numpy as np

from professionalization_world import build_professionalization_world
from world.campaign import load_campaigns
from world.climate_lab import plausibility
from world.health import SCHEMA_VERSION, load_or_build_simulation_health
from world.historical_maps import load_historical_map
from world.lore_map import build_lore_overlay
from world.map_catalog import build_map_catalog
from world.travel import solve_travel_route
from world.travel_inputs import travel_places


def test_fixture_is_semantically_deterministic(tmp_path):
    first = build_professionalization_world(tmp_path / "one")
    second = build_professionalization_world(tmp_path / "two")
    for filename in (
        "world.json", "world_config.json", "world_summary.json",
        "world_features.geojson", "world_lore.json", "campaigns.json",
        "historical_map.json", "simulation_health.json",
    ):
        assert (first / filename).read_text(encoding="utf-8") == (
            second / filename).read_text(encoding="utf-8"), filename
    with (np.load(first / "world_data.npz", allow_pickle=False) as left,
          np.load(second / "world_data.npz", allow_pickle=False) as right):
        assert left.files == right.files
        for field in left.files:
            # Ground outside every realm has no reach (NaN), the same in both.
            assert np.array_equal(left[field], right[field],
                                  equal_nan=left[field].dtype.kind == "f"), field
    for filename in (
        "01_relief.png", "02_biomes.png", "03_globes.png",
        "styles/style_modern.png", "plates/00-world.png",
        "plates/00-world-unlabelled.png", "vectors/world_map.svg",
    ):
        assert (first / filename).read_bytes() == (second / filename).read_bytes()


def test_fixture_supports_land_and_sea_travel(tmp_path):
    world = build_professionalization_world(tmp_path)
    places = travel_places(str(world))
    assert [row["name"] for row in places["places"]] == [
        "Westhaven", "Eastmere"]
    assert all("ship" in row["modes"] for row in places["places"])

    land = solve_travel_route(
        str(world), "C1", "s1", "foot", "annual", profile="balanced")
    sea = solve_travel_route(
        str(world), "C1", "s1", "ship", "annual", profile="balanced")
    assert land["distance_km"] > 0 and land["travel_days"] > 0
    assert sea["distance_km"] > 0 and sea["travel_days"] > 0
    assert land["road_share"] > 0
    assert sea["nautical"] is not None


def test_fixture_expresses_maps_health_climate_and_authoring_state(tmp_path):
    world = build_professionalization_world(tmp_path)
    catalog = build_map_catalog(world.name, str(world))
    views = {row["id"]: row for row in catalog["views"]}
    for view_id in (
        "relief", "biomes", "globes", "style_modern", "vector_sheet",
        "atlas_world_named", "atlas_world_unlabelled", "natural_regions",
        "groundwater",
    ):
        assert views[view_id]["available"], view_id

    health = load_or_build_simulation_health(str(world))
    assert health["schema_version"] == SCHEMA_VERSION
    assert health["checks"]
    climate = plausibility(str(world))
    assert climate["checks"]
    assert all("share_of_land" in row for row in climate["checks"])

    campaigns = load_campaigns(str(world))
    assert campaigns["active_id"] == "campaign_fixture"
    assert campaigns["campaigns"][0]["visible_map_views"] == ["relief"]
    chronicle = load_historical_map(str(world))
    assert chronicle["active_era_id"] == "era_fixture"
    assert chronicle["eras"][0]["events"][0]["title"] == "Meridian Road opened"
    overlay = build_lore_overlay(str(world))
    assert overlay["features"]


def test_fixture_manifest_identifies_disposable_non_user_state(tmp_path):
    world = build_professionalization_world(tmp_path)
    manifest = json.loads((world / "world.json").read_text(encoding="utf-8"))
    assert manifest["id"] == "world_professionalization"
    assert manifest["tags"] == ["fixture"]
    assert "Disposable" in manifest["notes"]


def test_the_wider_transport_modes_route_overland_at_their_own_pace(tmp_path):
    from world.travel_settings import FLYING, LAND_COSTS, MODES
    world = build_professionalization_world(tmp_path)
    places = travel_places(str(world))
    assert {"wagon", "courier", "march"} <= set(places["places"][0]["modes"])
    # A train is offered only on a world with a railway, and the rim transit
    # only on a ring; this globe has neither.
    assert {row["id"] for row in places["modes"]} == set(MODES) - {"rail", "rim"}
    routes = {mode: solve_travel_route(str(world), "C1", "s1", mode, "annual", profile="balanced", party_size=6)
              for mode in ("foot", "horse", "caravan", "wagon", "courier", "march")}
    assert routes["courier"]["travel_days"] < routes["horse"]["travel_days"] < routes["foot"]["travel_days"]
    assert routes["wagon"]["travel_days"] > routes["caravan"]["travel_days"]
    assert routes["march"]["travel_days"] > routes["foot"]["travel_days"]
    assert routes["courier"]["supplies"]["pack_animals"] == 12, "a relay rider changes horses"
    assert routes["wagon"]["supplies"]["pack_animals"] == 3 and routes["march"]["supplies"]["pack_animals"] == 2
    assert all(route["mode_label"] == MODES[mode]["label"] for mode, route in routes.items())
    # A ship sails, a train runs on rails, a river boat keeps to the water and
    # the Underworld goes by its own passages, each with no overland costs of
    # its own; the flying modes go by their ceiling and the winds.
    assert set(LAND_COSTS) == set(MODES) - {"ship", "rail", "riverboat", "underworld", "rim"} - set(FLYING)

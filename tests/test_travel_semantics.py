"""Travel objectives choose routes; one physical model times them."""

from __future__ import annotations

import json

import numpy as np
import pytest

from professionalization_world import build_professionalization_world
from world.travel_settings import PROFILES, SEASONS
from world.travel import solve_travel_route


def _route_signature(route):
    return tuple(tuple(point) for point in route["route"]["coordinates"])


@pytest.mark.parametrize("mode", ("foot", "horse", "caravan", "ship"))
@pytest.mark.parametrize("season", tuple(SEASONS))
def test_fastest_is_never_slower_than_an_alternative(tmp_path, mode, season):
    world = build_professionalization_world(tmp_path)
    result = solve_travel_route(
        str(world), "C1", "s1", mode, season, profile="fastest")
    assert {row["profile"] for row in result["alternatives"]} == (
        set(PROFILES) - {"fastest"})
    # Results are displayed to one decimal place.  A one-tenth tolerance keeps
    # a true sub-display-unit difference from becoming a false contradiction.
    assert all(result["travel_days"] <= row["travel_days"] + 0.1
               for row in result["alternatives"]), result


@pytest.mark.parametrize("mode", ("foot", "horse", "caravan", "ship"))
def test_identical_geometry_has_identical_elapsed_time(tmp_path, mode):
    world = build_professionalization_world(tmp_path)
    results = {
        profile: solve_travel_route(
            str(world), "C1", "s1", mode, "annual", profile=profile)
        for profile in PROFILES
    }
    grouped = {}
    for profile, result in results.items():
        grouped.setdefault(_route_signature(result), []).append(
            (profile, result["travel_days"], result["effective_distance_km"]))
    for rows in grouped.values():
        assert len({row[1] for row in rows}) == 1, rows
        assert len({row[2] for row in rows}) == 1, rows


def test_resource_preference_cannot_discount_time_on_an_unchanged_path(tmp_path):
    world = build_professionalization_world(tmp_path)
    before = solve_travel_route(
        str(world), "C1", "s1", "foot", "annual", profile="trade")
    archive_path = world / "world_data.npz"
    with np.load(archive_path, allow_pickle=False) as archive:
        fields = {key: np.asarray(archive[key]) for key in archive.files}
    fields["resource_primary_id"] = np.zeros_like(fields["resource_primary_id"])
    np.savez_compressed(archive_path, **fields)
    after = solve_travel_route(
        str(world), "C1", "s1", "foot", "annual", profile="trade")
    assert _route_signature(before) == _route_signature(after)
    assert before["travel_days"] == after["travel_days"]
    assert before["effective_distance_km"] == after["effective_distance_km"]


def test_response_names_preference_and_physical_costs_separately(tmp_path):
    world = build_professionalization_world(tmp_path)
    result = solve_travel_route(
        str(world), "C1", "s1", "foot", "annual", profile="trade")
    assert result["routing_score"] > 0
    assert result["effective_distance_km"] > 0
    assert result["travel_days"] == round(
        result["effective_distance_km"] / 27.0, 1)
    assert all(row["routing_score"] > 0 for row in result["alternatives"])
    assert all(row["effective_distance_km"] > 0
               for row in result["alternatives"])


def test_fixture_still_carries_the_trade_resource_after_semantics_test(tmp_path):
    """The preceding test mutates only its disposable pytest directory."""
    world = build_professionalization_world(tmp_path)
    with np.load(world / "world_data.npz", allow_pickle=False) as archive:
        assert np.count_nonzero(archive["resource_primary_id"]) > 0
    summary = json.loads(
        (world / "world_summary.json").read_text(encoding="utf-8"))
    assert summary["names"]["cities"] == {"C1": "Westhaven", "s1": "Eastmere"}


def test_a_dry_stretch_is_measured_against_the_land_not_the_sea():
    import numpy as np
    from world.travel_reading import _dry_runoff_threshold
    runoff = np.zeros((10, 10))
    land = np.zeros((10, 10), bool)
    land[:, :3] = True                      # 70% sea at 0 mm, as on a real world
    runoff[land] = np.linspace(100.0, 500.0, land.sum())
    assert _dry_runoff_threshold(runoff, None) == 0.0     # the old basis
    assert 180.0 < _dry_runoff_threshold(runoff, land) < 230.0

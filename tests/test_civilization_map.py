"""Readable settlement-map labels and route presentation."""

from types import SimpleNamespace

from world.render import (_civilization_route_segments,
                          _civilization_town_labels)
from world.sphere import Grid


def test_minor_city_labels_are_ranked_spread_out_and_keep_stable_ids():
    civilization = SimpleNamespace(
        cradles=[{"lat": 0.0, "lon": 0.0}],
        secondary=[{"lat": 20.0, "lon": 20.0}],
        towns=[
            {"lat": 0.5, "lon": 0.5, "suitability": 0.99},
            {"lat": -25.0, "lon": 70.0, "suitability": 0.91},
            {"lat": 38.0, "lon": -92.0, "suitability": 0.84},
        ],
    )
    selected = _civilization_town_labels(civilization, limit=2)
    assert [number for number, _town in selected] == [2, 3]


def test_civilization_routes_split_at_longitude_seam():
    grid = Grid(8, 5, 1000.0)
    segments = _civilization_route_segments(
        grid, [(2, 6), (2, 7), (2, 0), (2, 1)])
    assert len(segments) == 2
    assert all(len(segment) == 2 for segment in segments)

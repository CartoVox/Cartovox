"""Analytical routes and realms on a doubly periodic sheet."""
import math

import numpy as np
import pytest

from world.flat_library import _polygons
from world.line_geometry import split_sheet_line
from world.planar_grid import PlanarGrid
from world.road_network import candidate_pairs
from world.settlement import realm_flood
from world.transport_routing import PlanarRouter, SolveMemo, path_km


def test_route_candidates_search_approaches_and_cost_bounds_share_both_joins():
    grid = PlanarGrid(12, 8, 10., edge="wrap")
    pts = [(0, 0), (7, 11)]
    chords, radius = grid.chord_points(pts)
    pairs = dict(major_count=2, radius_km=radius, max_link_km=14.2)
    assert candidate_pairs(chords, [1, 1], **pairs,
                           periods=np.array([grid.width_km, grid.height_km]) / radius) == [(0, 1)]
    assert candidate_pairs(chords, [1, 1], **pairs) == []
    mask = np.zeros((8, 12), bool)
    mask[np.ix_([0, 7], [0, 11])] = True
    router = PlanarRouter(mask, grid)
    cost = np.ones(mask.shape)
    path = router.solve(cost, *pts, max_cost=14.2)
    assert path == pts and path_km(path, router) == pytest.approx(math.sqrt(2) * 10)
    assert router.solve(cost, *pts, max_cost=14) is None
    water = np.zeros(mask.shape, int)
    water[7, 0] = 1
    cost_km, approach = router.shore_access((0, 0), water, 10.1)[1]
    assert cost_km == 10 and approach == [(0, 0), (7, 0)]
    mask[7, 0] = mask[0, 11] = False
    assert PlanarRouter(mask, grid).solve(cost, *pts) is None
    assert PlanarRouter(mask, grid, diagonal_links=mask).solve(cost, *pts) == pts
    assert PlanarRouter(mask, PlanarGrid(12, 8, 10, edge="sea")).solve(cost, *pts) is None


def test_directional_sea_route_uses_the_row_join_only_on_a_torus():
    from world.decision_routing import sailing_cost_surface
    from world.travel_geometry import SheetTravelGrid
    mask = np.ones((8, 12), bool)
    zero = np.zeros(mask.shape)
    for wraps, expected in [(True, 10.), (False, 70.)]:
        grid = SheetTravelGrid(12, 8, 10., wraps)
        _cost, _wind, _current, km = sailing_cost_surface(
            mask, np.ones(mask.shape), zero, zero, zero, zero, (0, 5),
            "outbound", grid.radius_km, with_km=True, grid=grid)
        assert km[7, 5] == pytest.approx(expected)


def test_torus_memo_refuses_a_change_across_the_join(tmp_path):
    grid = PlanarGrid(30, 20, 10., edge="wrap")
    mask = np.ones((20, 30), bool)
    cost = np.ones(mask.shape)
    router = PlanarRouter(mask, grid)
    memo = SolveMemo(router, cost)
    a, b = (1, 1), (18, 1)
    memo.remember(a, b, 31., router.solve(cost, a, b, max_cost=31.))
    path = str(tmp_path / "routes.npz")
    memo.save(path)
    saved = SolveMemo.read(path)
    for cell, reusable in [((19, 1), False), ((10, 16), True)]:
        revised = cost.copy()
        revised[cell] = 5
        assert SolveMemo(router, revised, saved).recall(a, b, 31.)[0] is reusable


def test_realm_growth_and_polygon_area_on_a_corner():
    grid = PlanarGrid(12, 8, 10., edge="wrap")
    cc = np.ones((8, 12))
    own, distance = realm_flood(cc, [(0, 0)], [1.], [1.5], wrap_rows=True)
    assert own[-1, -1] == 0 and distance[-1, -1] == pytest.approx(1.414)
    open_own, _ = realm_flood(cc, [(0, 0)], [1.], [1.5], wrap_columns=False)
    assert open_own[-1, 0] == open_own[0, -1] == -1
    mask = np.zeros_like(cc, bool)
    mask[np.ix_([0, 7], [0, 11])] = True
    polys = _polygons(mask, grid)
    assert len(polys) == 1 and len(polys[0]) == 1
    ring = np.array(polys[0][0])
    assert tuple(np.ptp(ring, axis=0)) == (20., 20.)
    assert (ring[:-1, 0] @ ring[1:, 1] - ring[:-1, 1] @ ring[1:, 0]) / 2 == 400.


def test_corner_and_offset_crossings_retain_length_and_direction():
    for end, count in [((-175, -85), 2), ((-175, -87), 3)]:
        start = (175, 85)
        parts = split_sheet_line([start, end], (360, 180))
        assert len(parts) == count
        assert parts[0][0] == list(start) and parts[-1][-1] == list(end)
        length = sum(np.linalg.norm(np.diff(part, axis=0), axis=1).sum() for part in parts)
        assert length == pytest.approx(math.hypot(end[0] + 360 - start[0], end[1] + 180 - start[1]))


@pytest.mark.parametrize(("plane", "valid"), [
    ({"wraps": True, "adjacency_version": 2}, True),
    ({"wraps": False, "adjacency_version": 2}, False),
    ({"wraps": False, "adjacency_version": 1}, True),
    ({"wraps": False}, True),
])
def test_sheet_source_edge_contract_survives_reload(tmp_path, plane, valid):
    import json
    from world.transport_facts import read_transport_source
    from world.transport_routing import MODEL_VERSION

    source = {"schema_version": 1, "coordinate_units": "grid row, column",
              "grid": {"height": 8, "width": 12, "radius_km": 6371,
                       "plane": dict(plane, cell_km=10.0)},
              "settlement": {"routing_model": MODEL_VERSION, "railways": [[[1, 0], [1, 11]]]},
              "names": {"cities": {}}}
    (tmp_path / "transport_source.json").write_text(json.dumps(source))
    if valid:
        assert read_transport_source(tmp_path) == source
    else:
        with pytest.raises(ValueError, match="nonadjacent"):
            read_transport_source(tmp_path)

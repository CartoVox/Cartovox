"""Click routes use only descending saved drainage and become ordinary lines."""
import numpy as np
import pytest

from studio_routes.world_actions import dispatch_world_action_route
from world.river_inclusion import line_cells
from world.river_lines import _place


def point(row, col):
    place = _place(row * 12 + col, 12, 9)
    return [place["lon"], place["lat"]]


@pytest.fixture
def routes(tmp_path):
    folder = tmp_path / "world_click"
    folder.mkdir()
    rows, cols = np.indices((9, 12))
    head = 900. - rows * 100
    land = rows < 7
    lake = np.where((rows == 6) & (cols >= 7), 0, -1)
    channel = np.where(land & (lake < 0), (rows + 1) * 12 + cols, -1)
    side = np.where(channel >= 0, (rows + 1) * 12 + (cols + 1) % 12, -1)
    # A dry hollow and a lake with a surface above the inflow cell.
    channel[4, 0] = side[4, 0] = -1
    head[6, 8] = 700
    np.savez(folder / "world_data.npz", land=land, lake_id=lake, channel_receiver=channel,
             flow_receiver_a=channel, flow_receiver_b=side, hydrology_routing_elevation_m=head)

    def request(row, col, **kwargs):
        return dispatch_world_action_route("/api/worlds/world_click/river-suggestions",
                                           body={"source": point(row, col), **kwargs},
                                           worlds_root=str(tmp_path))
    return request, head, lake, land


def test_distinct_downhill_lines_end_at_real_water(routes):
    request, head, lake, land = routes
    offers = request(1, 4).body["routes"]
    assert 2 <= len(offers) <= 5
    footprints = [tuple(line_cells(route, 12, 9)) for route in offers]
    assert len(set(footprints)) == len(offers)
    for route, cells in zip(offers, footprints):
        assert cells[0] == 16
        assert np.all(np.diff(head.ravel()[list(cells)]) <= 0)
        assert all(land.flat[c] and lake.flat[c] < 0 for c in cells[:-1])
        assert (lake.flat[cells[-1]] >= 0 if route["end"] == "lake" else not land.flat[cells[-1]])
    assert {route["end"] for route in offers} == {"lake", "sea"}
    assert request(1, 4, meander=100).body["routes"][0] != offers[0]
    for row, col in ((4, 0), (7, 6), (6, 7)):
        assert request(row, col).body["routes"] == []


def test_tributary_stops_at_first_cell_of_selected_parent(routes):
    request, *_ = routes
    parent = request(1, 4).body["routes"][0]
    target = set(line_cells(parent, 12, 9))
    offers = request(1, 3, parent=parent["points"]).body["routes"]
    assert offers
    for branch in offers:
        cells = line_cells(branch, 12, 9)
        assert branch["end"] == "join" and cells[-1] in target
        assert not target.intersection(cells[:-1])


def test_route_inputs_and_revision(routes):
    request, *_ = routes
    assert request(1, 2, active_revision="old").status == 409
    assert request(1, 2, meander=101).status == 400
    assert request(1, 2, parent=[[0, 0]]).status == 400


def test_long_straight_downhill_run_fits_an_ordinary_line():
    from world.river_suggestions import _routes
    width = 2200
    head = np.arange(width, 0, -1, dtype=float)
    water = np.zeros(width, dtype=int)
    water[1700] = 1
    down = np.arange(1, width + 1)
    offers = _routes(0, width, head, water, [down], None, 100)
    assert len(offers) == 1 and len(offers[0]["points"]) <= 500
    np.testing.assert_array_equal(line_cells(offers[0], width, 1), np.arange(1701))

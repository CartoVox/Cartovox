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


def _settlement_world():
    import numpy as np
    grid = Grid(48, 24, 1000.0)
    land = np.zeros((24, 48), dtype=bool)
    land[6:18, 10:30] = True
    civilization = SimpleNamespace(
        suitability=np.where(land, 0.8, 0.0),
        cradles=[{"lat": 0.0, "lon": -30.0}],
        secondary=[{"lat": 15.0, "lon": -10.0}],
        towns=[{"lat": -10.0, "lon": -50.0, "suitability": 0.9}],
    )
    hydro = SimpleNamespace(is_major_river=np.zeros_like(land))
    settlement = SimpleNamespace(roads=[[(12, 12), (12, 20)]], road_class=["trunk"],
                                 sea_lanes=[])
    names = {"cities": {"C1": "Aster", "s1": "Blue Quay", "t1": "Fen"}}
    return grid, land, civilization, hydro, settlement, names


def test_the_settlement_sheet_is_a_bare_map_not_a_chart(tmp_path):
    """No page, axes or colour bar: the whole picture is the world, so the
    World map projects it and reads cells from it edge to edge."""
    import numpy as np
    from PIL import Image
    from world.render import render_civilization
    from world.map_appearance import ramp, ramp_stops, sea_colour_depth
    grid, land, civ, hydro, settlement, names = _settlement_world()
    out = tmp_path / "12_civilisation.png"
    render_civilization(grid, land, civ, hydro, str(out), names=names,
                        settlement=settlement, elev=np.where(land, 400.0, -2000.0))
    with Image.open(out) as image:
        assert image.width == 2 * image.height
        assert image.width % grid.w == 0 and image.width >= 1000
        pixels = np.asarray(image.convert("RGB"))
    # Open sea takes the same saved depth and colour as the relief.
    expected = ramp(sea_colour_depth(-2000.), ramp_stops("natural")[1]).astype(np.uint8)
    for corner in (pixels[0, 0], pixels[0, -1], pixels[-1, 0], pixels[-1, -1]):
        assert np.allclose(corner, expected, atol=1)


def test_the_settlement_and_landmarks_keys_come_from_their_own_colours():
    from world.sheet_style import (SUITABILITY_STOPS, landmarks_key,
                                   settlement_key)
    key = settlement_key()
    assert key["label"] == "Settlement suitability"
    assert len(key["gradient"]) == len(SUITABILITY_STOPS)
    assert {row["label"] for row in key["swatches"]} >= {"Capital", "Road", "Sea lane"}
    assert landmarks_key()["unit"] == "m"


def test_lowest_settlement_suitability_reads_as_land_on_paper():
    import numpy as np

    from world.map_appearance import _to_oklab, ramp_stops
    from world.render import suitability_colours
    from world.sheet_style import settlement_key

    lowland_paper = ramp_stops("paper")[0][0][1]
    scores = np.array([0.0, 0.3, 0.55, 0.78, 1.0])
    colours = suitability_colours(scores)
    assert np.array_equal(colours[0], lowland_paper)
    assert np.all(np.diff(_to_oklab(colours)[:, 0]) < 0)
    assert colours[2:].tolist() == [[226, 182, 118], [205, 128, 80], [158, 72, 52]]
    assert settlement_key()["gradient"][0] == "#e8d9b6 0.0%"

"""The shared river course: smooth, physical, pinned to the routed cells."""
from __future__ import annotations

import numpy as np

from world import river_course as rc


def _grid(width=40, height=20):
    land = np.ones((height, width), dtype=bool)
    land[:, :3] = False            # sea down the left edge
    water = np.zeros((height, width), dtype=bool)
    water[8:12, 20:24] = True      # a lake
    return land, water


def _cells(pairs, width):
    return [row * width + col for row, col in pairs]


def test_a_course_starts_and_ends_on_its_routed_cell_centres_and_bends_between():
    width, height = 40, 20
    land, water = _grid(width, height)
    path = _cells([(5, 30), (6, 29), (7, 28), (8, 28), (9, 27), (10, 26), (11, 26), (12, 25)], width)
    attributes = {"id": 3, "morphology": "meandering", "sinuosity_target": 1.5, "confinement": 0.1}
    course = rc.reach_course(path, width, height, attributes=attributes, land=land, water=water)
    assert course.shape[1] == 2 and len(course) > len(path)
    assert np.allclose(course[0], [30.5, 5.5]) and np.allclose(course[-1], [25.5, 12.5])
    # It is a curve, not a polyline of eighth-turns: many gentle turns, no sharp ones.
    vectors = np.diff(course, axis=0)
    norms = np.linalg.norm(vectors, axis=1)
    cosines = np.einsum("ij,ij->i", vectors[:-1], vectors[1:]) / np.maximum(norms[:-1] * norms[1:], 1e-9)
    turns = np.degrees(np.arccos(np.clip(cosines, -1, 1)))
    assert turns.max() < 40.0 and (turns > 1.0).mean() > 0.5
    # Deterministic: the same river is the same river on every sheet.
    again = rc.reach_course(path, width, height, attributes=attributes, land=land, water=water)
    assert np.array_equal(course, again)


def test_wander_follows_the_physics_hydrology_measured():
    long = 12.0
    torrent = rc.wander_amplitude({"morphology": "confined", "sinuosity_target": 1.04, "confinement": 0.9}, length_cells=long)
    meander = rc.wander_amplitude({"morphology": "meandering", "sinuosity_target": 1.55, "confinement": 0.1}, length_cells=long)
    short = rc.wander_amplitude({"morphology": "meandering", "sinuosity_target": 1.55, "confinement": 0.1}, length_cells=1.5)
    assert 0.0 <= torrent < 0.1 < meander <= rc.MAX_SWING_CELLS
    assert short < meander, "a short reach has no room to swing"
    assert rc.wander_amplitude({"morphology": "meandering", "sinuosity_target": 1.55, "confinement": 0.1},
                               meander_scale=0.0, length_cells=long) == 0.0


def test_the_wander_never_leaves_the_land_or_enters_a_lake():
    width, height = 40, 20
    land, water = _grid(width, height)
    # Along the coast, one cell in from the sea, and past the lake's shore.
    coast = _cells([(2, 3), (4, 3), (6, 3), (8, 3), (10, 3), (12, 3), (14, 3), (16, 3)], width)
    shore = _cells([(6, 19), (8, 19), (10, 19), (12, 19), (14, 19), (16, 19)], width)
    wild = {"id": 9, "morphology": "meandering", "sinuosity_target": 1.6, "confinement": 0.0}
    for path in (coast, shore):
        course = rc.reach_course(path, width, height, attributes=wild, land=land, water=water)
        cols = np.mod(np.floor(course[:, 0]).astype(int), width)
        rows = np.clip(np.floor(course[:, 1]).astype(int), 0, height - 1)
        assert land[rows, cols].all() and not water[rows, cols].any()


def test_a_course_crosses_the_seam_without_a_line_across_the_map():
    width, height = 40, 20
    path = _cells([(10, 38), (10, 39), (10, 0), (11, 1), (11, 2)], width)
    course = rc.reach_course(path, width, height, attributes={"id": 1, "morphology": "wandering",
                                                              "sinuosity_target": 1.2, "confinement": 0.4})
    assert np.all((course[:, 0] >= 0) & (course[:, 0] < width))
    jumps = np.abs(np.diff(course[:, 0]))
    assert (jumps > width / 2).sum() == 1, "exactly one wrap, at the seam"


def test_confluences_are_tangential_and_every_reach_gets_a_course():
    width, height = 40, 20
    land, water = _grid(width, height)
    trunk = {"id": 0, "path": _cells([(10, 10), (10, 11), (10, 12), (10, 13), (10, 14), (10, 15)], width),
             "upstream_reaches": [1, 2], "downstream_reach": -1, "mean_discharge_m3s": 50.0,
             "morphology": "meandering", "sinuosity_target": 1.3, "confinement": 0.2}
    side = {"id": 1, "path": _cells([(4, 6), (5, 7), (6, 8), (7, 9), (8, 9), (9, 10), (10, 10)], width),
            "upstream_reaches": [], "downstream_reach": 0, "mean_discharge_m3s": 20.0,
            "morphology": "wandering", "sinuosity_target": 1.2, "confinement": 0.3}
    other = {"id": 2, "path": _cells([(16, 10), (15, 10), (14, 10), (13, 10), (12, 10), (11, 10), (10, 10)], width),
             "upstream_reaches": [], "downstream_reach": 0, "mean_discharge_m3s": 5.0,
             "morphology": "confined", "sinuosity_target": 1.04, "confinement": 0.8}
    reaches = [trunk, side, other]
    assert rc.courses_for_reaches(reaches, width, height, land=land, water=water) == 3
    for reach in reaches:
        assert reach["geometry_xy"].shape[1] == 2
    # The tributary's last step heads the way the trunk sets off (east), not straight at it.
    tail = side["geometry_xy"][-1] - side["geometry_xy"][-3]
    trunk_start = trunk["geometry_xy"][2] - trunk["geometry_xy"][0]
    cosine = float(np.dot(tail, trunk_start) / (np.linalg.norm(tail) * np.linalg.norm(trunk_start)))
    assert cosine > 0.5
    # A reach without cells is left alone, and the scale multiplies the sheet.
    plain = [{"id": 7, "geometry_xy": None}]
    assert rc.courses_for_reaches(plain, width, height) == 0
    scaled = [dict(trunk)]
    rc.courses_for_reaches(scaled, width, height, scale=3.0)
    assert np.allclose(scaled[0]["geometry_xy"][0], [31.5, 31.5])


def test_the_saved_routing_walks_back_to_the_channel_and_gives_up_honestly():
    width = 10
    receiver = -np.ones(40, dtype=np.int64)
    alternate = -np.ones(40, dtype=np.int64)
    is_river = np.zeros(40, dtype=bool)
    drainage = np.zeros(40)
    # 11 -> 12 -> 22 -> 23, with a hillslope split at 12 whose other receiver is not a channel.
    receiver[11], receiver[12], receiver[22] = 12, 13, 23
    alternate[12] = 22
    is_river[[11, 12, 22, 23]] = True
    drainage[[11, 12, 22, 23]] = (1, 2, 3, 4)
    assert rc.walk_receivers(11, 23, receiver, 20, alternate=alternate, channel=is_river,
                             drainage=drainage) == [11, 12, 22, 23]
    assert rc.walk_receivers(11, 39, receiver, 20, alternate=alternate) == [11, 39]
    assert list(rc.taper_widths(1.0, 3.0, 3)) == [1.0, 2.0, 3.0]

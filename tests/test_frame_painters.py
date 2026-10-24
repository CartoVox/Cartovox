"""The map painters place marks, labels, lines and edges through a frame."""

import numpy as np

from world import dynamic_map_paint as paint
from world.frames import GlobalFrame, LAEAFrame


def test_the_worlds_frame_paints_what_no_frame_paints():
    rng = np.random.default_rng(2)
    world = GlobalFrame(36, 18, 6371.0)
    mask = rng.random((36, 72)) > 0.6
    np.testing.assert_array_equal(paint._inner_boundary(mask, world), paint._inner_boundary(mask))
    rgb = rng.uniform(0, 255, (36, 72, 3))
    np.testing.assert_array_equal(paint._paint_graticule(rgb.copy(), True, world),
                                  paint._paint_graticule(rgb.copy(), True))
    regions = rng.integers(0, 4, (36, 72))
    region = {"centroid": {"latitude_deg": 12.5, "longitude_deg": -170.0}}
    assert (paint._region_label_anchor(regions, 2, region, 2, world)
            == paint._region_label_anchor(regions, 2, region, 2))
    body = {"centroid": {"latitude_deg": -80.0, "longitude_deg": 179.0}}
    assert (paint._aquifer_label_anchor(regions, 1, body, world)
            == paint._aquifer_label_anchor(regions, 1, body))
    assert paint._copies(72, world) == paint._copies(72) == (-72, 0, 72)


def test_a_continent_frame_does_not_wrap():
    frame = LAEAFrame(0.0, 180.0, 50.0, 40, 30, 6371.0)
    mask = np.zeros(frame.shape, bool)
    mask[:, :2] = True
    # On the world the west column meets the empty east column across the
    # date line, an edge; a continent's frame ends there, and the place
    # goes on past it, so its last column is no edge.
    assert paint._inner_boundary(mask)[1:-1, 0].all()
    assert not paint._inner_boundary(mask, frame)[1:-1, 0].any()
    assert not paint._boxes_overlap_wrapped((0, 0, 4, 4), (36, 0, 40, 4), 40, frame=frame)
    assert paint._boxes_overlap_wrapped((0, 0, 4, 4), (36, 0, 40, 4), 40)
    assert paint._copies(40, frame) == (0,)


def test_labels_aim_through_the_frame():
    frame = LAEAFrame(-35.0, 179.0, 25.0, 64, 48, 6371.0)
    regions = np.zeros(frame.shape, dtype=int)
    centre = {"centroid": {"latitude_deg": -35.0, "longitude_deg": 179.0}}
    assert paint._region_label_anchor(regions, 0, centre, 1, frame) == (32, 24)
    # Off the frame: the label goes to a cell of its region instead.
    far = {"centroid": {"latitude_deg": 40.0, "longitude_deg": 0.0}}
    regions[10, 20] = 3
    assert paint._region_label_anchor(regions, 3, far, 1, frame) == (20, 10)


def test_a_graticule_curves_on_a_continent():
    frame = LAEAFrame(60.0, 10.0, 60.0, 80, 60, 6371.0)
    rgb = np.full(frame.shape + (3,), 100.0)
    out = paint._paint_graticule(rgb.copy(), True, frame)
    lines = (out != 100.0).any(axis=-1)
    assert lines.any()
    # A parallel is not a row here: no row is wholly a line.
    assert not lines.all(axis=1).any()
    band = np.floor(frame.lat_deg / 30.0)
    crossing = np.zeros(frame.shape, bool)
    crossing[1:] |= band[1:] != band[:-1]
    assert lines[crossing].all()
    # Drawn at twice the frame's cells, the same lines at the finer grid.
    fine = paint._paint_graticule(np.full((120, 160, 3), 100.0), True, frame)
    assert (fine != 100.0).any(axis=-1).any()


def test_edge_helpers_wrap_only_where_the_frame_does():
    from world.catchments import divide_cells
    from world.geological_survey import contact_mask
    from world.river_course import projected_parts
    world = GlobalFrame(8, 4, 6371.0)
    frame = LAEAFrame(10.0, 20.0, 50.0, 8, 4, 6371.0)
    # Two halves, which meet in the middle and, on the world, at the date line.
    ids = np.where(np.arange(8) < 4, 1, 2)[None, :].repeat(4, axis=0)
    land = np.ones((4, 8), bool)
    visible = np.ones((4, 8), bool)
    assert contact_mask(ids, visible)[:, 0].all()
    assert contact_mask(ids, visible, world)[:, 0].all()
    assert not contact_mask(ids, visible, frame)[:, 0].any()
    assert contact_mask(ids, visible, frame)[:, 4].all()
    assert divide_cells(ids, land)[:, [0, 7]].all()
    assert not divide_cells(ids, land, frame=frame)[:, [0, 7]].any()
    assert divide_cells(ids, land, frame=frame)[:, [3, 4]].all()
    # A course leaving a continent's frame is not folded back onto it.
    points = [(7.5, 1.0), (8.5, 1.2), (9.5, 1.4)]
    assert projected_parts(points, 8, 4) == [[(0.5, 1.2), (1.5, 1.4)]]
    kept = projected_parts(points, 8, 4, split_seam=False, wrap=False)
    assert kept == [[(7.5, 1.0), (8.5, 1.2), (9.5, 1.4)]]


def test_world_marks_land_on_their_ground_on_a_continent(tmp_path):
    (tmp_path / "world_config.json").write_text('{"radius_km": 6371.0}')
    np.savez_compressed(tmp_path / "world_data.npz", elevation=np.zeros((18, 36), np.float32))
    world = GlobalFrame(36, 18, 6371.0)
    # On the world's own grid a mark's pixel is its pixel.
    frame, place = paint._world_placer(str(tmp_path), (72, 36), (2, 2))
    assert frame.same_grid(world)
    assert place(13.0, 7.0) == (13.0, 7.0)
    # On a continent, a world cell's centre lands on the continent pixel of
    # its latitude and longitude.
    continent = LAEAFrame(5.0, -175.0, 100.0, 40, 30, 6371.0)
    frame, place = paint._world_placer(str(tmp_path), (80, 60), (2, 2), continent)
    assert frame is continent
    x, y = place((0 + 0.5) * 2, (8 + 0.5) * 2)
    fx, fy = continent.fractions(world.row_lat_deg[8], world.col_lon_deg[0])
    np.testing.assert_allclose((x, y), (fx * 80, fy * 60), atol=1e-9)

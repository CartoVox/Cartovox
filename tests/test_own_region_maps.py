"""The author's own regions on a continent's, region's or disc's own map
(world/own_region_maps.py, world/own_regions.FrameGround): drawn on the
map's plane, kept in degrees, read back onto that plane and the World
map's grid alike."""

from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np
import pytest

from tests.test_own_regions import _box, _create, world  # noqa: F401 -- the fixture
from world import own_region_maps as orm
from world import own_regions as own
from world.frames import LAEAFrame


def _frame(lat0=40.0, lon0=10.0, cell_km=20.0, width=160, height=120, radius_km=6371.0):
    return LAEAFrame(lat0, lon0, cell_km, width, height, radius_km)


def _ground(frame, land=None):
    shape = (frame.h, frame.w)
    land = np.ones(shape, dtype=bool) if land is None else land
    return own.FrameGround(frame, land, np.where(land, 0, -1).astype(np.int32))


def _plane_ring(frame, points_km, close=True):
    """Plane points (km) as a [lon, lat] ring, as the panel sends one: a
    point every few km along each edge drawn, so the edges are the plane's
    straight lines."""
    points = np.asarray(points_km, dtype=float)
    ends = np.roll(points, -1, axis=0) if close else points[1:]
    dense = []
    for a, b in zip(points if close else points[:-1], ends):
        steps = max(1, int(math.ceil(math.hypot(*(b - a)) / 10.0)))
        dense.extend(a + (b - a) * k / steps for k in range(steps))
    if not close:
        dense.append(points[-1])
    xs, ys = np.asarray(dense, dtype=float).T
    lat, lon = frame.inverse_km(xs, ys)
    return [[round(float(b), 6), round(float(a), 6)] for a, b in zip(lat, lon)]


def _plane_fill(frame, points_km):
    """The cells a plane polygon holds, filled on the plane itself."""
    xs, ys = np.asarray(points_km, dtype=float).T
    return own.fill((xs - frame.x_min_km) / frame.cell_km, (frame.y_max_km - ys) / frame.cell_km,
                    frame.w, frame.h, wrap=False)


# ---------------------------------------------------------------------------
# Round trips
# ---------------------------------------------------------------------------

def test_a_shape_drawn_on_a_continent_comes_back_on_its_own_cells():
    frame = _frame()
    corners = [(-900, 700), (600, 900), (1100, -300), (-200, -1000), (-1200, -100)]
    ground = _ground(frame)
    drawn = ground.mask([_plane_ring(frame, corners)])
    expected = _plane_fill(frame, corners)
    # The ring in degrees fills the very cells the plane polygon holds,
    # bar a cell where an edge passes within rounding of a centre.
    assert drawn.sum() > 1000
    assert (drawn ^ expected).sum() <= 0.01 * expected.sum()


def test_cells_painted_on_a_frame_trace_back_exactly():
    frame = _frame()
    ground = _ground(frame)
    rows, cols = np.ogrid[:frame.h, :frame.w]
    mask = ((rows - 60) ** 2 + (cols - 70) ** 2 <= 30 ** 2) & ~((rows - 60) ** 2 + (cols - 70) ** 2 <= 8 ** 2)
    rings = ground.trace(mask)
    assert len(rings) == 2
    assert (ground.mask(rings) == mask).all()


def test_a_shape_drawn_round_a_discs_hub_takes_in_the_hub():
    globe = 2000.0
    disc = LAEAFrame(90.0, 0.0, 10.0, 200, 200, globe)
    ground = _ground(disc)
    turn = np.linspace(0.0, 2 * math.pi, 64, endpoint=False)
    circle = [(500.0 * math.sin(a), 500.0 * math.cos(a)) for a in turn]
    ring = _plane_ring(disc, circle)
    mask = ground.mask([ring])
    rows, cols = np.ogrid[:disc.h, :disc.w]
    reach = (rows + 0.5 - 100) ** 2 + (cols + 0.5 - 100) ** 2
    assert mask[100, 100] and mask[reach <= 45 ** 2].all() and not mask[reach >= 55 ** 2].any()
    # On the World map's grid the same ring is the polar cap it encircles.
    lat_edge = 90.0 - math.degrees(2 * math.asin(500.0 / (2 * globe)))
    world_mask = own.rings_mask([ring], 72, 36)
    centres = 90.0 - (np.arange(36) + 0.5) * 5.0
    assert world_mask[centres > lat_edge + 3].all() and not world_mask[centres < lat_edge - 3].any()


def test_a_brush_on_a_disc_reaches_its_radius_on_the_plane():
    disc = LAEAFrame(90.0, 0.0, 10.0, 200, 200, 2000.0)
    ground = _ground(disc)
    path = _plane_ring(disc, [(-300.0, 0.0), (300.0, 0.0)], close=False)
    mask = ground.brush(path, 100.0)
    assert mask[100, 100] and mask[100, 70] and mask[100, 130]
    assert mask[90, 100] and not mask[85, 100] and not mask[100, 45]


# ---------------------------------------------------------------------------
# Changes drawn on a finer map
# ---------------------------------------------------------------------------

@pytest.fixture
def on_map(world, monkeypatch):  # noqa: F811
    """The world's own regions read on a continent-like frame over its
    land, served as world/own_region_maps.read_map serves a built map."""
    from world import own_region_maps
    frame = _frame(lat0=30.0, lon0=-60.0, cell_km=40.0, width=150, height=120)
    land = np.ones((frame.h, frame.w), dtype=bool)
    natural = np.zeros((frame.h, frame.w), dtype=np.int32)
    natural[:, 75:] = 1

    def read_map(world_dir, value):
        held = own.state(world_dir)
        read = own.read_on(own.FrameGround(frame, land, natural), held["document"], held["known"])
        read["ref"] = "continent:1"
        return read

    monkeypatch.setattr(own_region_maps, "read_map", read_map)
    return frame, read_map


def test_a_region_drawn_on_a_finer_map_is_kept_in_degrees_for_every_map(world, on_map):  # noqa: F811
    frame, read_map = on_map
    corners = [(-1010, 810), (910, 790), (890, -710), (-990, -690)]
    listing = own.change(str(world), {"action": "create", "revision": 0, "name": "Hinterland",
                                      "map": "continent:1", "shape": {"ring": _plane_ring(frame, corners)}})
    assert listing["map"] == "continent:1" and listing["regions"][0]["area_km2"] > 0
    saved = json.loads((world / own.FILE).read_text())["regions"][0]
    ring = saved["parts"][0]["rings"][0]
    assert all(-180 <= lon <= 180 and -90 <= lat <= 90 for lon, lat in ring)
    here = read_map(str(world), "continent:1")["masks"]["own_0001"]
    assert (here ^ _plane_fill(frame, corners)).sum() <= 0.01 * here.sum()
    # The World map reads the same ground at its own detail.
    world_mask = own.own_masks(str(world))["own_0001"]
    assert world_mask.any()
    lat, lon = frame.inverse_km(0.0, 0.0)
    row = int((90.0 - float(lat)) / 180.0 * world_mask.shape[0])
    col = int((float(lon) + 180.0) / 360.0 * world_mask.shape[1])
    assert world_mask[row, col]


def test_ground_painted_on_a_finer_map_keeps_its_edges_after_world_map_changes(world, on_map):  # noqa: F811
    frame, read_map = on_map
    _create(world, "West Coast", _box(6, 30, 10, 20))
    before = read_map(str(world), "continent:1")["masks"]["own_0001"].copy()
    stroke = _plane_ring(frame, [(-1500.0, 0.0), (1500.0, 0.0)], close=False)[::10]
    own.change(str(world), {"action": "paint", "revision": 1, "id": "own_0001", "mode": "add",
                            "map": "continent:1", "shape": {"path": stroke, "radius_km": 60}})
    painted = read_map(str(world), "continent:1")["masks"]["own_0001"]
    stripe = painted & ~before
    assert stripe.any() and stripe.sum() < 0.2 * painted.size
    # A change on the World map elsewhere never retraces the fine stroke.
    own.change(str(world), {"action": "paint", "revision": 2, "id": "own_0001", "mode": "add",
                            "shape": {"ring": _box(30, 34, 60, 70)}})
    after = read_map(str(world), "continent:1")["masks"]["own_0001"]
    assert (after & stripe).sum() == stripe.sum()


def test_a_split_on_a_finer_map_leaves_two_regions_meeting_on_the_cut(world, on_map):  # noqa: F811
    frame, read_map = on_map
    corners = [(-1000, 800), (900, 800), (900, -700), (-1000, -700)]
    own.change(str(world), {"action": "create", "revision": 0, "name": "Hinterland", "map": "continent:1",
                            "shape": {"ring": _plane_ring(frame, corners)}})
    whole = read_map(str(world), "continent:1")["masks"]["own_0001"].copy()
    cut = [(-1200, 900), (0, 900), (0, -900), (-1200, -900)]
    listing = own.change(str(world), {"action": "split", "revision": 1, "id": "own_0001", "name": "West End",
                                      "map": "continent:1", "shape": {"ring": _plane_ring(frame, cut)}})
    assert listing["selected"] == "own_0002"
    masks = read_map(str(world), "continent:1")["masks"]
    assert not (masks["own_0001"] & masks["own_0002"]).any()
    assert ((masks["own_0001"] | masks["own_0002"]) == whole).all()
    world_masks = own.own_masks(str(world))
    assert not (world_masks["own_0001"] & world_masks["own_0002"]).any()


def test_merged_regions_keep_both_parts(world):  # noqa: F811
    _create(world, "North", _box(6, 12, 10, 20))
    _create(world, "South", _box(20, 26, 10, 20))
    own.change(str(world), {"action": "merge", "revision": 2, "id": "own_0001", "into": "own_0002"})
    saved = json.loads((world / own.FILE).read_text())["regions"]
    assert [row["id"] for row in saved] == ["own_0002"] and len(saved[0]["parts"]) == 2
    assert own.own_masks(str(world))["own_0002"].sum() == 6 * 10 * 2


def test_a_natural_region_painted_on_a_finer_map(world, on_map):  # noqa: F811
    frame, read_map = on_map
    stroke = _plane_ring(frame, [(-2000.0, 0.0), (-1000.0, 0.0)], close=False)[::10]
    own.change(str(world), {"action": "paint", "revision": 0, "id": "phys_0001", "mode": "add",
                            "map": "continent:1", "shape": {"path": stroke, "radius_km": 80}})
    natural = read_map(str(world), "continent:1")["natural"]
    assert (natural[:, :75] == 1).any()


def test_the_field_on_a_finer_map_carries_its_plane(world, on_map):  # noqa: F811
    frame, _read_map = on_map
    _create(world, "West Coast", _box(6, 30, 10, 20))
    payload = own.field_payload(str(world), "continent:1")
    length = int.from_bytes(payload[4:8], "little")
    header = json.loads(payload[8:8 + length])
    assert header["map"] == "continent:1" and header["frame"]["lat0"] == pytest.approx(30.0)
    size = header["width"] * header["height"]
    assert (header["width"], header["height"]) == (frame.w, frame.h)
    assert len(payload) == 8 + length + size * 3 + (size + 7) // 8


# ---------------------------------------------------------------------------
# What the finer maps read
# ---------------------------------------------------------------------------

def test_the_maps_are_named_and_parsed():
    assert orm.parse_map("continent:3") == {"kind": "continent", "number": 3}
    assert orm.parse_map({"kind": "region", "region": "r1a", "level": "high"}) \
        == {"kind": "region", "region": "r1a", "level": "high"}
    with pytest.raises(ValueError):
        orm.parse_map("region:../x:standard")


def test_a_large_frame_is_read_in_steps():
    frame = _frame(width=3000, height=1500)
    land = np.zeros((frame.h, frame.w), dtype=bool)
    small, small_land, _natural = orm.sampled(frame, land, np.full(land.shape, -1))
    assert max(small.w, small.h) <= orm.MAX_SIDE
    assert small.x_min_km == frame.x_min_km and small.cell_km == pytest.approx(frame.cell_km * 3)
    assert small_land.shape == (small.h, small.w)


def test_a_continent_names_each_region_along_its_spine(world, on_map):  # noqa: F811
    frame, _read_map = on_map
    corners = [(-1500, 300), (1500, 300), (1500, -300), (-1500, -300)]
    own.change(str(world), {"action": "create", "revision": 0, "name": "The Long March", "map": "continent:1",
                            "shape": {"ring": _plane_ring(frame, corners)}})
    rows, masks = orm.masks_on(str(world), frame, (frame.h, frame.w))
    features = orm.author_features(rows, masks, (frame.h, frame.w))
    assert features[0]["name"]["name"] == "The Long March" and features[0]["kind"] == "author_region"
    assert len(features[0]["path"]) >= 2 and features[0]["rank"] == 1
    from world.continent_labels import candidates
    placed = candidates(features, [], (frame.h, frame.w))
    assert placed[0]["kind"] == "author_region" and placed[0]["placement"] == "line"


def test_a_region_map_letters_its_regions():
    rows = [{"id": "own_0001", "name": "Fenmark", "label_cell": [40.0, 50.0], "extent_cells": 30.0,
             "path": [[40.0, 30.0], [40.0, 70.0]]}]
    placed = orm.label_candidates(rows, (100, 120))
    assert placed[0]["feature"] == "own_0001" and placed[0]["placement"] == "line"


def test_a_disc_exports_its_regions_on_its_own_plane(world, monkeypatch):  # noqa: F811
    from world import own_region_maps
    disc = LAEAFrame(90.0, 0.0, 20.0, 100, 100, 2000.0)
    turn = np.linspace(0.0, 2 * math.pi, 48, endpoint=False)
    ring = _plane_ring(disc, [(400.0 * math.sin(a), 400.0 * math.cos(a)) for a in turn])
    land = np.ones((disc.h, disc.w), dtype=bool)

    def read_map(world_dir, value):
        held = own.state(world_dir)
        read = own.read_on(own.FrameGround(disc, land, np.zeros(land.shape, np.int32)),
                           held["document"], held["known"])
        read["ref"] = "region:disc:standard"
        return read

    monkeypatch.setattr(own_region_maps, "read_map", read_map)
    _create(world, "The Hublands", ring)
    features = orm.disc_features(str(world), "disc", "standard")
    assert features[0]["properties"]["name"] == "The Hublands"
    outer = features[0]["geometry"]["coordinates"][0][0]
    reach = [math.hypot(x, y) for x, y in outer]
    assert 360.0 <= min(reach) and max(reach) <= 440.0
    assert features[0]["properties"]["area_km2"] == pytest.approx(math.pi * 400.0 ** 2, rel=0.08)


def test_drawn_paths_are_densified_only_where_long():
    points = np.array([[0.0, 0.0], [10.0, 0.0], [10.0, 0.1]])
    dense = own.densified(points, 1.0)
    assert len(dense) == 10 + 1 + 10 and (dense[0] == points[0]).all()


def test_a_ring_that_stays_off_the_pole_is_unchanged():
    points = own._unwrap(_box(6, 12, 10, 14))
    assert (own.closed_round_pole(points) == points).all()


def test_the_regions_file_names_no_rings_outside_parts(world: Path):  # noqa: F811
    _create(world, "West Coast", _box(6, 30, 10, 14))
    saved = json.loads((world / own.FILE).read_text())["regions"][0]
    assert "rings" not in saved and saved["parts"][0]["rings"]

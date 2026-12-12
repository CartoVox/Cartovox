"""The same closed ribbon feeds Candidates, the saved floor and RD49."""
from dataclasses import replace
import json
import math
from types import SimpleNamespace

import numpy as np
import pytest

from world import ringworld
from world.config import PlanetConfig, load_saved_config, write_world_config
from world.planar_grid import PlanarGrid
from world.ring_globe_detail import belt_cells
from world.ring_path import BeltPath


BENDS = [18.25, 0, 0, 0, 0, 0]


def config(bends, **extra):
    return PlanetConfig(**ringworld.settings(dict(ring_globe="source", ring_path_offsets=bends,
                                                  flat_height_km=600, **extra)))


def test_zero_offsets_preserve_the_original_sampler_and_recipe(tmp_path):
    cfg = config([], ring_inclination_deg=49, ring_node_deg=-52, ring_globe_phase_deg=87)
    grid = PlanarGrid(360, 18, 10, edge="ring")
    along = grid.x2d_km * math.tau / grid.width_km + math.radians(87)
    across = grid.y2d_km * math.tau / grid.width_km
    i = math.radians(49)
    x, y, z = np.cos(across) * np.cos(along), np.cos(across) * np.sin(along), np.sin(across)
    original = (np.arctan2(y * math.cos(i) - z * math.sin(i), x) + math.radians(-52),
                np.arcsin(np.clip(y * math.sin(i) + z * math.cos(i), -1, 1)))
    for bends in ([], [0]*6, [0]*24):
        for actual, expected in zip(ringworld.globe_coordinates(grid, replace(cfg, ring_path_offsets=bends)), original):
            assert actual.tobytes() == expected.tobytes()
        assert "ring_path_offsets" not in write_world_config(str(tmp_path), config(bends))


def test_an_off_circle_island_is_read_by_preview_detail_and_reopened_ring(tmp_path):
    heights = np.full((180, 360), -100.)
    heights[69:75, 177:183] = 900.
    source = ringworld.GlobeSource(heights, None, None, ())
    grid = PlanarGrid(361, 17, 10, edge="ring")
    cfg = config(BENDS)
    assert ringworld.globe_floor(grid, config([]), source=source)[0].max() < 0
    preview = ringworld.globe_floor(grid, cfg, source=source)[0]
    assert preview[8, 180] == pytest.approx(900)
    band = belt_cells(grid, cfg, heights.shape)
    assert band[71, 180] and not belt_cells(grid, config([]), heights.shape)[71, 180]
    fine = np.repeat(np.repeat(heights * 2, 2, 0), 2, 1)
    assert ringworld.globe_floor(grid, cfg, source=replace(source, fine=fine))[0][8, 180] == pytest.approx(1800)
    write_world_config(str(tmp_path), cfg)
    saved = json.loads((tmp_path / "world_config.json").read_text())
    restored, report = load_saved_config(saved)
    assert report["is_current"] and restored.ring_path_offsets == saved["ring_path_offsets"] == BENDS
    assert np.array_equal(ringworld.globe_floor(grid, restored, source=source)[0], preview)


def test_periodic_seam_equal_arc_steps_and_normal_cross_sections():
    path = BeltPath(BENDS, math.pi / 20)
    assert path.length > math.tau
    for value in path.evaluate(np.array([-1e-8, math.tau - 1e-8])):
        assert value[0] == pytest.approx(value[1])
    cfg = config(BENDS, ring_globe_phase_deg=73, ring_inclination_deg=65, ring_node_deg=138)
    grid = SimpleNamespace(x2d_km=np.linspace(-.5, .5, 4097)[None, :],
                           y2d_km=np.array([[-.02], [0], [.02]]), width_km=1., height_km=.05)
    lon, lat = ringworld.globe_coordinates(grid, cfg)
    xyz = np.stack([np.cos(lat)*np.cos(lon), np.cos(lat)*np.sin(lon), np.sin(lat)], axis=-1)
    np.testing.assert_allclose(xyz[:, 0], xyz[:, -1], atol=1e-12)
    steps = np.diff(xyz[1], axis=0)
    np.testing.assert_allclose(np.linalg.norm(steps, axis=1), path.length / 4096, rtol=.002)
    across = xyz[2] - xyz[0]
    tangent = np.roll(xyz[1, :-1], -1, axis=0) - np.roll(xyz[1, :-1], 1, axis=0)
    assert np.max(np.abs(np.sum(tangent * across[:-1], axis=1))) < 1e-7
    np.testing.assert_allclose(np.linalg.norm(across, axis=1), 2*math.sin(.02*math.tau), atol=1e-12)


@pytest.mark.parametrize("bad", ["1,2,3,4", [0]*25, [2], [0, 0, True, 0], [0, 61, 0, 0],
                                 [1, 2, 3, float("nan")], [40, -40]*6])
def test_invalid_or_folding_belt_is_refused(bad):
    with pytest.raises(ValueError, match="belt"):
        config(bad)


def test_tight_turn_can_be_fixed_by_narrowing_the_belt():
    bends = [15, 0, 0, 0, 0, 0, 0, 0]
    with pytest.raises(ValueError, match="narrower"):
        ringworld.settings(dict(ring_globe="source", ring_path_offsets=bends))
    assert config(bends).ring_path_offsets == bends
    with pytest.raises(ValueError, match="great circle"):
        config(bends, ring_globe_mode="full_wrap")

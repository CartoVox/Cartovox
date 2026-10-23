"""A coastline mask borrows generated relief, and the relief drains to the sea.

No lake may stand on an author's land, so a hollow left in borrowed relief
was a dry pit that ended every river reaching it.
"""
import io
from dataclasses import replace
from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image

from world import import_workshop as iw
from world.config import CONFIG
from world.hydrography import condition_terrain
from world.sphere import Grid
from world.terrain_import import import_heightfield

W, H = 96, 48


def mask_import(tmp_path):
    yy, xx = np.mgrid[:H, :W]
    land = ((xx - 48) / 34) ** 2 + ((yy - 24) / 16) ** 2 < 1
    stream = io.BytesIO()
    Image.fromarray(np.where(land, 255, 0).astype(np.uint8)).save(stream, format="PNG")
    prepared = iw.prepare_generation(stream.getvalue(), "coast.png", kind="land-water")
    path = tmp_path / ("foundation" + prepared["extension"])
    path.write_bytes(prepared["data"])
    cfg = replace(CONFIG, seed=5, width=W, height=H, out_dir=str(tmp_path / "world"),
                  terrain_heightmap_path=str(path),
                  terrain_image_mode=prepared["terrain_image_mode"])
    return cfg


def reference(basins=True):
    """Generated relief: a dome, with ranges ringing deep closed basins."""
    yy, xx = np.mgrid[:H, :W]
    ground = 1500.0 - 1400.0 * (((xx - 48) / 30.0) ** 2 + ((yy - 24) / 14.0) ** 2)
    for cx, cy in ((36, 22), (60, 26)) if basins else ():
        ground -= 1600.0 * np.exp(-(((xx - cx) / 4.0) ** 2 + ((yy - cy) / 3.0) ** 2))
    return np.where(ground > 0, ground, -3000.0).astype(np.float32)


def hollows(cfg, result):
    grid = Grid(W, H, cfg.radius_km)
    conditioned = condition_terrain(grid, cfg, result.elevation, result.land)
    return [basin for basin in conditioned.basins if basin.maximum_depth_m > 1.0]


def test_borrowed_relief_drains_to_the_sea_and_the_coast_stays(tmp_path):
    cfg = mask_import(tmp_path)
    grid = Grid(W, H, cfg.radius_km)
    result = import_heightfield(cfg, grid, reference_elevation=reference())
    drainage = result.report["mapping"]["borrowed_relief_drainage"]
    assert drainage["gorges"] + drainage["raised_cells"] > 0
    assert hollows(cfg, result) == []
    # Only heights inside the author's coast moved: the coastline is what a
    # basin-free reference gives.
    plain = import_heightfield(cfg, grid, reference_elevation=reference(basins=False))
    np.testing.assert_array_equal(result.land, plain.land)
    assert result.land.any() and (~result.land).any()


def test_ground_kept_as_supplied_is_not_drained(tmp_path):
    cfg = replace(mask_import(tmp_path), terrain_ground="as_supplied")
    grid = Grid(W, H, cfg.radius_km)
    result = import_heightfield(cfg, grid, reference_elevation=reference())
    assert "borrowed_relief_drainage" not in result.report["mapping"]
    # The fixture's basins are real: undrained, they are still there.
    assert hollows(cfg, result)


@pytest.mark.parametrize("ground", ["reconstruct", "as_supplied"])
def test_the_drainage_repair_mends_borrowed_relief_but_not_ground_kept_as_supplied(
        tmp_path, monkeypatch, ground):
    from world import drainage_terrain, override

    cfg = replace(mask_import(tmp_path), out_dir=str(tmp_path), terrain_ground=ground)
    seen = {}

    class StopAtRepair(Exception):
        pass

    def spy(grid, cfg, elevation, land, *, protected=None):
        seen["land"], seen["protected"] = np.asarray(land), np.asarray(protected)
        raise StopAtRepair()

    monkeypatch.setattr(drainage_terrain, "repair", spy)
    ctx = SimpleNamespace(cfg=cfg, grid=Grid(W, H, cfg.radius_km), out_dir=str(tmp_path), seed=5,
                          step=lambda *a, **kw: None, prog=SimpleNamespace(subfn=lambda: None),
                          overrides_data={}, terrain_protection=None, previous_summary={},
                          generation=True, local_paths={})
    with pytest.raises(StopAtRepair):
        override._simulate_terrain(ctx)
    held = seen["protected"] & seen["land"]
    if ground == "reconstruct":
        assert not held.any()
    else:
        assert held.sum() == seen["land"].sum()

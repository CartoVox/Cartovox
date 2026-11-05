"""An author's land over the generated sea stands on land relief, not sea floor.

A coastline mask borrows the generated world's relief. Where the author's
land lies over the generated sea, that relief was abyssal plain -- flat, or
combed by ridge-parallel hills -- and a tester's continent drained in ruled
parallel lines. The plain now rises from the author's coast with rolling
relief, so water runs to the sea down wandering courses.
"""
import io
from dataclasses import replace

import numpy as np
import pytest
from PIL import Image

from world import import_workshop as iw
from world.config import CONFIG
from world.sphere import Grid
from world.terrain_import import import_heightfield, land_over_sea

W, H = 192, 96


def mask_import(tmp_path):
    yy, xx = np.mgrid[:H, :W]
    land = ((xx - 96) / 60) ** 2 + ((yy - 48) / 30) ** 2 < 1
    stream = io.BytesIO()
    Image.fromarray(np.where(land, 255, 0).astype(np.uint8)).save(stream, format="PNG")
    prepared = iw.prepare_generation(stream.getvalue(), "coast.png", kind="land-water")
    path = tmp_path / ("foundation" + prepared["extension"])
    path.write_bytes(prepared["data"])
    return replace(CONFIG, seed=5, width=W, height=H, out_dir=str(tmp_path / "world"),
                   terrain_heightmap_path=str(path),
                   terrain_image_mode=prepared["terrain_image_mode"])


def sea_floor(fabric):
    """The generated world: all sea, flat or combed by straight diagonal ridges."""
    yy, xx = np.mgrid[:H, :W]
    floor = np.full((H, W), -4200.0)
    if fabric:
        floor += 150.0 * np.sin((xx + yy) * 2.0 * np.pi / 6.0)
    return floor.astype(np.float32)


def downhill_directions(elevation, land):
    """Each land cell's steepest-descent step, as an index 0..7 (or -1)."""
    steps = [(-1, -1), (-1, 0), (-1, 1), (0, -1), (0, 1), (1, -1), (1, 0), (1, 1)]
    drops = []
    for dy, dx in steps:
        shifted = np.roll(np.roll(elevation, -dy, axis=0), -dx, axis=1)
        drops.append((elevation - shifted) / np.hypot(dy, dx))
    drops = np.stack(drops)
    best = np.argmax(drops, axis=0)
    best[drops.max(axis=0) <= 0.0] = -1
    return best[land]


def ruled_share(elevation, land):
    """The share of land whose downhill step is the commonest single heading.

    Ground that falls one way everywhere -- a ramp, or a comb of parallel
    ridges -- sends every river the same way; generated land spreads them.
    """
    directions = downhill_directions(elevation, land)
    directions = directions[directions >= 0]
    return float(np.bincount(directions, minlength=8).max() / max(directions.size, 1))


@pytest.mark.parametrize("fabric", [False, True])
def test_land_over_the_generated_sea_drains_like_land(tmp_path, fabric):
    cfg = mask_import(tmp_path)
    grid = Grid(W, H, cfg.radius_km)
    result = import_heightfield(cfg, grid, reference_elevation=sea_floor(fabric))
    land = result.land
    inner = land & (np.abs(np.mgrid[:H, :W][1] - 96) < 50) & (np.abs(np.mgrid[:H, :W][0] - 48) < 22)
    heights = result.elevation[inner]
    # Not a plain: the interior has relief at the scale rivers wander on.
    assert np.ptp(heights) > 200.0
    assert np.std(heights) > 50.0
    # Not the comb: rivers do not all run one way, and the ground does not
    # follow the sea floor's ridges (0.32 and 0.94 when it was borrowed).
    assert ruled_share(result.elevation, inner) < 0.25
    if fabric:
        yy, xx = np.mgrid[:H, :W]
        ridges = np.sin((xx + yy) * 2.0 * np.pi / 6.0)[inner]
        assert abs(np.corrcoef(heights, ridges)[0, 1]) < 0.2
    report = result.report["mapping"]["relief_placement"]["land_over_generated_sea"]
    assert report["land_share"] > 0.99


def test_the_coastline_is_the_authors(tmp_path):
    cfg = mask_import(tmp_path)
    grid = Grid(W, H, cfg.radius_km)
    flat = import_heightfield(cfg, grid, reference_elevation=sea_floor(False))
    combed = import_heightfield(cfg, grid, reference_elevation=sea_floor(True))
    np.testing.assert_array_equal(flat.land, combed.land)
    yy, xx = np.mgrid[:H, :W]
    drawn = ((xx - 96) / 60) ** 2 + ((yy - 48) / 30) ** 2 < 1
    # The prepared foundation resamples the drawing; its coast is the drawing's
    # to within a cell.
    assert (flat.land != drawn).mean() < 0.02


def test_generated_land_under_the_authors_land_is_kept():
    # A Quick world's grid, so the seam is measured across a real cell.
    width, height = 720, 360
    grid = Grid(width, height, CONFIG.radius_km)
    yy, xx = np.mgrid[:height, :width]
    land = ((xx - 360) / 240) ** 2 + ((yy - 180) / 120) ** 2 < 1
    # Generated land west of a coast at column 360, rising from its shore.
    reference = np.where(xx < 360, 4.0 * (360 - xx), -4000.0)
    out, report = land_over_sea(reference, land, grid, 5)
    # Generated land keeps its relief exactly; only the sea under the
    # author's land is raised, and the sea outside it is untouched.
    keep = reference > 0
    np.testing.assert_array_equal(out[keep], reference[keep])
    np.testing.assert_array_equal(out[~land], reference[~land])
    assert 0.3 < report["land_share"] < 0.7
    # It comes in from the generated land without a step.
    both = land[:, 359] & land[:, 360]
    assert np.abs(out[both, 360] - out[both, 359]).max() < 60.0
    # And is land relief further in.
    assert np.ptp(out[land & (xx > 440)]) > 300.0

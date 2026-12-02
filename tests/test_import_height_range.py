"""A heightmap's greys read raw, stretched to full range, or in metres set."""

import io
from dataclasses import replace

import numpy as np
from PIL import Image

from world import import_workshop as iw
from world.config import CONFIG
from world.hypsometry import ranged_elevation
from world.import_interview import build_interview, resolve_answers
from world.sphere import Grid
from world.terrain_import import import_heightfield

W, H = 96, 48


def _ramp() -> np.ndarray:
    """Sea at 0.2 grey, land rising from 0.5 to 0.7: a file in a narrow band."""
    field = np.full((H, W), 0.2)
    yy, xx = np.mgrid[:H, :W]
    hill = np.clip(1.0 - (((xx - 48) / 30.0) ** 2 + ((yy - 24) / 14.0) ** 2), 0, 1)
    land = hill > 0
    field[land] = 0.5 + 0.2 * hill[land]
    return field, land


def test_raw_reads_the_tones_as_stored():
    field, land = _ramp()
    elevation, report = ranged_elevation(field, land, mode="raw", sea_level=0.45,
                                         summit_m=6000.0, trench_m=8000.0)
    # 0.7 grey, measured from the 0.45 water line, is 45% of the way to white.
    assert 2600 < elevation[land].max() < 2850
    assert report["height_range"] == "raw"


def test_full_range_stretches_the_brightest_land_to_the_summit():
    field, land = _ramp()
    elevation, report = ranged_elevation(field, land, mode="full", sea_level=0.45,
                                         summit_m=6000.0, trench_m=8000.0)
    assert elevation[land].max() > 5900
    assert (elevation[land] >= 1.0).all() and (elevation[~land] <= -1.0).all()
    assert report["height_range"] == "full"


def test_metres_reads_black_and_white_as_the_heights_given():
    field, land = _ramp()
    elevation, report = ranged_elevation(field, land, mode="metres", sea_level=0.45,
                                         summit_m=6000.0, trench_m=8000.0,
                                         low_m=-4000.0, high_m=4000.0)
    # 0.7 grey between -4,000 and 4,000 m is 1,600 m; 0.2 grey is -2,400 m.
    assert abs(float(elevation[land].max()) - 1600.0) < 30.0
    assert abs(float(np.median(elevation[~land])) + 2400.0) < 1.0
    assert report["zero_tone"] == 0.5
    # White below black reads as stored instead.
    _, fallback = ranged_elevation(field, land, mode="metres", sea_level=0.45,
                                   summit_m=6000.0, trench_m=8000.0,
                                   low_m=100.0, high_m=-100.0)
    assert fallback["height_range"] == "raw"


def _import(tmp_path, **settings):
    field, _land = _ramp()
    stream = io.BytesIO()
    Image.fromarray((field * 65535).astype(np.uint16)).save(stream, format="PNG")
    prepared = iw.prepare_generation(stream.getvalue(), "height.png", kind="heightfield")
    tmp_path.mkdir(parents=True, exist_ok=True)
    path = tmp_path / ("foundation" + prepared["extension"])
    path.write_bytes(prepared["data"])
    cfg = replace(CONFIG, seed=5, width=W, height=H, out_dir=str(tmp_path / "world"),
                  terrain_heightmap_path=str(path), terrain_sea_level_auto=False,
                  terrain_sea_level_fraction=0.45,
                  terrain_image_mode=prepared["terrain_image_mode"], **settings)
    return import_heightfield(cfg, Grid(W, H, cfg.radius_km))


def test_the_build_reads_the_chosen_range(tmp_path):
    fitted = _import(tmp_path / "auto")
    full = _import(tmp_path / "full", terrain_height_range="full")
    metres = _import(tmp_path / "metres", terrain_height_range="metres",
                     terrain_height_low_m=-4000.0, terrain_height_high_m=4000.0)
    assert full.report["mapping"]["height_range"] == "full"
    assert "height_range" not in fitted.report["mapping"]
    assert np.array_equal(full.land, fitted.land)
    assert float(np.max(full.elevation)) > 5500
    assert 1300 < float(np.max(metres.elevation)) < 1700


def test_the_interview_asks_a_heightmap_and_typed_heights_mean_metres():
    interview = build_interview("heightfield")
    question = next(q for q in interview["questions"] if q["id"] == "height_range")
    assert [o["id"] for o in question["options"]] == ["keep", "raw", "full", "metres"]
    assert "height_range" not in [q["id"] for q in build_interview("colour-map")["questions"]]
    resolved = resolve_answers({"measurements": {
        "heightmap_white_m": {"value": 3000, "unit": "m"}}}, interview)
    assert resolved["settings"] == {"terrain_height_high_m": 3000.0,
                                    "terrain_height_range": "metres"}
    chosen = resolve_answers({"height_range": "full"}, interview)
    assert chosen["settings"] == {"terrain_height_range": "full"}


def test_a_shallow_winding_imported_valley_carries_a_river_to_the_sea(tmp_path):
    from world.hydrology import Hydrology

    y, x = np.indices((H, W))
    valley = np.rint(23 + 4 * np.sin(np.arange(W) / 8)).astype(int)
    island = (x > 5) & (x < W - 6) & (y > 3) & (y < H - 4)
    values = np.where(island, 35000 + W - x + 8 * np.abs(y - valley[x]), 1000)
    values[6:9, 12:18] = 60000  # A distant summit sets the image's range.
    stream = io.BytesIO()
    Image.fromarray(values.astype(np.uint16)).save(stream, format="PNG")
    prepared = iw.prepare_generation(stream.getvalue(), "valley.png", kind="heightfield",
                                     sea_level=0.5)
    path = tmp_path / "foundation.png"
    path.write_bytes(prepared["data"])
    cfg = replace(CONFIG, width=W, height=H, out_dir=str(tmp_path), terrain_heightmap_path=str(path),
                  terrain_image_mode="heightfield", terrain_sea_level_auto=False,
                  terrain_sea_level_fraction=prepared["terrain_sea_level_fraction"],
                  terrain_ground="as_supplied", terrain_height_range="raw")
    grid = Grid(W, H, cfg.radius_km)
    result = import_heightfield(cfg, grid, reference_elevation=np.zeros_like(values))
    assert result.report["mapping"]["height_sources"]["land"]["source"] == "picture"
    np.testing.assert_array_equal(result.land, island)
    hydro = Hydrology(grid, cfg, result.elevation, result.land,
                      np.full(values.shape, 1500.), np.full(values.shape, 15.)).run(erosion_passes=0)
    # Follow the actual channel through the valley's bends to its mouth.
    xs = np.arange(22, W - 6)
    ys = valley[xs]
    cells = ys * W + xs
    assert hydro.is_river[ys[0], xs[0]]
    np.testing.assert_array_equal(hydro.channel_downstream.ravel()[cells[:-1]], cells[1:])
    assert not result.land.ravel()[hydro.channel_downstream.ravel()[cells[-1]]]
    assert any(r["terminal_kind"] == "ocean" and cells[0] in r["path"]
               for r in hydro.river_branches)


def test_a_placed_high_precision_heightmap_keeps_its_coverage_and_coast(tmp_path):
    field, _ = _ramp()
    stream = io.BytesIO()
    Image.fromarray(np.rint(field * 65535).astype(np.uint16)).save(stream, format="PNG")
    prepared = iw.prepare_generation(stream.getvalue(), "hill.png", kind="heightfield",
                                     sea_level=0.45, complete_world=True)
    path = tmp_path / "foundation.png"
    path.write_bytes(prepared["data"])
    with Image.open(path) as im:
        size = (W, H)
        pixels = np.asarray(im)
        coverage = Image.fromarray(pixels != im.info["transparency"])
        land = Image.fromarray(pixels > 65535 * prepared["terrain_sea_level_fraction"])
        covered = np.asarray(coverage.resize(size, Image.Resampling.NEAREST))
        expected_land = np.asarray(land.resize(size, Image.Resampling.NEAREST))
    cfg = replace(CONFIG, width=W, height=H, out_dir=str(tmp_path), terrain_heightmap_path=str(path),
                  terrain_image_mode="heightfield", terrain_complete_world=True,
                  terrain_completion_fill="ocean", terrain_sea_level_auto=False,
                  terrain_sea_level_fraction=prepared["terrain_sea_level_fraction"])
    grid = Grid(W, H, cfg.radius_km)
    result = import_heightfield(cfg, grid, reference_elevation=np.full((H, W), -400.))
    assert covered.any() and not covered.all()
    np.testing.assert_array_equal(result.coverage, covered)
    np.testing.assert_array_equal(result.land[covered], expected_land[covered])
    reread = iw.read_source(prepared["data"], "placed.png")
    assert not reread["alpha"][0, 0] and np.any(reread["alpha"])

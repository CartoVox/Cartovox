"""Height files that leave the sea blank, stop at zero, or have gaps."""
import base64
import io
import os
import tempfile
from dataclasses import replace

import numpy as np
import pytest
from PIL import Image

from import_sheets import HEIGHT, WIDTH, heights, overlap
from world import import_workshop as iw
from world.config import CONFIG
from world.sphere import Grid
from world.terrain_import import import_heightfield
from world.terrain_interchange import sea_where_missing

METRES = heights()
LAND = METRES > 0


def confirmed(result):
    picture = Image.open(io.BytesIO(base64.b64decode(
        result["land_mask_data_url"].split(",")[1]))).convert("L")
    return np.asarray(picture.resize((WIDTH, HEIGHT), Image.Resampling.NEAREST)) > 127


def npy(array):
    buffer = io.BytesIO()
    np.save(buffer, array)
    return buffer.getvalue()


def asc(array, header="NODATA_value -9999\n"):
    rows = "\n".join(" ".join(f"{value:.1f}" for value in row) for row in array)
    return (f"ncols {WIDTH}\nnrows {HEIGHT}\nxllcorner -180\nyllcorner -90\ncellsize 1\n"
            f"{header}{rows}\n").encode()


def tif(array):
    buffer = io.BytesIO()
    Image.fromarray(array.astype(np.float32), "F").save(buffer, "TIFF")
    return buffer.getvalue()


@pytest.mark.parametrize("name,data", [
    ("nan.npy", npy(np.where(LAND, METRES, np.nan))),
    ("blank.asc", asc(np.where(LAND, METRES, -9999))),
    ("unnamed.asc", asc(np.where(LAND, METRES, -9999), header="")),
    ("nan.tif", tif(np.where(LAND, METRES, np.nan))),
    ("blank.tif", tif(np.where(LAND, METRES, -9999))),
    ("signed.tif", tif(METRES)),
], ids=lambda value: value if isinstance(value, str) else "")
def test_a_blank_sea_is_the_sea(name, data):
    result = iw.inspect(data, name)
    assert result["using_kind"] == "elevation-metres"
    assert overlap(confirmed(result), LAND) > 0.99
    if "signed" not in name:
        assert "read as sea" in result["source"]["units"]


def test_gaps_in_high_ground_are_filled_and_the_open_sea_is_not():
    plateau = METRES + 0.0
    blank = ~LAND
    hole = np.zeros_like(blank)
    row, column = np.unravel_index(np.argmax(METRES), METRES.shape)
    hole[row - 3:row + 4, column - 3:column + 4] = True
    grid, filled = sea_where_missing(np.where(blank | hole, np.nan, plateau), blank | hole)
    assert filled == hole.sum()
    assert grid[blank].max() <= -100
    assert grid[hole].min() > 500
    # A 0-1 grid keeps its relief: its sea is just under it, not 100 below.
    small, _none = sea_where_missing(np.where(blank, 0.0, METRES / METRES.max()), blank)
    assert -0.2 < small.min() < 0


def built(field, **settings):
    with tempfile.TemporaryDirectory() as folder:
        path = os.path.join(folder, "heights.npy")
        np.save(path, field)
        cfg = replace(CONFIG, width=WIDTH, height=HEIGHT, out_dir=folder,
                      terrain_heightmap_path=path, terrain_image_mode="elevation-metres",
                      terrain_sea_level_fraction=0.0, terrain_sea_level_auto=False, **settings)
        rng = np.random.default_rng(4)
        reference = np.where(LAND, 400.0, np.minimum(METRES, -50) + rng.normal(0, 60, METRES.shape))
        return import_heightfield(cfg, Grid(WIDTH, HEIGHT, cfg.radius_km),
                                  reference_elevation=reference)


def test_a_sea_that_is_all_zero_gets_a_floor_and_the_land_keeps_its_metres():
    result = built(np.where(LAND, METRES, 0.0))
    assert np.array_equal(result.land, LAND)
    assert np.median(result.elevation[~LAND]) < -500
    assert np.allclose(result.elevation[LAND], METRES[LAND], atol=1.0)
    assert result.report["mapping"]["sea_floor"]["one_level_in_file"] is True


def test_depths_in_the_file_are_kept():
    result = built(METRES)
    assert "sea_floor" not in result.report["mapping"]
    assert np.allclose(result.elevation, METRES, atol=1.0)
    flat = built(np.where(LAND, METRES, 0.0), terrain_sea_floor="picture")
    assert "sea_floor" not in flat.report["mapping"]


def test_the_review_says_who_shaped_the_sea_floor():
    rows = lambda field: {row["what"]: row["detail"] for part in
                          iw.inspect(npy(field), "h.npy")["report"].values()
                          if isinstance(part, list) for row in part if isinstance(row, dict)}
    assert "of its own" in rows(np.where(LAND, METRES, 0.0))["Sea floor"]
    assert "of its own" in rows(np.where(LAND, METRES, np.nan))["Sea floor"]
    assert "Sea floor" not in rows(METRES)
    prepared = iw.prepare_generation(npy(np.where(LAND, METRES, 0.0)), "h.npy")
    assert "Sea floor" in [row["what"] for row in prepared["report"]["import_report"]["transformed"]]

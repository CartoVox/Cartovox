"""The locator inset finds a sheet on a world with no sea."""
from __future__ import annotations

import numpy as np
from PIL import Image

from world import atlas

from test_atlas_stage_parity import _rich_plate_inputs


def _locator_tiles(tmp_path, lake_rows):
    (grid, cfg, elevation, land, hydrology, biome, canopy, civilization,
     settlement, fantasy, tectonics, names) = _rich_plate_inputs()
    # A desert planet: land from pole to pole, its water in lakes.
    land = np.ones_like(land)
    elevation = np.maximum(elevation, 120.0)
    hydrology.lake = np.zeros_like(land)
    hydrology.lake[lake_rows] = True
    path = tmp_path / "plate.png"
    atlas.render_atlas(
        grid, cfg, elevation, land, hydrology, biome, canopy, str(path),
        civ=civilization, fantasy=fantasy, settle=settlement, tec=tectonics,
        names=names, region=(-10.0, 40.0, -60.0, 20.0), width_px=480,
        title="Locator", seed=23, mode="region", label_mode="none")
    sheet = np.asarray(Image.open(path).convert("RGB"))
    # The inset sits in the margin band, at the band's right end.
    band = sheet[int(sheet.shape[0] * 0.75):, int(sheet.shape[1] * 0.7):]
    water = np.all(band == np.array(atlas.LETTERING["locator_sea"]), axis=-1)
    plain = np.all(band == np.array(atlas.LETTERING["locator_land"]), axis=-1)
    # The inset's inside: where its plain land is, short of its outline.
    rows, cols = np.nonzero(plain | water)
    band = band[rows.min() + 3:rows.max() - 2, cols.min() + 3:cols.max() - 2]
    water = np.all(band == np.array(atlas.LETTERING["locator_sea"]), axis=-1)
    plain = np.all(band == np.array(atlas.LETTERING["locator_land"]), axis=-1)
    # Land a tone darker than the plain land colour, and of its hue.
    land = np.array(atlas.LETTERING["locator_land"], float)
    darker = band.astype(float) / land
    upland = (np.ptp(darker, axis=-1) < 0.04) & (darker.mean(axis=-1) < 0.95) \
        & (darker.mean(axis=-1) > 0.75)
    return int(water.sum()), int(plain.sum()), int(upland.sum())


def test_a_world_without_sea_shows_its_lakes_in_the_locator(tmp_path):
    # Sekhuskarnrond (desert planet) is all land: its plates' locator was a
    # tan box with only the frame on it. Its lake belts are drawn as water.
    water, _plain, _upland = _locator_tiles(tmp_path, slice(4, 10))
    assert water > 20


def test_a_world_without_sea_shows_its_highlands_in_the_locator(tmp_path):
    # With almost no water to place the frame by, the inset shades the
    # world's high ground (the parity world's ridge) a tone darker.
    _water, plain, upland = _locator_tiles(tmp_path, slice(0, 0))
    assert plain > 100
    assert upland > 20

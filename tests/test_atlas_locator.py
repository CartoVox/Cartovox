"""The locator inset finds a sheet on a world with no sea."""
from __future__ import annotations

import numpy as np
from PIL import Image

from world import atlas

from test_atlas_stage_parity import _rich_plate_inputs


def _locator_water(tmp_path, lake_rows):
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
    return int(water.sum())


def test_a_world_without_sea_shows_its_lakes_in_the_locator(tmp_path):
    # Sekhuskarnrond (desert planet) is all land: its plates' locator was a
    # tan box with only the frame on it. Its lake belts are drawn as water.
    assert _locator_water(tmp_path, slice(4, 10)) > 20

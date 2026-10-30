"""The map's rivers can be hidden, and no picture rules in a grid unasked.

Two tester reports, Delta V9:

* "Can we get a button to toggle rivers on and off please? I find the rivers
  sort of ruin my maps most of the times sadly."
* "When saving image of the map, like i selected biomes, it saved with grid,
  but grid wasn't selected in the map view."

The rivers are a choice of the world's look (presentation.json), like its
shallows: only the drawing changes. The 30 degree graticule used to be ruled
into every 1x relief and biome sheet, which is what the whole-map exports
redraw; no density draws it now.
"""

import json
import shutil
from pathlib import Path

import numpy as np
from PIL import Image

from tests.test_dynamic_maps import _saved_world
from world.presentation import save_presentation


def _pixels(path):
    with Image.open(path) as image:
        return np.asarray(image.convert("RGB"), dtype=np.int16)


def _with_a_river(world):
    """The fixture's river column (11 of 24) as a saved reach, which is what
    the relief draws its rivers from.

    A map draws a river only once its system's basin covers a square of
    land ``BASIN_PX`` pixels on a side, and from where it drains one
    ``SPACING_PX`` on a side (world/river_display.py). One pixel of this
    24-cell world's 2x sheet is about 800 km, so the river is given a basin
    of a few billion square kilometres; the shared fixture's 8,000 km2 would
    be a brook that no sheet of so coarse a world draws.
    The drawing reads a reach's drainage from the saved field.
    """
    _saved_world(world)
    archive = Path(world, "world_data.npz")
    with np.load(archive, allow_pickle=False) as data:
        fields = {name: np.asarray(data[name]) for name in data.files}
    fields["drainage_km2"][:, 11] = 4.0e9
    np.savez_compressed(archive, **fields)
    cells = [row * 24 + 11 for row in range(1, 11)]
    Path(world, "hydrology_graph.json").write_text(json.dumps({"river_reaches": [{
        "id": 0, "start": {"column": 11, "row": 1}, "end": {"column": 11, "row": 10},
        "cells": cells, "stream_order": 3, "mean_discharge_m3s": 900.0,
        "upstream_reaches": [], "downstream_reach": -1}]}))


def test_hiding_the_rivers_redraws_the_relief_without_them_and_nothing_else(tmp_path):
    from world.upsample import render_scaled_source, scaled_source_cache_key

    world = str(tmp_path)
    _with_a_river(world)
    archive = (tmp_path / "world_data.npz").read_bytes()
    shown_key = scaled_source_cache_key(world, "relief", 2)
    shown = _pixels(render_scaled_source(world, "relief", 2))

    save_presentation(world, {"rivers": False})
    assert scaled_source_cache_key(world, "relief", 2) != shown_key
    hidden = _pixels(render_scaled_source(world, "relief", 2))

    changed = np.any(shown != hidden, axis=-1)
    assert changed.any(), "the river ink is gone"
    # Only along the saved river (column 11 of 24, drawn at 2x): the lake,
    # the coast and the sea are drawn exactly as before.
    columns = np.flatnonzero(changed.any(axis=0))
    assert columns.min() >= 18 and columns.max() <= 29, columns
    lake = (slice(10, 14), slice(28, 32))
    assert np.array_equal(shown[lake], hidden[lake])

    # Back on: the very picture that was there, and the saved world untouched.
    save_presentation(world, {"rivers": True})
    assert scaled_source_cache_key(world, "relief", 2) == shown_key
    assert np.array_equal(_pixels(render_scaled_source(world, "relief", 2)), shown)
    assert (tmp_path / "world_data.npz").read_bytes() == archive


def test_the_data_maps_open_without_rivers_once_the_world_hides_them(tmp_path):
    from world.dynamic_map_controls import dynamic_map_spec
    from world.dynamic_maps import render_dynamic_map

    world = str(tmp_path)
    _saved_world(world)
    overlays = {row["key"]: row for row in dynamic_map_spec(world, "biomes")["overlays"]}
    assert overlays["rivers"]["default"] is True
    with_rivers = render_dynamic_map(world, "biomes")

    save_presentation(world, {"rivers": False})
    overlays = {row["key"]: row for row in dynamic_map_spec(world, "biomes")["overlays"]}
    assert overlays["rivers"]["default"] is False
    # Lakes are not rivers: their own box keeps its default.
    assert overlays["lakes"]["default"] is True
    hidden = render_dynamic_map(world, "biomes")
    assert hidden != with_rivers
    assert hidden == render_dynamic_map(world, "biomes", rivers=False)
    # The map's own Rivers box can still bring them back on that map.
    assert render_dynamic_map(world, "biomes", rivers=True) == with_rivers


def test_the_relief_tiles_follow_the_rivers_switch(tmp_path):
    from world import map_tiles

    world = str(tmp_path)
    _saved_world(world)
    shown = map_tiles.revision(world)
    save_presentation(world, {"rivers": False})
    assert map_tiles.revision(world) != shown


def test_no_density_rules_in_the_old_graticule_even_when_the_world_asked(tmp_path):
    """A world built with ``draw_graticule`` on keeps it on the sheets in its
    folder only; the map on screen and every export are drawn without it."""
    from world.upsample import render_scaled_source

    plain, gridded = tmp_path / "plain", tmp_path / "gridded"
    plain.mkdir()
    _with_a_river(str(plain))
    shutil.copytree(plain, gridded)
    config_path = gridded / "world_config.json"
    config = json.loads(config_path.read_text()) if config_path.exists() else {}
    config["draw_graticule"] = True
    config_path.write_text(json.dumps(config))
    plain_config = plain / "world_config.json"
    config["draw_graticule"] = False
    plain_config.write_text(json.dumps(config))

    for view in ("relief", "biomes"):
        drawn = _pixels(render_scaled_source(str(gridded), view, 1))
        clean = _pixels(render_scaled_source(str(plain), view, 1))
        assert np.array_equal(drawn, clean), view


def test_a_new_world_rules_no_graticule_into_its_saved_sheets():
    from world.config import CONFIG

    assert CONFIG.draw_graticule is False


def test_patching_the_presentation_takes_true_or_false_and_nothing_else(tmp_path):
    from studio_routes.world_mutations import patch_presentation

    world = str(tmp_path)
    _saved_world(world)
    response = patch_presentation("w", world, {"rivers": False}, {})
    assert response.status == 200 and response.body["rivers"] is False
    assert json.loads(Path(world, "presentation.json").read_text())["rivers"] is False
    refused = patch_presentation("w", world, {"rivers": "off"}, {})
    assert refused.status == 400
    assert json.loads(Path(world, "presentation.json").read_text())["rivers"] is False

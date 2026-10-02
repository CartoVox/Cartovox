"""The flat atlas look (layer tints), the heightmap and greyscale pictures.

Layer tints colour the land in stepped height bands and the sea in stepped
depth bands, flat: no hillshade, no shelf glow. The bands are the vector map's
own, so a raster sheet and the SVG agree band for band. The heightmap reads
back to the saved metres within one grey step.
"""
from __future__ import annotations

from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image

from world import map_appearance as ma
from world import vector_map as vm
from world.heightmap import greyscale_copy, heightmap_levels


def test_the_tint_looks_are_map_looks_and_every_other_look_is_smooth():
    ids = [row["id"] for row in ma.style_options()]
    assert "tints" in ids and "tints_fine" in ids
    assert ma.tint_steps("tints") == 1 and ma.tint_steps("tints_fine") == 2
    for style in ma.MAP_STYLES:
        if style not in ("tints", "tints_fine"):
            assert ma.tint_steps(style) == 0
            # A smooth look's bands are its own ramp: the vector map is unchanged.
            assert ma.band_ramp_stops(style) == ma.ramp_stops(style)
    # The fine look cuts each step in two.
    land, sea = ma.band_ramp_stops("tints_fine")
    assert len(land) == 2 * len(ma.ramp_stops("tints")[0]) - 1
    assert len(sea) == 2 * len(ma.ramp_stops("tints")[1]) - 1
    # Biome swatches are not regraded by a tint look.
    colours = np.array([[10.0, 120.0, 30.0]])
    np.testing.assert_array_equal(ma.grade_colors(colours, "tints"), colours)


def test_band_fill_is_the_vector_maps_band_colour():
    land, sea = ma.band_ramp_stops("tints")
    bands = vm._band_colours(land)
    heights = np.array([0.0, 75.0, 149.9, 150.0, 1000.0, 5000.0, 8999.0, 9500.0])
    filled = ma.band_fill(heights, land)
    for height, colour in zip(heights, filled):
        expected = [hexed for low, high, hexed in bands
                    if low <= height and (high is None or height < high)][0]
        assert vm._hex(colour) == expected, height
    depths = np.array([-11500.0, -7000.0, -1000.0, -100.0, -1.0])
    sea_bands = vm._band_colours(sea)
    for depth, colour in zip(depths, ma.band_fill(depths, sea)):
        expected = [hexed for low, high, hexed in sea_bands
                    if (low <= depth or low == sea_bands[0][0]) and high is not None and depth < high][0]
        assert vm._hex(colour) == expected, depth


def _relief(style, tmp_path, monkeypatch):
    from world.config import PlanetConfig
    from world.sphere import Grid
    from world import render
    import world.lake_display as lake_display

    w, h = 96, 48
    x = np.arange(w)[None, :].repeat(h, 0).astype(float)
    y = np.arange(h)[:, None].repeat(w, 1).astype(float)
    # Land rising to 3 km with a ridge, sea falling to 5 km.
    elevation = np.where(x < 48, 40.0 * (48 - x) + 600.0 * np.sin(y / 3.0) ** 2,
                         -110.0 * (x - 47))
    land = elevation > 0
    cfg = PlanetConfig()
    cfg.draw_graticule = False
    cfg.draw_titles = False
    empty = np.zeros_like(land)
    hydro = SimpleNamespace(lake=empty, salt_pan=empty, names=None)
    monkeypatch.setattr(lake_display, "select_lakes_for_display", lambda *a, **k: hydro)
    captured = {}
    monkeypatch.setattr(render, "_composite_rivers",
                        lambda img, *a, **k: captured.setdefault("img", img))
    render.render_relief(Grid(w, h, 6371.0), cfg, elevation, land, hydro,
                         str(tmp_path / f"{style}.png"), map_style=style)
    return np.asarray(captured["img"]), elevation, land


def test_a_tinted_relief_is_flat_bands_with_no_shading_and_no_glow(tmp_path, monkeypatch):
    rgb, elevation, land = _relief("tints", tmp_path, monkeypatch)
    land_stops, sea_stops = ma.band_ramp_stops("tints")
    allowed = {vm._hex(colour) for colour in ma.band_fill(np.maximum(elevation, 0), land_stops)[land]}
    allowed |= {vm._hex(colour) for colour in ma.band_fill(np.minimum(elevation, -1e-6), sea_stops)[~land]}
    # Every cell away from the coast is exactly its band's colour.
    from world.sphere import Grid
    nb = Grid(96, 48, 6371.0).neighbors8(land.astype(np.int8))
    coast = land & (nb.min(axis=0) == 0)
    seen = {vm._hex(pixel) for pixel in rgb[~coast]}
    assert seen <= allowed
    # The same height in a different row is the same colour: no hillshade.
    smooth, _elevation, _land = _relief("natural", tmp_path, monkeypatch)
    assert len({vm._hex(p) for p in smooth[~coast]}) > 3 * len(seen)


def test_the_heightmap_reads_back_to_the_saved_metres():
    elevation = np.array([[-5000.0, -10.0, 0.0], [12.5, 900.0, 4321.0]])
    levels, scale = heightmap_levels(elevation, 16)
    assert levels.dtype == np.uint16 and levels.min() == 0 and levels.max() == 65535
    back = scale["low_m"] + levels * scale["metres_per_step"]
    assert np.abs(back - elevation).max() <= scale["metres_per_step"] / 2 + 1e-9
    assert abs(scale["low_m"] + scale["sea_level_grey"] * scale["metres_per_step"]) <= scale["metres_per_step"]
    levels8, scale8 = heightmap_levels(elevation, 8)
    assert levels8.dtype == np.uint8 and scale8["bits"] == 8 and levels8.max() == 255
    flat, flat_scale = heightmap_levels(np.zeros((2, 2)), 16)
    assert (flat == 0).all() and flat_scale["metres_per_step"] == 1.0
    with pytest.raises(ValueError):
        heightmap_levels(elevation, 12)


def test_a_greyscale_picture_is_its_luminance_with_alpha_and_text_kept(tmp_path):
    from PIL import PngImagePlugin
    source = tmp_path / "map.png"
    image = Image.new("RGBA", (4, 2), (200, 40, 10, 255))
    image.putpixel((0, 0), (0, 0, 0, 0))
    info = PngImagePlugin.PngInfo()
    info.add_text("Projection", "Robinson")
    image.save(source, pnginfo=info)
    target = greyscale_copy(str(source), str(tmp_path / "grey.png"))
    with Image.open(target) as grey:
        assert grey.mode == "LA"
        assert grey.text["Projection"] == "Robinson"
        luma, alpha = grey.getpixel((1, 0))
        assert luma == round(200 * 299 / 1000 + 40 * 587 / 1000 + 10 * 114 / 1000)
        assert alpha == 255 and grey.getpixel((0, 0))[1] == 0

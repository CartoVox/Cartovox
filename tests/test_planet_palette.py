"""A planet palette changes drawings and their caches, never world fields."""
from pathlib import Path

import numpy as np
import pytest

from tests.test_dynamic_maps import _saved_world
from world import planet_palette
from world.biomes import BIOME_INDEX
from world.map_appearance import MAP_STYLES
from world.presentation import appearance_revision, load_presentation, parse_look_token, save_presentation


@pytest.mark.parametrize("palette", planet_palette.COLOURS)
def test_materials_preserve_tonal_detail_and_biome_ids(palette):
    biome = np.array([[BIOME_INDEX[key] for key in (
        "tropical_rain", "hot_desert", "alpine", "ocean", "ice_cap", "lake")]])
    before = biome.copy()
    land = np.array([[True, True, True, False, True, True]])
    lake = np.array([[False, False, False, False, False, True]])
    pixels = np.full((1, 6, 3), 130.)
    earth = pixels.copy()
    assert planet_palette.paint_ground(earth, "earth", np.zeros(land.shape), land,
                                      biome_id=biome, water=lake) is earth
    planet_palette.paint_ground(pixels, palette, np.zeros(land.shape), land,
                                biome_id=biome, water=lake)
    assert len(np.unique(pixels[0], axis=0)) == 5
    assert np.allclose(pixels[0, 3], pixels[0, 5])
    assert np.allclose(pixels[0, 4], earth[0, 4])
    assert np.allclose(pixels @ planet_palette._LUMA, earth @ planet_palette._LUMA)
    assert np.array_equal(biome, before)


def test_palette_patch_is_per_world_and_earth_uses_the_original_file_format(tmp_path):
    from studio_routes.world_mutations import patch_presentation
    from world.map_tiles import revision
    world, other_world = tmp_path / "world", tmp_path / "other"
    world.mkdir()
    other_world.mkdir()
    save_presentation(str(world), {"map_style": "graphical", "rivers": False})
    original = (world / "presentation.json").read_bytes()
    earth_look = appearance_revision(str(world))
    earth_revision = revision(str(world))
    result = patch_presentation("world", str(world), {"planet_palette": "red_leaf"}, {})
    assert result.status == 200
    assert result.body["planet_palette"] == "red_leaf"
    assert parse_look_token(appearance_revision(str(world))) == ("graphical", "glow", False, "red_leaf")
    assert revision(str(world)) != earth_revision
    assert "planet_palette" not in load_presentation(str(other_world))
    assert patch_presentation("world", str(world), {"planet_palette": ["violet"]}, {}).status == 400
    assert load_presentation(str(world))["planet_palette"] == "red_leaf"
    save_presentation(str(world), {"planet_palette": "earth"})
    assert (world / "presentation.json").read_bytes() == original
    assert appearance_revision(str(world)) == earth_look
    assert revision(str(world)) == earth_revision


@pytest.mark.parametrize("look", MAP_STYLES)
def test_scaled_relief_recolours_every_map_look_and_restores_earth(tmp_path, look):
    from world.upsample import render_scaled_source
    _saved_world(str(tmp_path))
    world = str(tmp_path)
    arrays = (tmp_path / "world_data.npz").read_bytes()
    save_presentation(world, {"map_style": look})
    earth = Path(render_scaled_source(world, "relief", 1)).read_bytes()
    save_presentation(world, {"planet_palette": "violet"})
    violet = Path(render_scaled_source(world, "relief", 1)).read_bytes()
    assert violet != earth
    save_presentation(world, {"planet_palette": "earth"})
    assert Path(render_scaled_source(world, "relief", 1)).read_bytes() == earth
    assert (tmp_path / "world_data.npz").read_bytes() == arrays


def test_palette_updates_the_material_keys_and_their_drawings(tmp_path):
    from world.dynamic_map_controls import dynamic_map_spec
    from world.dynamic_maps import render_dynamic_map
    _saved_world(str(tmp_path))
    world = str(tmp_path)
    base = dynamic_map_spec(world, "biomes")["categories"]
    before = render_dynamic_map(world, "biomes")
    rain = render_dynamic_map(world, "precipitation")
    save_presentation(world, {"planet_palette": "ochre"})
    painted = dynamic_map_spec(world, "biomes")["categories"]
    assert [row["color"] for row in base] != [row["color"] for row in painted]
    assert {(row["key"], row["value"], row["label"], row["default"]) for row in base} == {
        (row["key"], row["value"], row["label"], row["default"]) for row in painted}
    assert render_dynamic_map(world, "biomes") != before
    assert render_dynamic_map(world, "precipitation") == rain


def test_export_sheet_restores_earth_even_after_a_themed_export(tmp_path):
    from world.interactive_map import _sheet
    from world.upsample import render_scaled_source
    _saved_world(str(tmp_path))
    world = str(tmp_path)
    render_scaled_source(world, "relief", 1)
    earth, _ = _sheet(world, "relief")
    save_presentation(world, {"planet_palette": "blue_grey"})
    coloured, _ = _sheet(world, "relief")
    assert coloured.tobytes() != earth.tobytes()
    save_presentation(world, {"planet_palette": "earth"})
    reset, _ = _sheet(world, "relief")
    assert reset.tobytes() == earth.tobytes()


def test_satellite_sky_changes_colour_with_the_same_silhouette():
    from world.satellite_overlays import edge_sheet
    earth, margin = edge_sheet("equal-earth", width=144)
    violet, themed_margin = edge_sheet("equal-earth", width=144, palette="violet")
    assert margin == themed_margin
    assert np.array_equal(earth[..., 3], violet[..., 3])
    assert not np.array_equal(earth[..., :3], violet[..., :3])

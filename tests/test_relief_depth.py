"""Relief that knows what stands in front of it.

The hillshade this joins is a pure Lambertian term: each pixel lit by the angle
of its own slope and nothing else, which is why a range has always read as
texture rather than terrain. A peak's own flank darkens, but the valley it
should be throwing a shadow across stays as bright as the open plain.

Two measured terms fix that -- cast shadow and sky openness -- and the tests
that matter are the ones proving they are measurements rather than effects:
they must respond to the terrain, stay registered with every other layer, and
leave every existing sheet exactly as it was until an author asks otherwise.
"""

from __future__ import annotations

import hashlib

import numpy as np
import pytest
from PIL import Image

from world import cartography as cart, render_studio as rs
from world.relief_depth import QUALITY, cast_shadow, depth_shade, sky_view
from test_render_studio import world  # shared small saved-world fixture


def _ridge(height=2000.0, size=64):
    """A north-south wall across flat ground, at x = size // 2."""
    field = np.full((size, size), 10.0)
    field[:, size // 2 - 1:size // 2 + 2] = height
    return field


def _bowl(depth=1500.0, size=64):
    """A crater: high rim, low floor."""
    y, x = np.mgrid[0:size, 0:size]
    radius = np.hypot(y - size / 2, x - size / 2)
    return np.where(radius < size / 4, 10.0,
                    np.where(radius < size / 3, depth, 10.0))


# --- cast shadow ------------------------------------------------------------

def test_a_ridge_throws_its_shadow_away_from_the_sun():
    field = _ridge()
    # Sun in the east: the shadow falls to the west of the wall.
    lit = cast_shadow(field, metres_per_pixel_x=100.0, metres_per_pixel_y=100.0,
                      azimuth_deg=90.0, altitude_deg=25.0, steps=64)
    row = lit[32]
    west, east = row[:30].min(), row[34:].min()
    assert west < 0.5, "the ground west of the wall is in its shadow"
    assert east > 0.95, "the ground east of it faces the sun"


def test_the_shadow_turns_with_the_sun():
    field = _ridge()
    options = dict(metres_per_pixel_x=100.0, metres_per_pixel_y=100.0,
                   altitude_deg=25.0, steps=64)
    east_sun = cast_shadow(field, azimuth_deg=90.0, **options)
    west_sun = cast_shadow(field, azimuth_deg=270.0, **options)
    assert east_sun[32][:30].min() < 0.5 and east_sun[32][34:].min() > 0.95
    assert west_sun[32][34:].min() < 0.5 and west_sun[32][:30].min() > 0.95


def test_a_lower_sun_throws_a_longer_shadow():
    # A modest wall on a wide plain, so neither shadow runs off the edge.
    field = np.full((64, 256), 10.0)
    field[:, 200:203] = 900.0
    def reach(altitude):
        lit = cast_shadow(field, metres_per_pixel_x=100.0,
                          metres_per_pixel_y=100.0, azimuth_deg=90.0,
                          altitude_deg=altitude, steps=192)
        return int((lit[32][:200] < 0.5).sum())
    low, high = reach(15.0), reach(55.0)
    assert low > high > 0, f"low sun {low}px, high sun {high}px"


def test_flat_ground_casts_nothing():
    flat = np.full((32, 32), 250.0)
    lit = cast_shadow(flat, metres_per_pixel_x=100.0, metres_per_pixel_y=100.0,
                      steps=32)
    assert np.allclose(lit, 1.0)


def test_a_map_scale_too_coarse_for_shadows_simply_has_none():
    """Honest physics rather than a painted effect: at eight kilometres a
    pixel, a one-kilometre peak casts less than one pixel of shadow."""
    field = _ridge(height=1000.0)
    lit = cast_shadow(field, metres_per_pixel_x=8000.0,
                      metres_per_pixel_y=8000.0, azimuth_deg=90.0, steps=64)
    assert (lit < 0.5).mean() < 0.01


def test_no_edge_of_a_tile_shadows_the_opposite_edge():
    """A tile's left edge is not adjacent to its right one. Wrapping here
    would throw a mountain's shadow onto the far side of the map."""
    field = np.full((32, 32), 10.0)
    field[0, :] = 6000.0           # a wall along the top edge
    lit = cast_shadow(field, metres_per_pixel_x=100.0, metres_per_pixel_y=100.0,
                      azimuth_deg=0.0, altitude_deg=20.0, steps=24)
    assert lit[-1].min() > 0.95, "the far south is not in the far north's shadow"


# --- sky openness -----------------------------------------------------------

def test_a_valley_floor_sees_less_sky_than_the_rim_above_it():
    field = _bowl()
    sky = sky_view(field, metres_per_pixel_x=100.0, metres_per_pixel_y=100.0,
                   rays=8, steps=16)
    floor = sky[32, 32]
    outside = sky[2, 2]
    assert floor < outside
    assert floor < 0.9 and outside > 0.95


def test_open_ground_sees_the_whole_sky():
    flat = np.full((32, 32), 100.0)
    sky = sky_view(flat, metres_per_pixel_x=100.0, metres_per_pixel_y=100.0,
                   rays=8, steps=16)
    assert np.allclose(sky, 1.0)


# --- the combined term ------------------------------------------------------

def test_off_means_the_relief_is_exactly_what_it_was():
    field = _ridge()
    shade = depth_shade(field, metres_per_pixel_x=100.0,
                        metres_per_pixel_y=100.0, quality="off")
    assert np.array_equal(shade, np.ones_like(field))


def test_strength_scales_the_whole_term_toward_no_change():
    field = _ridge()
    options = dict(metres_per_pixel_x=100.0, metres_per_pixel_y=100.0,
                   azimuth_deg=90.0, altitude_deg=25.0, quality="full")
    full = depth_shade(field, strength=1.0, **options)
    half = depth_shade(field, strength=0.5, **options)
    none = depth_shade(field, strength=0.0, **options)
    assert full.min() < half.min() < 1.0
    assert np.allclose(none, 1.0)


def test_nothing_is_ever_taken_all_the_way_to_black():
    """A shadowed valley floor still has to be readable: a map is not a render."""
    field = _ridge(height=9000.0)
    shade = depth_shade(field, metres_per_pixel_x=100.0,
                        metres_per_pixel_y=100.0, azimuth_deg=90.0,
                        altitude_deg=15.0, quality="full")
    assert shade.min() > 0.25


@pytest.mark.parametrize("quality", sorted(QUALITY))
def test_every_quality_is_a_multiplier_in_range(quality):
    shade = depth_shade(_bowl(), metres_per_pixel_x=100.0,
                        metres_per_pixel_y=100.0, quality=quality)
    assert shade.min() >= 0.0 and shade.max() <= 1.0


def test_an_unknown_quality_is_refused_by_name():
    with pytest.raises(ValueError, match="Choose a relief depth"):
        depth_shade(_ridge(), metres_per_pixel_x=100.0,
                    metres_per_pixel_y=100.0, quality="cinematic")


# --- how it reaches a sheet -------------------------------------------------

def test_a_saved_sheet_does_not_move_because_the_renderer_learned_something():
    """Off by default, and the default is what every existing recipe carries.
    A render saved last week must come back identical."""
    assert cart.DEFAULTS["relief_depth"] == "off"
    for recipe in cart.RECIPES:
        cleaned = cart.clean_appearance(recipe["appearance"], rs.LAYER_IDS)
        assert cleaned["relief_depth"] == "off"


def test_the_option_is_validated_rather_than_taken_on_trust():
    with pytest.raises(ValueError, match="unknown relief depth"):
        cart.clean_appearance({"relief_depth": "cinematic"}, rs.LAYER_IDS)
    cleaned = cart.clean_appearance(
        {"relief_depth": "full", "relief_depth_strength": 0.4}, rs.LAYER_IDS)
    assert cleaned["relief_depth"] == "full"
    assert cleaned["relief_depth_strength"] == pytest.approx(0.4)
    with pytest.raises(ValueError):
        cart.clean_appearance({"relief_depth_strength": 4.0}, rs.LAYER_IDS)


def test_turning_it_on_changes_the_drawing_and_leaves_the_world_alone(
        world, tmp_path):
    source = __import__("pathlib").Path(world) / "world_data.npz"
    before = hashlib.sha256(source.read_bytes()).digest()

    layers = ["ocean", "land", "relief", "coastline"]
    flat = rs.render(world, str(tmp_path / "flat"), resolution=512,
                     layers=layers, appearance={"relief_depth": "off"})
    deep = rs.render(world, str(tmp_path / "deep"), resolution=512,
                     layers=layers, appearance={"relief_depth": "full"})

    flat_pixels = np.asarray(rs.flatten(flat, str(tmp_path / "flat")))
    deep_pixels = np.asarray(rs.flatten(deep, str(tmp_path / "deep")))
    assert flat_pixels.shape == deep_pixels.shape
    assert not np.array_equal(flat_pixels, deep_pixels), "depth changed nothing"
    # Only ever darker: these terms remove light that the surface never had.
    assert deep_pixels.astype(int).sum() < flat_pixels.astype(int).sum()
    # And the saved simulation is untouched, as every render must leave it.
    assert hashlib.sha256(source.read_bytes()).digest() == before


def test_the_sheet_records_the_depth_it_was_drawn_with(world, tmp_path):
    manifest = rs.render(world, str(tmp_path / "out"), resolution=256,
                         layers=["ocean", "land", "relief"],
                         appearance={"relief_depth": "subtle",
                                     "relief_depth_strength": 0.6})
    assert manifest["appearance"]["relief_depth"] == "subtle"
    assert manifest["appearance"]["relief_depth_strength"] == pytest.approx(0.6)

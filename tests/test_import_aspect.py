"""A world map that is not 2:1 (tester round 2026-09-23).

"I am working on a world map with large horizontal dimensions, so when I
bring it into CartoVox it squeezes the preview and makes it look stretched on
the final CartoVox atlas." A whole planet is 2:1; a 3:1 sheet stretched over
it keeps two thirds of every shape's width. The reader now says so, and a
wide sheet is placed at its own proportions the whole way round.
"""
from __future__ import annotations

import numpy as np

from world import import_workshop as iw


def _wide_world(ratio=3.0, height=200):
    width = int(height * ratio)
    land = np.zeros((height, width), bool)
    land[40:160, :80] = True             # runs off the west edge...
    land[60:140, width - 60:] = True     # ...and back in from the east
    land[80:120, width // 2 - 50:width // 2 + 50] = True
    return land


def test_a_two_to_one_sheet_is_left_alone():
    report = iw.aspect_report((500, 1000))
    assert report["distorted"] is False
    extent = iw.suggest_world_extent(_wide_world(ratio=2.0))
    assert extent["suggested"] == "planet"
    assert "coverage_fraction" not in extent


def test_a_wide_world_map_is_wrapped_round_at_its_own_proportions():
    report = iw.aspect_report((200, 600))
    assert report["distorted"] and report["planet_width_kept"] < 0.7
    assert report["band_latitudes"] == [60.0, -60.0]
    extent = iw.suggest_world_extent(_wide_world())
    assert extent["suggested"] == "region"
    assert extent["coverage_fraction"] == 1.0
    assert "3.0 : 1" in extent["reason"] and "60°N" in extent["reason"]
    canvas, coverage, placed = iw._place_on_world_canvas(
        _wide_world(), 1.0, categorical=True)
    assert coverage.any(axis=0).all(), "the whole way round"
    top, bottom = placed["placed_latitudes"][1], placed["placed_latitudes"][0]
    assert abs(top - 60.0) < 1.5 and abs(bottom + 60.0) < 1.5
    # Proportions kept: the placed block is 3:1 like the sheet.
    rows, cols = placed["placed_shape"]
    assert abs(cols / rows - 3.0) < 0.05


def test_a_tall_sheet_kept_as_a_planet_is_warned_about():
    report = iw.aspect_report((700, 1000))
    assert report["distorted"]
    assert "wider than drawn" in report["note"]
    land = np.zeros((700, 1000), bool)
    land[:, :100] = True
    extent = iw.suggest_world_extent(land)
    assert extent["suggested"] == "planet"
    assert report["note"] in extent["reason"]


def test_reading_a_wide_picture_places_it_the_whole_way_round():
    """End to end through the bench: the preview is 2:1, the sheet is not."""
    import io

    from PIL import Image

    pixels = np.zeros((300, 900, 3), np.uint8)
    pixels[:] = (27, 58, 107)
    pixels[100:200, :60] = (232, 220, 160)
    pixels[80:220, 380:520] = (232, 220, 160)
    stream = io.BytesIO()
    Image.fromarray(pixels).save(stream, format="PNG")
    result = iw.inspect(stream.getvalue(), "wide.png")
    assert result["world_extent"]["aspect"]["ratio"] == 3.0
    assert result["world_extent"]["suggested"] == "region"
    assert result["placement"]["enabled"]
    assert result["placement"]["requested_longitude_fraction"] == 1.0
    # Chosen as a planet anyway, the stretch is said where warnings are read.
    planet = iw.inspect(stream.getvalue(), "wide.png", complete_world=False)
    assert any("3.0 : 1" in note for note in
               planet["interpretation"]["warnings"])

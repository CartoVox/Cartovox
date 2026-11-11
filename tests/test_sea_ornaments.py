"""Sea ornaments: drawn in every stamp style, painted as stamps, laid on open water."""

from __future__ import annotations

import numpy as np
import pytest
from PIL import Image

from world import map_painting, sea_ornaments as so
from world import render_studio as rs
from test_render_studio import world  # noqa: F401  (fixture)


@pytest.mark.parametrize("style", so.STYLES)
def test_every_ornament_draws_in_every_style(style):
    for kind in so.KINDS:
        for variant in range(so.VARIANTS):
            image, ax, ay = so.sprite(kind, variant, 96, False, style)
            alpha = np.asarray(image)[..., 3]
            assert image.width == 96 or abs(image.width - 96) <= 2
            assert (alpha > 0).mean() > 0.04, (kind, variant, style)
            assert (ax, ay) == (image.width // 2, image.height // 2)


def test_the_styles_draw_differently_and_mirroring_flips():
    drawn = np.asarray(so.sprite("galleon", 0, 120, False, "drawn")[0])
    painted = np.asarray(so.sprite("galleon", 0, 120, False, "painted")[0])
    line = np.asarray(so.sprite("galleon", 0, 120, False, "line_art")[0])
    assert not np.array_equal(drawn, painted) and not np.array_equal(drawn, line)
    # Line art is ink and paper only: no sea-green body paint.
    opaque = line[..., 3] > 250
    assert (np.abs(line[opaque][:, :3].astype(int) - so.LINE_PAPER).sum(axis=1) < 40).mean() > 0.3
    mirrored = np.asarray(so.sprite("galleon", 0, 120, True, "drawn")[0])
    assert np.array_equal(mirrored, drawn[:, ::-1])


def test_sea_stamps_are_painting_stamps_in_the_sheets_style():
    assert set(so.KINDS) == set(map_painting.SEA_STAMPS) <= set(map_painting.STAMPS)
    stroke = {"id": "s1", "layer": "base", "tool": "stamp", "points": [[50, 50, 1]], "size": 5, "opacity": 1,
              "pressure": "none", "stamp": "kraken", "seed": 7, "spacing": 2, "jitter": 0, "scale_jitter": 0,
              "snow": 0}
    clean = map_painting.clean([stroke])
    instances = map_painting.scatter(clean[0], 0.5)
    assert len(instances) == 1 and instances[0]["kind"] == "kraken"
    pictures = []
    for style in ("drawn", "line_art"):
        image = Image.new("RGBA", (400, 200))
        map_painting.paint_stamps(image, instances, 400, 200, map_painting.stamp_art(), sea=style)
        pixels = np.asarray(image)
        assert (pixels[..., 3] > 0).sum() > 100
        pictures.append(pixels)
    assert not np.array_equal(*pictures)
    sheet = map_painting.stamp_sheet()
    assert all(len(sheet["sprites"][kind]) == 4 for kind in so.KINDS)


def test_decorate_keeps_to_open_water_and_away_from_what_it_avoids():
    sea = np.ones((120, 240), dtype=bool)
    sea[:, :90] = False                      # a continent in the west
    sea[50:70, 150:170] = False              # an island
    places = so.decorate(sea, seed=3, count=6, avoid=[(0.8, 0.3, 0.1)], keep=[(75.0, 75.0)])
    assert 3 <= len(places) <= 6
    assert sum(place["kind"] == "rose" for place in places) <= 1
    for place in places:
        x, y = place["x"] / 100, place["y"] / 100
        column, row = int(x * 240), int(y * 120)
        assert sea[row, column] and column > 90 + int(so.COAST_CLEAR * 240)
        assert np.hypot(x - 0.8, (y - 0.3) * 0.5) > 0.1
        assert np.hypot(x - 0.75, (y - 0.75) * 0.5) > so.ORNAMENT_CLEAR
    assert so.decorate(sea, seed=3, count=6, avoid=[(0.8, 0.3, 0.1)], keep=[(75.0, 75.0)]) == places
    assert so.decorate(np.zeros((40, 80), dtype=bool), seed=1) == []


def test_decorating_a_sheet_gives_strokes_the_painting_accepts(world):
    plan = rs.plan(world, resolution=1024, layers=["ocean", "land", "objects"])
    strokes = so.decorate_sheet(world, plan, seed=11, layer="base")
    assert 3 <= len(strokes) <= so.DECORATE_MAX
    assert all(stroke["id"].startswith("seas-") for stroke in strokes)
    clean = map_painting.clean(strokes)
    source = rs.Source(world)
    for stroke in clean:
        x, y = stroke["points"][0][:2]
        column, row = int(x / 100 * source.columns), int(y / 100 * source.rows)
        assert source.elevation[row, column] <= 0
    assert so.decorate_sheet(world, plan, seed=11, layer="base") == strokes

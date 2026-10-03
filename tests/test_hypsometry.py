"""An imported picture becomes a world with a plausible distribution of height.

A tester's report: maps brought in from a terrain tool "are not working
properly ... everything is getting recognized as glacial, mountains or ice
caps". Two faults produced that, and both are measured here.

The first is scale. Tone was read as metres — mid-grey is half of the ceiling
— so any sheet that used its brightness evenly came out as a plateau in the
sky. A land/water mask round-tripped through the importer came back with a
median land height of 2,347 m and 56% of its land above 2,000 m, which is
above the snow line for most of a temperate planet.

The second is the water line. It was a fixed 50% of brightness, so a terrain
export with its ocean clipped flat at black lost everything but its peaks:
1.2% of the sheet survived as land where 20.9% should have.

The ground truth is a saved world's own elevation, exported as a picture and
read back: a round trip whose right answer is known.
"""
from __future__ import annotations

import os
import tempfile
from dataclasses import replace

import numpy as np
import pytest
from PIL import Image

from world import hypsometry as hy
from world.config import CONFIG
from world.sphere import Grid
from world.terrain_import import import_heightfield


WIDTH, HEIGHT = 240, 120


def synthetic_world(seed: int = 7):
    """Continents and a sea floor, with a hypsometry a real planet could have.

    Median land near 520 m, a sixth of it above 2,000 m, and a shelf that
    shallows continuously to the shore — so nothing in the height field itself
    marks where the coastline is. That last part matters: it is the case no
    reader can solve, and one of the tests below is about saying so.
    """
    rows = np.linspace(-1.0, 1.0, HEIGHT)[:, None]
    columns = np.linspace(-1.0, 1.0, WIDTH)[None, :]
    rng = np.random.default_rng(seed)
    blobs = sum(
        np.exp(-(((columns - x) ** 2 + (rows - y) ** 2) / (2 * r * r)))
        for x, y, r in rng.uniform(
            [-0.7, -0.6, 0.15], [0.7, 0.6, 0.38], size=(9, 3)))

    def wave(count):
        return sum(np.sin(rows * a + columns * b + c)
                   for a, b, c in rng.uniform([2, 2, 0], [9, 9, 6],
                                              size=(count, 3))) / count

    shape = np.clip(blobs / blobs.max() + wave(6) * 0.012, 0.0, 1.0)
    land = shape > 0.42
    height = np.clip((shape - 0.42) / 0.58, 0, 1)
    depth = np.clip((0.42 - shape) / 0.42, 0, 1)
    floor = 0.78 + 0.22 * (wave(4) * 0.5 + 0.5)
    elevation = np.where(land, 5800.0 * height ** 2.0,
                         -6800.0 * depth ** 0.85 * floor)
    return elevation.astype(np.float32), land


def land_stats(elevation, land):
    values = np.asarray(elevation)[np.asarray(land, dtype=bool)]
    return {
        "median": float(np.median(values)),
        "mean": float(values.mean()),
        "above_2000": float(np.mean(values > 2000.0)),
        "max": float(values.max()),
    }


# ---------------------------------------------------------------------------
# The curve itself
# ---------------------------------------------------------------------------

def test_the_curves_are_monotone_and_reach_their_ceiling():
    for curve in (hy.LAND_SHARE, hy.OCEAN_SHARE):
        assert curve.shape == hy.RANKS.shape
        assert np.all(np.diff(curve) > 0)
        assert curve[0] < 0.005 and curve[-1] == pytest.approx(1.0)
    assert np.all(np.diff(hy.RANKS) > 0)


def test_an_evenly_used_tone_range_lands_where_land_belongs():
    """The fault in one line: even tone must not mean even height.

    A borrowed relief stretched across the land is close to uniform in tone.
    Read as metres that is a world whose median cell sits half way to the
    ceiling; read as a rank on the curve it is a world with a coastal plain.
    """
    rng = np.random.default_rng(3)
    tone = rng.random((HEIGHT, WIDTH))
    land = tone > 0.62
    elevation, report = hy.elevation_from_tone(
        tone, land, summit_m=6500.0, trench_m=8000.0)
    stats = land_stats(elevation, land)
    assert 250.0 < stats["median"] < 600.0
    assert 600.0 < stats["mean"] < 1200.0
    assert stats["above_2000"] < 0.16
    assert 6000.0 < stats["max"] <= 6500.0
    # The naive reading of the same field, for the record.
    naive = (tone - 0.62) / 0.38 * 6500.0
    assert float(np.median(naive[land])) > 2900.0
    assert report["land"]["median_m"] == pytest.approx(stats["median"], abs=0.1)


def test_the_order_of_the_ground_is_never_changed():
    rng = np.random.default_rng(11)
    tone = rng.random((HEIGHT, WIDTH))
    land = tone > 0.5
    elevation, _ = hy.elevation_from_tone(
        tone, land, summit_m=6500.0, trench_m=8000.0)
    order = np.argsort(tone[land])
    assert np.all(np.diff(elevation[land][order]) >= -1e-6)
    deep = np.argsort(tone[~land])
    assert np.all(np.diff(elevation[~land][deep]) >= -1e-6)
    # And the coastline the caller confirmed is exactly the one it gets back.
    assert np.array_equal(elevation > 0.0, land)


def test_one_flat_tone_sits_where_that_much_ground_belongs():
    """A silhouette with no relief in it is lowland, not a 3 km tableland."""
    _elevation, land = synthetic_world()
    tone = np.where(land, 0.8, 0.2)
    elevation, _ = hy.elevation_from_tone(
        tone, land, summit_m=6500.0, trench_m=8000.0)
    heights = np.unique(np.round(elevation[land], 3))
    assert heights.size == 1
    assert 250.0 < heights[0] < 550.0
    depths = np.unique(np.round(elevation[~land], 3))
    assert depths.size == 1
    assert -3000.0 < depths[0] < -1500.0


def test_gamma_still_means_what_the_interview_promises():
    """Rugged keeps most land low; worn broadens the uplands."""
    rng = np.random.default_rng(5)
    tone = rng.random((HEIGHT, WIDTH))
    land = tone > 0.55
    medians = {}
    for name, gamma in (("rugged", 1.6), ("even", 1.0), ("worn", 0.7)):
        elevation, _ = hy.elevation_from_tone(
            tone, land, summit_m=6500.0, trench_m=8000.0, gamma=gamma)
        medians[name] = land_stats(elevation, land)["median"]
        assert land_stats(elevation, land)["max"] == pytest.approx(6500.0, rel=0.05)
    assert medians["rugged"] < medians["even"] < medians["worn"]


def test_the_ceiling_is_the_authors_and_scales_the_whole_curve():
    rng = np.random.default_rng(9)
    tone = rng.random((HEIGHT, WIDTH))
    land = tone > 0.5
    low, _ = hy.elevation_from_tone(tone, land, summit_m=2500.0, trench_m=4000.0)
    high, _ = hy.elevation_from_tone(tone, land, summit_m=9500.0, trench_m=8000.0)
    assert land_stats(low, land)["max"] == pytest.approx(2500.0, rel=0.02)
    assert land_stats(high, land)["max"] == pytest.approx(9500.0, rel=0.02)
    assert land_stats(low, land)["median"] < land_stats(high, land)["median"]


def test_the_poles_do_not_decide_the_curve():
    """Area, not pixels: a polar row is a sliver of ground on a globe."""
    tone = np.linspace(0.5, 1.0, HEIGHT)[:, None] * np.ones((1, WIDTH))
    land = np.ones_like(tone, dtype=bool)
    elevation, _ = hy.elevation_from_tone(
        tone, land, summit_m=6500.0, trench_m=8000.0)
    flat, _ = hy.elevation_from_tone(
        tone, land, summit_m=6500.0, trench_m=8000.0,
        weights=np.ones_like(tone))
    assert not np.allclose(elevation, flat)
    equator = elevation[HEIGHT // 2, 0]
    assert equator == pytest.approx(
        hy.LAND_SHARE[hy.RANKS.searchsorted(0.5)] * 6500.0, rel=0.6)


# ---------------------------------------------------------------------------
# Where the water line falls
# ---------------------------------------------------------------------------

def test_a_clipped_ocean_is_read_from_its_flat_tone():
    elevation, land = synthetic_world()
    tone = np.where(land, 0.02 + 0.98 * np.clip(elevation, 0, None) / elevation.max(), 0.0)
    level, report = hy.water_tone(tone)
    assert report["method"] == "clipped floor"
    found = tone > level
    overlap = (found & land).sum() / (found | land).sum()
    assert overlap > 0.98
    # The old fixed threshold on the same sheet, which is the reported bug.
    lost = tone > 0.5
    assert lost.mean() < 0.25 * land.mean()


def test_water_drawn_in_its_own_tones_is_found_in_the_gap():
    elevation, land = synthetic_world()
    tone = np.where(
        land, 0.55 + 0.40 * np.clip(elevation, 0, None) / elevation.max(),
        0.10 + 0.30 * (1.0 - np.clip(-elevation, 0, None) / -elevation.min()))
    tone = np.round(tone * 255) / 255.0
    level, report = hy.water_tone(tone)
    assert report["method"] == "tone gap"
    found = tone > level
    assert (found & land).sum() / (found | land).sum() > 0.99


def test_a_sheet_with_no_shoreline_in_it_keeps_the_stated_level_and_says_so():
    """No evidence is a fact worth reporting, not a licence to guess."""
    elevation, _land = synthetic_world()
    span = elevation.max() - elevation.min()
    tone = (elevation - elevation.min()) / span
    level, report = hy.water_tone(tone, stated=0.37)
    assert report["method"] == "stated"
    assert level == pytest.approx(0.37)
    assert "nothing in it marks the shore" in report["detail"]


# ---------------------------------------------------------------------------
# End to end, through the importer
# ---------------------------------------------------------------------------

def _import(folder, image, reference, **overrides):
    path = os.path.join(folder, "source.png")
    image.save(path)
    cfg = replace(CONFIG, width=WIDTH, height=HEIGHT, out_dir=folder,
                  terrain_heightmap_path=path, **overrides)
    return import_heightfield(cfg, Grid(WIDTH, HEIGHT, cfg.radius_km),
                              reference_elevation=reference)


def test_a_land_water_mask_no_longer_builds_a_world_in_the_sky():
    """The tester's world: a confirmed coastline with borrowed relief inside.

    Before this calibration the same mask produced a median land height of
    2.3 km with 56% of the land above 2,000 m. The coastline was perfect and
    the world was still uninhabitable.
    """
    reference, land = synthetic_world()
    pixels = np.zeros((HEIGHT, WIDTH, 3), dtype=np.uint8)
    pixels[:] = (24, 72, 156)
    pixels[land] = (255, 255, 255)
    with tempfile.TemporaryDirectory() as folder:
        result = _import(folder, Image.fromarray(pixels, mode="RGB"),
                         reference, terrain_image_mode="land-water")
    assert np.array_equal(result.land, land)
    stats = land_stats(result.elevation, result.land)
    assert stats["median"] < 700.0
    assert stats["above_2000"] < 0.20
    assert result.report["mapping"]["height_calibration"]["method"] == (
        "hypsometric rank calibration")


def test_a_terrain_export_with_a_clipped_sea_keeps_its_coastline():
    """Read at a fixed half-brightness this sheet loses all but its peaks."""
    elevation, land = synthetic_world()
    tone = np.where(land, 0.05 + 0.95 * np.clip(elevation, 0, None) / elevation.max(), 0.0)
    image = Image.fromarray(np.rint(tone * 255).astype(np.uint8), mode="L")
    with tempfile.TemporaryDirectory() as folder:
        result = _import(folder, image, None, terrain_image_mode="heightfield")
        pinned = _import(folder, image, None, terrain_image_mode="heightfield",
                         terrain_sea_level_auto=False)
    overlap = (result.land & land).sum() / (result.land | land).sum()
    assert overlap > 0.95
    assert result.report["mapping"]["water_line"]["method"] == "clipped floor"
    # An author who states a level is obeyed, even into a worse reading.
    assert "water_line" not in pinned.report["mapping"]
    assert pinned.land.mean() < 0.3 * land.mean()


def test_a_placed_canvas_reads_its_water_line_inside_the_map_only():
    """A world-completion canvas: the map in a box, transparent black around it.

    Read over the whole sheet the margin is the biggest flat tone there is,
    so it became the "clipped floor", the cut fell below every tone the
    author drew and the whole box turned to land (Ljosgardr: 27.6% -> 100%).
    """
    elevation, land = synthetic_world()
    tone = np.where(land, 0.5 + 0.13 * np.clip(elevation, 0, None) / elevation.max(), 0.27)
    rgba = np.zeros((HEIGHT, WIDTH, 4), dtype=np.uint8)
    box = (slice(25, HEIGHT - 25), slice(60, WIDTH - 60))
    rgba[box + (slice(0, 3),)] = np.rint(tone[box] * 255).astype(np.uint8)[..., None]
    rgba[box + (3,)] = 255
    covered = rgba[..., 3] > 0
    with tempfile.TemporaryDirectory() as folder:
        result = _import(folder, Image.fromarray(rgba, mode="RGBA"), None,
                         terrain_image_mode="heightfield")
    water = result.report["mapping"]["water_line"]
    assert water["method"] == "clipped floor"
    assert 0.25 < result.report["mapping"]["sea_level_fraction"] < 0.5
    inside, truth = result.land[covered], land[covered]
    assert (inside & truth).sum() / (inside | truth).sum() > 0.95


def test_the_workshop_hands_generation_the_level_it_read():
    """The reading has to survive the hand-off, or it fixed the preview only.

    The workshop settles the water line on the same field generation is given,
    so the preparation carries both the level and the fact that it is settled
    — a second reading downstream could reach a second opinion and move the
    coastline the author confirmed.
    """
    import io

    from world import import_workshop as iw

    elevation, land = synthetic_world()
    tone = np.where(land, 0.05 + 0.95 * np.clip(elevation, 0, None) / elevation.max(), 0.0)
    stream = io.BytesIO()
    Image.fromarray(np.rint(tone * 255).astype(np.uint8), mode="L").save(
        stream, format="PNG")

    read = iw.inspect(stream.getvalue(), "gaea.png", kind="heightfield")
    assert read["sea_level_source"]["method"] == "clipped floor"
    assert read["sea_level"] < 0.1
    assert 0.15 < read["after"]["land_share"] < 0.35

    prepared = iw.prepare_generation(
        stream.getvalue(), "gaea.png", kind="heightfield")
    assert prepared["terrain_sea_level_fraction"] == pytest.approx(
        read["sea_level"], abs=0.01)
    assert prepared["terrain_sea_level_auto"] is False
    # And an author who states a level keeps it, evidence or not.
    pinned = iw.prepare_generation(
        stream.getvalue(), "gaea.png", kind="heightfield", sea_level=0.5)
    assert pinned["terrain_sea_level_fraction"] == pytest.approx(0.5)
    assert pinned["report"]["sea_level_source"]["method"] == "author"


def test_a_level_read_at_the_clipped_floor_survives_every_rebuild():
    """The first build and its rebuilds cut the sheet at the same tone.

    A sea clipped flat at black is read as (0 + 1.5) / 256 = 0.0059. The
    setting was bounded at 0.01, so the first build cut there and every
    rebuild, loading the saved world, was clamped to 0.01: a coastal plain
    drawn at tone 2 (0.0078) was land once and sea ever after. Measured on a
    workshop build: 25.3% land, 14.6% after its first rebuild.
    """
    import io
    import json

    from world import import_workshop as iw
    from world.config import LIMITS, load_saved_config, write_world_config

    assert hy.SEA_LEVEL_BOUNDS == LIMITS["terrain_sea_level_fraction"]
    y, x = np.mgrid[0:HEIGHT, 0:WIDTH]
    r = np.hypot((x - WIDTH * 0.45) / (WIDTH * 0.22), (y - HEIGHT * 0.5) / (HEIGHT * 0.32))
    tone = np.where(r < 1.0, np.clip(260.0 * np.clip(1.0 - r, 0.0, None) ** 1.5, 0, 255), 0.0)
    tone[(r < 1.0) & (r >= 0.8)] = 2.0
    stream = io.BytesIO()
    Image.fromarray(np.rint(tone).astype(np.uint8), mode="L").save(stream, format="PNG")

    prepared = iw.prepare_generation(stream.getvalue(), "floor.png", kind="heightfield")
    level = prepared["terrain_sea_level_fraction"]
    assert prepared["report"]["sea_level_source"]["method"] == "clipped floor"
    assert level == pytest.approx(1.5 / 256) and level < 2 / 255

    with tempfile.TemporaryDirectory() as folder:
        write_world_config(folder, replace(CONFIG, terrain_sea_level_fraction=level,
                                           terrain_sea_level_auto=False))
        with open(os.path.join(folder, "world_config.json")) as handle:
            loaded, report = load_saved_config(json.load(handle))
    assert loaded.terrain_sea_level_fraction == level
    assert "terrain_sea_level_fraction" not in report["clamped"]


def test_an_export_that_says_where_its_sea_is_is_reproduced_faithfully():
    """The round trip that must not move: a faithful full-range export.

    A world's own relief, written out as a full-range greyscale sheet and read
    back with its sea level stated, has to come back as the world it was. The
    coastline is within 8 bits of exact: over a 12 km range one tone step is
    48 m, so a coastal plain thinner than that cannot survive any 8-bit export
    and 7% of this one does not.
    """
    elevation, land = synthetic_world()
    low, high = float(elevation.min()), float(elevation.max())
    tone = (elevation - low) / (high - low)
    image = Image.fromarray(np.rint(tone * 255).astype(np.uint8), mode="L")
    with tempfile.TemporaryDirectory() as folder:
        result = _import(folder, image, None, terrain_image_mode="heightfield",
                         terrain_sea_level_fraction=(0.0 - low) / (high - low),
                         terrain_sea_level_auto=False,
                         terrain_land_max_m=high)
    overlap = (result.land & land).sum() / (result.land | land).sum()
    assert overlap > 0.90
    truth = land_stats(elevation, land)
    read = land_stats(result.elevation, result.land)
    assert read["median"] == pytest.approx(truth["median"], rel=0.5)
    assert read["above_2000"] == pytest.approx(truth["above_2000"], abs=0.07)
    assert read["max"] == pytest.approx(truth["max"], rel=0.05)

"""A drawing followed as a guide: the middle ground between keeping it and generating.

Tester feedback (Delta V9): "After you draw a map, you can choose if the app
will use your heights or generate its own. ... it'd be nice to have a third
option where the app sees what you drew and builds something kind of using
the drawing as a reference."

``terrain_land_heights = "guide"`` (and the sea floor's) keeps the drawing's
shape at landform scale and makes the ground below it (world/relief_guide.py).
These tests pin what that promises: the coastline never moves, the broad
shape follows the drawing closely, the fine detail is not the drawing's, a
closer follow is closer, and nothing else reads the new setting.
"""
from __future__ import annotations

import os
import tempfile
from dataclasses import replace

import numpy as np
import pytest
from PIL import Image

from world import import_interview as ii
from world.config import CONFIG, LIMITS, SETTING_CHOICES
from world.relief_guide import guided_tone, length_km
from world.setting_help import HINT_MAX_WORDS, HINTS
from world.sphere import Grid
from world.terrain_import import import_heightfield

WIDTH, HEIGHT = 360, 180


def drawing():
    """A continent with one drawn range, a plateau and a basin; a shaded sea."""
    rows, cols = np.mgrid[0:HEIGHT, 0:WIDTH].astype(float)
    shape = np.exp(-(((cols - 180) / 110) ** 2 + ((rows - 90) / 55) ** 2))
    land = shape > 0.35
    # A range drawn as a stroke from north-west to south-east.
    t = np.clip(((cols - 120) * 60 + (rows - 60) * 60) / (60 * 60 * 2), 0, 1)
    across = np.hypot(cols - (120 + 60 * t), rows - (60 + 60 * t))
    ridge = 0.3 * np.exp(-(across / 5.0) ** 2)
    plateau = 0.12 * np.exp(-(((cols - 235) / 25) ** 2 + ((rows - 95) / 18) ** 2))
    tone = np.where(land, 0.58 + ridge + plateau, 0.30 - 0.12 * (1 - shape))
    return land, np.clip(tone, 0.0, 1.0), ridge > 0.15


def reference(seed=3):
    """A generated relief to borrow: ranges in places the drawing never put them."""
    rng = np.random.default_rng(seed)
    rows, cols = np.mgrid[0:HEIGHT, 0:WIDTH].astype(float)
    smooth = np.zeros((HEIGHT, WIDTH))
    for k in range(1, 9):
        a, b, p, q = rng.uniform(0, 2 * np.pi, 4)
        smooth += np.sin(cols / WIDTH * 2 * np.pi * k + a) * np.cos(rows / HEIGHT * np.pi * k + b) / k
    return 2500.0 * smooth + rng.normal(0.0, 60.0, size=smooth.shape)


def build(tone, ref, **settings):
    with tempfile.TemporaryDirectory() as folder:
        path = os.path.join(folder, "drawn-world.png")
        Image.fromarray(np.rint(tone * 255).astype(np.uint8), mode="L").save(path)
        cfg = replace(CONFIG, width=WIDTH, height=HEIGHT, out_dir=folder, seed=11,
                      terrain_heightmap_path=path, terrain_image_mode="heightfield",
                      terrain_sea_level_fraction=0.5, terrain_sea_level_auto=False,
                      **settings)
        grid = Grid(WIDTH, HEIGHT, cfg.radius_km)
        return import_heightfield(cfg, grid, reference_elevation=ref), grid


def ranks(values):
    order = np.argsort(values, kind="stable")
    out = np.empty(values.size)
    out[order] = np.arange(values.size)
    return out


def spearman(a, b):
    return float(np.corrcoef(ranks(a), ranks(b))[0, 1])


def low(grid, values, mask, km=900.0):
    top = grid.smooth_km(np.where(mask, values, 0.0), km)
    bottom = grid.smooth_km(mask.astype(float), km)
    return top / np.maximum(bottom, 1e-9)


GUIDE = dict(terrain_land_heights="guide", terrain_sea_floor="guide")


def test_the_guide_keeps_the_coast_and_the_shape_but_not_the_brush():
    land, tone, _ridge = drawing()
    ref = reference()
    exact, grid = build(tone, ref)
    guided, _ = build(tone, ref, **GUIDE)
    assert np.array_equal(guided.land, exact.land), "the coastline is the author's"
    inner = guided.land
    e_exact = exact.elevation.astype(float)
    e_guide = guided.elevation.astype(float)
    # The broad shape is the drawing's ...
    big_guide = np.corrcoef(low(grid, e_guide, inner)[inner], low(grid, tone, inner)[inner])[0, 1]
    assert big_guide > 0.9
    # ... the ground below that scale is not.
    fine = lambda field: field - low(grid, field, inner, 400.0)  # noqa: E731
    fine_exact = np.corrcoef(fine(e_exact)[inner], fine(tone)[inner])[0, 1]
    fine_guide = np.corrcoef(fine(e_guide)[inner], fine(tone)[inner])[0, 1]
    assert fine_exact > 0.9 and fine_guide < fine_exact - 0.25
    # In between the two existing readings, cell by cell.
    rank_guide = spearman(e_guide[inner], tone[inner])
    assert 0.4 < rank_guide < 0.97
    mapping = guided.report["mapping"]
    assert {side: row["source"] for side, row in mapping["height_sources"].items()} \
        == {"land": "guide", "sea": "guide"}
    assert mapping["relief_basis"].startswith("author image followed as a guide")
    assert mapping["relief_guide"]["strength"] == 0.5
    from world.depression_hierarchy import native_drainage
    receivers = native_drainage(grid, guided.elevation, guided.land).receiver
    assert (receivers[guided.land] >= 0).all()


def test_the_drawn_range_stays_the_high_ground():
    land, tone, ridge = drawing()
    guided, _ = build(tone, reference(), **GUIDE)
    heights = guided.elevation[land]
    on_range = guided.elevation[ridge & land]
    assert float(np.median(on_range)) > float(np.percentile(heights, 85))
    assert guided.report["mapping"]["relief_guide"]["land"]["crest_cells"] > 0


def test_closely_follows_closer_than_loosely():
    land, tone, _ridge = drawing()
    ref = reference()
    loose, grid = build(tone, ref, terrain_guide_strength=0.0, **GUIDE)
    close, _ = build(tone, ref, terrain_guide_strength=1.0, **GUIDE)

    def follow(result):
        """How much of the drawing's finer shape (under 400 km) survives."""
        field = result.elevation.astype(float)
        fine = lambda values: values - low(grid, values, land, 400.0)  # noqa: E731
        return float(np.corrcoef(fine(field)[land], fine(tone)[land])[0, 1])

    assert follow(close) > follow(loose) + 0.1
    assert length_km(1.0) < length_km(0.5) < length_km(0.0)


def test_the_guide_is_reproducible_and_its_ground_is_the_seeds():
    _land, tone, _ridge = drawing()
    first, _ = build(tone, reference(3), **GUIDE)
    again, _ = build(tone, reference(3), **GUIDE)
    other, _ = build(tone, reference(4), **GUIDE)
    assert np.array_equal(first.elevation, again.elevation)
    assert not np.array_equal(first.elevation, other.elevation)


def test_a_flat_side_has_nothing_to_follow_and_is_raised_instead():
    land, tone, _ridge = drawing()
    flat = np.where(land, 0.62, tone)
    result, _ = build(flat, reference(), **GUIDE)
    land_row = result.report["mapping"]["height_sources"]["land"]
    assert land_row["source"] == "generated"
    assert "no shape to follow" in land_row["note"]
    assert float(np.std(result.elevation[land])) > 200.0


def test_strength_is_read_only_by_a_guide():
    """Keep and generate build byte for byte whatever the strength says."""
    _land, tone, _ridge = drawing()
    ref = reference()
    for settings in ({}, {"terrain_land_heights": "generated"},
                     {"terrain_land_heights": "picture"}):
        one, _ = build(tone, ref, terrain_guide_strength=0.1, **settings)
        two, _ = build(tone, ref, terrain_guide_strength=0.9, **settings)
        assert np.array_equal(one.elevation, two.elevation)
        assert "relief_guide" not in one.report["mapping"]


def test_kept_as_supplied_ground_reads_a_guide_as_drawn():
    _land, tone, _ridge = drawing()
    result, _ = build(tone, reference(), terrain_ground="as_supplied", **GUIDE)
    row = result.report["mapping"]["height_sources"]["land"]
    assert row["source"] == "picture" and "as supplied" in row["note"]


def test_guided_tone_stays_in_the_pictures_units():
    land, tone, _ridge = drawing()
    cfg = replace(CONFIG, width=WIDTH, height=HEIGHT, seed=5)
    grid = Grid(WIDTH, HEIGHT, cfg.radius_km)
    out, report = guided_tone(cfg, grid, tone, land, 0.5, reference(), ("land",))
    assert np.all(out[land] > 0.5), "guided land stays above the water line"
    assert np.array_equal(out[~land], tone[~land]), "an unguided side is untouched"
    assert set(report) == {"strength", "land"}


def test_a_new_strength_rebuilds_the_ground():
    """The terrain checkpoint is keyed on it, so a resumed rebuild cannot keep old ground."""
    from world.stage_checkpoint import (CIVILISATION_FIELDS, PUBLISH_ONLY_FIELDS,
                                        _terrain_config)
    assert "terrain_guide_strength" not in CIVILISATION_FIELDS | PUBLISH_ONLY_FIELDS
    one = _terrain_config(replace(CONFIG, terrain_guide_strength=0.2))
    two = _terrain_config(replace(CONFIG, terrain_guide_strength=0.8))
    assert one != two


def test_the_setting_and_its_choices_are_declared():
    assert ("guide", "The picture as a guide") in SETTING_CHOICES["terrain_land_heights"]
    assert ("guide", "The picture as a guide") in SETTING_CHOICES["terrain_sea_floor"]
    assert LIMITS["terrain_guide_strength"] == (0.0, 1.0)
    assert CONFIG.terrain_guide_strength == 0.5
    assert len(HINTS["terrain_guide_strength"].split()) <= HINT_MAX_WORDS


@pytest.mark.parametrize("question, field", [("land_heights", "terrain_land_heights"),
                                             ("sea_floor", "terrain_sea_floor")])
def test_the_interview_offers_the_guide_between_picture_and_generated(question, field):
    interview = ii.build_interview(
        "heightfield", None, drawn=True, painted_classes=(),
        evidence={"land": {"one_flat_tone": False}, "sea": {"one_flat_tone": False}})
    row = next(q for q in interview["questions"] if q["id"] == question)
    ids = [option["id"] for option in row["options"]]
    assert ids == ["keep", "picture", "guide", "generated"]
    resolved = ii.resolve_answers({question: "guide"}, interview)
    assert resolved["settings"] == {field: "guide"}

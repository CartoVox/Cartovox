"""A picture side that is one flat tone carries no heights.

Two reports this answers:

* "I tried importing an image. It found the landmasses easily enough. When I
  generated the world, it didn't create any mountains, even though I told it
  to. It made beautifully sculpted ocean depths, but the land stayed flat."
  -- land coloured in with one tone, sea shaded. Read as it stood, one tone
  is one height, whatever the peak-height answer said.
* "Is there a way to keep the mountains I drew but have the app generate the
  ocean depths?" -- the reverse: shaded land, a sea left one flat colour.

A flat side now takes the relief a coastline mask gets, and the other keeps
the picture's own shading. The author can ask for either reading outright.
"""
from __future__ import annotations

import os
import tempfile
from dataclasses import replace

import numpy as np
import pytest
from PIL import Image

from world import import_interview as ii
from world.config import CONFIG
from world.sphere import Grid
from world.terrain_import import import_heightfield, tone_evidence

WIDTH, HEIGHT = 240, 120


def world(seed=5):
    """Two continents, a shelf, an abyss; and a generated relief to borrow."""
    rows = np.linspace(-1.0, 1.0, HEIGHT)[:, None]
    columns = np.linspace(-1.0, 1.0, WIDTH)[None, :]
    shape = (np.exp(-((columns + 0.4) ** 2 + rows ** 2) / 0.08)
             + np.exp(-((columns - 0.45) ** 2 + (rows - 0.2) ** 2) / 0.05))
    land = shape > 0.45
    depth = np.clip(1.0 - shape / 0.45, 0.0, 1.0)
    rng = np.random.default_rng(seed)
    reference = (np.where(land, 3000.0 * np.sin(columns * 11) ** 2 + 200.0,
                          -4000.0 * depth - 300.0)
                 + rng.normal(0.0, 40.0, size=shape.shape))
    return land, depth, reference


def picture(land, depth, *, land_tone=None, sea_tone=None):
    """Grey sheet: the given tone on a side, or that side shaded."""
    rows = np.linspace(0.0, 1.0, HEIGHT)[:, None] * np.ones((1, WIDTH))
    shaded_land = 0.62 + 0.3 * rows
    shaded_sea = 0.42 - 0.35 * depth
    tone = np.where(land, shaded_land if land_tone is None else land_tone,
                    shaded_sea if sea_tone is None else sea_tone)
    return Image.fromarray(np.rint(tone * 255).astype(np.uint8), mode="L")


def read(image, reference, **settings):
    with tempfile.TemporaryDirectory() as folder:
        path = os.path.join(folder, "map.png")
        image.save(path)
        cfg = replace(CONFIG, width=WIDTH, height=HEIGHT, out_dir=folder,
                      terrain_heightmap_path=path, terrain_image_mode="heightfield",
                      terrain_sea_level_fraction=0.5, terrain_sea_level_auto=False,
                      **settings)
        return import_heightfield(cfg, Grid(WIDTH, HEIGHT, cfg.radius_km),
                                  reference_elevation=reference)


def follows(heights, tones):
    """Heights rise with tone everywhere: the picture's own ordering stands."""
    order = np.argsort(np.ravel(tones), kind="stable")
    return bool(np.all(np.diff(np.ravel(heights)[order]) >= -1e-3))


def test_land_coloured_in_gets_mountains_and_keeps_its_shaded_sea():
    land, depth, reference = world()
    result = read(picture(land, depth, land_tone=0.7), reference,
                  terrain_land_max_m=9500.0)
    assert np.array_equal(result.land, land), "the coastline does not move"
    sources = result.report["mapping"]["height_sources"]
    assert sources["land"]["source"] == "generated"
    assert sources["land"]["one_flat_tone"] is True
    assert sources["sea"]["source"] == "picture"
    heights = result.elevation[land]
    assert float(heights.max()) > 5000.0, "the peak height asked for is reached"
    assert float(np.std(heights)) > 300.0
    # The sea is still the picture's: deeper where it was drawn darker.
    tone = np.asarray(picture(land, depth, land_tone=0.7), dtype=np.float64)
    assert follows(result.elevation[~land], tone[~land])
    assert float(np.std(result.elevation[~land])) > 500.0
    assert result.report["mapping"]["relief_basis"].startswith("author coastline")


def test_drawn_mountains_keep_their_shape_and_a_flat_sea_gets_depths():
    land, depth, reference = world()
    image = picture(land, depth, sea_tone=0.30)
    result = read(image, reference)
    sources = result.report["mapping"]["height_sources"]
    assert (sources["land"]["source"], sources["sea"]["source"]) == ("picture", "generated")
    tone = np.asarray(image, dtype=np.float64) / 255.0
    assert follows(result.elevation[land], tone[land]), "the drawn relief stands"
    sea = result.elevation[~land]
    assert float(sea.max()) < 0.0
    assert float(np.std(sea)) > 500.0, "shelves and deeps, not one flat floor"
    assert "sea floor shaped" in result.report["mapping"]["relief_basis"]


def test_the_author_can_ask_for_either_reading():
    land, depth, reference = world()
    flat = read(picture(land, depth, land_tone=0.7), reference,
                terrain_land_heights="picture")
    assert float(np.ptp(flat.elevation[land])) < 0.01, "their flat land, as asked"
    raised = read(picture(land, depth), reference, terrain_land_heights="generated",
                  terrain_sea_floor="generated")
    assert {s: r["source"] for s, r in raised.report["mapping"]["height_sources"].items()} \
        == {"land": "generated", "sea": "generated"}
    with pytest.raises(ValueError):
        read(picture(land, depth), reference, terrain_sea_floor="sometimes")


def test_a_fully_shaded_picture_is_read_exactly_as_before():
    land, depth, reference = world()
    image = picture(land, depth)
    with_reference = read(image, reference)
    without = read(image, None)
    assert np.array_equal(with_reference.elevation, without.elevation)
    assert {row["source"] for row in with_reference.report["mapping"]["height_sources"].values()} \
        == {"picture"}


def test_the_relief_gathers_where_the_author_asked():
    land, depth, reference = world()
    result = read(picture(land, depth, land_tone=0.7), reference,
                  terrain_relief_placement="coastal")
    assert result.report["mapping"]["relief_placement"]["placement"] == "coastal"


@pytest.mark.parametrize("tones, flat", [
    (np.full(2000, 0.7), True),
    (0.7 + np.random.default_rng(1).integers(-2, 3, 2000) / 255.0, True),  # JPEG noise
    (np.r_[np.full(1960, 0.7), np.linspace(0.0, 1.0, 40)], True),         # labels on a fill
    (np.r_[np.full(1880, 0.58), np.linspace(0.6, 0.95, 120)], False),     # a small drawn range
    (np.linspace(0.55, 0.95, 2000), False),                                # shading
    (np.r_[np.full(1500, 0.58), np.linspace(0.6, 0.95, 500)], False),     # drawn ranges on a plain
])
def test_what_counts_as_one_flat_tone(tones, flat):
    assert tone_evidence(tones, np.ones(tones.shape, dtype=bool))["one_flat_tone"] is flat


def test_a_feathered_shore_does_not_count_as_depths():
    """The canvas draws its coast with a soft edge; the sea beyond is one tone."""
    from world.terrain_import import side_evidence
    land, depth, _reference = world()
    tone = np.asarray(picture(land, depth, sea_tone=0.30), dtype=np.float64) / 255.0
    from world.terrain_import import coast_distance_cells
    near = coast_distance_cells(~land, 4) <= 3
    tone = np.where(~land & near, 0.30 + 0.05 * (4 - coast_distance_cells(~land, 4)), tone)
    evidence = side_evidence(tone, land)
    assert evidence["sea"]["one_flat_tone"] is True
    assert evidence["land"]["one_flat_tone"] is False


def test_the_interview_asks_about_each_side_and_offers_flat_land():
    flat_land = {"land": {"one_flat_tone": True}, "sea": {"one_flat_tone": False}}
    interview = ii.build_interview("heightfield", {"readable": False}, evidence=flat_land)
    questions = {q["id"]: q for q in interview["questions"]}
    assert "flat colour" in questions["land_heights"]["why"]
    assert "raises its own relief" in questions["land_heights"]["options"][0]["detail"]
    # A coloured-in continent is asked where its mountains go, like a mask.
    placement = questions["relief_placement"]
    assert "one flat colour" in placement["why"]
    flat = next(o for o in placement["options"] if o["id"] == "flat")
    assert flat["settings"] == {"land_relief": "flat"}
    assert "shaded" in questions["sea_floor"]["why"]
    for field in ("terrain_land_heights", "terrain_sea_floor", "land_relief"):
        assert field in interview["settings_fields"]
    resolved = ii.resolve_answers({"sea_floor": "generated", "land_heights": "picture"},
                                  interview)
    assert resolved["settings"] == {"terrain_sea_floor": "generated",
                                    "terrain_land_heights": "picture"}
    # A shaded continent is not asked where its mountains go: it drew them.
    shaded = ii.build_interview("heightfield", {"readable": False},
                                evidence={"land": {"one_flat_tone": False},
                                          "sea": {"one_flat_tone": True}})
    assert "relief_placement" not in {q["id"] for q in shaded["questions"]}
    # A mask has no shading to ask about.
    mask = ii.build_interview("land-water", {"readable": False})
    ids = {q["id"] for q in mask["questions"]}
    assert "relief_placement" in ids and "land_heights" not in ids


def test_the_workshop_measures_the_same_evidence_it_hands_on():
    import io

    from world import import_workshop as iw

    land, depth, _reference = world()
    stream = io.BytesIO()
    picture(land, depth, land_tone=0.7).save(stream, format="PNG")
    read_back = iw.inspect(stream.getvalue(), "coloured.png", kind="heightfield", sea_level=0.5)
    ids = {q["id"] for q in read_back["interview"]["questions"]}
    assert {"land_heights", "sea_floor", "relief_placement"} <= ids
    assert read_back["interview"]["context"]["land_flat"] is True
    prepared = iw.prepare_generation(stream.getvalue(), "coloured.png", kind="heightfield",
                                     sea_level=0.5, answers={"relief_placement": "flat"})
    assert prepared["report"]["interview"]["settings"] == {"land_relief": "flat"}

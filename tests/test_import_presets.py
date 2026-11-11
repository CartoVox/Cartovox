"""Reading presets for common map styles, tuned on synthetic samples."""

import io

import numpy as np
import pytest
from PIL import Image, ImageDraw

from world import import_presets, import_workshop as iw
from test_import_ink_map import parchment

W, H = 900, 450


def _png(array: np.ndarray) -> bytes:
    stream = io.BytesIO()
    Image.fromarray(array.astype(np.uint8)).save(stream, format="PNG")
    return stream.getvalue()


def _land() -> np.ndarray:
    yy, xx = np.mgrid[0:H, 0:W]
    left = ((xx - 300) / 220.0) ** 2 + ((yy - 220) / 150.0) ** 2 < 1
    right = ((xx - 700) / 140.0) ** 2 + ((yy - 250) / 120.0) ** 2 < 1
    return left | right


def mask() -> bytes:
    return _png(np.where(_land(), 255, 0))


def azgaar() -> bytes:
    land = _land()
    yy, xx = np.mgrid[0:H, 0:W]
    image = np.zeros((H, W, 3))
    image[...] = (70, 120, 180)
    image[land] = (164, 201, 118)
    image[land & (xx < 300)] = (82, 141, 79)
    image[land & (yy < 150)] = (231, 214, 152)
    image[land & (xx > 640)] = (200, 200, 200)
    picture = Image.fromarray(image.astype(np.uint8))
    pen = ImageDraw.Draw(picture)
    pen.line([(150, 260), (260, 230), (380, 250)], fill=(76, 132, 204), width=2)
    pen.text((250, 200), "Realm", fill=(30, 30, 30))
    stream = io.BytesIO()
    picture.save(stream, format="PNG")
    return stream.getvalue()


def satellite() -> bytes:
    land = _land()
    yy, xx = np.mgrid[0:H, 0:W]
    height = np.clip(1.0 - (((xx - 300) / 220.0) ** 2 + ((yy - 220) / 150.0) ** 2), 0, 1)
    height = np.maximum(height, np.clip(1.0 - (((xx - 700) / 140.0) ** 2
                                               + ((yy - 250) / 120.0) ** 2), 0, 1))
    low, mid, high = np.array((70, 110, 50.0)), np.array((140, 120, 80.0)), np.array((245, 245, 245.0))
    t = height[..., None]
    colour = np.where(t < 0.5, low + (mid - low) * (t / 0.5), mid + (high - mid) * ((t - 0.5) / 0.5))
    shade = 0.85 + 0.15 * np.sin(xx / 9.0) * np.cos(yy / 7.0)
    colour = colour * shade[..., None]
    colour[~land] = (15, 40, 80)
    return _png(np.clip(colour, 0, 255))


SAMPLES = {"parchment": lambda: parchment(), "azgaar": azgaar,
           "satellite": satellite, "mask": mask}


@pytest.mark.parametrize("style", sorted(SAMPLES))
def test_each_sample_suggests_its_own_preset(style):
    source = iw.read_source(SAMPLES[style](), f"{style}.png")
    assert iw.preview(source, [])["style_suggestion"] == style


@pytest.mark.parametrize("style", sorted(SAMPLES))
def test_each_preset_reads_its_sample_cleanly(style):
    options = import_presets.options(style)
    operations = ([{"op": "remove_ink"}] if options["remove_ink"] else []) + [
        {"op": "despeckle", "min_cells": options["speck_cells"]}]
    kind = "" if options["kind"] == "auto" else options["kind"]
    seen = iw.inspect(SAMPLES[style](), f"{style}.png", operations, kind=kind,
                      import_rivers=options["import_rivers"], complete_world=False)
    assert seen["after"]["landmasses"] == (1 if style == "parchment" else 2)
    assert 0.2 < seen["after"]["land_share"] < 0.55
    assert [row["id"] for row in seen["styles"]] == list(import_presets.PRESETS)


def test_presets_speak_the_coastline_pages_vocabulary():
    rivers = set(iw.RIVER_MODES) | {"auto"}
    kinds = {"auto", "colour-map", "land-water", "heightfield", "hypsometric-map",
             "transparent-mask", "contour-map"}
    for row in import_presets.public():
        options = row["options"]
        assert set(options) == {"kind", "remove_ink", "import_rivers", "despeckle", "speck_cells"}
        assert options["kind"] in kinds and options["import_rivers"] in rivers
        assert options["speck_cells"] in (8, 64, 256, 1024)
    assert import_presets.options("nonsense") is None

"""A parchment ink map's pen rivers and drawn symbols are read."""

import io
import math

import numpy as np
from PIL import Image, ImageDraw

from world import import_workshop as iw, map_ink

PAPER = (226, 205, 165)
SEA = (176, 186, 178)
INK = (64, 44, 28)


def _png(image: Image.Image) -> bytes:
    stream = io.BytesIO()
    image.save(stream, format="PNG")
    return stream.getvalue()


def _river(start, steps, heading):
    x, y = start
    points = [(x, y)]
    for step in range(steps):
        heading += 0.35 * math.sin(step / 5.0)
        x += 3.0 * math.cos(heading)
        y += 3.0 * math.sin(heading)
        points.append((x, y))
    return points


def parchment(*, river=True, carets=True, trees=True, ruled=False, land_colours=1):
    image = Image.new("RGB", (900, 450), SEA)
    pen = ImageDraw.Draw(image)
    box = (90, 50, 810, 400)
    pen.ellipse(box, fill=PAPER)
    if land_colours > 1:
        # A painted cover: the east half green, the west tan.
        mask = Image.new("L", image.size, 0)
        ImageDraw.Draw(mask).ellipse(box, fill=255)
        green = Image.new("RGB", image.size, (96, 150, 80))
        mask.paste(0, (0, 0, 450, 450))
        image.paste(green, (0, 0), mask)
        pen = ImageDraw.Draw(image)
    pen.ellipse(box, outline=INK, width=3)
    if river:
        pen.line(_river((330, 120), 70, 0.9), fill=INK, width=2)
    if ruled:
        pen.line([(200, 225), (700, 225)], fill=INK, width=2)
    if carets:
        for column in range(5):
            for row in range(2):
                x, y = 520 + column * 26, 140 + row * 30 + (column % 2) * 8
                pen.line([(x - 9, y + 6), (x, y - 7), (x + 9, y + 6)], fill=INK, width=2)
    if trees:
        for column in range(7):
            for row in range(4):
                x, y = 520 + column * 16 + (row % 2) * 8, 280 + row * 14
                pen.ellipse([x - 3, y - 3, x + 3, y + 3], fill=INK)
    return _png(image)


def test_a_river_inked_in_the_land_is_read_as_a_river():
    seen = iw.inspect(parchment(carets=False, trees=False), "parchment.png",
                      complete_world=False)
    rivers = seen["map_rivers"]
    assert rivers["inked_strokes"] >= 1
    assert rivers["confidence"] == "high"
    assert rivers["recommended_mode"] == "author"
    assert rivers["count"] >= 1
    assert any("pen lines" in line for line in rivers["evidence"])


def test_a_ruled_line_or_a_painted_map_is_not_an_inked_river():
    ruled = iw.inspect(parchment(river=False, carets=False, trees=False, ruled=True),
                       "ruled.png", complete_world=False)["map_rivers"]
    assert ruled.get("inked_strokes", 0) == 0
    assert ruled["count"] == 0
    painted = iw.inspect(parchment(carets=False, trees=False, land_colours=2),
                         "painted.png", complete_world=False)["map_rivers"]
    assert "inked_strokes" not in painted


def test_carets_and_tree_marks_become_mountains_and_forest():
    seen = iw.inspect(parchment(river=False), "symbols.png", complete_world=False)
    reading = seen["reading"]
    assert reading["symbols"]["ranges"] == 1
    assert reading["symbols"]["forests"] == 1
    assert reading["symbols"]["carets"] >= 8
    assert reading["symbols"]["trees"] >= 20
    assert reading["classes"].get("mountains", 0) > 0.005
    assert reading["classes"].get("forest", 0) > 0.005
    assert "drawn peaks" in reading["summary"]


def test_symbols_reach_the_class_raster_the_build_honours():
    prepared = iw.prepare_generation(parchment(river=False), "symbols.png")
    classes = prepared["class_index"]
    from world.map_reading import CLASS_IDS
    assert (classes == CLASS_IDS.index("mountains")).any()
    assert (classes == CLASS_IDS.index("forest")).any()


def test_a_sheet_without_symbols_reads_as_before():
    plain = iw.inspect(parchment(river=False, carets=False, trees=False), "plain.png",
                       complete_world=False)["reading"]
    assert "symbols" not in plain
    assert plain.get("steers") is False


def test_plain_land_is_one_paper_tone():
    rgb = np.zeros((40, 40, 3), dtype=np.float32)
    rgb[...] = PAPER
    land = np.ones((40, 40), dtype=bool)
    assert map_ink.plain_land(rgb, land)[0]
    rgb[:, 20:] = (96, 150, 80)
    assert not map_ink.plain_land(rgb, land)[0]


def _lettered(text_rows, *, river=False, trees=True, face="DejaVuSans.ttf", size=16):
    """The parchment at twice the size, where a name's letters are no
    larger than its tree marks, with names written on it."""
    import os

    import matplotlib
    from PIL import ImageFont
    image = Image.open(io.BytesIO(parchment(river=river, carets=False, trees=trees))).convert("RGB")
    image = image.resize((1800, 900), Image.NEAREST)
    font = ImageFont.truetype(os.path.join(os.path.dirname(matplotlib.__file__), "mpl-data/fonts/ttf", face), size)
    pen = ImageDraw.Draw(image)
    for (x, y), words in text_rows:
        pen.text((x, y), words, font=font, fill=INK)
    land = Image.new("L", image.size, 0)
    ImageDraw.Draw(land).ellipse((180, 100, 1620, 800), fill=255)
    return image, np.asarray(land) > 0


def test_lettering_beside_a_forest_does_not_widen_it():
    bare, land = _lettered([])
    named, _land = _lettered([((1290, 560), "Moorwood"), ((1290, 600), "Rooks Hollow"), ((1290, 640), "Coombe Moor")])
    forest = map_ink.read_symbols(np.asarray(bare, dtype=np.float32), land)
    beside = map_ink.read_symbols(np.asarray(named, dtype=np.float32), land)
    # The letters' "o"s and "e"s were read as tree marks, and the forest
    # spread over the names (50,796 pixels against 30,923).
    assert beside["trees"] == forest["trees"] == 28
    assert int(beside["forest"].sum()) == int(forest["forest"].sum())


def test_overlapping_lettering_is_not_an_inked_river():
    names = [((700, 420), "Marrowmere Downs of the Eld"), ((712, 425), "the Sorrowing Waters")]
    image, _land = _lettered(names, trees=False, face="DejaVuSans-Bold.ttf", size=18)
    lettering = iw.inspect(_png(image), "names.png", complete_world=False)["map_rivers"]
    assert lettering["count"] == 0 and not lettering.get("inked_strokes")
    # A river inked beside them is still read, alone.
    image, _land = _lettered(names, river=True, trees=False, face="DejaVuSans-Bold.ttf", size=18)
    river = iw.inspect(_png(image), "river.png", complete_world=False)["map_rivers"]
    assert river["inked_strokes"] == 1 and river["count"] == 1


def test_lettering_is_rows_of_unlike_letters_not_rows_of_stamps():
    ink = np.zeros((400, 800), dtype=bool)
    # A row of one stamp, a few pixels apart: no lettering.
    for x in range(20, 200, 12):
        ink[20:28, x:x + 8] = True
    # Letters of unlike widths, close together on one line: lettering.
    for x, width in ((20, 6), (28, 10), (40, 4), (46, 8)):
        ink[100:112, x:x + width] = True
    letters = map_ink.lettering(ink)
    assert not letters[20:28].any()
    assert letters[100:112, 20:54].sum() == ink[100:112, 20:54].sum()

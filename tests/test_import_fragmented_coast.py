"""A map of hundreds of islands and thousands of specks reads in moments.

Tester, Delta V15: "I also had issues with importing my map, it would never
complete generating it after I selected all the coastlines". Their map was a
flat land/water sheet broken into some three hundred islands, nine hundred
specks, fjord slivers and two craters of concentric island arcs.

The coastline cleanups (drop specks, pen strokes and lettering) asked a
pure-Python flood fill for every piece's cells and then cleared each piece
with a comparison over the whole sheet, so their time grew with the number
of islands times the size of the sheet; the lettering search compared every
small mark with every later one. They now read the pieces once and clear
them in one pass. The fixture is a synthetic sheet of the same kind (2,501
pieces, a seam-crossing island, crater rings, rows of lettering-like marks
and pen strokes at sea); what the cleanups remove is pinned to what they
removed before the change.
"""
from __future__ import annotations

import hashlib
import time
from collections import Counter
from pathlib import Path

import numpy as np
from PIL import Image

from world import import_workshop as workshop
from world.analysis import label_components
from world.sphere import Grid

FIXTURE = Path(__file__).parent / "fixtures" / "import" / "fragmented-coast.png"


def _land(scale: int = 1) -> np.ndarray:
    with Image.open(FIXTURE) as image:
        picture = image.convert("L")
        if scale != 1:
            picture = picture.resize((picture.width * scale, picture.height * scale),
                                     Image.NEAREST)
        return np.asarray(picture) > 127


def _cleaned(land: np.ndarray):
    land, specks = workshop._despeckle(land, 8)
    land, strokes = workshop._remove_thin_land_artifacts(land)
    land, lettering = workshop._remove_label_marks(land)
    return land, (specks, strokes, lettering)


def _digest(mask: np.ndarray) -> str:
    return hashlib.sha256(np.packbits(mask).tobytes()).hexdigest()[:16]


def test_the_pieces_are_the_grid_flood_fills_pieces():
    land = _land()
    labels, components = label_components(Grid(land.shape[1], land.shape[0], 6100.0), land)
    pieces = workshop._sheet_components(land)
    assert int(pieces["count"]) == len(components) == 2501

    def box(cells):
        return (len(cells), int(cells[:, 0].min()), int(cells[:, 0].max()),
                int(cells[:, 1].min()), int(cells[:, 1].max()))

    expected = Counter(box(component["cells"]) for component in components)
    found = Counter(zip(*(pieces[name][1:].tolist()
                          for name in ("cells", "top", "bottom", "left", "right"))))
    assert found == expected
    # The island drawn across the seam is one piece, its box the whole width.
    assert pieces["labels"][600, 0] == pieces["labels"][600, -1] != 0
    seam = pieces["labels"][600, 0]
    assert (pieces["left"][seam], pieces["right"][seam]) == (0, land.shape[1] - 1)


def test_the_cleanups_remove_what_they_removed_before():
    cleaned, counts = _cleaned(_land())
    assert counts == (723, 220, 49)
    assert _digest(cleaned) == "124eb1b93e7f4c4c"


def test_a_sheet_of_thousands_of_islands_cleans_in_moments():
    land = _land(scale=2)
    started = time.perf_counter()
    cleaned, counts = _cleaned(land)
    took = time.perf_counter() - started
    assert counts == (33, 313, 0)
    assert _digest(cleaned) == "220c7071c246f45e"
    # 7.3 s before the change on the machine that measured it, 0.14 s after.
    assert took < 2.5, f"{took:.2f} s"


def test_the_reading_of_a_fragmented_sheet_is_unchanged():
    result = workshop.inspect(FIXTURE.read_bytes(), FIXTURE.name,
                              [{"op": "despeckle", "min_cells": 8}], kind="")
    assert result["detected"]["kind"] == "land-water"
    assert result["after"]["specks_removed"] == 992
    assert result["after"]["landmasses"] == 1532

"""A dithered or noisy picture is read in seconds, whatever its speckle says.

A dithered GIF breaks its blues into thousands of touching specks. Thinned,
they are one tangle whose every line end meets at the same place, and pairing
those ends took minutes; the closed loops inside it were as slow. The
pictures here are made in the test: an island map dithered to the web's 216 colours.
"""

from __future__ import annotations

import io
import time

import numpy as np
from PIL import Image

from world import import_workshop as iw
from world import river_guide as rg
from world.map_rivers import thin

#: Processor seconds allowed. Each case takes about ten; the dithered map took over a hundred.
SECONDS = 60.0


def _island(width: int = 1024) -> np.ndarray:
    height = width // 2
    y, x = np.mgrid[0:height, 0:width] / height
    wave = .5 + .06 * np.sin(9 * x) + .05 * np.cos(13 * x)
    rise = np.clip(1 - np.hypot((x - 1) / .8, (y - wave) / .38), -1, 1)[..., None]
    land = np.array([120, 160, 90]) * (1 - np.clip(rise, 0, 1)) + np.array([225, 190, 150]) * np.clip(rise, 0, 1)
    sea = np.array([95, 150, 205]) * (1 + rise) + np.array([20, 50, 115]) * -rise
    return np.clip(np.where(rise > 0, land, sea), 0, 255).astype(np.uint8)


def _dithered(rgb: np.ndarray) -> bytes:
    stream = io.BytesIO()
    Image.fromarray(rgb).convert("P").save(stream, "GIF")
    return stream.getvalue()


def _png(rgb: np.ndarray) -> bytes:
    stream = io.BytesIO()
    Image.fromarray(rgb).save(stream, "PNG", compress_level=1)
    return stream.getvalue()


def test_a_sheet_of_speckle_traces_in_seconds():
    speckle = np.random.default_rng(4).random((700, 1400)) < .55
    started = time.process_time()
    lines = rg._trace(rg._without_stairs(speckle), spur=4)
    joined = rg._merge_at_junctions(lines)
    assert time.process_time() - started < SECONDS
    ends: dict = {}
    for line in lines:
        for end in (line[0], line[-1]):
            ends[end] = ends.get(end, 0) + 1
    # The tangle really is one place where thousands of lines end.
    assert max(ends.values()) > 20 * rg.MAX_MEETING
    assert 0 < len(joined) <= len(lines)


def test_a_dithered_gif_is_reviewed_in_seconds():
    picture = _dithered(_island())
    started = time.process_time()
    review = iw.inspect(picture, "island.gif")
    assert time.process_time() - started < SECONDS
    assert review["map_rivers"]["found"] < 200


def test_a_noisy_river_guide_is_reviewed_in_seconds_and_counted():
    rgb = _island()
    noisy = np.random.default_rng(7).integers(0, 256, rgb.shape, dtype=np.uint8)
    mask = np.repeat(np.where(rgb[..., 2:] < 170, 255, 0).astype(np.uint8), 3, axis=2)
    started = time.process_time()
    review = iw.inspect(_png(mask), "land.png", guides={
        "rivers": {"data": _png(noisy), "filename": "rivers.png"}})
    assert time.process_time() - started < SECONDS
    read = review["guides"]["layers"]["rivers"]
    assert read["river_count"] > 300
    assert [row["rivers"] for row in read["fit"]] == [read["river_count"]] * 3


def test_a_river_still_runs_straight_on_through_a_junction():
    sheet = np.zeros((60, 90), bool)
    sheet[30, 5:85] = True
    sheet[8:30, 40] = True
    lines = rg._merge_at_junctions(rg._trace(rg._without_stairs(thin(sheet)), spur=4))
    assert sorted(len(line) for line in lines)[-1] >= 78
    assert len(lines) == 2


def test_lines_meeting_in_their_hundreds_are_left_apart():
    turns = np.linspace(0, 2 * np.pi, rg.MAX_MEETING + 6, endpoint=False)
    star = [[(100, 100), (int(100 + 90 * np.sin(t)), int(100 + 90 * np.cos(t)))] for t in turns]
    assert len(rg._merge_at_junctions(star)) == len(star)
    assert len(rg._merge_at_junctions(star[::8])) < len(star[::8])

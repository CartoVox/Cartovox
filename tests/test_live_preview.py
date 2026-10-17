"""Frames of a world while it is still being built.

The point of these is not that the pictures are pretty. It is that they cost
almost nothing, that they cannot take a build down with them, and that the
build they come from is byte-for-byte the one that ran before they existed.
"""

from __future__ import annotations

import dataclasses
import os
from unittest.mock import patch

import numpy as np
import pytest

from generate import build_world
from world.config import CONFIG
from world.live_preview import FRAMES, PREVIEW_DIRNAME, biome_frame, emitter
from world.sphere import Grid


def _tiny_fields(width=48, height=24):
    grid = Grid(width, height, CONFIG.radius_km)
    lon = np.linspace(-np.pi, np.pi, width)
    lat = np.linspace(-np.pi / 2, np.pi / 2, height)
    elevation = (np.outer(np.cos(lat), np.sin(lon)) * 3000.0).astype(float)
    return grid, elevation, elevation > 0


# --- it costs nothing when nobody is watching ------------------------------

def test_a_scripted_build_pays_nothing_for_frames_it_will_never_see(tmp_path):
    """The command line passes no callback, so not one pixel is drawn."""
    emit = emitter(str(tmp_path), None)
    grid, elevation, land = _tiny_fields()
    emit("relief", grid=grid, elevation=elevation, land=land)
    assert not os.path.isdir(os.path.join(tmp_path, PREVIEW_DIRNAME))


def test_an_unknown_stage_is_ignored_rather_than_guessed(tmp_path):
    seen = []
    emit = emitter(str(tmp_path), seen.append)
    emit("hydrology", grid=None, elevation=None, land=None)
    assert seen == []


# --- the frames themselves --------------------------------------------------

def test_the_relief_frame_lands_where_the_browser_can_ask_for_it(tmp_path):
    seen = []
    emit = emitter(str(tmp_path), seen.append)
    grid, elevation, land = _tiny_fields()
    emit("relief", grid=grid, elevation=elevation, land=land)

    assert len(seen) == 1
    frame = seen[0]
    assert frame["stage"] == "relief"
    # A world-relative path, because that is what the file route takes.
    assert frame["file"] == f"{PREVIEW_DIRNAME}/{FRAMES['relief']['file']}"
    assert frame["label"] and frame["note"]
    assert os.path.isfile(os.path.join(tmp_path, frame["file"]))


def test_the_biome_frame_shows_the_land_answer_against_a_flat_sea(tmp_path):
    from PIL import Image

    land = np.zeros((6, 8), dtype=bool)
    land[2:4, 2:6] = True
    biome_id = np.zeros((6, 8), dtype=int)
    biome_id[2:4, 2:6] = 3

    path = biome_frame(str(tmp_path), biome_id, land)
    image = Image.open(os.path.join(tmp_path, path))
    pixels = np.asarray(image.convert("RGB"))

    # Every water cell takes the same colour, whatever the classifier said.
    assert len({tuple(pixel) for pixel in pixels[~land]}) == 1
    assert tuple(pixels[0, 0]) == (24, 44, 66)
    assert tuple(pixels[2, 2]) != (24, 44, 66)


def test_a_frame_is_never_readable_half_drawn(tmp_path):
    """A poller arrives whenever it likes; it must not catch a partial PNG."""
    written = []

    class _Recorder:
        def save(self, path, **_kwargs):
            written.append(path)
            open(path, "wb").close()

    with patch("world.preview.render_fast_relief", return_value=_Recorder()):
        emit = emitter(str(tmp_path), lambda _frame: None)
        grid, elevation, land = _tiny_fields()
        emit("relief", grid=grid, elevation=elevation, land=land)

    assert written and os.path.basename(written[0]).startswith(".tmp-")
    assert os.path.isfile(
        os.path.join(tmp_path, PREVIEW_DIRNAME, FRAMES["relief"]["file"]))


# --- it can never take a build down ----------------------------------------

@pytest.mark.parametrize("failure", [RuntimeError("no"), MemoryError()])
def test_a_frame_that_cannot_be_drawn_is_skipped_in_silence(tmp_path, failure):
    seen = []
    with patch("world.preview.render_fast_relief", side_effect=failure):
        emit = emitter(str(tmp_path), seen.append)
        grid, elevation, land = _tiny_fields()
        emit("relief", grid=grid, elevation=elevation, land=land)
    assert seen == []


def test_a_callback_that_throws_does_not_reach_the_pipeline(tmp_path):
    def angry(_frame):
        raise RuntimeError("the browser went away")

    emit = emitter(str(tmp_path), angry)
    grid, elevation, land = _tiny_fields()
    emit("relief", grid=grid, elevation=elevation, land=land)


# --- the build it came from -------------------------------------------------

def _tiny_config(out_dir):
    return dataclasses.replace(
        CONFIG, seed=24681357, width=120, height=60, out_dir=str(out_dir),
        moisture_iterations=12, current_iterations=24, erosion_passes=1,
        n_cradles=3, n_secondary=4, n_towns=20, fantasy_enabled=False)


def test_a_build_reports_relief_before_biomes_and_finishes_either_way(tmp_path):
    frames = []
    build_world(_tiny_config(tmp_path), atlas_enabled=False,
                preview_callback=frames.append)

    assert [frame["stage"] for frame in frames] == ["relief", "biomes"]
    for frame in frames:
        assert os.path.isfile(os.path.join(tmp_path, frame["file"]))
    # The world itself still arrived.
    assert os.path.isfile(os.path.join(tmp_path, "world_data.npz"))


def test_watching_a_build_does_not_change_what_it_produces(tmp_path):
    """The frames are read from fields the pipeline had already computed, so
    a watched build and an unwatched one must agree field for field."""
    quiet = tmp_path / "quiet"
    watched = tmp_path / "watched"
    build_world(_tiny_config(quiet), atlas_enabled=False)
    build_world(_tiny_config(watched), atlas_enabled=False,
                preview_callback=lambda _frame: None)

    with np.load(quiet / "world_data.npz", allow_pickle=False) as left, \
            np.load(watched / "world_data.npz", allow_pickle=False) as right:
        assert set(left.files) == set(right.files)
        differing = [name for name in sorted(left.files)
                     if not np.array_equal(left[name], right[name])]
    assert differing == [], differing


# --- what the browser does with the frames ---------------------------------

def _runner_source():
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    return (root / "web" / "generation-runner.js").read_text(encoding="utf-8")


def test_the_same_frame_is_not_refetched_on_every_poll():
    """Status is polled several times a second; re-fetching a PNG each time
    would spend more on the picture than on the world."""
    source = _runner_source()
    block = source[source.index("function showLivePreview("):]
    block = block[:block.index("\n      function hideLivePreview")]
    assert "if (key === shownPreview) return;" in block
    # Keyed by world as well as file, so the next build's first frame is not
    # mistaken for the last build's.
    assert "`${worldId}:${frame.file}`" in block


def test_a_frame_is_asked_for_afresh_when_its_file_is_rewritten():
    """Both frames keep the same filename across builds, so a cache-buster is
    the difference between a live preview and the previous world's picture."""
    source = _runner_source()
    assert "?frame=${Date.now()}" in source


def test_a_new_run_does_not_open_showing_the_last_world():
    source = _runner_source()
    start = source.index("hideLivePreview();")
    assert "generationModal?.classList?.remove('hidden')" in source[start:start + 200]


def test_the_frame_is_described_rather_than_left_as_a_bare_image():
    source = _runner_source()
    assert "image.alt = frame.label" in source
    assert "drawn while the world builds" in source

"""Frames of a world while it is still being built.

The point of these is not that the pictures are pretty. It is that they cost
almost nothing, that they cannot take a build down with them, and that the
build they come from is byte-for-byte the one that ran before they existed.
"""

from __future__ import annotations

import dataclasses
import os
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pytest

from generate import build_world
from world.config import CONFIG
from world.live_preview import (FIELD_FILES, FRAMES, PREVIEW_DIRNAME, SEA_RGB, WATER_RGB,
                                 _frame_scale, biome_frame, climate_frame, discard_pictures, emitter)
from world.sphere import Grid


def _cell(pixels, row, column):
    """The picture's colour at the centre of grid cell (row, column)."""
    scale = pixels.shape[1] // 8 if pixels.shape[1] % 8 == 0 else 1
    return pixels[row * scale + scale // 2, column * scale + scale // 2]


def _near(colour, want, tolerance=18):
    return all(abs(int(a) - int(b)) <= tolerance for a, b in zip(colour, want))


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

    # Every water cell away from the coast takes the same colour, whatever
    # the classifier said.
    scale = _frame_scale(8)
    open_sea = np.repeat(np.repeat(~land, scale, axis=0), scale, axis=1)
    far = np.repeat(np.repeat(np.pad(~land, 1, constant_values=True)[2:, 1:-1]
                              & np.pad(~land, 1, constant_values=True)[:-2, 1:-1]
                              & np.pad(~land, 1, constant_values=True)[1:-1, 2:]
                              & np.pad(~land, 1, constant_values=True)[1:-1, :-2]
                              & ~land, scale, axis=0), scale, axis=1)
    assert open_sea.shape == pixels.shape[:2]
    assert len({tuple(pixel) for pixel in pixels[far]}) == 1
    assert tuple(pixels[0, 0]) == (24, 44, 66)
    assert tuple(_cell(pixels, 2, 2)) != (24, 44, 66)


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


def test_a_build_reports_each_stage_in_order_and_finishes_either_way(tmp_path):
    frames = []
    build_world(_tiny_config(tmp_path), atlas_enabled=False,
                preview_callback=frames.append)

    assert [frame["stage"] for frame in frames] == ["relief", "climate", "biomes", "map"]
    for number, frame in enumerate(frames, 1):
        assert os.path.isfile(os.path.join(tmp_path, frame["file"]))
        # Every picture says it is provisional and how far the build has come.
        assert frame["provisional"] is True
        assert (frame["index"], frame["count"]) == (number, len(FRAMES))
    # The last is the world's own map, not a copy of it.
    assert frames[-1]["file"] == "20_landmarks_routes.png"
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
    assert "stagePicture(`/api/worlds/${id}/file/${frame.file}?frame=${Date.now()}`, picture.alt)" in source
    presentation = (Path(__file__).resolve().parents[1] / "web" / "job-presentation.js").read_text(
        encoding="utf-8")
    assert "drawn while the world builds" in presentation
    assert "Still taking shape" in presentation
    assert "Provisional picture" not in presentation


# --- the stages added for streaming --------------------------------------------

def test_the_climate_frame_whitens_frozen_ground_and_greens_wet_ground(tmp_path):
    from PIL import Image

    grid = Grid(8, 4, CONFIG.radius_km)
    elevation = np.full((4, 8), 200.0)
    land = np.ones((4, 8), dtype=bool)
    land[:, 6:] = False
    temperature = np.full((4, 8), 20.0)
    temperature[0, :] = -30.0
    rain = np.zeros((4, 8))
    rain[2, :] = 2500.0
    path = climate_frame(str(tmp_path), grid, elevation, land, temperature, rain)
    image = Image.open(tmp_path / path).convert("RGB")
    assert image.size == (8 * _frame_scale(8), 4 * _frame_scale(8))
    pixels = np.asarray(image).astype(int)

    frozen, wet, dry = _cell(pixels, 0, 2), _cell(pixels, 2, 2), _cell(pixels, 3, 2)
    assert frozen.min() > 200                      # ice reads white
    assert wet[1] > wet[0] and wet[1] > wet[2]     # rain reads green
    assert dry[0] > dry[2]                         # dry ground reads tan
    assert _near(_cell(pixels, 3, 7), SEA_RGB)     # a warm sea stays flat
    # A frozen sea is the same flat sea, not a grey fade toward ice.
    assert _near(_cell(pixels, 0, 7), SEA_RGB)


def test_a_sea_is_one_flat_colour_to_the_poles(tmp_path):
    from PIL import Image

    grid = Grid(8, 4, CONFIG.radius_km)
    land = np.zeros((4, 8), dtype=bool)
    temperature = np.array([[-20.0] * 8, [-5.0] * 8, [5.0] * 8, [25.0] * 8])
    path = climate_frame(str(tmp_path), grid, np.full((4, 8), -3000.0), land,
                         temperature, np.zeros((4, 8)))
    pixels = np.asarray(Image.open(tmp_path / path).convert("RGB")).astype(int)
    rows = [_cell(pixels, row, 3) for row in range(4)]
    assert all(tuple(row) == SEA_RGB for row in rows)


def test_the_biome_frame_draws_the_rivers_and_lakes_on_land_only(tmp_path):
    from PIL import Image

    land = np.zeros((6, 8), dtype=bool)
    land[1:5, 1:7] = True
    rivers = np.zeros((6, 8), dtype=bool)
    rivers[2, :] = True                            # runs out to sea both ways
    lakes = np.zeros((6, 8), dtype=bool)
    lakes[4, 3] = True
    path = biome_frame(str(tmp_path), np.full((6, 8), 3), land, rivers=rivers, lakes=lakes)
    pixels = np.asarray(Image.open(tmp_path / path).convert("RGB")).astype(int)

    assert _near(_cell(pixels, 2, 3), WATER_RGB) and _near(_cell(pixels, 4, 3), WATER_RGB)
    assert _near(_cell(pixels, 2, 0), SEA_RGB)     # a river cell at sea is sea


def test_a_small_grid_is_drawn_up_with_a_smooth_coast(tmp_path):
    """A Sketch grid shown full-screen read as a pixel mosaic: the frames
    are drawn up to FRAME_WIDTH, the coast between cells rather than on
    their edges."""
    from PIL import Image

    assert _frame_scale(360) == 4 and _frame_scale(1440) == 1 and _frame_scale(8) == 8
    land = np.zeros((6, 8), dtype=bool)
    land[1:5, 1:7] = True
    path = biome_frame(str(tmp_path), np.full((6, 8), 3), land)
    pixels = np.asarray(Image.open(tmp_path / path).convert("RGB")).astype(int)
    # Across the coast from land (column 1) to sea (column 0) the colour
    # passes through blends, not one hard step.
    row = pixels[3 * 8 + 4, 0:16]
    distinct = {tuple(pixel) for pixel in row}
    assert len(distinct) > 2


def test_the_map_frame_points_at_the_world_map_and_draws_nothing(tmp_path):
    seen = []
    emit = emitter(str(tmp_path), seen.append)
    emit("map", file="20_landmarks_routes.png")
    assert seen == []                              # not drawn yet: no frame
    (tmp_path / "20_landmarks_routes.png").write_bytes(b"png")
    emit("map", file="20_landmarks_routes.png")
    assert [frame["file"] for frame in seen] == ["20_landmarks_routes.png"]
    assert not (tmp_path / PREVIEW_DIRNAME).exists()


def test_a_rebuild_shows_its_own_pictures_and_leaves_none_behind(tmp_path):
    """No workbench fields, pictures under their own names so the world's
    creation pictures stay as they were, and every one removed at the end."""
    previews = tmp_path / PREVIEW_DIRNAME
    previews.mkdir()
    (previews / FRAMES["relief"]["file"]).write_bytes(b"made when the world was created")
    seen = []
    emit = emitter(str(tmp_path), seen.append, fields=False, prefix="rebuild")
    grid, elevation, land = _tiny_fields()
    emit("relief", grid=grid, elevation=elevation, land=land)
    assert seen and seen[0]["field"] is None and seen[0]["fields"] == {}
    assert seen[0]["file"] == f"{PREVIEW_DIRNAME}/rebuild-relief.png"
    assert sorted(os.listdir(previews)) == [FRAMES["relief"]["file"], "rebuild-relief.png"]

    discard_pictures(str(tmp_path))
    assert os.listdir(previews) == [FRAMES["relief"]["file"]]
    assert (previews / FRAMES["relief"]["file"]).read_bytes() == b"made when the world was created"


def test_a_rebuild_that_made_the_picture_folder_takes_it_away_again(tmp_path):
    emit = emitter(str(tmp_path), lambda _frame: None, fields=False, prefix="rebuild")
    grid, elevation, land = _tiny_fields()
    emit("relief", grid=grid, elevation=elevation, land=land)
    discard_pictures(str(tmp_path))
    assert not (tmp_path / PREVIEW_DIRNAME).exists()


def test_every_whole_rebuild_runner_hands_its_pictures_to_the_job():
    source = (Path(__file__).resolve().parents[1] / "world" / "world_update_job_runners.py").read_text(
        encoding="utf-8")
    assert source.count("preview_callback=_show_preview(handle)") == 2
    override = (Path(__file__).resolve().parents[1] / "world" / "override.py").read_text(
        encoding="utf-8")
    assert 'fields=False,\n                                      prefix="rebuild")' in override
    assert "discard_pictures(world_dir)" in override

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
from world.live_preview import (FIELD_FILES, FRAMES, MIN_FRAME_WIDTH, PREVIEW_DIRNAME,
                                 _rain_tint, _style_colour, biome_frame, climate_frame,
                                 discard_pictures, emitter, frame_width)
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
    emit.flush()
    assert not os.path.isdir(os.path.join(tmp_path, PREVIEW_DIRNAME))


def test_an_unknown_stage_is_ignored_rather_than_guessed(tmp_path):
    seen = []
    emit = emitter(str(tmp_path), seen.append)
    emit("hydrology", grid=None, elevation=None, land=None)
    emit.flush()
    assert seen == []


# --- the frames themselves --------------------------------------------------

def test_the_relief_frame_lands_where_the_browser_can_ask_for_it(tmp_path):
    seen = []
    emit = emitter(str(tmp_path), seen.append)
    grid, elevation, land = _tiny_fields()
    emit("relief", grid=grid, elevation=elevation, land=land)
    emit.flush()

    assert len(seen) == 1
    frame = seen[0]
    assert frame["stage"] == "relief"
    # A world-relative path, because that is what the file route takes.
    assert frame["file"] == f"{PREVIEW_DIRNAME}/{FRAMES['relief']['file']}"
    assert frame["label"] and frame["note"]
    assert os.path.isfile(os.path.join(tmp_path, frame["file"]))


def _flat_world(tmp_path):
    """A world that opens on the plain grid (presentation.json), so a cell's
    pixels are where the cell is."""
    (tmp_path / "presentation.json").write_text('{"projection": "equirectangular"}')


def test_a_frame_is_drawn_in_the_projection_the_world_map_opens_with(tmp_path):
    """A new world opens on Equal Earth: the frame is that sheet, clear
    off its outline, as wide as the World map draws the whole world."""
    from PIL import Image
    from world.presentation import sheet_aspect

    grid, elevation, land = _tiny_fields()
    emit = emitter(str(tmp_path), lambda _frame: None)
    emit("relief", grid=grid, elevation=elevation, land=land)
    emit.flush()
    image = Image.open(tmp_path / PREVIEW_DIRNAME / FRAMES["relief"]["file"])
    width = frame_width(grid.w)
    assert width == MIN_FRAME_WIDTH
    assert image.mode == "RGBA"
    assert image.size == (width, round(width / sheet_aspect("equal-earth")))
    assert image.getpixel((0, 0))[3] == 0                        # off the sheet
    assert image.getpixel((width // 2, image.height // 2))[3] == 255


def test_a_rebuilt_world_is_framed_in_its_own_projection(tmp_path):
    from PIL import Image

    _flat_world(tmp_path)
    grid, elevation, land = _tiny_fields()
    emit = emitter(str(tmp_path), lambda _frame: None, fields=False, prefix="rebuild")
    emit("relief", grid=grid, elevation=elevation, land=land)
    emit.flush()
    image = Image.open(tmp_path / PREVIEW_DIRNAME / "rebuild-relief.png")
    assert image.size == (MIN_FRAME_WIDTH, MIN_FRAME_WIDTH // 2)
    assert image.getpixel((0, 0))[3] == 255


def test_a_frame_is_never_readable_half_drawn(tmp_path):
    """A poller arrives whenever it likes; it must not catch a partial PNG."""
    written = []

    class _Recorder:
        def save(self, path, **_kwargs):
            written.append(path)
            open(path, "wb").close()

    with patch("world.live_preview.map_look", return_value=_Recorder()):
        emit = emitter(str(tmp_path), lambda _frame: None)
        grid, elevation, land = _tiny_fields()
        emit("relief", grid=grid, elevation=elevation, land=land)
        emit.flush()

    assert written and os.path.basename(written[0]).startswith(".tmp-")
    assert os.path.isfile(
        os.path.join(tmp_path, PREVIEW_DIRNAME, FRAMES["relief"]["file"]))


# --- it can never take a build down ----------------------------------------

@pytest.mark.parametrize("failure", [RuntimeError("no"), MemoryError()])
def test_a_frame_that_cannot_be_drawn_is_skipped_in_silence(tmp_path, failure):
    seen = []
    with patch("world.live_preview.map_look", side_effect=failure):
        emit = emitter(str(tmp_path), seen.append)
        grid, elevation, land = _tiny_fields()
        emit("relief", grid=grid, elevation=elevation, land=land)
        emit.flush()
    assert seen == []


def test_a_callback_that_throws_does_not_reach_the_pipeline(tmp_path):
    def angry(_frame):
        raise RuntimeError("the browser went away")

    emit = emitter(str(tmp_path), angry)
    grid, elevation, land = _tiny_fields()
    emit("relief", grid=grid, elevation=elevation, land=land)
    emit.flush()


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
    # Towns, roads and names keep the biomes picture up under their own
    # caption: the map the world opens on is the reveal's to draw.
    assert frames[-1]["file"] == frames[-2]["file"]
    assert frames[-1]["label"] != frames[-2]["label"]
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
    assert "if (!samePicture) stagePicture(" in block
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

def test_the_rain_is_laid_in_the_styles_own_land_colours():
    """Wet ground takes the style's lowland colour, dry ground its
    sandstone and frozen ground its snow: the climate frame stays in the
    World map's palette rather than a chart's greens and whites."""
    temperature = np.array([[20.0, 20.0, -30.0]])
    rain = np.array([[2500.0, 80.0, 600.0]])
    colour, weight = _rain_tint("natural", temperature, rain)
    wet, dry, snow = (_style_colour("natural", metres) for metres in (0.0, 900.0, 5200.0))
    assert np.allclose(colour[0, 0], wet, atol=1) and np.allclose(colour[0, 1], dry, atol=1)
    assert np.allclose(colour[0, 2], snow, atol=1)
    assert (weight > 0).all() and (weight <= 0.56).all()


def test_the_climate_frame_tints_the_land_and_leaves_the_sea(tmp_path):
    from PIL import Image

    _flat_world(tmp_path)
    grid, elevation, land = _tiny_fields()
    plain = np.asarray(Image.open(tmp_path / climate_frame(
        str(tmp_path), grid, elevation, land, np.full(land.shape, 20.0),
        np.full(land.shape, 600.0), name="plain.png")).convert("RGB")).astype(int)
    frozen = np.asarray(Image.open(tmp_path / climate_frame(
        str(tmp_path), grid, elevation, land, np.full(land.shape, -30.0),
        np.full(land.shape, 600.0), name="frozen.png")).convert("RGB")).astype(int)
    scale = MIN_FRAME_WIDTH // grid.w
    on_land = np.repeat(np.repeat(land, scale, 0), scale, 1)
    on_sea = np.repeat(np.repeat(~land & (elevation < -500), scale, 0), scale, 1)
    assert frozen[on_land].mean() > plain[on_land].mean() + 10   # snow is paler
    assert np.abs(frozen[on_sea] - plain[on_sea]).max() == 0      # the sea is the sea


def test_the_biome_frame_draws_the_rivers_in(tmp_path):
    from PIL import Image

    _flat_world(tmp_path)
    grid = Grid(48, 24, CONFIG.radius_km)
    land = np.zeros((24, 48), dtype=bool)
    land[6:18, 8:40] = True
    elevation = np.where(land, 400.0, -3000.0)
    rivers = np.zeros_like(land)
    # A river running east, downhill, to the sea.
    rivers[12, 10:40] = True
    elevation[12, 10:40] = np.linspace(900.0, 20.0, 30)
    ids = np.full(land.shape, 3)
    dry = np.asarray(Image.open(tmp_path / biome_frame(
        str(tmp_path), grid, elevation, ids, land, name="dry.png")).convert("RGB")).astype(int)
    wet = np.asarray(Image.open(tmp_path / biome_frame(
        str(tmp_path), grid, elevation, ids, land, rivers=rivers, name="wet.png")).convert("RGB")).astype(int)
    scale = MIN_FRAME_WIDTH // 48
    changed = np.abs(wet - dry).sum(axis=-1) > 30
    river_row = slice(12 * scale, 13 * scale)
    assert changed[river_row, 15 * scale:35 * scale].any(axis=0).mean() > 0.8
    assert not changed[:5 * scale].any()                          # far off it, nothing


def test_a_small_grid_is_drawn_up_with_a_smooth_coast(tmp_path):
    """A Sketch grid shown full-screen read as a pixel mosaic: the coast
    is drawn between cells, as the World map draws it."""
    from PIL import Image

    _flat_world(tmp_path)
    grid = Grid(8, 4, CONFIG.radius_km)
    land = np.zeros((4, 8), dtype=bool)
    land[1:3, 2:6] = True
    path = biome_frame(str(tmp_path), grid, np.where(land, 300.0, -2000.0), np.full((4, 8), 3), land)
    pixels = np.asarray(Image.open(tmp_path / path).convert("RGB")).astype(int)
    scale = MIN_FRAME_WIDTH // 8
    # Down the land's west side the coast wanders and rounds its corners,
    # where a staircase would hold one column on every row.
    sea = pixels[2 * scale, scale // 2]
    shore = [int(np.argmax(np.abs(pixels[y, :4 * scale] - sea).sum(axis=-1) > 40))
             for y in range(int(1.1 * scale), int(2.9 * scale), max(1, scale // 10))]
    assert len(set(shore)) > 4
    # Anti-aliased: colours between the sea's and the land's on the line.
    across = pixels[2 * scale, int(1.5 * scale):int(2.5 * scale)]
    assert len({tuple(pixel) for pixel in across}) > 2


def test_the_map_stage_keeps_the_last_picture_and_draws_nothing(tmp_path):
    seen = []
    emit = emitter(str(tmp_path), seen.append)
    emit("map", file="20_landmarks_routes.png")
    emit.flush()
    assert seen == []                              # no picture yet: no frame
    grid, elevation, land = _tiny_fields()
    emit("relief", grid=grid, elevation=elevation, land=land)
    emit.flush()
    emit("map", file="20_landmarks_routes.png")
    emit.flush()
    assert [frame["stage"] for frame in seen] == ["relief", "map"]
    assert seen[1]["file"] == seen[0]["file"]
    assert sorted(os.listdir(tmp_path / PREVIEW_DIRNAME)) == sorted(
        [FRAMES["relief"]["file"], FIELD_FILES["relief"]])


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
    emit.flush()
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
    emit.flush()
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


# --- drawn beside the build ---------------------------------------------------

def test_the_build_does_not_wait_for_a_picture(tmp_path):
    """``emit`` hands its stage over and returns; the picture is drawn on
    the pictures' own thread and reported once it is on disk."""
    import threading
    from world import live_preview

    gate = threading.Event()
    real = live_preview.map_look

    def slow(*args, **kwargs):
        gate.wait(10)
        return real(*args, **kwargs)

    seen = []
    with patch("world.live_preview.map_look", side_effect=slow):
        emit = emitter(str(tmp_path), seen.append)
        grid, elevation, land = _tiny_fields()
        emit("relief", grid=grid, elevation=elevation, land=land)
        assert seen == []                          # returned before drawing
        gate.set()
        emit.flush()
    assert [frame["stage"] for frame in seen] == ["relief"]
    live_preview.settle(str(tmp_path))


def test_pictures_drawn_beside_the_build_are_the_ones_drawn_in_place(tmp_path):
    """The same copies, the same drawing: byte for byte, even when the build
    changes its arrays straight after handing them over."""
    import threading
    from world import live_preview

    grid, elevation, land = _tiny_fields()
    rivers = land & (np.arange(land.shape[1])[None, :] % 5 == 0)
    stages = (
        ("relief", dict(grid=grid, elevation=elevation, land=land)),
        ("climate", dict(grid=grid, elevation=elevation, land=land,
                         temperature=np.full(land.shape, 4.0), precipitation=np.full(land.shape, 900.0))),
        ("biomes", dict(grid=grid, elevation=elevation, land=land, biome_id=np.full(land.shape, 3),
                        temperature=np.full(land.shape, 4.0), precipitation=np.full(land.shape, 900.0),
                        rivers=rivers, lakes=None)),
    )
    in_place = tmp_path / "in_place"
    beside = tmp_path / "beside"
    quiet = emitter(str(in_place), lambda _frame: None, background=False)
    for stage, values in stages:
        quiet(stage, **{name: (value.copy() if isinstance(value, np.ndarray) else value)
                        for name, value in values.items()})

    gate = threading.Event()
    real = live_preview.map_look

    def held(*args, **kwargs):
        gate.wait(10)
        return real(*args, **kwargs)

    with patch("world.live_preview.map_look", side_effect=held):
        emit = emitter(str(beside), lambda _frame: None)
        for stage, values in stages:
            mine = {name: (value.copy() if isinstance(value, np.ndarray) else value)
                    for name, value in values.items()}
            emit(stage, **mine)
            # The build goes on with its own arrays before the picture is drawn.
            for value in mine.values():
                if isinstance(value, np.ndarray) and value.dtype != bool:
                    value += 1000
        gate.set()
        live_preview.settle(str(beside))
    names = sorted(os.listdir(in_place / PREVIEW_DIRNAME))
    assert names == sorted(os.listdir(beside / PREVIEW_DIRNAME))
    for name in names:
        assert (in_place / PREVIEW_DIRNAME / name).read_bytes() == \
            (beside / PREVIEW_DIRNAME / name).read_bytes(), name


def test_a_stopped_build_draws_nothing_more(tmp_path):
    """Settled with ``cancel``, the stages not yet begun are dropped, the one
    being drawn is waited for, and nothing is written after: a rebuild then
    clears its pictures, a cancelled world goes to the trash."""
    import threading
    from world import live_preview

    gate = threading.Event()
    started = threading.Event()
    real = live_preview.map_look

    def held(*args, **kwargs):
        started.set()
        gate.wait(10)
        return real(*args, **kwargs)

    seen = []
    grid, elevation, land = _tiny_fields()
    with patch("world.live_preview.map_look", side_effect=held):
        emit = emitter(str(tmp_path), seen.append, fields=False, prefix="rebuild")
        emit("relief", grid=grid, elevation=elevation, land=land)
        emit("climate", grid=grid, elevation=elevation, land=land,
             temperature=np.full(land.shape, 4.0), precipitation=np.full(land.shape, 900.0))
        assert started.wait(10)
        threading.Timer(0.2, gate.set).start()
        live_preview.settle(str(tmp_path), cancel=True)
        emit("biomes", grid=grid, elevation=elevation, land=land, biome_id=np.full(land.shape, 3))
    assert [frame["stage"] for frame in seen] == ["relief"]
    assert os.listdir(tmp_path / PREVIEW_DIRNAME) == ["rebuild-relief.png"]


def test_publication_and_every_end_of_a_build_settle_its_pictures():
    override = (Path(__file__).resolve().parents[1] / "world" / "override.py").read_text(
        encoding="utf-8")
    publish = override[override.index("def _publish_world("):]
    publish = publish[:publish.index("ctx.drawn_beside = []")]
    assert "_flush_pictures(ctx.out_dir)" in publish
    generate = override[override.index("def generate_world("):override.index("def _source_kind(")]
    assert "_settle_pictures(out_dir, cancel=True)" in generate
    assert "_settle_pictures(out_dir)\n    return stats" in generate
    rebuild = override[override.index("hold.close()\n        # Its stage pictures"):]
    assert rebuild.index("_settle_pictures(world_dir, cancel=True)") < rebuild.index(
        "discard_pictures(world_dir)")


def test_numbered_pictures_keep_the_two_before_the_newest(tmp_path):
    """The build window lays the frame it shows under the next one, which
    asks for it again (web/generation-runner.js): the one before the newest
    must outlast the next frame landing, and every older one goes."""
    from PIL import Image
    from world.live_preview import discard_numbered, numbered_picture
    picture = Image.new("RGB", (4, 4))
    written = [numbered_picture(str(tmp_path), "region", picture) for _ in range(5)]
    assert written[-1] == f"{PREVIEW_DIRNAME}/region-5.png"
    previews = tmp_path / PREVIEW_DIRNAME
    assert sorted(path.name for path in previews.iterdir()) == [
        "region-3.png", "region-4.png", "region-5.png"]
    discard_numbered(str(tmp_path), "region")
    assert not list(previews.iterdir())

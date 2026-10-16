"""Plates and city plans are kept as lossless WebP and handed out as PNG."""

from __future__ import annotations

import io
import json
from pathlib import Path

import numpy as np
from PIL import Image

from studio_routes.parsers import BinaryResponse, FileResponse
from studio_routes.world_read import dispatch_world_read_route
from world import sheet_files
from world.map_catalog import build_map_catalog
from world.sheet_files import (drop_png_twin, find_sheet, png_bytes, save_sheet,
                               sheet_name)

WORLD_ID = "world_sheets"


def _picture(seed=3, size=(96, 48)):
    rng = np.random.default_rng(seed)
    return Image.fromarray(rng.integers(0, 256, (size[1], size[0], 3), dtype=np.uint8), "RGB")


def _pixels(data_or_path):
    source = io.BytesIO(data_or_path) if isinstance(data_or_path, bytes) else data_or_path
    with Image.open(source) as image:
        return image.mode, np.asarray(image).copy()


def test_a_webp_sheet_holds_exactly_the_pixels_it_was_given(tmp_path):
    picture = _picture()
    path = tmp_path / sheet_name("00-world")
    save_sheet(picture, str(path))
    assert path.suffix == ".webp" and path.read_bytes()[8:12] == b"WEBP"
    mode, pixels = _pixels(path)
    assert mode == "RGB" and np.array_equal(pixels, np.asarray(picture))


def test_png_bytes_hand_out_the_same_pixels_as_png(tmp_path):
    picture = _picture(5)
    webp = tmp_path / "a.webp"
    save_sheet(picture, str(webp))
    data = png_bytes(str(webp))
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    assert np.array_equal(_pixels(data)[1], np.asarray(picture))
    # A PNG is handed out as stored.
    png = tmp_path / "b.png"
    save_sheet(picture, str(png))
    assert png_bytes(str(png)) == png.read_bytes()


def test_either_suffix_finds_the_sheet_and_webp_wins(tmp_path):
    stem = tmp_path / "01-north"
    assert find_sheet(str(stem)) is None
    _picture().save(str(stem) + ".png")
    assert find_sheet(str(stem) + ".webp") == str(stem) + ".png"
    save_sheet(_picture(), str(stem) + ".webp")
    assert find_sheet(str(stem) + ".png") == str(stem) + ".webp"
    drop_png_twin(str(stem) + ".webp")
    assert not Path(str(stem) + ".png").exists()


def _world(root: Path) -> Path:
    world = root / WORLD_ID
    (world / "plates").mkdir(parents=True)
    (world / "city_plans").mkdir()
    save_sheet(_picture(1), str(world / "plates" / "00-world.webp"))
    save_sheet(_picture(2), str(world / "plates" / "00-world-unlabelled.webp"))
    save_sheet(_picture(3), str(world / "plates" / "11-north-reach.webp"))
    save_sheet(_picture(4), str(world / "city_plans" / "C1-port.webp"))
    (world / "world_summary.json").write_text(json.dumps({}), encoding="utf-8")
    return world


def _dispatch(root: Path, suffix: str, query=None):
    return dispatch_world_read_route(
        f"/api/worlds/{WORLD_ID}/{suffix}", query=query or {}, worlds_root=str(root))


def test_the_png_address_of_a_webp_plate_serves_png(tmp_path):
    world = _world(tmp_path)
    stored = _dispatch(tmp_path, "file/plates/11-north-reach.webp")
    assert isinstance(stored, FileResponse)
    from studio import static_content_type
    assert static_content_type(stored.path) == "image/webp"

    for relative in ("plates/11-north-reach", "city_plans/C1-port"):
        handed = _dispatch(tmp_path, f"file/{relative}.png")
        assert isinstance(handed, BinaryResponse) and handed.content_type == "image/png"
        assert np.array_equal(_pixels(handed.body)[1],
                              _pixels(world / f"{relative}.webp")[1])
    # Only sheets are converted; any other missing PNG is still missing.
    assert not isinstance(_dispatch(tmp_path, "file/01_relief.png"), BinaryResponse)


def test_atlas_lists_and_previews_webp_sheets(tmp_path):
    _world(tmp_path)
    catalog = _dispatch(tmp_path, "plates").body
    files = {row["file"]: row for row in catalog["plates"]}
    assert set(files) == {"00-world.webp", "00-world-unlabelled.webp",
                          "11-north-reach.webp", "C1-port.webp"}
    assert files["00-world-unlabelled.webp"]["variant"] == "unlabelled"
    assert files["11-north-reach.webp"]["source_file"] == "11-north-reach"
    preview = _dispatch(tmp_path, "plate-preview/plates/11-north-reach.webp")
    assert isinstance(preview, FileResponse) and preview.path.endswith("11-north-reach.jpg")


def test_the_map_viewer_shows_the_webp_and_downloads_a_png_name(tmp_path):
    world = _world(tmp_path)
    views = {view["id"]: view for view in build_map_catalog(WORLD_ID, str(world))["views"]}
    for view_id, stem in (("atlas_world_named", "00-world"),
                          ("atlas_world_unlabelled", "00-world-unlabelled"),
                          ("atlas_11_north_reach", "11-north-reach")):
        view = views[view_id]
        assert view["available"] and view["url"].split("?")[0].endswith(f"/plates/{stem}.webp")
        assert view["download_name"] == f"{stem}.png"


def test_a_redrawn_plate_retires_the_png_beside_it(tmp_path):
    """The deferred path draws to a temporary folder and moves the sheet in."""
    from world import deferred_atlas
    world = tmp_path / "w"
    (world / "plates").mkdir(parents=True)
    old = world / "plates" / "00-world.png"
    _picture().save(old)
    target = world / "plates" / sheet_name("00-world")

    def draw(*args, **_kwargs):
        save_sheet(_picture(9), args[7])

    from unittest.mock import patch
    with patch.object(deferred_atlas.atlas, "render_atlas", side_effect=draw), \
            patch("world.atlas_freshness.sources", return_value="same"):
        deferred_atlas._render_published(*([None] * 7), str(target),
                                         expected="same", world_dir=str(world))
    assert target.is_file() and not old.exists()
    assert sheet_files.find_sheet(str(old)) == str(target)

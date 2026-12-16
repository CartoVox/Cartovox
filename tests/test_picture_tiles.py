"""IM-1 part B: the tracing view's working image and tile pyramid
(world/picture_tiles.py, studio_routes/import_pictures.py)."""

from __future__ import annotations

import hashlib
import io
import json
import sys
import types

import numpy as np
import pytest
from PIL import Image

from world import import_picture as ip
from world import picture_tiles as pt

KEY = "ab" * 32


@pytest.fixture(autouse=True)
def small_pyramid(monkeypatch):
    monkeypatch.setattr(pt, "TILE", 128)
    monkeypatch.setattr(pt, "WORKING_EDGE", 400)
    monkeypatch.setattr(pt, "TILED_ABOVE_PIXELS", 100_000)
    monkeypatch.setattr(ip, "BAND_BYTES", 50_000)


def _picture(tmp_path, width=1100, height=700, mode="RGBA", **options):
    rng = np.random.default_rng(3)
    pixels = (rng.random((height, width, 4)) * 255).astype(np.uint8)
    pixels[..., 3] = np.where(rng.random((height, width)) < 0.1, 0, 255)
    image = Image.fromarray(pixels)
    if mode != "RGBA":
        image = image.convert(mode)
    path = tmp_path / "map.png"
    image.save(path, **options)
    return path, image


def _assemble(folder, entry, suffix):
    out = Image.new("RGBA", (entry["width"], entry["height"]))
    for row in range(entry["rows"]):
        for column in range(entry["columns"]):
            with Image.open(folder / str(entry["level"]) / f"{column}_{row}.{suffix}") as tile:
                out.paste(tile.convert("RGBA"), (column * pt.TILE, row * pt.TILE))
    return out


def test_the_pyramid_is_the_picture_and_its_halvings(tmp_path):
    path, image = _picture(tmp_path)
    record = pt.describe(path, KEY, root=tmp_path / "cache")
    folder = tmp_path / "cache" / KEY
    assert record["tiled"] and record["format"] == "png"
    assert (record["width"], record["height"]) == image.size
    expected = image
    for entry in record["levels"]:
        assert (entry["width"], entry["height"]) == expected.size
        assert _assemble(folder, entry, "png").tobytes() == expected.tobytes()
        expected = expected.reduce(2)
    top = record["levels"][-1]
    assert max(top["width"], top["height"]) <= pt.TILE
    working = Image.open(folder / record["working"]["file"])
    assert max(working.size) <= pt.WORKING_EDGE
    level = next(e for e in record["levels"] if e["level"] == record["working"]["level"])
    assert working.size == (level["width"], level["height"])
    assert _assemble(folder, level, "png").tobytes() == working.convert("RGBA").tobytes()


def test_an_opaque_picture_is_tiled_as_jpeg(tmp_path):
    y, x = np.mgrid[0:700, 0:1100]
    land = np.sin(x / 60.0) + np.cos(y / 45.0) > 0.3
    pixels = np.where(land[..., None], (96, 150, 72), (28, 84, 168)).astype(np.uint8)
    image = Image.fromarray(pixels)
    path = tmp_path / "map.png"
    image.save(path)
    record = pt.describe(path, KEY, root=tmp_path / "cache")
    assert record["format"] == "jpg" and record["working"]["file"] == "working.jpg"
    level0 = _assemble(tmp_path / "cache" / KEY, record["levels"][0], "jpg").convert("RGB")
    error = np.abs(np.asarray(level0, np.int16) - np.asarray(image, np.int16))
    assert error.mean() < 2 and np.percentile(error, 99) < 24


def test_small_and_turned_pictures_load_whole_as_before(tmp_path):
    path, _ = _picture(tmp_path, width=200, height=150)
    assert pt.describe(path, KEY, root=tmp_path / "cache") == {"tiled": False, "width": 200, "height": 150}
    exif = Image.Exif()
    exif[274] = 6
    turned, _ = _picture(tmp_path, exif=exif.tobytes())
    assert pt.describe(turned, KEY, root=tmp_path / "cache")["tiled"] is False
    assert not (tmp_path / "cache").exists()


def test_a_built_pyramid_is_reused_and_tiles_are_bounded(tmp_path, monkeypatch):
    path, _ = _picture(tmp_path)
    root = tmp_path / "cache"
    record = pt.describe(path, KEY, root=root)
    monkeypatch.setattr(pt, "build", lambda *a, **k: pytest.fail("rebuilt"))
    assert pt.describe(path, KEY, root=root) == record
    entry = record["levels"][0]
    assert pt.tile_file(KEY, 0, entry["columns"] - 1, entry["rows"] - 1, root=root).is_file()
    assert pt.tile_file(KEY, 0, entry["columns"], 0, root=root) is None
    assert pt.tile_file(KEY, 99, 0, 0, root=root) is None
    assert pt.tile_file("../" + KEY, 0, 0, 0, root=root) is None
    assert pt.working_file(KEY, root=root).is_file()
    with pytest.raises(ValueError):
        pt.describe(path, "not-a-key", root=root)


def test_the_cache_drops_the_least_recently_used_pyramid(tmp_path, monkeypatch):
    path, _ = _picture(tmp_path)
    root = tmp_path / "cache"
    pt.describe(path, "11" * 32, root=root)
    pt.describe(path, "22" * 32, root=root)
    monkeypatch.setattr(pt, "CACHE_LIMIT_BYTES", 1)
    pt.describe(path, "33" * 32, root=root)
    assert sorted(p.name for p in root.iterdir() if not p.name.startswith(".")) == ["33" * 32]


def test_a_big_picture_is_tiled_without_a_whole_sized_allocation(tmp_path, monkeypatch):
    from tests.test_import_picture import _NoWholeAllocation, _write_big_png
    monkeypatch.setattr(pt, "TILE", 256)
    monkeypatch.setattr(pt, "WORKING_EDGE", 1024)
    path = tmp_path / "big.png"
    _write_big_png(path, 4000, 3000, colour=6)
    _NoWholeAllocation(monkeypatch, 4000 * 3000)
    record = pt.describe(path, KEY, root=tmp_path / "cache")
    assert record["levels"][0]["columns"] == 16 and record["working"]["level"] == 2


# --- routes -------------------------------------------------------------------


@pytest.fixture
def uploads(tmp_path, monkeypatch):
    """Part A's upload store (world/upload_stream.py), stood in for."""
    store = {}
    module = types.ModuleType("world.upload_stream")

    class UploadError(ValueError):
        pass

    def resolve_upload(upload_id, world_id=None):
        if upload_id not in store:
            raise UploadError("missing")
        return store[upload_id]

    module.UploadError = UploadError
    module.resolve_upload = resolve_upload
    module.uploads_root = lambda create=True: tmp_path / "uploads"
    monkeypatch.setitem(sys.modules, "world.upload_stream", module)
    return store


def test_the_routes_describe_and_serve_an_upload(tmp_path, uploads):
    from studio_routes import import_pictures as routes
    from studio_routes.parsers import FileResponse
    path, _ = _picture(tmp_path)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    upload_id = "c" * 32
    uploads[upload_id] = types.SimpleNamespace(path=path, sha256=digest)
    answer = routes.get_import_picture({"upload": [upload_id]})
    assert answer.status == 200 and answer.body["tiled"] and answer.body["key"] == digest
    assert (tmp_path / "picture-tiles" / digest / "pyramid.json").is_file()
    working = routes.get_import_picture_working({"key": [digest]})
    assert isinstance(working, FileResponse) and working.content_type == "image/png"
    tile = routes.get_import_picture_tile({"key": [digest], "level": ["0"], "column": ["1"], "row": ["0"]})
    assert isinstance(tile, FileResponse) and tile.path.endswith("0/1_0.png")
    assert "immutable" in tile.cache_control
    for query in ({"key": [digest], "level": ["0"], "column": ["-1"], "row": ["0"]},
                  {"key": [digest], "level": ["0"], "column": ["999"], "row": ["0"]},
                  {"key": ["../x"], "level": ["0"], "column": ["0"], "row": ["0"]}):
        assert routes.get_import_picture_tile(query).status == 404
    assert routes.get_import_picture({"upload": ["d" * 32]}).status == 404
    assert routes.get_import_picture({"upload": ["../etc"]}).status == 404


def test_the_routes_are_registered():
    from studio_routes.registry import EXACT_ROUTES
    paths = {(route.method, route.path): route.target for route in EXACT_ROUTES}
    assert paths[("GET", "/api/import-workshop/picture")] == "import_pictures:get_import_picture"
    assert ("GET", "/api/import-workshop/picture/tile") in paths
    assert ("GET", "/api/import-workshop/picture/working") in paths

"""Interactive fields share the picture tile cache, revision and river ink."""
import json
from pathlib import Path
import zlib

import numpy as np
import pytest

from studio_routes.world_map_reads import get_map_tile
from tests.test_map_tiles import world  # noqa: F401
from world import map_fields, map_tiles


def decode(body):
    end = 4 + int.from_bytes(body[:4], "big")
    meta = json.loads(body[4:end])
    return meta, np.frombuffer(zlib.decompress(body[end:]), dtype=np.uint8).reshape(10, meta["h"], meta["w"])


def test_native_blocks_meet_exactly_and_carry_both_coast_heights(world, monkeypatch):
    monkeypatch.setattr(map_fields, "BLOCK", 35)
    source = map_tiles._source(str(world), map_tiles.revision(str(world)))
    rows = []
    for y in range(2):
        blocks = []
        for x in range(3):
            meta, block = decode(map_fields.encode(source, x, y))
            assert (meta["x"], meta["y"], meta["version"]) == (x, y, map_fields.VERSION)
            blocks.append(block)
        rows.append(np.concatenate(blocks, axis=2))
    fields = np.concatenate(rows, axis=1).astype(int)
    for index, height in [(0, source.land_side), (2, source.sea_side)]:
        np.testing.assert_allclose(fields[index] * 256 + fields[index+1] - 32768, height, atol=.501)
    assert np.array_equal(fields[8], source.biome_id)
    assert np.array_equal(fields[4] > 128, source.coast_sign > 0)
    assert np.array_equal(fields[5] > 128, source.lake_sign > 0)


def test_field_route_is_warm_and_revision_safe(world, monkeypatch):
    query = {"kind": ["fields"], "rev": [map_tiles.revision(str(world))]}
    response = get_map_tile("test", str(world), query, {})
    assert response.status == 200 and "immutable" in response.cache_control
    meta, _ = decode(Path(response.path).read_bytes())
    assert meta["width"] == 96 and len(meta["suns"]) == 16
    monkeypatch.setattr(map_tiles, "_source", lambda *_: pytest.fail("cache hit reloaded fields"))
    assert get_map_tile("test", str(world), query, {}) == response
    stale = get_map_tile("test", str(world), dict(query, rev=["old"]), {})
    assert stale.status == 307 and "kind=fields" in stale.headers["Location"]


def test_invalid_blocks_and_unported_looks(world):
    for key, value in (("x", "1"), ("y", "-1"), ("level", "2")):
        assert get_map_tile("test", str(world), {"kind": ["fields"], key: [value]}, {}).status == 400
    for key, value in (("view", "biomes"), ("projection", "mercator")):
        assert get_map_tile("test", str(world), {"kind": ["fields"], key: [value]}, {}).status == 204


@pytest.mark.parametrize("projection", ["equirectangular", "equal-earth"])
def test_gpu_and_picture_rivers_are_identical(world, projection):
    def paths(kind):
        query = {"kind": [kind], "projection": [projection], "x": ["0"]}
        response = get_map_tile("test", str(world), query, {})
        assert response.status == 200
        return json.loads(Path(response.path).read_bytes())["paths"]
    ink = paths("ink")
    assert not list((world / ".map-tiles").glob("*.webp"))
    assert ink == [path for path in paths("geography") if path["kind"] == "rivers"]


def test_changed_world_cannot_publish_a_block(world, monkeypatch):
    original = map_fields.encode

    def change_during_upload(*args):
        result = original(*args)
        monkeypatch.setattr(map_tiles, "revision", lambda *_: "newer")
        return result

    monkeypatch.setattr(map_fields, "encode", change_during_upload)
    with pytest.raises(map_tiles.TileChangedWhileDrawing):
        map_fields.render(str(world), "fields", "relief", 0, 0, 0)
    assert not list((world / ".map-tiles").glob("*.bin"))

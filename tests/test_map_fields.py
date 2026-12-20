"""Interactive fields share the picture tile cache, revision and river ink."""
import json
from pathlib import Path
import zlib

import numpy as np
import pytest

from studio_routes.world_map_reads import get_map_tile
from tests.test_map_tiles import world  # noqa: F401
from tests.test_region_maps import small_levels  # noqa: F401
from world import map_fields, map_tiles


def decode(body):
    end = 4 + int.from_bytes(body[:4], "big")
    meta = json.loads(body[4:end])
    return meta, np.frombuffer(zlib.decompress(body[end:]), dtype=np.uint8).reshape(meta["planes"], meta["h"], meta["w"])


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
    for key, value in (("view", "realms"), ("projection", "mercator")):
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

    def change_during_upload(*args, **kwargs):
        result = original(*args, **kwargs)
        monkeypatch.setattr(map_tiles, "revision", lambda *_: "newer")
        return result

    monkeypatch.setattr(map_fields, "encode", change_during_upload)
    with pytest.raises(map_tiles.TileChangedWhileDrawing):
        map_fields.render(str(world), "fields", "relief", 0, 0, 0)
    assert not list((world / ".map-tiles").glob("*.bin"))


def test_all_world_looks_supply_the_shader_with_their_own_ramps(world):
    from world.map_appearance import MAP_STYLES, ramp_stops, tint_steps
    source = map_tiles._source(str(world), map_tiles.revision(str(world)))
    for style in MAP_STYLES:
        meta, block = decode(map_fields.encode(source, 0, 0, style=style))
        assert meta["style"] == style
        assert meta["bands"] == tint_steps(style)
        assert meta["land"] == [[*rgb, z] for z, rgb in ramp_stops(style)[0]]
        assert len(meta["land"]) == 10 and len(meta["sea"]) == 8
        assert len(block) == (14 if style in {"graphical", "satellite", "shaded_atlas"} else 10)
    path = map_fields.render(str(world), "fields", "biomes", 0, 0, 0)
    meta, fields = decode(path.read_bytes())
    assert meta["style"] == "biomes"
    assert np.array_equal(fields[8], source.biome_id)
    assert np.array_equal(fields[5] > 128, source.saved_lake_sign > 0)


def test_projected_samples_keep_below_datum_land_and_transparent_edges():
    land = np.array([[True, False], [True, False]])
    outside = np.array([[False, False], [False, True]])
    values = {"elevation": np.array([[-300., -30.], [500., 0.]]),
              "_shade": np.array([[0., .33], [.66, 1.]])}
    meta, planes = decode(map_fields.sampled_block(values, land, outside, "dusk", "flat", 1, 3, 4))
    assert (meta["sampled"], meta["x"], meta["y"], meta["seaLight"]) == (True, 3, 4, 0.)
    assert np.array_equal(planes[0].astype(int)*256 + planes[1] - 32768, values["elevation"])
    np.testing.assert_allclose(planes[2]/255, values["_shade"], atol=.002)
    assert np.array_equal(planes[3] & 1, land)
    assert np.array_equal(planes[3] >> 1, outside)


def test_projected_rivers_together_match_individual_tile_requests(world):
    def read(kind, x=0, y=0):
        path = map_fields.render(str(world), kind, "relief", 1, x, y, projection="equal-earth")
        return json.loads(path.read_bytes())

    streams = read("streams")
    assert streams
    for y in range(2):
        for x in range(4):
            tile = read("ink", x, y)
            assert tile == streams.get(f"{x},{y}", {"paths": [], "limb_clip": None})
    assert map_fields.render(str(world), "streams", "relief", 1, 0, 0) is None
    assert map_fields.render(str(world), "streams", "relief", 5, 0, 0, projection="equal-earth") is None


def test_closer_fields_and_picture_routes_have_separate_cache_entries(tmp_path, small_levels):
    from studio_routes.continent_reads import get_continent_tile
    from studio_routes.region_world_reads import get_region_tile
    from tests.test_region_maps import _world, EXTENT
    from world import continent_generation, region_generation, region_maps

    directory = str(_world(tmp_path))
    continent_generation.generate(directory, 1, workers=1)
    region = region_maps.create_region(directory, EXTENT, "Coast")["id"]
    region_generation.generate(directory, region, "standard")
    for get in (lambda q: get_continent_tile("world_r1", directory, dict(q, number=["1"]), {}),
                lambda q: get_region_tile("world_r1", directory, dict(q, region=[region]), {})):
        original = get({}).body
        assert original.startswith(b"\x89PNG")
        fields = get({"kind": ["fields"]})
        assert fields.status == 200 and fields.content_type == "application/octet-stream"
        meta, block = decode(fields.body)
        assert meta["sampled"] and block.shape == (4, 512, 512)
        assert get({"kind": ["fields"]}).body == fields.body
        assert get({}).body == original
        assert get({"kind": ["fields"], "view": ["temperature"]}).status == 204

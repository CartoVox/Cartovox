"""Interactive fields share the picture tile cache, revision and river ink."""
import io
import json
from pathlib import Path
import zlib

import numpy as np
from PIL import Image
import pytest

from studio_routes.world_map_reads import get_map_tile
from tests.test_map_tiles import world  # noqa: F401
from tests.test_map_tile_views import world as weather_world  # noqa: F401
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


def test_relief_on_continent_and_region_maps_draws_the_lakes(tmp_path, small_levels, monkeypatch):
    """Physical relief promises lakes and the exports drew them; the maps on
    screen left them out, with borders and rivers stopping at bare hills."""
    from studio_routes.continent_reads import get_continent_tile
    from studio_routes.region_world_reads import get_region_tile
    from tests.test_region_maps import _world, EXTENT
    from world import continent_generation, continent_views, region_generation, region_maps

    traced = continent_views.lake_sign

    def with_a_lake(z, lake, *rest):
        # This continent holds no lake of its own: one is laid on its ground.
        sign = traced(z, lake, *rest)
        if not np.any(np.asarray(lake)):
            sign = np.where(np.asarray(z) > np.median(z), 1.0, -1.0).astype(np.float32)
        return sign

    monkeypatch.setattr(continent_views, "lake_sign", with_a_lake)
    directory = str(_world(tmp_path))
    continent_generation.generate(directory, 1, workers=1)
    region = region_maps.create_region(directory, EXTENT, "Coast")["id"]
    region_generation.generate(directory, region, "standard")
    for get in (lambda q: get_continent_tile("world_r1", directory, dict(q, number=["1"]), {}),
                lambda q: get_region_tile("world_r1", directory, dict(q, region=[region]), {})):
        _meta, planes = decode(get({"kind": ["fields"]}).body)
        lake = (planes[3] & 4) > 0
        assert lake.sum() > 100, "the shader's ground marks the lakes"
        assert np.all(planes[3][lake] & 1), "on land"
        # The picture tiles paint the exports' water (large_maps.LAKE_RGB).
        rgb = np.asarray(Image.open(io.BytesIO(get({}).body)).convert("RGB"), dtype=float)
        light = 0.88 + 0.16 * planes[2][lake][:, None] / 255.0
        np.testing.assert_allclose(rgb[lake], np.array((122, 168, 196)) * light, atol=1.6)
        # So do the other views, which drew bare ground there: the World map and
        # the exports draw their lakes.
        for view in ("koppen", "biomes", "temperature"):
            answer = get({"view": [view]})
            assert answer.status == 200, answer.body
            rgb = np.asarray(Image.open(io.BytesIO(answer.body)).convert("RGB"), dtype=float)
            np.testing.assert_allclose(rgb[lake], np.array((122, 168, 196)) * light, atol=1.6, err_msg=view)


def test_native_cache_keys_keep_block_position_and_author_choices(world, monkeypatch):
    monkeypatch.setattr(map_fields, "BLOCK", 35)
    def get(x, y, **choices):
        path = map_fields.render(str(world), "fields", "biomes", 0, x, y, **choices)
        meta, block = decode(path.read_bytes())
        assert (meta["x"], meta["y"]) == (x, y)
        return path, block

    first, coloured = get(0, 0)
    assert get(1, 0)[0] != first and get(0, 1)[0] != first
    no_classes, blank = get(0, 0, include=[], rivers=False, lakes=False)
    assert no_classes != first
    assert coloured[13].any() and not blank[13].any()
    assert (coloured[5] > 128).any() and not blank[5].any()
    assert get(0, 0, projection="equal-earth")[0] == first
    assert np.array_equal(get(0, 0)[1], coloured)
    # Fallback can complete the same native source with CPU-only detail.
    source = map_tiles._SOURCES[(str(world.resolve()), map_tiles.revision(str(world)))]
    assert not hasattr(source, "sea_detail")
    assert map_tiles._source(str(world), map_tiles.revision(str(world))) is source
    assert source.sea_detail is not None


@pytest.mark.parametrize("planet", ["red_leaf", "violet", "blue_grey", "ochre", "ash"])
def test_planet_materials_and_river_ink_match_picture(world, planet):
    from world import planet_palette, presentation
    presentation.save_presentation(str(world), {"planet_palette": planet})
    path = map_fields.render(str(world), "fields", "relief", 0, 0, 0)
    meta, _ = decode(path.read_bytes())
    assert meta["materials"] == planet_palette._biome_materials().tolist()
    assert meta["planet"][3] == list(planet_palette._RGB[planet]["ocean"])
    runs = map_fields.render(str(world), "ink", "relief", 0, 0, 0)
    picture = map_tiles.render_tile(str(world), "relief", 0, 0, 0, geography=True)
    rivers = [p for p in json.loads(picture.read_bytes())["paths"] if p["kind"] == "rivers"]
    assert rivers and json.loads(runs.read_bytes())["paths"] == rivers


def test_season_and_rainfall_legend_filters_reach_the_field_route(weather_world):
    archive = weather_world / "world_data.npz"
    with np.load(archive) as data:
        fields = dict(data)
    np.savez_compressed(archive, **fields, temp_annual=np.full((48, 96), 10.),
                        season_spring_temperature=np.full((24, 48), -5.))

    def get(view, **options):
        query = {"view": [view], "kind": ["fields"], **{k:[v] for k,v in options.items()}}
        response = get_map_tile("test", str(weather_world), query, {})
        assert response.status == 200
        return response.path, decode(Path(response.path).read_bytes())
    rain, (meta, values) = get("precipitation")
    muted, (off, _) = get("precipitation", include="_none")
    assert rain != muted and any(meta["legend"]) and not any(off["legend"])
    with np.load(weather_world / "world_data.npz") as fields:
        from world.dynamic_map_paint import PRECIPITATION_BOUNDS_MM
        depth = (values[10].astype(float)*256 + values[11]) * PRECIPITATION_BOUNDS_MM[-1] / 65535
        np.testing.assert_allclose(depth, fields["precip_annual"], atol=.08)
    annual, (natural, _) = get("natural_colour")
    assert natural["style"] == "natural_colour"
    assert annual != get("natural_colour", season="spring")[0]


@pytest.mark.parametrize("projection", ["equal-earth", "equirectangular"])
def test_filtered_map_projects_its_graticule_without_rivers(world, projection):
    opts = dict(projection=projection, rivers=False, graticule=True, include=[])
    ink = map_fields.render(str(world), "ink", "biomes", 0, 0, 0, **opts)
    picture = map_tiles.render_tile(str(world), "biomes", 0, 0, 0, geography=True, **opts)
    lines = [p for p in json.loads(picture.read_bytes())["paths"] if p["kind"] == "graticule"]
    assert lines and json.loads(ink.read_bytes())["paths"] == lines


def test_available_properties_keep_separate_legends_and_validity(tmp_path):
    from tests.professionalization_world import build_professionalization_world
    from world import map_field_themes, map_tile_views
    from world.upsample import SCALED_VIEW_REGISTRY

    world = str(build_professionalization_world(tmp_path))
    for view in sorted(map_field_themes.VIEWS):
        if not map_tiles.capability("test", world, view):
            continue
        choices = SCALED_VIEW_REGISTRY.get(view, {}).get("variants") or [{}]
        paths = set()
        for choice in choices:
            path = map_fields.render(world, "fields", view, 0, 0, 0, variant=choice.get("key"))
            assert path and path not in paths, (view, choice)
            paths.add(path)
            meta, samples = decode(path.read_bytes())
            assert len(samples) == 14
            if view in map_tile_views.MEASURE_MAPS:
                assert len(meta["legend"]) == 256 * 4
                assert set(np.unique(samples[12])) <= {0, 255}
    def gradient(name):
        path = map_fields.render(world, "fields", "temperature", 0, 0, 0, palette=name)
        return decode(path.read_bytes())
    blue, a = gradient("Blues")
    magma, b = gradient("magma")
    assert blue["legend"] != magma["legend"]
    assert np.array_equal(a, b)

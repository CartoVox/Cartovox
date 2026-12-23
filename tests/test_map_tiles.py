"""Interactive drawing density, coherent seams and immutable saved worlds."""
import hashlib
import io
import json
from pathlib import Path
import subprocess
import time
from urllib.parse import parse_qs, urlsplit

import numpy as np
from PIL import Image
import pytest

from world import map_tiles
from studio_routes.world_map_reads import get_map_tile


@pytest.fixture
def world(tmp_path):
    root = tmp_path / "world_test"
    root.mkdir()
    yy, xx = np.mgrid[:48, :96]
    elevation = (1000 * np.sin(xx * 2 * np.pi / 96) + 400 * np.cos(yy * np.pi / 48)).astype(np.float32)
    lake = (xx - 25) ** 2 + (yy - 23) ** 2 < 15
    np.savez_compressed(root / "world_data.npz", elevation=elevation,
                        land=elevation > 0, lake=lake, salt_pan=np.zeros_like(lake),
                        is_river=np.zeros_like(lake), biome_id=np.where(elevation > 0, 12, 0),
                        canopy=np.zeros_like(elevation))
    (root / "world_config.json").write_text(json.dumps({"width": 96, "height": 48,
                                                        "lake_display_profile": "scientific"}))
    (root / "world_summary.json").write_text('{}')
    # Saved routed geometry, not manufactured detail inside the tile.
    (root / "hydrology_graph.json").write_text(json.dumps({"river_reaches": [{
        "id": 0, "start": {"row": 18, "column": 17},
        "end": {"row": 29, "column": 36}, "cells": [18 * 96 + 17, 23 * 96 + 26, 29 * 96 + 36],
        "stream_order": 2, "mean_discharge_m3s": 15}]}))
    return root


def _picture(png):
    """A tile's own 512 pixels, without the bleed under its neighbours."""
    image = np.asarray(Image.open(io.BytesIO(png) if isinstance(png, bytes) else png))
    edge = map_tiles.BLEED
    return image[edge:edge + 512, edge:edge + 512]


@pytest.fixture(autouse=True)
def _exact_tile_pixels(monkeypatch):
    """The drawing tests compare pixels across seams and runs: tiles kept
    losslessly here. ``test_tiles_are_kept_as_lossy_webp`` checks the
    format the app keeps."""
    monkeypatch.setattr(map_tiles, "WEBP_QUALITY", None)


def _options():
    return {"include": None, "rivers": True, "lakes": True, "graticule": False}


def test_tile_samples_saved_fields_without_writing_the_world(world):
    before = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in world.iterdir()}
    stamp = map_tiles.revision(str(world))
    path = map_tiles.render_tile(str(world), "relief", 3, 3, 3, expected_revision=stamp)
    with Image.open(path) as image:
        assert image.size == (512 + 2 * map_tiles.BLEED,) * 2
        assert image.format == "WEBP"
    vectors = json.loads(map_tiles.render_tile(str(world), "relief", 3, 3, 3,
                                             geography=True).read_text())
    assert vectors["simulation_resolution_unchanged"]
    assert any(p["kind"] == "rivers" for p in vectors["paths"])
    assert {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
            for p in world.iterdir() if p.is_file()} == before


def test_overlapping_tiles_have_identical_terrain_and_lighting(world):
    with map_tiles._LOCK:
        source = map_tiles._source(str(world), map_tiles.revision(str(world)))
        bounds = map_tiles.tile_bounds(2, 1, 1)
        shifted = {**bounds, "x": bounds["x"] + 256}
        left, _ = map_tiles._draw(source, "relief", bounds, _options())
        right, _ = map_tiles._draw(source, "relief", shifted, _options())
    a = _picture(left)[:, 256:]
    b = _picture(right)[:, :256]
    assert np.max(np.abs(a.astype(int) - b.astype(int))) <= 1


def test_relief_tile_bundle_contains_the_same_png_and_geography(world, monkeypatch):
    assert map_tiles.capability("test", str(world), "relief")["bundle"]
    query = {"view": ["relief"], "rev": [map_tiles.revision(str(world), "relief")], "level": ["1"]}
    answer = get_map_tile("test", str(world), {**query, "kind": ["bundle"]}, {})
    terrain = get_map_tile("test", str(world), query, {})
    ink = get_map_tile("test", str(world), {**query, "kind": ["geography"]}, {})
    assert answer.status == 200
    assert answer.cache_control == terrain.cache_control == ink.cache_control
    assert len({answer.etag, terrain.etag, ink.etag}) == 3
    geography_end = 4 + int.from_bytes(answer.body[:4], "big")
    assert answer.body[4:geography_end] == Path(ink.path).read_bytes()
    assert answer.body[geography_end:] == Path(terrain.path).read_bytes()

    from studio_routes import world_map_reads
    monkeypatch.setattr(world_map_reads, "MAP_TILE_BUNDLE_MAX_BYTES", 6)
    oversized = get_map_tile("test", str(world), {**query, "kind": ["bundle"]}, {})
    assert oversized.status == 204 and oversized.body == b""


def test_cached_tile_does_not_load_or_redraw_fields(world, monkeypatch):
    first = map_tiles.render_tile(str(world), "relief", 1, 0, 0)
    modified = first.stat().st_mtime_ns
    monkeypatch.setattr(map_tiles, "_source", lambda *_: pytest.fail("cached tile reloaded fields"))
    assert map_tiles.render_tile(str(world), "relief", 1, 0, 0) == first
    assert first.stat().st_mtime_ns == modified


@pytest.mark.parametrize('bookkeeping', ['atlas_render', 'atlas_edition'])
def test_atlas_bookkeeping_preserves_tile_revision_and_cached_picture(world, bookkeeping):
    stamp = map_tiles.revision(str(world))
    tile = map_tiles.render_tile(str(world), 'relief', 1, 0, 0, expected_revision=stamp)
    before = (tile.read_bytes(), tile.stat().st_mtime_ns)
    archive = (world / 'world_data.npz').read_bytes()
    (world / 'world_summary.json').write_text(json.dumps({bookkeeping: {'saved': True}}))
    assert map_tiles.revision(str(world)) == stamp
    assert map_tiles.render_tile(str(world), 'relief', 1, 0, 0, expected_revision=stamp) == tile
    assert (tile.read_bytes(), tile.stat().st_mtime_ns) == before
    assert (world / 'world_data.npz').read_bytes() == archive


def test_look_and_saved_edit_invalidate_tiles_but_projection_does_not(world):
    stamp = map_tiles.revision(str(world))
    (world / "presentation.json").write_text('{"projection":"equal-earth"}')
    assert map_tiles.revision(str(world)) == stamp
    (world / "presentation.json").write_text('{"map_style":"graphical"}')
    assert map_tiles.revision(str(world)) != stamp
    (world / "presentation.json").unlink()
    (world / "world_summary.json").write_text('{"names": {"lakes": {"1": "New lake"}}}')
    assert map_tiles.revision(str(world)) != stamp
    # A tile asked for at the revision the view has left is sent on to the
    # current one, not refused: a refusal reached the page's console as an
    # error after every nation recolour (web/map-tiles.js follows it).
    response = get_map_tile("test", str(world), {"rev": [stamp], "level": ["1"], "x": ["0"]}, {})
    current = map_tiles.revision(str(world), "relief")
    assert response.status == 307 and response.cache_control == "no-store"
    assert parse_qs(response.headers["Location"].removeprefix("?")) == {
        "rev": [current], "level": ["1"], "x": ["0"]}
    assert get_map_tile("test", str(world), {"rev": [current], "level": ["1"], "x": ["0"]}, {}).status == 200


def test_a_story_pin_keeps_the_tiles_and_a_terrain_edit_does_not(world):
    """Tiles read only the terrain edits in overrides.json (their drawn
    coasts); a story pin saved there left the open map asking for tiles at a
    revision the server no longer had, and they came back 409."""
    stamp = map_tiles.revision(str(world))
    (world / "overrides.json").write_text(json.dumps({"custom_pois": [
        {"id": "pin-1", "name": "The Lantern", "lat": 12.5, "lon": -40.0}]}))
    assert map_tiles.revision(str(world)) == stamp
    (world / "overrides.json").write_text(json.dumps({
        "custom_pois": [{"id": "pin-1", "name": "The Lantern", "lat": 12.5, "lon": -40.0}],
        "elevation_nudges": [{"id": "e1", "lat": 0.0, "lon": 0.0, "radius_km": 300.0,
                              "delta_m": 500.0}]}))
    assert map_tiles.revision(str(world)) != stamp


def test_edit_during_draw_is_not_published(world, monkeypatch):
    draw = map_tiles._draw
    def changing(*args, **kwargs):
        result = draw(*args, **kwargs)
        (world / "world_summary.json").write_text('{"changed":true}')
        return result
    monkeypatch.setattr(map_tiles, "_draw", changing)
    with pytest.raises(OSError, match="changed while"):
        map_tiles.render_tile(str(world), "relief", 1, 0, 0)
    assert not list((world / ".map-tiles").glob('*.webp'))


def test_tile_changed_during_draw_redirects_to_the_renamed_world(world, monkeypatch):
    from world.world_move import _record_alias

    live = world.with_name("renamed_world")
    stamp = map_tiles.revision(str(world), "relief")
    query = {"rev": [stamp], "projection": ["equal-earth"], "kind": ["geography"],
             "level": ["1"], "x": ["0"], "view": ["relief"], "rivers": ["0"]}
    render = map_tiles.render_tile

    def interrupted(*_args, **_kwargs):
        world.rename(live)
        _record_alias(str(world.parent), world.name, live.name)
        raise map_tiles.TileChangedWhileDrawing("Changed during a rename")

    monkeypatch.setattr(map_tiles, "render_tile", interrupted)
    answer = get_map_tile(world.name, str(world), query, {})
    assert answer.status == 307 and answer.cache_control == "no-store"
    location = urlsplit(answer.headers["Location"])
    assert location.path == f"/api/worlds/{live.name}/map-tile"
    expected = {**query, "rev": [map_tiles.revision(str(live), "relief")]}
    assert parse_qs(location.query) == expected

    monkeypatch.setattr(map_tiles, "render_tile", render)
    assert get_map_tile(live.name, str(live), expected, {}).status == 200


def test_tile_follows_world_renamed_just_before_loading_saved_fields(world, monkeypatch):
    from world.world_move import _record_alias

    live = world.with_name("renamed_world")
    query = {"rev": [map_tiles.revision(str(world), "relief")],
             "projection": ["equal-earth"], "view": ["relief"]}
    source = map_tiles._source

    def moved(directory, stamp, need_river_courses):
        world.rename(live)
        _record_alias(str(world.parent), world.name, live.name)
        return source(directory, stamp, need_river_courses)

    monkeypatch.setattr(map_tiles, "_source", moved)
    answer = get_map_tile(world.name, str(world), query, {})
    assert answer.status == 307 and answer.cache_control == "no-store"
    location = urlsplit(answer.headers["Location"])
    assert location.path == f"/api/worlds/{live.name}/map-tile"
    expected = {**query, "rev": [map_tiles.revision(str(live), "relief")]}
    assert parse_qs(location.query) == expected
    assert not list((live / ".map-tiles").glob("*.webp"))

    monkeypatch.setattr(map_tiles, "_source", source)
    assert get_map_tile(live.name, str(live), expected, {}).status == 200


def test_tile_reports_missing_saved_fields_in_the_existing_world(world):
    (world / "world_data.npz").unlink()
    query = {"rev": [map_tiles.revision(str(world), "relief")]}
    answer = get_map_tile(world.name, str(world), query, {})
    assert answer.status == 409
    assert answer.body == {"error": "world_data.npz is required to render this world"}


def test_relief_refuses_a_changed_source_before_loading_it(world, monkeypatch):
    versions = iter(("asked-for", "changed"))
    monkeypatch.setattr(map_tiles, "revision", lambda *_args: next(versions))
    monkeypatch.setattr(map_tiles, "_source", lambda *_args: pytest.fail("loaded a changed source"))
    with pytest.raises(map_tiles.TileChangedWhileDrawing):
        map_tiles.render_tile(str(world), "relief", 0, 1, 0, expected_revision="asked-for")
    assert not list((world / ".map-tiles").glob("*.webp"))


def test_tile_changed_during_draw_retries_when_requested_revision_returns(world, monkeypatch):
    from contextlib import contextmanager

    from world import document_lock

    summary = world / "world_summary.json"
    original = summary.read_bytes()
    stamp = map_tiles.revision(str(world), "relief")
    draws, sources = [], []
    settling = False

    def source(directory, revision, _need_river_courses):
        key = (str(world.resolve()), revision)
        assert directory == str(world) and key not in map_tiles._SOURCES
        value = object()
        sources.append(value)
        map_tiles._SOURCES[key] = value
        return value

    def draw(_source, view, bounds, options, **_kwargs):
        assert not settling, "the redraw should not hold the project lock"
        assert view == "relief" and options["projection"] == "equal-earth"
        draws.append(bounds)
        if len(draws) == 1:
            summary.write_text('{"changed":true}')
            assert map_tiles.revision(str(world), view) != stamp
            return b"transitional tile", {"draw": 1}
        assert map_tiles.revision(str(world), view) == stamp
        return b"stable tile", {"draw": 2}

    @contextmanager
    def finish_save(directory, *, timeout, shared):
        nonlocal settling
        assert directory == str(world) and timeout is None and shared
        assert not list((world / ".map-tiles").glob("*.webp"))
        settling = True
        summary.write_bytes(original)
        try:
            yield
        finally:
            settling = False

    monkeypatch.setattr(map_tiles, "_SOURCES", {})
    monkeypatch.setattr(map_tiles, "_source", source)
    monkeypatch.setattr(map_tiles, "_draw", draw)
    monkeypatch.setattr(document_lock, "document_lock", finish_save)
    query = {"view": ["relief"], "rev": [stamp], "projection": ["equal-earth"],
             "level": ["0"], "x": ["1"], "y": ["0"]}
    answer = get_map_tile(world.name, str(world), query, {})
    assert answer.status == 200 and answer.cache_control.endswith("immutable")
    assert draws[0] == draws[1] and len(draws) == 2
    assert len(sources) == 2 and sources[0] is not sources[1]
    png, = (world / ".map-tiles").glob("*.webp")
    assert png.read_bytes() == b"stable tile"
    assert json.loads(png.with_suffix(".json").read_text()) == {"draw": 2}


def test_tile_redirect_requires_progress_and_preserves_other_io_errors(world, monkeypatch):
    stamp = map_tiles.revision(str(world), "relief")

    attempts = []

    def interrupted(*_args, **_kwargs):
        attempts.append(1)
        raise map_tiles.TileChangedWhileDrawing("Changed mid-draw")

    monkeypatch.setattr(map_tiles, "render_tile", interrupted)
    versioned = get_map_tile(world.name, str(world), {"rev": [stamp]}, {})
    assert versioned.status == 409 and versioned.body == {"error": "Changed mid-draw"}
    assert len(attempts) == 2
    unversioned = get_map_tile(world.name, str(world), {}, {})
    assert unversioned.status == 307
    assert parse_qs(urlsplit(unversioned.headers["Location"]).query) == {"rev": [stamp]}

    def unreadable(*_args, **_kwargs):
        raise OSError("Unreadable tile cache")

    monkeypatch.setattr(map_tiles, "render_tile", unreadable)
    rejected = get_map_tile(world.name, str(world), {"rev": ["old"]}, {})
    assert rejected.status == 409 and rejected.body == {"error": "Unreadable tile cache"}


@pytest.mark.parametrize('query', [
    {"level": ["18"]}, {"level": ["-1"]}, {"x": ["1000000000"]},
    {"y": ["-1"]}, {"view": ["../bad"]}, {"projection": ["unknown"]},
    {"kind": ["svg"]}, {"include": ["unknown-biome"]},
])
def test_invalid_tile_requests_are_bounded(world, query):
    response = get_map_tile("test", str(world), query, {})
    assert response.status == 400
    assert not (world / ".map-tiles").exists()


def test_filters_change_terrain_and_vector_overlays(world):
    all_classes = map_tiles.render_tile(str(world), "biomes", 1, 1, 1)
    none = map_tiles.render_tile(str(world), "biomes", 1, 1, 1, include=[], rivers=False)
    assert all_classes.read_bytes() != none.read_bytes()
    geometry = json.loads(map_tiles.render_tile(str(world), "biomes", 1, 1, 1,
                                               include=[], rivers=False, geography=True).read_text())
    assert all(p["kind"] != "rivers" for p in geometry["paths"])


def test_cache_cannot_follow_a_symlink_outside_world(world, tmp_path):
    (world / ".map-tiles").symlink_to(tmp_path / "elsewhere")
    with pytest.raises(OSError, match="inside the saved world"):
        map_tiles.render_tile(str(world), "relief", 0, 0, 0)


def test_negative_land_tint_is_a_curve_round_its_saved_cells_at_mid_zoom():
    # ZM1b: the tint was cut at each cell's side, a ruler-straight green
    # rectangle at the tester's 50 km view; it follows the fractal edge now.
    from world.coastline import sample_cubic
    field = np.zeros((24, 48), dtype=bool)
    field[8:14, 20:30] = True
    sign = map_tiles._sign_field(field)
    scale = 64.0
    sx, sy = np.meshgrid(np.arange(17.0, 33.0, 1 / scale), np.arange(5.0, 17.0, 1 / scale))
    continuous = lambda f: sample_cubic(f, sx, sy)
    coverage = map_tiles._hollow_coverage(sign, map_tiles._edge_reader(sx, sy, 48, scale, continuous, salt=2))
    centre = (np.abs(sx - 24.5) < 0.6) & (np.abs(sy - 10.5) < 0.6)
    far = (np.abs(sx - 24.5) > 7.0) | (np.abs(sy - 10.5) > 5.0)
    assert np.all(coverage[centre] == 1.0) and np.all(coverage[far] == 0.0)
    # Not a straight side: along the hollow's west side the edge's column
    # wanders by more than a few pixels.
    rows = (sy[:, 0] > 9.0) & (sy[:, 0] < 12.0)
    edge = np.argmax(coverage[rows] > 0.5, axis=1)
    assert edge.max() - edge.min() > 4
    # Seeded: the same pixels read the same tint; tiles meet exactly.
    again = map_tiles._hollow_coverage(sign, map_tiles._edge_reader(sx, sy, 48, scale, continuous, salt=2))
    np.testing.assert_array_equal(coverage, again)
    assert map_tiles._hollow_coverage(None, continuous) is None
    tint = map_tiles._tint_hollow_coverage(Image.new("RGB", sx.shape[::-1], (127, 159, 128)),
                                           coverage, "natural")
    a = np.asarray(tint).astype(int)
    assert np.all(a[far] == (127, 159, 128))
    assert 0 < np.abs(a[centre][0] - (127, 159, 128)).max() < 24


def test_equal_lake_pixel_bands_reuse_warp_but_keep_distinct_sign_reads(monkeypatch):
    from world import coastline

    sx, sy = np.meshgrid(np.linspace(2.0, 3.0, 9), np.linspace(1.0, 2.0, 9))
    a = np.zeros((5, 8), dtype=np.float32)
    b = np.full((5, 8), 0.25, dtype=np.float32)
    real_warp = coastline.fractal_warp
    calls = []

    def count(*args, **kwargs):
        calls.append(True)
        return real_warp(*args, **kwargs)

    monkeypatch.setattr(coastline, "fractal_warp", count)

    def reader():
        return map_tiles._edge_reader(sx, sy, 8, 8.0, lambda field: field[:1, :1] + np.zeros_like(sx))

    shared = reader()
    first, second = shared(a), shared(b)
    assert calls == [True]
    np.testing.assert_array_equal(first, reader()(a))
    np.testing.assert_array_equal(second, reader()(b))
    assert np.all(second > first)


def test_bicubic_native_coast_reads_elevation_without_moving_saved_centres():
    from world import coastline

    z = np.empty((7, 8), dtype=np.float32)
    z[:, :4], z[:, 4:] = -300, 300
    z[:3, 3:5] = (-2000, 20)
    z[4:, 3:5] = (-20, 2000)
    sign = coastline.elevation_sign_field(z)
    assert np.array_equal(sign > 0, z > 0)
    xs = np.linspace(3.0, 4.0, 601)
    edges = [xs[np.flatnonzero(coastline.sample_cubic(sign, xs, np.full(xs.shape, row)) > 0)[0]]
             for row in (1, 3, 5)]
    assert edges[0] > edges[1] > edges[2]
    assert max(abs(edge - 3.5) for edge in edges) < 0.2


def test_visible_tiles_cover_retina_demand_and_wrap_the_seam():
    module = Path(__file__).parents[1] / "web/map-tiles.js"
    result = subprocess.run(["node", "-e", f"""
      const m = require({json.dumps(str(module))});
      const options = {{plate:{{left:-3000,top:-1000,width:8640,height:4320}},
        viewport:{{left:0,top:0,width:1440,height:1000}},zoom:6,dpr:2,centre:179}};
      const a=m.visibleTiles(options);
      const seam=m.visibleTiles({{...options,plate:{{left:0,top:0,width:1440,height:720}},centre:170}});
      process.stdout.write(JSON.stringify({{a,seam}}));
    """], capture_output=True, text=True, check=True)
    data = json.loads(result.stdout)
    assert data['a']['width'] >= 8640 * 2
    assert len(data['a']['tiles']) < 160
    assert all(0 <= t['x'] < 2 ** (data['a']['level'] + 1) for t in data['a']['tiles'])
    xs = {t['x'] for t in data['seam']['tiles']}
    assert 0 in xs and 2 ** (data['seam']['level'] + 1) - 1 in xs


@pytest.mark.parametrize("transport", ["split", "bundle", "oversized"])
def test_wide_curved_fit_replaces_preview_only_after_complete_decode(transport):
    module = Path(__file__).parents[1] / "web/map-tiles.js"
    script = """
      const {create, fullFitCoverage, visibleTiles} = require(process.argv[1]);
      const transport = process.argv[2];
      const bundled = transport !== 'split';
      const native = transport === 'bundle';
      let backingSwaps = 0;
      function element() {
        const flags = new Set();
        return {style: {}, dataset: {}, childNodes: [], classList: {
          toggle(flag, on) { if (on) flags.add(flag); else flags.delete(flag); },
          contains: flag => flags.has(flag),
        }, setAttribute() {}, append() {}, appendChild() {}, replaceChildren() {},
        cloneNode: element, replaceWith() { backingSwaps++; }, querySelectorAll: () => [], remove() {}};
      }
      const frame = {left: 96.5, top: 126.25, width: 2440, height: 1188};
      const viewport = {left: 72, top: 48, width: 2488, height: 1370};
      const image = Object.assign(element(), {offsetLeft: frame.left, offsetTop: frame.top,
        offsetWidth: frame.width, offsetHeight: frame.height, complete: true, naturalWidth: frame.width,
        naturalHeight: frame.height, currentSrc: '/sheet', getBoundingClientRect: () => frame});
      const stage = Object.assign(element(), {getBoundingClientRect: () => viewport});
      let canvas, draws = [], noCanvas = false;
      const port = {...element(), getBoundingClientRect: () => viewport,
        insertBefore(value, sibling) { if (sibling !== stage) throw Error('Fit raster must not be in the transformed stage');
          canvas = value; }};
      const state = {mapZoom: 1};
      const callbacks = new Map();
      let finish;
      const decoded = new Promise(done => { finish = done; });
      let requests = 0, failing = false;
      const nativeDraws = [];
      const doc = {
        defaultView: {CSS:{supports:() => native}, CustomEvent: class {
          constructor(type, {detail}) { this.type = type; this.detail = detail; }
        }},
        dispatchEvent(event) {
          if (event.type === 'cartovox:map-native-tiles-drawn') nativeDraws.push(event.detail);
        },
        getElementById: id => id === 'map-viewport' ? port : stage,
        createElement: tag => Object.assign(element(), tag === 'img' ? {decode: () => decoded} :
          tag === 'canvas' ? {getContext: () => noCanvas ? null : {drawImage(_image, ...args) { draws.push(args); }}} : {}),
        createElementNS: element,
        addEventListener: (id, fn) => callbacks.set(id, fn),
        removeEventListener: id => callbacks.delete(id),
      };
      const view = {id:'relief', layout:'world-map', resolution:{
        tiles:{endpoint:'/tile',revision:'r',max_level:8,bundle:bundled},source_dimensions:{width:720,height:360}}};
      const noop = () => {};
      const ink = JSON.stringify({paths:[],bleed:2});
      const blob = new Blob([new Uint8Array([0, 0, 0, ink.length]), ink, new Uint8Array([1])]);
      const painter = create({document:doc,state,elements:{activeMapImg:image},mapGeometry:{geoRect:box=>box},
        projection:{centreLongitude:()=>0,activeId:()=> 'equal-earth'}, currentMapView:()=>view,
        fetch:async(url)=>{
          requests++;
          const bundledRequest = url.includes('kind=bundle');
          if (transport !== 'oversized' && bundled !== bundledRequest) throw Error('wrong tile transport');
          if (bundledRequest && transport === 'oversized') return {ok:!failing,status:204};
          return {ok:!failing,blob:async()=>blob,json:async()=>JSON.parse(ink)};
        },
        URL:{createObjectURL:()=> 'blob:tile',revokeObjectURL:noop}, AbortController,
        selection:()=> 'auto',devicePixelRatio:()=>1,mapViewUrl:()=>'/sheet',
        setStatus:noop,hideStatusSoon:noop,updateResolutionBadge:noop,updateDrawingActions:noop,originalScale:()=>1});
      const cover = () => image.classList.contains('is-covered-fit-preview');
      (async()=>{
        const first = painter.render();
        const pending = cover();
        callbacks.get('cartovox:map-moved')();
        image.currentSrc = '/settled-sheet';
        // The debounced refresh arrives while the original batch is still
        // decoding. It has the same key and should not restart the requests.
        await painter.render();
        const movedWhileDecoding = cover();
        const nativeBeforeDecode = nativeDraws.length;
        finish();
        await first;
        const fit = cover();
        if (!canvas) throw Error('A fully decoded fit must replace the preview without another gesture');
        const fitPixels = [canvas.width, canvas.height, canvas.style.left, canvas.style.top];
        const fitOffset = draws[0].map(n=>Math.round(n*1e6)/1e6);
        const fitRequests = requests;
        callbacks.get('cartovox:map-moved')();
        const moved = cover();
        const rasterHiddenOnMove = canvas.hidden;
        await painter.render();
        const fittedAgain = cover();
        const drawCount = draws.length;
        const repeatedRequests = requests - fitRequests;
        failing = true; view.resolution.tiles.revision = 'new';
        await painter.render();
        const failed = cover();
        const nativeAfterFailed = nativeDraws.slice();
        failing = false; noCanvas = true; view.resolution.tiles.revision = 'no-canvas';
        await painter.render();
        const fallback = !cover() && canvas.hidden;
        state.mapZoom = 84;
        port.classList.toggle('is-close-zoom', true);
        view.resolution.tiles.revision = 'deep';
        const deep = painter.render();
        callbacks.get('cartovox:map-moved')();
        await deep;
        const nativeDeepDraw = nativeDraws.at(-1);
        const previousSwaps = backingSwaps;
        const previousRequests = requests;
        state.isPanning = true;
        callbacks.get('cartovox:map-moved')();
        await painter.render();
        const heldSwaps = backingSwaps - previousSwaps;
        state.isPanning = false;
        await painter.render();
        await painter.render();
        const settledSwaps = backingSwaps - previousSwaps;
        const settledRequests = requests - previousRequests;
        painter.dispose();
        const batch = visibleTiles({plate:frame,viewport,zoom:1,dpr:1});
        const small = fullFitCoverage(batch,{...frame,width:1400},viewport,'equal-earth');
        const zoomed = fullFitCoverage({...batch,zoom:2},frame,viewport,'equal-earth');
        const partial = fullFitCoverage({...batch,tiles:batch.tiles.slice(1)},frame,viewport,'equal-earth');
        const flat = fullFitCoverage(batch,frame,viewport,'equirectangular');
        console.log(JSON.stringify({pending,movedWhileDecoding,fit,moved,fittedAgain,repeatedRequests,failed,small,zoomed,partial,flat,
          listeners:callbacks.size,disposed:cover(),fitRequests,fitPixels,fitOffset,drawCount,
          rasterHiddenOnMove,fallback,nativeBeforeDecode,nativeAfterFailed,nativeDeepDraw,
          heldSwaps,settledSwaps,settledRequests}));
      })().catch(error=>{console.error(error);process.exit(1)});
    """
    result = subprocess.run(["node", "-e", script, str(module), transport], capture_output=True, text=True, check=True)
    assert json.loads(result.stdout) == {
        "pending": False, "movedWhileDecoding": False, "fit": True, "moved": False, "fittedAgain": True,
        "repeatedRequests": 0, "failed": False, "small": False, "zoomed": False,
        "partial": False, "flat": False, "listeners": 0, "disposed": False, "fitRequests": {"split": 64, "bundle": 32, "oversized": 96}[transport],
        "fitPixels": [2441, 1189, "24px", "78px"],
        "fitOffset": [-0.691406, -0.910156, 307.382813, 299.320313],
        "drawCount": 32, "rasterHiddenOnMove": True, "fallback": True,
        "nativeBeforeDecode": 0,
        "nativeAfterFailed": [{"view": "relief", "zoom": 1}, {"view": "relief", "zoom": 1}],
        "nativeDeepDraw": {"view": "relief", "zoom": 84},
        "heldSwaps": 0, "settledSwaps": int(transport == "bundle"), "settledRequests": 0,
    }


def test_a_map_not_yet_laid_out_is_unplaced_not_finished():
    """The first request of a busy page can come before the image has a box.

    The plate cannot be placed then, and the answer must be 'unplaced' so the
    caller waits for the layout (map-detail retries up to 5 s). It answered
    false, which fell back to the plain map for good: 3 of 90 loaded openings
    never sharpened, and the visual baselines timed out waiting for them.
    """
    module = Path(__file__).parents[1] / "web/map-tiles.js"
    result = subprocess.run(["node", "-e", f"""
      const m = require({json.dumps(str(module))});
      const view = {{id:'relief', layout:'world-map', geo_frame:null,
        resolution:{{tiles:{{revision:'r', max_level:4, endpoint:'/t'}},
                     source_dimensions:{{width:96, height:48}}}}}};
      const image = {{offsetLeft:0, offsetTop:0, offsetWidth:0, offsetHeight:0,
        complete:false, naturalWidth:0, getBoundingClientRect:() => ({{left:0, top:0, width:0, height:0}})}};
      const viewport = {{getBoundingClientRect:() => ({{left:0, top:0, width:1280, height:720}})}};
      const tiles = m.create({{document:{{getElementById:id => id === 'map-viewport' ? viewport : null}},
        state:{{mapZoom:1}}, elements:{{activeMapImg:image}},
        mapGeometry:{{geoRect:box => box.width > 0 && box.height > 0 ? box : null}},
        projection:null, selection:() => 'auto', currentMapView:() => view,
        devicePixelRatio:() => 1}});
      tiles.render(view).then(answer => process.stdout.write(JSON.stringify(answer)));
    """], capture_output=True, text=True, check=True)
    assert json.loads(result.stdout) == "unplaced"


@pytest.mark.parametrize('projection', ['equal-earth', 'mollweide', 'robinson',
                                       'mercator', 'gott', 'cahill', 'waterman', 'icosahedron'])
def test_presentation_tiles_have_coherent_terrain_and_transparent_frames(world, projection):
    with map_tiles._LOCK:
        source = map_tiles._source(str(world), map_tiles.revision(str(world)))
        bounds = map_tiles.tile_bounds(1, 0, 0)
        options = {**_options(), 'projection': projection}
        left, geometry = map_tiles._draw(source, 'relief', bounds, options)
        right, _ = map_tiles._draw(source, 'relief', {**bounds, 'x':256}, options)
    a, b = _picture(left), _picture(right)
    assert a.shape == (512, 512, 4)
    if projection != 'mercator':
        assert a[0, 0, 3] == 0
    assert np.max(np.abs(a[:, 256:].astype(int) - b[:, :256].astype(int))) <= 1
    assert 'nan' not in json.dumps(geometry).lower()


def test_tile_cache_is_excluded_from_normal_project_backups():
    from world.storage import classify_path
    assert classify_path('.map-tiles/world-relief-0.png') == 'derived_cache'


def test_projected_course_cache_keeps_the_eastern_hemisphere(world):
    with map_tiles._LOCK:
        source = map_tiles._source(str(world), map_tiles.revision(str(world)))
        source.runs = [(np.array([[65.,18.], [78.,30.]]), 1.)]
        courses = map_tiles._projected_runs(source, 'equal-earth')
    assert courses
    assert all(np.min(points[:,0]) > .5 for points, *_ in courses)


def test_a_saved_course_is_drawn_where_it_was_saved(world):
    # A reach's course is already in sheet cell units, its cells' centres at
    # +0.5 (world/river_course.py). Adding another half cell put every river
    # on the World map half a cell south-east of its valley.
    with map_tiles._LOCK:
        source = map_tiles._source(str(world), map_tiles.revision(str(world)))
    # Split where it crosses the lake, so it arrives as two runs.
    first, last = source.runs[0][0], source.runs[-1][0]
    assert tuple(first[0]) == (17.5, 18.5) and tuple(last[-1]) == (36.5, 29.5)


def _sampled(field, cell_land, per_cell=8, seed=11):
    """Classes drawn over cells 2..9 of `field`, a cell centre on every
    `per_cell`-th pixel."""
    sx, sy = np.meshgrid(2 + np.arange(8 * per_cell) / per_cell,
                         2 + np.arange(8 * per_cell) / per_cell)
    nearest = map_tiles._sample_points(field, sx, sy, nearest=True)
    land = map_tiles._sample_points(np.where(cell_land, 1.0, -1.0), sx, sy) > 0
    sampler = map_tiles._class_sampler(sx, sy, seed, field.shape[1])
    return map_tiles._smoothed_classes(field, cell_land, nearest, land, sampler), nearest, land


def test_smoothed_class_edges_keep_every_cell_centre_and_invent_no_class():
    rng = np.random.default_rng(4)
    field = rng.choice(np.array([3, 7, 12, 20], dtype=np.int16), size=(12, 24))
    cell_land = np.ones(field.shape, dtype=bool)
    cell_land[:, :6] = False
    field[:, :6] = 0
    smooth, nearest, land = _sampled(field, cell_land)
    assert not np.array_equal(smooth, nearest)
    # Every eighth pixel is a cell centre: the saved class, exactly.
    assert np.array_equal(smooth[::8, ::8], field[2:10, 2:10])
    # Every pixel takes a class saved in the cells about it, and a land
    # class only on land.
    for y, x in np.ndindex(smooth.shape):
        row, column = int(round(2 + y / 8)), int(round(2 + x / 8))
        around = field[max(row - 1, 0):row + 2, max(column - 1, 0):column + 2]
        assert smooth[y, x] in around
        if land[y, x] and smooth[y, x] != nearest[y, x]:
            assert smooth[y, x] != 0


@pytest.mark.parametrize("radial", [False, True])
@pytest.mark.parametrize("wrap", [False, True])
def test_marine_biome_edges_round_the_steps_and_keep_every_cell_centre(wrap, radial):
    yy, xx = np.mgrid[:12, :16]
    classes = np.where(xx <= yy, 2, np.where(xx <= yy + 2, 3, 0)).astype(np.int16)
    before = classes.tobytes()
    signs = [(value, map_tiles._marine_biome_sign(classes == value, wrap=wrap))
             for value in np.unique(classes)]
    centres = map_tiles._marine_biome_edges(classes, signs, xx, yy, wrap=wrap, radial=radial)
    assert np.array_equal(classes, centres)
    y, x = np.mgrid[:12 * 8, :16 * 8].astype(float)
    x, y = (x + 0.5) / 8 - 0.5, (y + 0.5) / 8 - 0.5
    nearest = classes[yy.repeat(8, 0).repeat(8, 1), xx.repeat(8, 0).repeat(8, 1)]
    drawn = map_tiles._marine_biome_edges(nearest, signs, x, y, wrap=wrap, radial=radial)
    assert np.any(drawn != nearest)
    assert set(np.unique(drawn)) == {0, 2, 3}
    assert classes.tobytes() == before


def test_a_one_cell_reef_keeps_its_neighbourhood_gradient_and_cell_centres():
    reef = np.zeros((9, 13), dtype=bool)
    reef[4, 2:11] = True
    reef[3, 8:11] = True
    sign = map_tiles._marine_biome_sign(reef, wrap=False)
    assert np.array_equal(sign > 0, reef)
    # These are both narrow reef cells, with different support at the corner.
    # A hard sign floor rounds them to the same score.
    assert sign[4, 2] < sign[4, 3]


@pytest.mark.parametrize("radial", [False, True])
def test_marine_coverage_joins_world_tiles_across_the_longitude_seam(radial):
    height, width = 12, 16
    yi, xi = np.indices((height, width))
    across_seam = (xi + 3) % width
    field = np.where(across_seam <= yi // 2 + 1, 2,
                     np.where(across_seam <= yi // 2 + 3, 3, 0)).astype(np.int16)
    signs = [(value, map_tiles._marine_biome_sign(field == value)) for value in np.unique(field)]
    sx, sy = np.meshgrid(np.arange(13.0, 19, 0.125), np.arange(1.0, 9, 0.125))
    sx %= width

    def render(sx, sy):
        shape = sx.shape
        nearest = map_tiles._marine_biome_edges(np.zeros(shape, dtype=np.int16), signs, sx, sy, radial=radial)
        mask = np.ones(shape, dtype=bool)
        mask[:2] = False
        result = np.repeat(nearest[..., None], 4, axis=2)
        coverage = map_tiles._marine_coverage(nearest, signs, sx, sy, mask, radial=radial)
        if coverage is not None:
            at, votes = coverage
            result[at] = np.stack(votes, axis=-1)
        assert np.array_equal(result[:2], np.repeat(nearest[:2, :, None], 4, axis=2))
        return result

    whole = render(sx, sy)
    mid = sx.shape[1] // 2
    left = render(sx[:, :mid], sy[:, :mid])
    right = render(sx[:, mid:], sy[:, mid:])
    assert np.array_equal(whole, np.concatenate((left, right), axis=1))
    assert np.any(np.ptp(whole, axis=-1))
    assert {0, 2, 3} == set(np.unique(whole))


def test_edge_smoothing_only_the_pixels_beside_another_class_draws_the_same_classes():
    """``_edge_smoothed`` works only on the pixels of cells beside another
    class or the coast; every pixel comes out as smoothing them all."""
    from types import SimpleNamespace
    rng = np.random.default_rng(9)
    field = rng.choice(np.array([3, 7, 12], dtype=np.int16), size=(12, 24))
    field[3:9, 10:20] = 7
    cell_land = np.ones(field.shape, dtype=bool)
    cell_land[:, :5] = False
    field[:, :5] = 0
    whole, nearest, land = _sampled(field, cell_land, per_cell=10, seed=0)
    sx, sy = np.meshgrid(2 + np.arange(80) / 10, 2 + np.arange(80) / 10)
    source = SimpleNamespace(cfg=SimpleNamespace(seed=0), columns=field.shape[1], class_edges={})
    part = map_tiles._edge_smoothed(source, "c", field, cell_land, nearest, land, sx, sy,
                                    lambda a: map_tiles._sample_points(a, sx, sy, nearest=True))
    assert np.array_equal(part, whole)


def test_a_lone_cell_is_an_irregular_patch_not_a_disc():
    """Interpolated alone, a single cell of a class drew as a perfect disc.
    The seeded warp makes it a patch whose edge wanders, differently in
    each world, while its centre stays its saved class."""
    field = np.full((12, 24), 3, dtype=np.int16)
    field[6, 6] = 7
    land = np.ones(field.shape, dtype=bool)
    shapes = []
    for seed in (11, 12):
        smooth, _nearest, _land = _sampled(field, land, per_cell=32, seed=seed)
        assert smooth[4 * 32, 4 * 32] == 7
        ys, xs = np.nonzero(smooth == 7)
        edge = [(y, x) for y, x in zip(ys, xs)
                if not np.all(smooth[max(y - 1, 0):y + 2, max(x - 1, 0):x + 2] == 7)]
        radius = np.hypot(*(np.array(edge) - 4 * 32).T)
        # A disc's edge is one radius all round; this one is not.
        assert radius.std() / radius.mean() > 0.08
        shapes.append(smooth == 7)
    assert not np.array_equal(*shapes)


def test_biome_tiles_say_their_class_edges_are_drawn(world, monkeypatch):
    with monkeypatch.context() as patch:
        # Cells a few pixels wide keep their nearest-cell drawing.
        patch.setattr(map_tiles, "SMOOTH_CLASSES_FROM", 100)
        coarse = json.loads(map_tiles.render_tile(str(world), "biomes", 0, 0, 0,
                                                  geography=True).read_text())
    assert "class_edges" not in coarse
    fine = json.loads(map_tiles.render_tile(str(world), "biomes", 3, 3, 3,
                                            geography=True).read_text())
    assert "every cell keeps its saved class" in fine["class_edges"]



def test_tiles_draw_side_by_side_and_each_tile_once(world, monkeypatch):
    """A cold deep view asks for about fifty tiles; drawn one at a time
    they took 8 to 12 s. They are drawn RENDER_WORKERS at a time, and a
    tile's picture and ink asked for together are still drawn once."""
    import threading
    import time
    draw = map_tiles._draw
    calls, active, peak = [], [0], [0]
    guard = threading.Lock()

    def counted(source, view, bounds, options, **kwargs):
        with guard:
            calls.append((bounds["x"], bounds["y"]))
            active[0] += 1
            peak[0] = max(peak[0], active[0])
        time.sleep(0.05)
        try:
            return draw(source, view, bounds, options, **kwargs)
        finally:
            with guard:
                active[0] -= 1

    monkeypatch.setattr(map_tiles, "_draw", counted)
    monkeypatch.setattr(map_tiles, "_WORKERS", threading.BoundedSemaphore(3))
    jobs = [(x, y, geography) for x in range(4) for y in range(2) for geography in (False, True)]
    errors = []

    def ask(x, y, geography):
        try:
            map_tiles.render_tile(str(world), "relief", 1, x, y, geography=geography)
        except Exception as error:  # noqa: BLE001 - collected for the assert
            errors.append(error)

    # Every tile at once, against a full cache, so each drawing trims the
    # cache while others are still writing theirs.
    monkeypatch.setattr(map_tiles, "CACHE_BYTES", 1)
    threads = [threading.Thread(target=ask, args=job) for job in jobs]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert not errors, errors
    assert sorted(calls) == sorted({(x * 512, y * 512) for x, y, _ in jobs})
    assert 1 < peak[0] <= 3
    assert not map_tiles._DRAWING
    assert len(list((world / ".map-tiles").glob("*-relief-1-*.webp"))) == 8
    assert map_tiles.RENDER_WORKERS >= 1


@pytest.mark.parametrize('projection', ['equirectangular', 'equal-earth'])
def test_satellite_tiles_draw_water_without_ink_and_agree_at_their_seam(world, projection):
    """The Satellite look: no coast or lake ink, uncased rivers, and two
    overlapping deep-zoom tiles still agree where they overlap."""
    from world.presentation import save_presentation
    save_presentation(str(world), {'map_style': 'satellite'})
    before = hashlib.sha256((world / 'world_data.npz').read_bytes()).hexdigest()
    with map_tiles._LOCK:
        source = map_tiles._source(str(world), map_tiles.revision(str(world)))
        bounds = map_tiles.tile_bounds(2, 1, 1)
        options = {**_options(), 'projection': projection}
        left, geometry = map_tiles._draw(source, 'relief', bounds, options)
        right, _ = map_tiles._draw(source, 'relief', {**bounds, 'x': bounds['x'] + 256}, options)
    kinds = {path['kind'] for path in geometry['paths']}
    # Rivers are plain water (no cased "rivers" paths), and nothing inks the coast.
    assert 'water' in kinds and not kinds & {'coastline', 'lakes', 'rivers'}
    a, b = (np.asarray(Image.open(io.BytesIO(body)).convert('RGB')).astype(int)
            for body in (left, right))
    # Tiles carry a bleed of map_tiles.BLEED pixels each side; the overlap is
    # the left tile's right half against the right tile's left half.
    width = a.shape[1] - 256
    assert np.max(np.abs(a[:, 256:] - b[:, :width])) <= 1
    assert hashlib.sha256((world / 'world_data.npz').read_bytes()).hexdigest() == before


def test_tile_levels_follow_the_screen_to_the_deepest_zoom():
    """At every zoom up to street scale a tile pixel is no larger than a
    Retina screen pixel: no level is magnified on screen."""
    module = Path(__file__).parents[1] / "web/map-tiles.js"
    result = subprocess.run(["node", "-e", f"""
      const m = require({json.dumps(str(module))});
      const rows = [];
      for (const zoom of [1, 4, 16, 64, 1000, 14000]) for (const dpr of [1, 2]) {{
        const width = 1440 * zoom;
        const plate = {{left: 720 - width / 2, top: 450 - width / 4, width, height: width / 2}};
        const batch = m.visibleTiles({{plate, viewport: {{left: 0, top: 0, width: 1440, height: 900}},
          zoom, dpr, maxLevel: {map_tiles.MAX_LEVEL}}});
        rows.push({{zoom, dpr, level: batch.level, texture: batch.width / (width * dpr),
          tiles: batch.tiles.length}});
      }}
      process.stdout.write(JSON.stringify(rows));
    """], capture_output=True, text=True, check=True)
    for row in json.loads(result.stdout):
        assert row["texture"] >= 1, row
        # Never more than twice the screen's pixels, and a bounded batch.
        assert row["texture"] < 2.01 or row["level"] == 0, row
        assert row["tiles"] <= 60, row


def test_the_sign_field_keeps_every_cell_on_its_side():
    yy, xx = np.mgrid[:40, :80]
    cells = ((xx - 40) ** 2 + (yy - 20) ** 2 < 60) | ((xx == 10) & (yy == 10))
    cells[20, 40] = False  # a one-cell lake in the island
    sign = map_tiles._sign_field(cells)
    assert np.all((sign > 0) == cells)
    assert np.abs(sign).min() >= map_tiles.SIGN_MARGIN - 1e-6


@pytest.fixture
def drawn_world(tmp_path):
    """A round island the author drew as a filled polygon in a deep sea."""
    from types import SimpleNamespace
    from world.terrain_protection import polygon_mask
    root = tmp_path / "world_drawn"
    root.mkdir()
    rows, columns = 90, 180
    corners = [{"lat": 10 + 8 * np.sin(a), "lon": 20 + 8 * np.cos(a)}
               for a in np.linspace(0, 2 * np.pi, 24, endpoint=False)]
    grid = SimpleNamespace(h=rows, w=columns,
                           lat_deg=90 - (np.arange(rows) + .5) * 2.0,
                           lon_deg=-180 + (np.arange(columns) + .5) * 2.0)
    land = polygon_mask(grid, [(c["lat"], c["lon"]) for c in corners])
    elevation = np.where(land, 40.0, -4000.0).astype(np.float32)
    np.savez_compressed(root / "world_data.npz", elevation=elevation, land=land,
                        lake=np.zeros_like(land), salt_pan=np.zeros_like(land),
                        is_river=np.zeros_like(land), biome_id=np.where(land, 12, 0),
                        canopy=np.zeros_like(elevation))
    (root / "world_config.json").write_text(json.dumps({"width": columns, "height": rows}))
    (root / "world_summary.json").write_text('{}')
    (root / "hydrology_graph.json").write_text('{"river_reaches": []}')
    (root / "overrides.json").write_text(json.dumps({"elevation_nudges": [{
        "id": "isle", "mode": "stroke", "tool": "land", "fill": "polygon",
        "path": corners, "target_m": 40, "strength": 1.0, "radius_km": 50}]}))
    return root, corners


def _edge_distance(points, corners):
    """Distance of each point to the nearest edge of a closed polygon."""
    best = np.full(len(points), np.inf)
    for (x0, y0), (x1, y1) in zip(corners, np.roll(corners, -1, axis=0)):
        d = np.array([x1 - x0, y1 - y0])
        t = np.clip(((points - (x0, y0)) @ d) / (d @ d), 0, 1)
        best = np.minimum(best, np.hypot(*(points - (x0, y0) - t[:, None] * d).T))
    return best


def test_a_drawn_coast_is_the_line_the_author_drew(drawn_world):
    """Deep in, the coast's ink and the land's fill follow the drawn polygon,
    not the cells' staircase, and the sea beside it is the sea's colour."""
    root, corners = drawn_world
    level = 5  # 182 tile pixels a cell
    columns, rows = 2 ** (level + 1), 2 ** level
    lon, lat = 25.66, 15.66  # the island's north-eastern shore
    x, y = int((lon + 180) / 360 * columns), int((90 - lat) / 180 * rows)
    with map_tiles._LOCK:
        source = map_tiles._source(str(root), map_tiles.revision(str(root)))
        bounds = map_tiles.tile_bounds(level, x, y)
        png, vectors = map_tiles._draw(source, "relief", bounds, _options())
    polygon = np.array([((c["lon"] + 180) / 360 * bounds["width"] - bounds["x"],
                         (90 - c["lat"]) / 180 * bounds["height"] - bounds["y"])
                        for c in corners])
    coast = [p for p in vectors["paths"] if p["kind"] == "coastline"]
    assert coast
    points = np.array([[float(v) for v in token[1:].split(",")]
                       for path in coast for token in path["d"].split()])
    inside = (points[:, 0] > 0) & (points[:, 0] < 512) & (points[:, 1] > 0) & (points[:, 1] < 512)
    assert inside.sum() > 50
    # Within a tile pixel of the drawn edge (a cell is 182 pixels here).
    assert _edge_distance(points[inside], polygon).max() < 1.0
    # The fill agrees with the ink, and the sea a few pixels off the shore
    # is deep water's colour, not a glow: no pale ramp across the coast.
    from matplotlib.path import Path as Polygon
    image = _picture(png).astype(float)
    gx, gy = np.meshgrid(np.arange(512) + .5, np.arange(512) + .5)
    pixels = np.column_stack((gx.ravel(), gy.ravel()))
    distance = _edge_distance(pixels, polygon).reshape(512, 512)
    land = Polygon(polygon).contains_points(pixels).reshape(512, 512)
    sea_near = ~land & (distance > 2) & (distance < 6)
    sea_far = ~land & (distance > 60)
    assert sea_near.any() and sea_far.any()
    near, far = image[sea_near].mean(axis=0), image[sea_far].mean(axis=0)
    assert np.abs(near - far).max() < 12



@pytest.mark.parametrize("projection", ["equirectangular", "equal-earth"])
def test_ripple_lines_follow_the_coast_out_to_sea_each_fainter(world, projection):
    """Shallows: Ripple lines. Water lines run offshore, at a fixed pixel
    spacing from the tile's own drawn coast, each fainter than the last;
    every other look draws none."""
    def paths():
        out = []
        for x in range(4):
            out += json.loads(map_tiles.render_tile(str(world), "relief", 1, x, 0, geography=True,
                                                    projection=projection).read_text())["paths"]
        return out
    assert not any(p["kind"] == "ripples" for p in paths())
    (world / "presentation.json").write_text('{"shallows":"ripples"}')
    ripples = [p for p in paths() if p["kind"] == "ripples"]
    assert ripples
    opacities = sorted({p["opacity"] for p in ripples}, reverse=True)
    assert len(opacities) >= 2 and opacities[0] == map_tiles.RIPPLE_OPACITY
    assert all(a > b for a, b in zip(opacities, opacities[1:]))


def test_ripple_lines_run_beside_the_drawn_coast_at_deep_zoom(drawn_world):
    """Deep in, the first water line keeps its spacing from the edge the
    author drew, not from the cells' staircase."""
    root, corners = drawn_world
    (root / "presentation.json").write_text('{"shallows":"ripples"}')
    level = 5
    columns, rows = 2 ** (level + 1), 2 ** level
    lon, lat = 25.66, 15.66
    x, y = int((lon + 180) / 360 * columns), int((90 - lat) / 180 * rows)
    with map_tiles._LOCK:
        source = map_tiles._source(str(root), map_tiles.revision(str(root)))
        bounds = map_tiles.tile_bounds(level, x, y)
        _png, vectors = map_tiles._draw(source, "relief", bounds, _options())
    polygon = np.array([((c["lon"] + 180) / 360 * bounds["width"] - bounds["x"],
                         (90 - c["lat"]) / 180 * bounds["height"] - bounds["y"])
                        for c in corners])
    first = [p for p in vectors["paths"]
             if p["kind"] == "ripples" and p["opacity"] == map_tiles.RIPPLE_OPACITY]
    assert first
    points = np.array([[float(v) for v in token[1:].split(",")]
                       for path in first for token in path["d"].split()])
    inside = (points[:, 0] > 20) & (points[:, 0] < 492) & (points[:, 1] > 20) & (points[:, 1] < 492)
    assert inside.sum() > 30
    distance = _edge_distance(points[inside], polygon)
    assert abs(float(np.median(distance)) - map_tiles.RIPPLE_SPACING_PX) < 1.0
    assert distance.max() - distance.min() < 2.0


def test_native_ground_loads_without_courses_and_promotes_for_other_views(world, monkeypatch):
    from world import upsample
    from world.kept_answers import arrays_held

    (world / "presentation.json").write_text('{"rivers": false}')
    real_load = upsample.saved_river_reaches
    reads = []

    def courses(*args, **kwargs):
        reads.append(True)
        return real_load(*args, **kwargs)

    monkeypatch.setattr(upsample, "saved_river_reaches", courses)
    stamp = map_tiles.revision(str(world))
    bounds = map_tiles.tile_bounds(1, 1, 0)
    options = {**_options(), "rivers": False}
    path = map_tiles.render_tile(str(world), "relief", 1, 1, 0, expected_revision=stamp)
    source = map_tiles._SOURCES[(str(world.resolve()), stamp)]
    assert source.river_courses_ready is False
    assert reads == []
    assert arrays_held(str(world), map_tiles.GROUND_PARTS, parts=map_tiles.SOURCE_PARTS_VERSION)
    assert not arrays_held(str(world), map_tiles.SOURCE_PARTS, parts=map_tiles.SOURCE_PARTS_VERSION)
    before = path.read_bytes(), json.loads(path.with_suffix(".json").read_bytes())

    map_tiles.render_tile(str(world), "biomes", 1, 1, 0, rivers=True)
    assert map_tiles._SOURCES[(str(world.resolve()), stamp)] is source
    assert source.river_courses_ready is True
    assert reads == [True]
    assert arrays_held(str(world), map_tiles.SOURCE_PARTS, parts=map_tiles.SOURCE_PARTS_VERSION)
    assert map_tiles._draw(source, "relief", bounds, options) == before


def test_a_new_session_draws_its_tiles_from_the_kept_source_byte_for_byte(world, monkeypatch):
    """The tile source's drawn parts are kept on disk (world/kept_answers.py):
    a new session reads them back, and draws the same bytes."""
    def tiles():
        out = {}
        for view in ("relief", "biomes"):
            for x in range(4):
                path = map_tiles.render_tile(str(world), view, 1, x, 0)
                out[(view, x)] = (path.read_bytes(), path.with_suffix(".json").read_bytes())
        return out

    def new_session():
        map_tiles._SOURCES.clear()
        for path in (world / ".map-tiles").iterdir():
            path.unlink()

    built = tiles()
    assert map_tiles.keep_source(str(world))
    new_session()
    monkeypatch.setattr(map_tiles, "_drawn_parts",
                        lambda *_: pytest.fail("the kept source was drawn again"))
    assert tiles() == built
    with map_tiles._LOCK:
        source = map_tiles._source(str(world), map_tiles.revision(str(world)))
    assert source.courses and all(points.dtype == np.float64 for points, *_ in source.courses)

@pytest.mark.parametrize("projection", ["equal-earth", "mollweide", "robinson"])
def test_curved_limb_matches_the_sheet_on_both_sides_of_a_tile_edge(projection):
    from world.presentation import inverse_fraction, project_image
    from world.projection import soften_limb
    solid = Image.new("RGB", (512, 256), (83, 111, 122))
    whole = np.asarray(project_image(solid, projection, width=512))
    height, width = whole.shape[:2]
    assert np.count_nonzero((whole[..., 3] > 0) & (whole[..., 3] < 255)) >= height
    for top, bottom in [(0, height // 2 + 2), (height // 2 - 2, height)]:
        fx = (np.arange(width) + .5) / width
        fy = (np.arange(top, bottom) + .5) / height
        _, _, valid = inverse_fraction(projection, fx[None, :], fy[:, None])
        tile = np.zeros((bottom - top, width, 4), dtype=np.uint8)
        tile[valid] = (83, 111, 122, 255)
        soften_limb(tile, projection, (width, height), (0, top))
        assert np.array_equal(tile, whole[top:bottom])


def test_a_drawn_shore_only_shows_biomes_from_its_side():
    from types import SimpleNamespace
    field = np.tile(np.array([0, 1, 2, 8, 9, 9, 9, 9]), (6, 1))
    water = field < 3
    source = SimpleNamespace(biome_id=field, columns=8, class_edges={})
    sx, sy = np.meshgrid(np.arange(8), np.arange(6))
    categorical = lambda a: a[sy, sx]
    land = ~water.copy()
    land[2, 2] = True
    land[3, 3] = False
    drawn = map_tiles._coastal_biomes(source, field.copy(), land, ~water, sx, sy, 9., categorical)
    assert set(np.unique(drawn[land])) <= {8, 9}
    assert set(np.unique(drawn[~land])) <= {0, 1, 2}
    assert np.array_equal(drawn[land == ~water], field[land == ~water])


def test_vector_ink_is_clipped_only_on_tiles_crossing_the_limb():
    inner = map_tiles.tile_bounds(2, 3, 1)
    assert map_tiles._limb_clip("equal-earth", inner) is None
    outer = map_tiles.tile_bounds(2, 0, 0)
    assert map_tiles._limb_clip("equirectangular", outer) is None
    clip = map_tiles._limb_clip("equal-earth", outer)
    assert clip.startswith("polygon(") and clip.endswith(")")
    for pair in clip[8:-1].split(","):
        x, y = (float(value.rstrip("%")) for value in pair.split())
        assert 0 <= x <= 100 and 0 <= y <= 100


@pytest.mark.parametrize("projection", ["equirectangular", "equal-earth"])
def test_relief_raster_keeps_only_unchanged_sampled_footprints(world, monkeypatch, projection):
    from world import render

    draw = render.render_relief
    calls = []

    def counted(*args, **kwargs):
        calls.append(True)
        return draw(*args, **kwargs)

    monkeypatch.setattr(render, "render_relief", counted)
    directory = str(world)

    def tile(column, *, geography=False):
        return map_tiles.render_tile(directory, "relief", 1, column, 0,
                                     projection=projection, geography=geography)

    before_stamp = map_tiles.revision(directory, "relief")
    old_west = tile(1)
    old_east = tile(2)
    expected_east = old_east.read_bytes()
    old_geography = tile(2, geography=True)
    expected_geography = old_geography.read_bytes()
    old_geography.write_text('{"stale":true}')
    assert len(calls) == 2

    archive = world / "world_data.npz"
    with np.load(archive, allow_pickle=False) as held:
        fields = dict(held.items())
    fields["elevation"][18:21, 36:39] += 490
    np.savez_compressed(archive, **fields)
    with pytest.raises(map_tiles.StaleTileRevision):
        map_tiles.render_tile(directory, "relief", 1, 2, 0, expected_revision=before_stamp,
                             projection=projection)
    new_west = tile(1)
    new_east = tile(2)
    assert new_west.read_bytes() != old_west.read_bytes()
    assert new_east != old_east and new_east.read_bytes() == expected_east
    assert len(calls) == 3

    # The cold drawing at the new revision must produce identical terrain bytes
    # and geography. A corrupt prior raster cannot be carried to the next one.
    assert tile(2, geography=True).read_bytes() == expected_geography
    new_east.write_bytes(b"damaged tile")
    (world / "world_summary.json").write_text('{"changed":true}')
    repaired = tile(2)
    assert repaired.read_bytes() == expected_east
    assert tile(2, geography=True).read_bytes() == expected_geography
    assert len(calls) == 4

    # A malformed footprint receipt is also just a cold render.
    receipt = repaired.with_name(repaired.name.split("-", 1)[1] + ".footprint")
    receipt.write_text("[]")
    (world / "world_summary.json").write_text('{"changed":false}')
    assert tile(2).read_bytes() == expected_east
    assert len(calls) == 5


def test_render_workers_use_installed_ram_without_sysconf(monkeypatch):
    from world import plate_memory

    monkeypatch.delattr(map_tiles.os, "sysconf", raising=False)
    monkeypatch.setattr(map_tiles.os, "cpu_count", lambda: 16)
    for gib, expected in ((4, 1), (16, 4), (0, 2)):
        monkeypatch.setattr(plate_memory, "machine_memory", lambda: (0, gib * 2**30))
        assert map_tiles._render_workers() == expected


def test_the_tile_cache_is_trimmed_now_and_then_not_after_every_tile(monkeypatch, tmp_path):
    """A zoom draws twenty tiles; listing the cache after each, under the lock
    every request takes, queued them behind each other (GPU1, 6 Dec 2026)."""
    calls = []
    monkeypatch.setattr(map_tiles, "_trim", lambda cache_dir: calls.append(cache_dir))
    monkeypatch.setattr(map_tiles, "_TRIMMED", {})
    clock = [100.0]
    monkeypatch.setattr(map_tiles.time, "monotonic", lambda: clock[0])
    for _ in range(20):
        map_tiles._trim_now_and_then(tmp_path)
    assert calls == [tmp_path]
    clock[0] += map_tiles.TRIM_EVERY_S
    map_tiles._trim_now_and_then(tmp_path)
    map_tiles._trim_now_and_then(tmp_path / "other")
    assert calls == [tmp_path, tmp_path, tmp_path / "other"]
    # Never while another trim runs; and never under the lock requests take.
    with map_tiles._TRIMMING:
        clock[0] += map_tiles.TRIM_EVERY_S
        map_tiles._trim_now_and_then(tmp_path)
    assert len(calls) == 3


def test_a_kept_tile_another_request_reads_does_not_stop_the_trim(monkeypatch, tmp_path):
    """Windows refuses to delete an open file: the refusal went on to the
    request that had just drawn its own tile, which was then not served."""
    import os
    old, reading = [tmp_path / f"{'a' * 24}-relief-1-{n}-0-{'b' * 12}{map_tiles.TILE_SUFFIX}" for n in (0, 1)]
    legacy = tmp_path / f"{'a' * 24}-relief-1-2-0-{'b' * 12}.png"
    for path in (old, reading, legacy):
        path.write_bytes(b"x" * 100)
        os.utime(path, (1, 1))
    unlink = type(old).unlink

    def refused(path, missing_ok=False):
        if path in (reading, legacy):
            raise PermissionError(32, "being used by another process", str(path))
        unlink(path, missing_ok=missing_ok)
    monkeypatch.setattr(type(old), "unlink", refused)
    monkeypatch.setattr(map_tiles, "cache_budget", lambda _cache: 0)
    map_tiles._trim(tmp_path)
    assert reading.exists() and legacy.exists() and not old.exists()


def test_mountain_slopes_keep_short_ridges_at_every_orientation():
    from types import SimpleNamespace

    y, x = np.mgrid[:96, :96]
    grid = SimpleNamespace(dlon_km=1., dlat_km=1.)
    land = np.ones(x.shape, dtype=bool)
    gains = []
    for angle in np.deg2rad([0, 45, 90, 135]):
        phase = (x * np.cos(angle) + y * np.sin(angle)) * (np.pi / 2)
        z = 1000 * np.sin(phase)
        east, south = map_tiles._side_slopes(z, z, land, grid)
        inside = np.s_[4:-4, 4:-4]
        power = np.mean((east**2 + south**2)[inside])
        gains.append(power / np.mean(((np.pi / 2) * np.cos(phase[inside]))**2))
    assert max(gains) / min(gains) < 1.1
    assert min(gains) > .65


def test_relief_tile_uses_the_physical_length_of_a_longitude_pixel(world, monkeypatch):
    src = map_tiles._source(str(world), map_tiles.revision(str(world)))
    bounds = map_tiles.tile_bounds(3, 3, 1)
    read = map_tiles._side_slopes
    widths = []
    def capture(land_z, sea_z, land, grid):
        widths.append((grid.dlon_km[:, 0].copy(), grid.lat_deg.copy()))
        return read(land_z, sea_z, land, grid)
    monkeypatch.setattr(map_tiles, "_side_slopes", capture)
    map_tiles._draw(src, "relief", bounds, _options())
    km, lat = widths[0]
    np.testing.assert_allclose(km, np.cos(np.deg2rad(lat)) * 2 * np.pi * src.radius_km / bounds["width"])


# ZM1 (2026-12-12): up close (Real Earth at 49.5 N 125.5 W, the deepest
# zoom) class edges drawn bilinear between cell centres were ruler-straight
# along a row of cells, an X across a checkerboard and a block where land
# was drawn over cells saved as sea. They are drawn as the coast is.

def _close_up(field, per_cell=48, seed_columns=None, lake=None, cell_lake=None):
    rows, columns = field.shape
    sx, sy = np.meshgrid(2 + np.arange((columns - 4) * per_cell) / per_cell,
                         2 + np.arange((rows - 4) * per_cell) / per_cell)
    nearest = map_tiles._sample_points(field, sx, sy, nearest=True)
    land = np.ones(sx.shape, dtype=bool)
    sampler = map_tiles._curved_class_sampler(sx, sy, seed_columns or columns, float(per_cell))
    assert sampler is not None
    drawn = map_tiles._smoothed_classes(field, np.ones(field.shape, dtype=bool), nearest, land,
                                        sampler, cell_lake=cell_lake, lake=lake)
    return drawn, nearest


def _longest_straight_run(drawn):
    """The longest run of pixels along which the class changes from one row
    (or column) to the next at the same place."""
    longest = 0
    for a in (drawn, drawn.T):
        changes = a[1:] != a[:-1]
        for row in changes:
            run = 0
            for flag in row:
                run = run + 1 if flag else 0
                longest = max(longest, run)
    return longest


def test_close_up_class_edges_are_curves_through_every_centre():
    field = np.full((14, 20), 3, dtype=np.int16)
    field[7:] = 7                       # a long straight row of cells
    field[2:6, 10:14] = np.indices((4, 4)).sum(axis=0) % 2 * 9 + 3   # a checkerboard
    drawn, nearest = _close_up(field)
    # Every cell centre keeps its saved class, and no class is invented.
    assert np.array_equal(drawn[::48, ::48], field[2:12, 2:18])
    assert set(np.unique(drawn)) <= set(np.unique(field))
    # Bilinear drew the row's edge as one straight line across 16 cells;
    # here no edge runs straight for even half a cell.
    assert _longest_straight_run(nearest) >= 16 * 48
    assert _longest_straight_run(drawn) < 24


def test_close_up_class_edges_meet_across_tiles():
    """The sampler reads a window of cells round its own points: two halves
    of a picture draw exactly what the whole does."""
    rng = np.random.default_rng(3)
    field = rng.choice(np.array([3, 7, 12], dtype=np.int16), size=(16, 40))
    sx, sy = np.meshgrid(np.arange(4.0, 30.0, 1 / 16), np.arange(4.0, 12.0, 1 / 16))
    ones = np.ones(field.shape, dtype=bool)

    def draw(x, y):
        nearest = map_tiles._sample_points(field, x, y, nearest=True)
        sampler = map_tiles._curved_class_sampler(x, y, field.shape[1], 16.0)
        return map_tiles._smoothed_classes(field, ones, nearest, np.ones(x.shape, bool), sampler,
                                           values=np.unique(field))

    whole = draw(sx, sy)
    mid = sx.shape[1] // 2
    halves = np.concatenate((draw(sx[:, :mid], sy[:, :mid]), draw(sx[:, mid:], sy[:, mid:])), axis=1)
    assert np.array_equal(whole, halves)


def test_a_lakes_class_stays_inside_its_drawn_shore():
    field = np.full((12, 16), 5, dtype=np.int16)
    field[4:8, 5:11] = 3              # the lake's class
    cell_lake = field == 3
    per_cell = 32
    sx, sy = np.meshgrid(2 + np.arange(12 * per_cell) / per_cell,
                         2 + np.arange(8 * per_cell) / per_cell)
    # The drawn shore: a fractal edge of its own, as the tiles draw lakes.
    lake = map_tiles._edge_reader(sx, sy, field.shape[1], float(per_cell),
                                  lambda a: map_tiles._sample_points(a, sx, sy))(
        map_tiles._sign_field(cell_lake, wrap=False)) > 0
    drawn, _nearest = _close_up(field, per_cell=per_cell, lake=lake, cell_lake=cell_lake)
    assert np.all(drawn[lake] == 3) and not np.any(drawn[~lake] == 3)


def test_close_up_class_edges_start_past_a_few_pixels_a_cell():
    from types import SimpleNamespace
    source = SimpleNamespace(cfg=SimpleNamespace(seed=1), columns=40)
    x, y = np.meshgrid(np.arange(4.0, 8.0, 0.25), np.arange(4.0, 8.0, 0.25))
    assert getattr(map_tiles._edge_class_sampler(x, y, source, 2.0), "window", None) is None
    assert map_tiles._edge_class_sampler(x, y, source, map_tiles.CURVED_CLASSES_FROM).window


def _lake_bits(water):
    """Pack a (16h, 16w) bool water map into observed_earth's (4, h, w) bits."""
    rows, columns = water.shape[0] // 16, water.shape[1] // 16
    bits = np.zeros((4, rows, columns), dtype=np.uint64)
    r, c = np.nonzero(water)
    offset = (r % 16) * 16 + c % 16
    np.bitwise_or.at(bits, (offset // 64, r // 16, c // 16),
                     np.left_shift(np.uint64(1), (offset % 64).astype(np.uint64)))
    return bits


def test_measured_lake_shores_are_curves_not_squares_of_bits_at_mid_zoom():
    # ZM1b: Observed Earth's lakes read their sixteenth-of-a-cell bits
    # nearest, so a lake a few bits wide was a staircase of rectangles.
    from world.observed_earth import sample_shoreline
    water = np.zeros((16 * 6, 16 * 12), dtype=bool)
    water[30:62, 40:46] = True      # a lake six bits wide, a long rectangle
    water[40:46, 46:70] = True      # and its arm
    bits = _lake_bits(water)
    scale = 91.0
    sx, sy = np.meshgrid(np.arange(1.0, 5.5, 1 / scale), np.arange(1.0, 4.5, 1 / scale))
    assert map_tiles._observed_lake_sign(bits, sx, sy, 16.0) is None
    sign = map_tiles._observed_lake_sign(bits, sx, sy, scale)
    nearest = sample_shoreline(bits, sx, sy)
    # Every bit's centre keeps its side; the shore is still the lake's.
    ux, uy = (sx + 0.5) * 16 - 0.5, (sy + 0.5) * 16 - 0.5
    centres = (np.abs(ux - np.rint(ux)) < 0.02) & (np.abs(uy - np.rint(uy)) < 0.02)
    assert np.array_equal((sign > 0)[centres], nearest[centres])
    assert abs((sign > 0).mean() - nearest.mean()) < 0.2 * nearest.mean()
    # The lake's long side is no longer one column of pixels from end to end.
    rows = (uy[:, 0] > 33) & (uy[:, 0] < 58)
    edge = np.argmax(sign[rows] > 0, axis=1)
    assert len(set(edge.tolist())) > 2
    # Tiles meet exactly: a point reads the same in any window round it.
    part = map_tiles._observed_lake_sign(bits, sx[:120, :150], sy[:120, :150], scale)
    np.testing.assert_array_equal(part, sign[:120, :150])


def test_a_hidden_measured_lake_leaves_its_neighbours_curved_shores():
    # ZM1c: the profile's visible lakes were cut by the nearest cell, a
    # ruler-straight edge across a lake drawn with curved shores.
    water = np.zeros((16 * 4, 16 * 6), dtype=bool)
    water[20:44, 18:46] = True                     # one lake in cells 1-2 x 1-2
    water[20:44, 50:62] = True                     # a second lake in column 3
    bits = _lake_bits(water)
    keep = np.zeros((4, 6), dtype=bool)
    keep[1:3, 1:3] = True                          # only the first is shown
    scale = 91.0
    sx, sy = np.meshgrid(np.arange(0.5, 4.5, 1 / scale), np.arange(0.5, 3.5, 1 / scale))
    every = map_tiles._observed_lake_sign(bits, sx, sy, scale)
    shown = map_tiles._observed_lake_sign(bits, sx, sy, scale, keep=keep)
    second = (sx > 2.8) & (sx < 3.2) & (sy > 1.0) & (sy < 2.0)
    assert np.all(every[second] > 0) and np.all(shown[second] <= 0)
    first = (sx > 1.0) & (sx < 2.0) & (sy > 1.0) & (sy < 2.0)
    np.testing.assert_array_equal(shown[first] > 0, every[first] > 0)
    # Its shore is the curve, not a cell side: the east shore wanders.
    rows = (sy[:, 0] > 1.2) & (sy[:, 0] < 2.0)
    east = shown.shape[1] - 1 - np.argmax((shown[rows] > 0)[:, ::-1], axis=1)
    assert len(set(east.tolist())) > 2


def test_a_height_packs_sea_floor_eases_into_the_open_sea_it_lacks():
    # ZM1c: the pack keeps only one-degree blocks with land, so its sea
    # floor stopped on a whole degree beside the open sea's.
    from world.earth_heights import BLOCK_COLUMNS, BLOCK_ROWS, Pack
    pack = Pack.__new__(Pack)
    pack.present = np.zeros((BLOCK_ROWS, BLOCK_COLUMNS), dtype=bool)
    pack.present[40, 50] = pack.present[40, 51] = True    # 49-51 N, 130-128 W
    lat = np.full(9, 49.5)
    lon = np.array([-129.99, -129.75, -129.5, -129.0, -128.5, -128.25, -128.01, -130.2, -128.0 + 1e-9])
    reach = pack.reach(lon, lat, 0.5)
    assert reach[0] < 0.01 and reach[6] < 0.01              # at the open sea's side
    assert reach[2] == 1.0 and reach[3] == 1.0 and reach[4] == 1.0
    assert 0 < reach[1] < 1 and 0 < reach[5] < 1
    assert reach[7] == 0.0 and reach[8] == 0.0              # inside a missing block
    np.testing.assert_array_equal(reach, pack.reach(lon + 360.0, lat, 0.5))


def test_curved_classes_prepare_one_cubic_lookup_per_window(monkeypatch):
    calls = []
    cubic = map_tiles._coastline.cubic_sampler

    def prepare(shape, *args, **kwargs):
        calls.append(shape)
        return cubic(shape, *args, **kwargs)

    monkeypatch.setattr(map_tiles._coastline, "cubic_sampler", prepare)
    yy, xx = np.mgrid[:8, :12]
    read = map_tiles._curved_class_sampler(xx / 8, yy / 8, 16, 12)
    classes = read.window(np.arange(96).reshape(6, 16) % 3)
    scores = [read(classes == i) for i in range(3)]
    assert len(calls) == 1
    assert all(np.isfinite(score).all() for score in scores)


def test_changing_layers_reuses_ground_but_a_neighbour_samples_its_own(world, monkeypatch):
    from world import seafloor_detail
    calls = []
    original = seafloor_detail.draw

    def sample(*args, **kwargs):
        calls.append(True)
        return original(*args, **kwargs)

    monkeypatch.setattr(seafloor_detail, "draw", sample)
    root = str(world)
    first = map_tiles.render_tile(root, "relief", 4, 2, 2).read_bytes()
    map_tiles.render_tile(root, "biomes", 4, 2, 2)
    assert len(calls) == 1
    for x in (3, 4, 2):
        plan = map_tiles.tile_plan(root, "relief", 4, x, 2)
        map_tiles.draw_planned(plan)
    assert len(calls) == 4
    assert plan.png_path.read_bytes() == first


def test_rectangular_relief_bounds_equal_the_same_points_sampled_individually():
    rng = np.random.default_rng(42)
    field = rng.normal(size=(17, 31)).astype(np.float32)
    x, y = np.meshgrid(np.linspace(-2, 3, 137), np.linspace(-1, 4, 94))
    values = rng.normal(size=x.shape).astype(np.float32)
    expected = map_tiles._within_cells(values, field, x, y)
    np.testing.assert_array_equal(map_tiles._within_cells(values, field, x[:1], y[:, :1]), expected)


def test_tiles_are_kept_as_lossy_webp(world, monkeypatch):
    """A tenth of a PNG's bytes (perf review P4, Dec 2026); an opaque tile
    drops its alpha plane."""
    monkeypatch.setattr(map_tiles, "WEBP_QUALITY", 90)
    path = map_tiles.render_tile(str(world), "relief", 2, 1, 1)
    assert path.suffix == ".webp" and path.read_bytes()[8:12] == b"WEBP"
    with Image.open(path) as image:
        assert image.format == "WEBP" and image.mode == "RGB"
    picture = Image.new("RGBA", (8, 8), (10, 20, 30, 0))
    with Image.open(io.BytesIO(map_tiles.encode_tile(picture))) as image:
        assert image.mode == "RGBA"


def test_the_tile_cache_evicts_the_least_recently_used_tile(tmp_path, monkeypatch):
    """The cache was first-in-first-out by write time: the opening view,
    drawn first and used at every open, went first. A served tile is touched."""
    import os
    cache = tmp_path / ".map-tiles"
    cache.mkdir()
    stamp = "0" * 24
    names = {age: f"{stamp}-relief-2-{age}-0-{'a' * 12}" for age in (1, 2, 3)}
    old = time.time() - 3600
    for age, name in names.items():
        for suffix in (".webp", ".json"):
            path = cache / f"{name}{suffix}"
            path.write_bytes(b"x" * 100)
            os.utime(path, (old + age, old + age))
    legacy = cache / f"{stamp}-relief-2-9-0-{'b' * 12}.png"
    legacy.write_bytes(b"x")
    os.utime(legacy, (old, old))
    keep = cache / "hd-region.png"
    keep.write_bytes(b"x")
    os.utime(keep, (old + 10, old + 10))
    # The first drawn tile is used again: it is now the most recent.
    map_tiles.touch_tile(cache / f"{names[1]}.webp", cache / f"{names[1]}.json")
    monkeypatch.setattr(map_tiles, "cache_budget", lambda _cache: 450)
    map_tiles._trim(cache)
    left = sorted(path.name for path in cache.iterdir())
    assert not legacy.exists() and keep.exists()
    # Tile 2 (least recently used) went whole, picture and ink together.
    assert not any(names[2] in name for name in left)
    assert sum(names[1] in name for name in left) == 2
    assert sum(names[3] in name for name in left) == 2


def test_the_tile_cache_budget_scales_with_the_world_and_the_disk(tmp_path, monkeypatch):
    import shutil
    from types import SimpleNamespace
    cache = tmp_path / ".map-tiles"
    cache.mkdir()
    monkeypatch.setattr(shutil, "disk_usage", lambda _path: SimpleNamespace(free=500 * 2**30))
    assert map_tiles.cache_budget(cache) == map_tiles.CACHE_BYTES
    with (tmp_path / "world_data.npz").open("wb") as data:
        data.truncate(600 * 2**20)
    assert map_tiles.cache_budget(cache) == 600 * 2**20
    with (tmp_path / "world_data.npz").open("wb") as data:
        data.truncate(5 * 2**30)
    assert map_tiles.cache_budget(cache) == map_tiles.CACHE_CEILING
    monkeypatch.setattr(shutil, "disk_usage", lambda _path: SimpleNamespace(free=2 * 2**30))
    assert map_tiles.cache_budget(cache) == int(2 * 2**30 * map_tiles.CACHE_FREE_SHARE)


def test_a_retina_zoom_is_drawn_for_fewer_pixels_until_the_map_rests():
    """At devicePixelRatio 2 a zoom step asked for four times the tiles
    (perf review P5): drawn for QUICK_DPR while it moves, refined to the
    screen's own pixels once it rests (web/map-detail.js), pans at that zoom
    included. A bundle's picture keeps its own type (WebP, or PNG)."""
    module = Path(__file__).parents[1] / "web/map-tiles.js"
    script = """
      const {create, visibleTiles} = require(process.argv[1]);
      function element() {
        return {style: {}, dataset: {}, childNodes: [], classList: {toggle() {}, contains: () => false},
          setAttribute() {}, append() {}, appendChild() {}, replaceChildren() {},
          cloneNode: element, replaceWith() {}, querySelectorAll: () => [], remove() {}};
      }
      const frame = {left: 0, top: 0, width: 1400, height: 700};
      const viewport = {left: 0, top: 0, width: 1400, height: 800};
      const image = Object.assign(element(), {offsetLeft: 0, offsetTop: 0, offsetWidth: 1400,
        offsetHeight: 700, complete: true, naturalWidth: 1400, naturalHeight: 700,
        currentSrc: '/sheet', getBoundingClientRect: () => frame});
      const stage = Object.assign(element(), {getBoundingClientRect: () => viewport});
      const port = {...element(), getBoundingClientRect: () => viewport};
      const state = {mapZoom: 1};
      const callbacks = {}, sheet = element();
      stage.querySelector = () => sheet;
      let nextId = 0;
      const timers = new Map();
      const doc = {defaultView: {CSS: {supports: () => false},
          setTimeout: fn => { timers.set(++nextId, fn); return nextId; },
          clearTimeout: id => timers.delete(id)}, dispatchEvent() {},
        getElementById: id => id === 'map-viewport' ? port : stage,
        createElement: () => Object.assign(element(), {decode: async () => {}}),
        createElementNS: element, addEventListener(id, fn) { callbacks[id] = fn; }, removeEventListener() {}};
      const view = {id: 'relief', layout: 'world-map', resolution: {
        tiles: {endpoint: '/tile', revision: 'r', max_level: 8, bundle: true},
        source_dimensions: {width: 720, height: 360}}};
      const ink = JSON.stringify({paths: [], bleed: 2});
      const types = [];
      let levels = [];
      const noop = () => {};
      const painter = create({document: doc, state, elements: {activeMapImg: image},
        mapGeometry: {geoRect: box => box}, projection: {centreLongitude: () => 0, activeId: () => 'equirectangular'},
        currentMapView: () => view,
        fetch: async url => {
          levels.push(Number(new URL(url, 'http://x').searchParams.get('level')));
          const picture = levels.length % 2 ? [0x52, 0x49, 0x46, 0x46] : [0x89, 0x50, 0x4e, 0x47];
          const blob = new Blob([new Uint8Array([0, 0, 0, ink.length]), ink, new Uint8Array(picture)]);
          return {ok: true, status: 200, url: 'http://x' + url, blob: async () => blob};
        },
        URL: {createObjectURL: blob => { types.push(blob.type); return 'blob:tile'; }, revokeObjectURL: noop},
        AbortController, selection: () => 'auto', devicePixelRatio: () => 2, mapViewUrl: () => '/sheet',
        setStatus: noop, hideStatusSoon: noop, updateResolutionBadge: noop, updateDrawingActions: noop,
        originalScale: () => 1});
      const take = () => { const seen = [...new Set(levels)]; const n = levels.length; levels = []; return [seen, n]; };
      (async () => {
        const full = visibleTiles({plate: frame, viewport, zoom: 1, dpr: 2});
        await painter.render(view);
        const opened = take(), openedRefine = painter.refineWanted();
        const assert = require('node:assert/strict');
        const move = callbacks['cartovox:map-moved'];
        move();
        assert.ok(!image.style.filter); // Panning at the same scale.
        state.mapZoom = 1.25;
        move();
        assert.equal(image.style.filter, 'none');
        assert.equal(sheet.style.filter, 'none');
        state.mapZoom = 1.5;
        move();
        assert.equal(timers.size, 1);
        [...timers.values()][0]();
        assert.equal(image.style.filter, '');
        assert.equal(sheet.style.filter, '');
        frame.width = 2100; frame.height = 1050;
        await painter.render(view);
        const zoomed = take(), zoomedRefine = painter.refineWanted();
        // At rest: the screen's own level.
        painter.settle();
        await painter.render(view);
        const rested = take(), restedRefine = painter.refineWanted();
        image.style.filter = 'contrast(2)';
        state.mapZoom = 1.75;
        move();
        assert.equal(sheet.style.filter, 'none');
        painter.dispose();
        assert.equal(image.style.filter, 'contrast(2)');
        assert.equal(sheet.style.filter, '');
        assert.equal(timers.size, 0);
        console.log(JSON.stringify({full: [full.level, full.tiles.length], opened, openedRefine,
          zoomed, zoomedRefine, rested, restedRefine, types: [...new Set(types)].sort()}));
      })().catch(error => { console.error(error); process.exit(1); });
    """
    result = subprocess.run(["node", "-e", script, str(module)], capture_output=True, text=True, check=True)
    assert json.loads(result.stdout) == {
        # Opened afresh: the screen's level at once.
        "full": [2, 32], "opened": [[2], 32], "openedRefine": False,
        # A new zoom: QUICK_DPR's level, here the opening's tiles, held.
        "zoomed": [[], 0], "zoomedRefine": True,
        "rested": [[3], 77], "restedRefine": False,
        "types": ["image/png", "image/webp"]}


def test_a_reopened_sculpted_world_relights_only_the_affected_window(world, monkeypatch):
    from world import relief_light

    def load():
        return map_tiles._source(str(world), map_tiles.revision(str(world)))

    previous = load()
    path = world / "world_data.npz"
    with np.load(path) as source:
        fields = dict(source)
    fields["elevation"][21, 19] += 400.
    np.savez_compressed(path, **fields)
    sizes = []
    full = relief_light.cell_terms

    def measured(z, *args):
        sizes.append(z.size)
        return full(z, *args)

    monkeypatch.setattr(relief_light, "cell_terms", measured)
    updated = load()
    assert len(sizes) == 1 and sizes[0] < fields["land"].size // 4
    assert not np.array_equal(previous.light["ambient"], updated.light["ambient"])
    map_tiles._SOURCES.clear()
    cold = load()
    for key in cold.light:
        np.testing.assert_array_equal(updated.light[key], cold.light[key])


def test_unsampled_relief_keeps_only_the_unedited_window(world, monkeypatch):
    """An unchanged coast skips sampling. A changed river still gets fresh ink."""
    directory = str(world)

    def pair(col):
        return tuple(map_tiles.render_tile(directory, 'relief', 3, col, 3,
                                            geography=ink).read_bytes() for ink in (False, True))

    west, east = pair(1), pair(8)
    archive = world / 'world_data.npz'
    with np.load(archive, allow_pickle=False) as held:
        fields = dict(held.items())
    fields['elevation'][19:22, 7:10] += 300
    np.savez_compressed(archive, **fields)
    draw = map_tiles._draw
    calls = []

    def counted(*args, **kwargs):
        calls.append(args[2]['x'])
        return draw(*args, **kwargs)

    monkeypatch.setattr(map_tiles, '_draw', counted)
    assert pair(8) == east
    assert not calls
    assert pair(1) != west
    assert calls == [map_tiles.TILE_SIZE]

    pair(0)
    # The next revision changes a neighbouring column across the seam.
    # The halo must invalidate the edge but spare the opposite hemisphere.
    calls.clear()
    fields['canopy'][20, -1] = .5
    np.savez_compressed(archive, **fields)

    def new_river(paths, *_args):
        paths.append({'kind': 'rivers', 'd': 'M5,5 L10,10'})

    monkeypatch.setattr(map_tiles, 'river_paths', new_river)
    image, ink = pair(8)
    assert image == east[0]
    assert json.loads(ink)['paths'][-1]['d'] == 'M5,5 L10,10'
    assert not calls
    changed = pair(0)
    assert calls == [0]
    # A cold render of that revision must agree down to the encoded bytes.
    import shutil
    shutil.rmtree(world / '.map-tiles')
    assert pair(0) == changed
    assert pair(8) == (image, ink)

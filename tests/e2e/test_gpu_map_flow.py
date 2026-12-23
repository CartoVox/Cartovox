"""Exercise both real renderers. Set ATLAS_REQUIRE_GPU_MAP=1 on a GPU runner."""
import io
import os

import numpy as np
from PIL import Image
import pytest

from tests.e2e.test_map_sharpness_flow import READY

pytestmark = pytest.mark.e2e


def _choose(page, value):
    page.evaluate("atlasAppSettingsSurface.open('performance')")
    line = page.locator('#settings-map-renderer')
    assert line.inner_text().strip()
    assert line.evaluate('el => el.scrollWidth <= el.clientWidth + 1')
    page.locator(f'#settings-gpu-map input[value="{value}"]').check()
    page.keyboard.press("Escape")
    assert page.evaluate("atlasAppSettings.get().workspace.gpuMap") == value


def _ground(page):
    page.wait_for_function(READY, timeout=90_000)
    png = page.locator('.map-sharp-layer').screenshot()
    return np.asarray(Image.open(io.BytesIO(png)).convert("RGB"), dtype=float)


def test_natural_relief_switch_keeps_ground_and_ink(atlas_page):
    page = atlas_page.page
    atlas_page.failures.ignore_navigation_aborts = True
    page.evaluate("localStorage.setItem('cartovox.mapSharpen', 'off')")
    _choose(page, 'on')
    atlas_page.open_fixture_world()
    actual = _ground(page)
    gpu = page.locator('.map-gpu-ground')
    using_gpu = bool(gpu.count())
    if os.environ.get("ATLAS_REQUIRE_GPU_MAP") == "1":
        assert using_gpu
    if using_gpu:
        assert page.evaluate("AtlasMapGpu.active()") == "gpu"
        assert float(gpu.get_attribute('data-sample-ms')) <= 40
        assert not page.locator('[data-map-tile-picture]').count()
    else:
        # A missing or slow context must leave a complete picture.
        assert page.locator('[data-map-tile-picture]').count()
    # Each ground tile has an SVG for river ink. Coasts in GPU mode
    # are in the shader, and the small fixture has no major rivers.
    assert page.locator('.map-sharp-tile > svg').count() == page.evaluate('state.mapViewportDrawing.tiles')
    _choose(page, 'off')
    expected = _ground(page)
    assert not gpu.count()
    assert page.evaluate("AtlasMapGpu.active()") == "off"
    delta = abs(actual - expected)
    print('Natural relief', 'WebGL' if using_gpu else 'fallback', 'mean / p95',
          delta.mean(), np.percentile(delta, 95))
    assert delta.mean() < 8
    assert np.percentile(delta, 95) < 30
    _choose(page, 'on')
    page.wait_for_function(READY, timeout=90_000)
    assert bool(gpu.count()) == using_gpu
    page.evaluate("atlasAppSettings.set({appearance:{theme:'cartovox-dark',motion:'reduced'}})")
    page.evaluate("performance.clearResourceTimings()")
    # At a shallow zoom the ordinary stylesheet still casts the preview's
    # plate-sized shadow. Suspend just the blur until the camera rests.
    assert page.evaluate("""() => {
      state.mapZoom = 1.5;
      updateMapTransform();
      const image = document.querySelector('#active-map-img');
      return getComputedStyle(image).filter === 'none' && image.clientWidth > 0;
    }""")
    page.wait_for_function("""() => {
      const image = document.querySelector('#active-map-img');
      return !image.style.filter && getComputedStyle(image).filter.includes('drop-shadow');
    }""")
    page.evaluate('state.mapZoom = 4; state.mapPan.x += 150; updateMapTransform()')
    page.wait_for_function(READY, timeout=90_000)
    if using_gpu and not gpu.count():
        # A renderer whose first sample was borderline (>= 3 ms) is timed
        # again on its first large view and may hand back to pictures for the
        # session (headless Chromium on Apple silicon: 6 ms sample, > 80 ms
        # full view). That hand-back must leave a complete picture.
        assert page.locator('[data-map-tile-picture]').count()
        using_gpu = False
    assert bool(gpu.count()) == using_gpu
    if using_gpu:
        assert page.evaluate("""() => !performance.getEntriesByType('resource')
          .some(e => e.name.includes('kind=fields'))""")
        assert page.evaluate("getComputedStyle(document.querySelector('.map-gpu-ground')).animationName") == "none"
        page.evaluate("state.mapZoom = 1; state.mapPan = {x:0,y:0}; updateMapTransform()")
        page.wait_for_function(READY, timeout=90_000)
        # A lost context falls back even with the switch still on.
        gpu.evaluate('c => c.getContext("webgl2").getExtension("WEBGL_lose_context").loseContext()')
        page.wait_for_selector('.map-sharp-layer [data-map-tile-picture]', state='attached', timeout=90000)
        page.wait_for_function(READY, timeout=90_000)
        assert not gpu.count()
    page.evaluate('selectMapView("biomes")')
    page.wait_for_function(READY, timeout=90_000)
    assert not gpu.count()
    page.evaluate("atlasAppSettingsSurface.open('performance')")
    for language in ('de', 'pl'):
        page.evaluate("language => atlasAppSettings.set({appearance:{language}})", language)
        page.wait_for_function("lang => document.documentElement.lang.startsWith(lang)", arg=language)
        page.wait_for_function('''() => document.querySelector('#settings-gpu-map legend').textContent ===
          AtlasInterfaceLanguage.t('GPU map rendering')''')
        assert page.locator('#settings-gpu-map').evaluate(
            'el => el.scrollWidth <= el.clientWidth + 1 && !!el.querySelector("[role=status]").textContent')
    page.keyboard.press('Escape')


def test_projected_relief_on_continent_and_region(atlas_page, monkeypatch):
    from tests.e2e.test_continent_map_flow import _drawn
    from tests.e2e.test_continent_names_flow import _build_world as named_world, WORLD_NAME as NAMED_WORLD
    from world.continent_gazetteer import catalogue
    from world.region_generation import generate
    from world.region_maps import create_region

    world_dir, number = named_world()
    town = next(row for row in catalogue(str(world_dir), number)["places"]
                if row["class"] in {"capital", "city", "town"})
    region = create_region(str(world_dir), {"kind": "centre", "lat": town["lat"], "lon": town["lon"],
                           "width": 50, "height": 50, "unit": "mi"}, "Tools region")["id"]
    # The same projected tile route with a small Standard grid.
    from world import region_maps
    monkeypatch.setitem(region_maps.DETAIL_LEVELS, "standard", 200)
    generate(str(world_dir), region, "standard")

    page = atlas_page.page
    atlas_page.reload()
    page.get_by_role("button", name=f"Open {NAMED_WORLD}", exact=True).click()
    atlas_page.wait_for_map_ready()

    for scope in ("continent", "region"):
        _choose(page, 'on')
        page.evaluate("""([kind, number, region]) => kind === 'region'
          ? AtlasContinentMaps.instance.openRegion(region, 'standard')
          : AtlasContinentMaps.instance.openContinent(number)""", [scope, number, region])
        _drawn(page, "relief")
        canvas = page.locator('#continent-canvas')
        active = page.evaluate('AtlasMapGpu.active()')
        if os.environ.get("ATLAS_REQUIRE_GPU_MAP") == "1":
            assert active == "gpu"
        actual = np.asarray(Image.open(io.BytesIO(canvas.screenshot())).convert("RGB"), dtype=float)
        _choose(page, 'off')
        assert page.locator('#continent-stage').is_visible(), 'Escape closed the map along with Settings'
        _drawn(page, "relief")
        assert page.evaluate('AtlasMapGpu.active()') == 'off'
        expected = np.asarray(Image.open(io.BytesIO(canvas.screenshot())).convert("RGB"), dtype=float)
        delta = abs(actual - expected)
        print(scope, active, 'mean / p95', delta.mean(), np.percentile(delta, 95))
        assert delta.mean() < 8
        assert np.percentile(delta, 95) < 30
        canvas.press('Escape')
        page.locator('#continent-stage').wait_for(state='hidden')


def test_world_palette_and_biome_renderers(atlas_page):
    page = atlas_page.page
    atlas_page.failures.ignore_navigation_aborts = True
    page.evaluate("localStorage.setItem('cartovox.mapSharpen', 'off')")
    _choose(page, 'on')
    atlas_page.open_fixture_world()
    page.wait_for_function(READY, timeout=90_000)
    # Each shader family, including switching back to a ten-plane ramp.
    for style in ('dusk', 'graphical', 'tints', 'satellite', 'shaded_atlas', 'biomes'):
        if style == 'biomes':
            page.evaluate('selectMapView("biomes")')
        else:
            page.locator('#map-view-menu > summary').click()
            page.locator('#map-style-select').select_option(style)
            page.wait_for_function("""style => state.mapPresentation.map_style === style &&
              !document.querySelector('#map-style-select').disabled &&
              document.querySelector('#map-viewport').getAttribute('aria-busy') !== 'true'""",
                                   arg=style, timeout=90_000)
            page.locator('#map-view-menu[open] > summary').click()
        actual = _ground(page)
        active = page.evaluate("AtlasMapGpu.active()")
        if os.environ.get("ATLAS_REQUIRE_GPU_MAP") == "1":
            assert active == 'gpu', style
        _choose(page, 'off')
        expected = _ground(page)
        assert page.evaluate("AtlasMapGpu.active()") == 'off'
        delta = abs(actual - expected)
        print(style, active, 'mean / p95', delta.mean(), np.percentile(delta, 95))
        assert delta.mean() < 8
        assert np.percentile(delta, 95) < 30
        _choose(page, 'on')
        page.wait_for_function(READY, timeout=90_000)


def test_themes_and_planet_colours_use_their_own_fields(atlas_page):
    page = atlas_page.page
    atlas_page.failures.ignore_navigation_aborts = True
    page.evaluate("localStorage.setItem('cartovox.mapSharpen', 'off')")
    _choose(page, 'on')
    atlas_page.open_fixture_world()
    page.wait_for_function(READY, timeout=90_000)
    page.locator('#map-view-menu > summary').click()
    page.locator('#map-planet-palette-select').select_option('violet')
    page.wait_for_function("""() => state.mapPresentation.planet_palette === 'violet' &&
          !document.querySelector('#map-planet-palette-select').disabled &&
          document.querySelector('#map-viewport').getAttribute('aria-busy') !== 'true'""")
    page.locator('#map-view-menu[open] > summary').click()
    for view in ('relief', 'biomes', 'natural_colour', 'temperature', 'precipitation', 'bathymetry',
                 'marine_zones', 'drainage'):
        if view != 'relief':
            page.evaluate('id => selectMapView(id)', view)
            page.wait_for_function('id => state.mapViewportDrawing?.view === id', arg=view)
        if view == 'biomes':
            painted = _ground(page)
            page.evaluate("""() => {
              const filter=dynamicMapFilter(state.mapCatalog.find(v => v.id === 'biomes'));
              filter.selected.clear();
              filter.overlays.rivers=false;
              filter.overlays.lakes=false;
              refreshActiveDynamicMap();
            }""")
        actual = _ground(page)
        if view == 'biomes':
            assert abs(actual - painted).mean() > 2
        active = page.evaluate("AtlasMapGpu.active()")
        if os.environ.get("ATLAS_REQUIRE_GPU_MAP") == "1":
            assert active == 'gpu', view
        if active == "gpu":
            assert page.evaluate("state.mapViewportDrawing.classEdges") == (view in {"biomes", "marine_zones"})
        _choose(page, 'off')
        expected = _ground(page)
        assert page.evaluate("AtlasMapGpu.active()") == 'off'
        delta = abs(actual - expected)
        print(view, active, 'mean / p95', delta.mean(), np.percentile(delta, 95), flush=True)
        assert delta.mean() < 8
        assert np.percentile(delta, 95) < 30
        _choose(page, 'on')
        page.wait_for_function(READY, timeout=90_000)


def test_projected_disc_edge_and_airless_strip_match_the_saved_picture(atlas_page):
    """Sample both edges across a tile join and clear them on a normal block."""
    import base64
    from types import SimpleNamespace
    from world import continent_views, map_fields, region_views

    page = atlas_page.page
    atlas_page.open_fixture_world()
    # 'auto' leaves a software renderer, as a headless browser's is, to the pictures.
    _choose(page, 'on')
    frame = SimpleNamespace(cell_km=1., x_min_km=-506., y_max_km=251.)
    y, x = np.mgrid[:512, :512]
    land = y < 245
    for edge in ('ice', 'falls', None):
        disc = dict(rim_km=212., edge=edge) if edge else None
        rows = y[:, 0]
        for tile in (0, 1):
            cols = x[0] + tile*512
            # A lake across the tile join: water on land, never on the sea.
            lake = (y > 90) & (y < 300) & (x + tile*512 > 420) & (x + tile*512 < 640)
            values = dict(elevation=np.where(land, 450., -850.), _shade=y / 512.,
                          _lake_sign=np.where(lake, 1., -1.))
            if not edge:
                values["_airless"] = (x + tile*512 > 330) & (x + tile*512 < 610)
            rim = map_fields.disc_rim(disc, frame, rows, cols, 1) if disc else None
            body = map_fields.sampled_block(values, land, np.zeros_like(land), 'natural', 'glow',
                                           1, tile, 0, rim=rim)
            pixels = page.evaluate("""async block => {
              const api = AtlasMapGpu;
              const renderer = window.projectedTest ||= api.local(document);
              if (!renderer.enabled()) return null;
              const bytes = Uint8Array.from(atob(block), c => c.charCodeAt(0));
              const data = await api.read({ok:true, url:location.href, blob:()=>new Blob([bytes])});
              const bitmap = await renderer.paint(data);
              const out = document.createElement('canvas');
              out.width = out.height = 512;
              out.getContext('2d').drawImage(bitmap,0,0);
              bitmap.close();
              return out.toDataURL().split(',')[1];
            }""", base64.b64encode(body).decode())
            if not pixels:
                assert os.environ.get('ATLAS_REQUIRE_GPU_MAP') != '1'
                pytest.skip("No accelerated closer-map renderer")
            actual = np.asarray(Image.open(io.BytesIO(base64.b64decode(pixels))).convert("RGB"), dtype=float)
            rgb = continent_views.colour("relief", values, land, values["_shade"])
            rgb = continent_views.draw_lakes(rgb, lake & land, values["_shade"])
            expected = region_views.disc_edge(disc, frame, rows, cols, 1, rgb)
            delta = abs(actual - expected.clip(0, 255))
            print(edge or 'airless', tile, delta.mean(), delta.max())
            assert delta.max() < 2
    page.evaluate('window.projectedTest.dispose()')

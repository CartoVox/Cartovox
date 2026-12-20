"""Opt-in cold-start probe. Run modes in separate processes (see perf-b1-gpu-map.md)."""
import os
import time

import numpy as np
import psutil
import pytest
from PIL import Image

from tests.e2e.test_map_sharpness_flow import READY

# The regular journey trace records the changing desktop and walks the
# entire DOM between moves. Keep that mode for historical comparisons.
pytestmark = [pytest.mark.e2e]
if os.environ.get("CARTOVOX_LARGE_REBUILD_TEST") == "1":
    pytestmark.append(pytest.mark.capacity)


def _terrain(path):
    """Only replace the disposable fixture's fields. Keep half-size seasons."""
    def zoom(field):
        image = Image.fromarray(field.astype("f"))
        return np.asarray(image.resize((1440, 720), Image.Resampling.BICUBIC))

    rng = np.random.default_rng(772)
    with np.load(path) as src:
        fields = {k: np.repeat(np.repeat(src[k], 30, 0), 30, 1)
                  if src[k].shape in ((24, 48), (12, 24)) else src[k] for k in src.files}
    height = sum(zoom(rng.normal(size=(720 // n, 1440 // n))) * (n ** .65) * 62
                 for n in [120, 60, 24, 12, 6, 3, 1]) - 640
    fields.update(elevation=height.astype('f'), land=height > 0,
                  biome_id=np.where(height > 0, 3, 0).astype('int16'),
                  is_river=np.zeros_like(height, dtype=bool))
    np.savez_compressed(path, **fields)


def _server():
    # The Studio HTTP server runs inside pytest. Include Python tile workers
    # and exclude the browser and its Playwright driver.
    proc = psutil.Process()
    workers = [proc] + [p for p in proc.children() if 'python' in p.name().lower()]
    return np.array([sum(sum(p.cpu_times()[:2]) for p in workers),
                     sum(p.memory_info().rss for p in workers) / 2**20])


@pytest.mark.parametrize('pixel_ratio', [2])
def test_open_and_pan(atlas_page, pixel_ratio):
    page = atlas_page.page
    atlas_page.failures.ignore_navigation_aborts = True
    browser = page.context.browser
    if browser.browser_type.name == 'chromium':
        session = browser.new_browser_cdp_session()
        features = session.send('SystemInfo.getInfo')['gpu']['featureStatus']
        session.detach()
        print('COMPOSITOR', features.get('gpu_compositing'), 'RASTER', features.get('rasterization'),
              'TRACE', os.environ.get("CARTOVOX_LARGE_REBUILD_TEST") != "1", flush=True)
    _terrain(atlas_page.server.data_root / 'worlds/world_professionalization/world_data.npz')
    mode = os.environ.get('B1_MODE', 'auto')
    assert mode in ('auto', 'on', 'off')
    page.evaluate('(gpuMap)=>atlasAppSettings.set({workspace:{gpuMap}})', mode)
    page.evaluate('performance.clearResourceTimings();performance.setResourceTimingBufferSize(2000)')
    page.evaluate('performance.mark("b1-open")')
    before = _server()
    start = time.perf_counter()
    atlas_page.open_fixture_world(map_timeout=120_000)
    page.wait_for_function(READY, timeout=120_000)
    opened = time.perf_counter()
    stats = page.evaluate("""() => {
      const entries=performance.getEntriesByType('resource');
      const start=performance.getEntriesByName('b1-open').at(-1).startTime;
      const tiles=entries.filter(e=>e.name.includes('/map-tile?'));
      const preview=entries.find(e=>e.name===document.querySelector('#active-map-img').currentSrc);
      const timing=e=>e && [Math.round(e.startTime-start),Math.round(e.duration),e.encodedBodySize];
      return {requests:tiles.length, bytes:tiles.reduce((n,t)=>n+t.encodedBodySize,0),
        firstTile:timing(tiles[0]), preview:timing(preview), renderer:AtlasMapGpu.active(),
        sample:document.querySelector('.map-gpu-ground')?.dataset.sampleMs, grid:state.mapViewportDrawing};
    }""")
    print('OPEN', mode, opened - start, stats, _server() - before, flush=True)
    if mode == 'off':
        assert not stats.get('sample')
    elif os.environ.get('ATLAS_REQUIRE_GPU_MAP') == '1':
        assert stats.get('sample'), 'The browser selected picture fallback'
    page.keyboard.press('F8')
    _pan(page, mode, before)
    if os.environ.get("B1_VIEWS") == "1":
        for look in (*STYLES, "biomes", "natural_colour", "marine_zones",
                     "temperature", "drainage", "precipitation"):
            _switch(page, look)
            _pan(page, look, before)


STYLES = ("classic", "graphical", "satellite", "shaded_atlas", "tints")


def _switch(page, look):
    page.evaluate("state.mapZoom=1; state.mapPan={x:0,y:0}; updateMapTransform()")
    page.wait_for_function(READY, timeout=120_000)
    if look in STYLES:
        page.locator('#map-view-menu > summary').click()
        page.locator('#map-style-select').select_option(look)
        page.wait_for_function("""style => state.mapPresentation.map_style === style &&
          !document.querySelector('#map-style-select').disabled &&
          document.querySelector('#map-viewport').getAttribute('aria-busy') !== 'true'""",
                               arg=look, timeout=120_000)
        page.locator('#map-view-menu[open] > summary').click()
    else:
        page.evaluate('id => selectMapView(id)', look)
        page.wait_for_function('id => state.mapViewportDrawing?.view === id', arg=look, timeout=120_000)
    page.wait_for_function(READY, timeout=120_000)


def _pan(page, mode, before):
    frames = []
    waits = []
    samples = [_server()]
    for z, x in [(2, 100), (3, 400), (3, -300)]:
        frames += page.evaluate("""async ([z,x])=>{
          const prev=state.mapZoom, start=state.mapPan.x, times=[];
          for(let i=0;i<=36;i++){
            times.push(await new Promise(requestAnimationFrame));
            state.mapZoom=prev+(z-prev)*i/36;
            state.mapPan.x=start+(x-start)*i/36;
            updateMapTransform();
          }
          return times.slice(1).map((t,i)=>t-times[i]);
        }""", [z, x])
        then = time.perf_counter()
        page.wait_for_function(READY, timeout=120_000)
        waits.append(time.perf_counter() - then)
        samples.append(_server())
        print('METER', page.locator('#frame-rate-meter').inner_text(), 'p95', round(np.percentile(frames[-36:], 95), 2),
              flush=True)
        if os.environ.get('ATLAS_REQUIRE_GPU_MAP') == '1':
            assert page.evaluate('AtlasMapGpu.active()') == 'gpu', mode
    print('PAN', mode, np.percentile(frames, [50, 95]), waits, _server() - samples[0],
          'max sampled RSS', max(s[1] for s in samples), 'baseline', before, flush=True)

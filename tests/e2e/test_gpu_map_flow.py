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

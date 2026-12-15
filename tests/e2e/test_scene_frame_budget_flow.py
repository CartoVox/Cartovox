"""CS-14: measure real scroll frames, without the trace recorder or a wheel driver."""
import json
import os

import pytest

from test_art_capacity_flow import open_scene
from test_scene_capacity import capacity_appearance
from test_scene_capacity_flow import load_recipe, percentile

pytestmark = pytest.mark.e2e
FRAME_MS = 16.7
SLACK = float(os.environ.get('CARTOVOX_PERF_SLACK', '2'))


def settle_library(page):
    # WebKit reports leaving during the Library's warm fetch as a page
    # error. Let it finish before navigating. Polling can keep the tab busy.
    from playwright.sync_api import TimeoutError
    if page.context.browser.browser_type.name == 'webkit':
        try:
            page.wait_for_load_state('networkidle', timeout=2500)
        except TimeoutError:
            pass


# The audit's four-second circuit. At 100% the square sheet fits in
# width, so only the vertical axis scrolls. Include slow frames and
# check actual travel as well as the requestAnimationFrame timestamps.
SCROLL = r"""async () => {
  const port = document.getElementById('render-object-viewport');
  const frame = () => new Promise(requestAnimationFrame);
  await frame(); await frame();
  const x = port.scrollWidth - port.clientWidth, y = port.scrollHeight - port.clientHeight;
  port.scrollTo(x/2, y);
  await frame(); await frame();
  const requested = performance.now();
  const stage = document.getElementById('render-object-canvas');
  while (stage.dataset.tileState === 'drawing' && performance.now()-requested < 1500) await frame();
  const readyMs = Math.round(performance.now()-requested);
  const start = await frame(), times = [];
  let last = start, minX = x, minY = y, maxX = 0, maxY = 0;
  while (last - start < 4000) {
    const now = await frame();
    times.push(now-last);
    last = now;
    const angle = (now-start) * 2*Math.PI/4000;
    port.scrollTo(x * (.5 + .5*Math.sin(angle)), y * (.5 + .5*Math.cos(angle)));
    minX = Math.min(minX, port.scrollLeft); maxX = Math.max(maxX, port.scrollLeft);
    minY = Math.min(minY, port.scrollTop); maxY = Math.max(maxY, port.scrollTop);
  }
  return {times, readyMs, x: maxX-minX, y: maxY-minY};
}"""


@pytest.mark.viewports('desktop', reason='one fixed scrolling distance for the scene frame budget')
@pytest.mark.solo
@pytest.mark.parametrize('count', [2500, 4500])
def test_crowded_scene_scroll_frames(atlas_page, tmp_path, count):
    settle_library(atlas_page.page)
    page = open_scene(atlas_page)
    load_recipe(page, tmp_path, capacity_appearance(count, assets=40))
    page.wait_for_function("n => parseInt(document.querySelector('#render-object-count').textContent) === n", arg=count)
    atlas_page.context.tracing.stop()
    rows = []
    try:
        for scale in (1, 4):
            page.locator('#render-object-zoom').select_option(str(scale))
            result = page.evaluate(SCROLL)
            page.wait_for_selector('#render-object-canvas[data-tile-state=ready]')
            page.wait_for_selector('[data-tiles] canvas')
            times = result.pop('times')
            rows.append(dict(result, objects=count, zoom=scale, frames=len(times),
                             p50=round(percentile(times, .5), 1), p95=round(percentile(times, .95), 1),
                             worst=round(max(times), 1)))
    finally:
        atlas_page.context.tracing.start(screenshots=True, snapshots=True, sources=False)
    (tmp_path / 'frames.json').write_text(json.dumps(rows, indent=2))
    print(json.dumps(rows))
    assert all(row['y'] > 100 and (row['zoom'] == 1 or row['x'] > 100) for row in rows), rows
    assert all(row['p95'] <= FRAME_MS * SLACK for row in rows), rows


def lab(png):
    """Linear sRGB to CIE L*a*b* (D65), in units of a hundredth of white."""
    import io
    import numpy as np
    from PIL import Image

    rgb = np.asarray(Image.open(io.BytesIO(png)).convert('RGB'), dtype=float) / 255
    linear = np.where(rgb <= .04045, rgb / 12.92, ((rgb + .055) / 1.055)**2.4)
    xyz = linear @ np.array([[.4124564, .2126729, .0193339], [.3575761, .7151522, .119192],
                             [.1804375, .072175, .9503041]]) / [.95047, 1, 1.08883]
    x, y, z = np.where(xyz > (6/29)**3, np.cbrt(xyz), xyz / (3*(6/29)**2) + 4/29).transpose(2, 0, 1)
    return np.stack([116*y-16, 500*(x-y), 200*(y-z)])


@pytest.mark.viewports('desktop', reason='compare the same crop and scale with the SVG renderer')
@pytest.mark.parametrize('kind', ['mixed', 'keep'])
def test_tiles_match_the_vector_drawing(atlas_page, tmp_path, kind):
    import numpy as np
    from world import site_builder as sites

    if kind == 'mixed':
        recipe = capacity_appearance(1200, assets=40)
    else:
        level = sites.plan({'kind': kind, 'seed': 17})['levels'][1]
        objects = sites.level_objects(level, sites.look_of(kind))
        # Follow the audit's stress sheet: repeat one storey to reach the
        # crowded renderer, giving each copy its own instance ids.
        recipe = {'scene': {'space': 'local', 'canvas': sites.canvas_of(level)},
                  'objects': [dict(item, id=f'copy{n}-{i}', stair_to='')
                              for n in range(1 + 1000 // len(objects)) for i, item in enumerate(objects)]}
    page = atlas_page.page
    settle_library(page)
    shots = {}
    for renderer in ('tiles', 'svg'):
        if renderer == 'svg':
            page.route('**/render-tiles.js*', lambda route: route.fulfill(content_type='application/javascript', body=''))
        open_scene(atlas_page)
        load_recipe(page, tmp_path, recipe)
        for zoom in (1, 4):
            page.locator('#render-object-zoom').select_option(str(zoom))
            viewport = page.locator('#render-object-viewport')
            viewport.evaluate("""async port => {
              const frame = () => new Promise(requestAnimationFrame);
              await frame(); await frame();
              port.scrollTo((port.scrollWidth-port.clientWidth)/2, (port.scrollHeight-port.clientHeight)/2);
              await frame(); await frame();
            }""")
            if renderer == 'tiles':
                page.wait_for_selector('#render-object-canvas[data-tile-state=ready]')
                page.wait_for_selector('[data-tiles] canvas')
            else:
                page.wait_for_selector('#render-object-canvas [data-object-id]')
            shot = viewport.screenshot()
            (tmp_path / f'{renderer}-{zoom}.png').write_bytes(shot)
            shots[renderer, zoom] = lab(shot)
    # Same perceptual metric as the look catalogue. Skip only identical
    # pixels (zero contribution), keeping the entire area as denominator.
    from test_look_distance import delta

    errors = {}
    for zoom in (1, 4):
        a, b = shots['tiles', zoom], shots['svg', zoom]
        mask = (a != b).any(axis=0)
        errors[zoom] = sum(delta(u, v) for u, v in zip(a[:, mask].T.tolist(), b[:, mask].T.tolist())) / mask.size
        print(kind, zoom, 'CIEDE2000', errors[zoom], 'CIE76', np.linalg.norm(a-b, axis=0).mean())
    assert max(errors.values()) < 1, errors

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
  return {times, x: maxX-minX, y: maxY-minY};
}"""


@pytest.mark.viewports('desktop', reason='one fixed scrolling distance for the scene frame budget')
@pytest.mark.solo
@pytest.mark.parametrize('count', [2500, 4500])
def test_crowded_scene_scroll_frames(atlas_page, tmp_path, count):
    page = open_scene(atlas_page)
    load_recipe(page, tmp_path, capacity_appearance(count, assets=40))
    page.wait_for_function("n => parseInt(document.querySelector('#render-object-count').textContent) === n", arg=count)
    atlas_page.context.tracing.stop()
    rows = []
    try:
        for scale in (1, 4):
            page.locator('#render-object-zoom').select_option(str(scale))
            result = page.evaluate(SCROLL)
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

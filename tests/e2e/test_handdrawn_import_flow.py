"""A photographed hand-drawn map imports as land and sea, and a region swaps.

Tester report: the coastline reader failed on a pencil map photographed on
notebook paper, and they traced it by hand. Here the photo is read as a drawn
outline map, one island is swapped to sea with a click in Inspect the
reading, and the corrected coastline carries on into the workshop.
"""

import os
from pathlib import Path

import pytest

from tests.e2e.test_v082_flow import open_create
from tests.handdrawn_fixtures import ink_cream_photo, pencil_notebook_photo

pytestmark = pytest.mark.e2e


def _shots(tmp_path):
    folder = Path(os.environ.get("CARTOVOX_HANDDRAWN_SHOTS") or tmp_path)
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def _upload(page, raw, name):
    with page.expect_response('**/api/import-workshop/inspect', timeout=90000) as pending:
        page.locator('#terrain-heightfield-file').set_input_files({
            'name': name, 'mimeType': 'image/jpeg', 'buffer': raw})
    review = pending.value.json()
    page.wait_for_function(
        "document.querySelector('#import-workshop')?.getAttribute('aria-busy') !== 'true'")
    return review


def _open_inspector(page):
    page.locator('.import-preview-actions [data-import-zoom]').click()
    page.locator('#import-viewer-region-tools').wait_for(state='visible', timeout=30000)


def test_pencil_notebook_photo_reads_swaps_an_island_and_continues(atlas_page, tmp_path):
    shots = _shots(tmp_path)
    page = open_create(atlas_page)
    review = _upload(page, pencil_notebook_photo()['jpeg'], 'pencil-map.jpg')
    assert review['detected']['reading'] == 'drawn-outline'
    assert review['source']['frame']['kind'] == 'sheet'
    assert .1 < review['after']['land_share'] < .4
    assert review['after']['landmasses'] == 4
    assert 'Drawn outline map' in page.locator('#import-workshop').inner_text()
    assert page.locator('[data-import-crop-frame]').is_checked()
    _open_inspector(page)
    assert page.locator('#import-viewer-reading').inner_text() == 'Read as a drawn outline map'
    assert page.locator('#import-viewer-fix-regions').get_attribute('aria-pressed') == 'true'
    page.screenshot(path=str(shots / 'pencil-notebook-inspect.png'))
    # The smallest land region is an island: find it and click its middle.
    target = page.evaluate("""() => {
      const s = importViewerDomain.state, fix = s.regionFix, {width, height} = s.regionSize;
      const sizes = new Map(), sums = new Map();
      for (let i = 0; i < fix.ids.length; i++) {
        const id = fix.ids[i]; if (!id || !fix.mask[i]) continue;
        sizes.set(id, (sizes.get(id) || 0) + 1);
        const c = sums.get(id) || [0, 0]; c[0] += i % width; c[1] += Math.floor(i / width); sums.set(id, c);
      }
      const [id, size] = [...sizes].filter(([, n]) => n > 200).sort((a, b) => a[1] - b[1])[0];
      const [sx, sy] = sums.get(id);
      const ix = sx / size / width * s.sourceWidth, iy = sy / size / height * s.sourceHeight;
      const rect = document.getElementById('import-viewer-stage').getBoundingClientRect();
      return {id, x: rect.left + s.view.x + ix * s.view.zoom, y: rect.top + s.view.y + iy * s.view.zoom};
    }""")
    page.mouse.click(target['x'], target['y'])
    assert 'Region swapped to sea' in page.locator('#import-viewer-status').inner_text()
    assert page.evaluate("importViewerDomain.state.regionFix.swapped") == 1
    apply = page.locator('#import-viewer-region-apply')
    assert apply.is_visible() and '1 region swapped' in apply.inner_text()
    page.screenshot(path=str(shots / 'pencil-notebook-swapped.png'))
    with page.expect_response('**/api/import-workshop/inspect', timeout=90000) as pending:
        apply.click()
    corrected = pending.value.json()
    assert corrected['after']['landmasses'] == 3
    assert corrected['after']['land_share'] < review['after']['land_share']
    page.locator('#import-viewer-close').click()
    page.wait_for_function(
        "document.querySelector('#import-workshop')?.getAttribute('aria-busy') !== 'true'")
    assert 'Corrected reading in use' in page.locator('#import-workshop').inner_text()
    # Tracing by hand is still there for anything a swap cannot fix.
    assert page.locator('[data-import-trace]').first.is_visible()
    page.locator('[data-confirm-import]').click()
    # Confirming opens On the planet; Build is one click on from there.
    page.locator('[data-import-continue]').click()
    # The confirmed coastline opens Build, where the world is generated.
    page.locator('#create-stage-build').wait_for(state='visible')
    assert page.locator('#btn-generate-full').is_enabled()


def test_ink_on_cream_photo_reads_land_running_off_the_sheet(atlas_page, tmp_path):
    shots = _shots(tmp_path)
    page = open_create(atlas_page)
    review = _upload(page, ink_cream_photo()['jpeg'], 'ink-map.jpg')
    assert review['detected']['reading'] == 'drawn-outline'
    # Not the whole sheet: the tester's reading had every inch of paper as land.
    assert .2 < review['after']['land_share'] < .5
    _open_inspector(page)
    assert page.locator('#import-viewer-reading').inner_text() == 'Read as a drawn outline map'
    page.screenshot(path=str(shots / 'ink-cream-inspect.png'))

"""A photographed hand-drawn map imports as land and sea, and a region swaps.

Tester report: the coastline reader failed on a pencil map photographed on
notebook paper, and they traced it by hand. Here the photo is read as a drawn
outline map, one island is swapped to sea with a click in Inspect the
reading, and the corrected coastline carries on into the workshop.
"""

import base64
import io
import os
from pathlib import Path

import cv2
import numpy as np
import pytest
from PIL import Image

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
    # An outline can also delimit a country inside the mainland. Pick the
    # smallest connected island, then click safely inside its coastline.
    mask_bytes = base64.b64decode(review['land_mask_data_url'].split(',', 1)[1])
    with Image.open(io.BytesIO(mask_bytes)) as image:
        land = np.asarray(image.convert('L')) > 0
    _, labels, stats, _ = cv2.connectedComponentsWithStats(land.astype(np.uint8))
    island = 1 + int(np.argmin(stats[1:, cv2.CC_STAT_AREA]))
    distance = cv2.distanceTransform((labels == island).astype(np.uint8), cv2.DIST_L2, 5)
    row, col = np.unravel_index(distance.argmax(), distance.shape)
    h, w = land.shape
    target = page.evaluate("""([x, y]) => {
      const s = importViewerDomain.state;
      const rect = document.getElementById('import-viewer-stage').getBoundingClientRect();
      return {x: rect.left + s.view.x + x * s.sourceWidth * s.view.zoom,
              y: rect.top + s.view.y + y * s.sourceHeight * s.view.zoom};
    }""", [(col + 0.5) / w, (row + 0.5) / h])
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

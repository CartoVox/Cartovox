"""A trace whose draft cannot be saved still closes, and the map still builds.

A tester traced a large map's coastline, and every draft save failed with
"Draft not saved: Failed to fetch". The trace window's X waited on that
save, so it would not close, the map could not go on to be built, and
closing the app hung until it was ended in Task Manager. Two causes:

* the draft was capped at 96 MB with its picture while the importer takes
  256 MB files, so tracing any map over about 70 MB could never be kept,
  and the refusal (sent with the body unread) reached WebView2 as a reset;
* closing the trace window, and the app, required that save to succeed.
"""
from __future__ import annotations

import numpy as np
import pytest
from PIL import Image

from tests.e2e.test_v082_flow import open_create

pytestmark = pytest.mark.e2e

DRAFTS = '/api/tracing-drafts'


def _large_map(path):
    """A noisy hypsometric map: about 80 MB as PNG, 107 MB as base64,
    over the old 96 MB draft cap however its outlines are counted."""
    # 27 million RGB pixels, uncompressed. At 4200 x 6000 even raw
    # RGB was below 75 MiB and the compressed size depended on zlib.
    height, width = 4500, 6000
    y, x = np.mgrid[0:height, 0:width].astype(np.float32)
    relief = 1 - np.hypot((x - width / 2) / (width * .33), (y - height / 2) / (height * .3))
    relief += .12 * np.sin(x / 290) * np.cos(y / 260)
    land = relief > .15
    shade = np.clip((relief - .15) / .85, 0, 1)[..., None]
    pixels = np.where(land[..., None], (1 - shade) * (70, 150, 70) + shade * (200, 180, 120),
                      np.array((50, 110, 180), np.float32))
    pixels += np.random.default_rng(7).normal(0, 10, pixels.shape)
    Image.fromarray(np.clip(pixels, 0, 255).astype(np.uint8)).save(path, compress_level=0)
    assert path.stat().st_size > 75 * 1024 * 1024
    return path


def _detected(page):
    """The coastline panel has read the picture (closing sooner cancels it)."""
    page.wait_for_function(
        "document.querySelector('#import-coast-panel').getAttribute('aria-busy') === 'false'", timeout=120_000)


def _status(page):
    return page.locator('#tracing-draft-status').text_content() or ''


def _question_fits(page):
    """Nothing in the close question is cut off, at any window size."""
    return page.evaluate("""() => [...document.querySelectorAll(
        '#text-input-modal button:not(.hidden), #text-input-title, #text-input-description')]
      .filter(el => el.offsetParent)
      .filter(el => el.scrollWidth > el.clientWidth + 1 || el.scrollHeight > el.clientHeight + 1
        || el.getBoundingClientRect().right > innerWidth || el.getBoundingClientRect().bottom > innerHeight)
      .map(el => el.id || el.textContent.trim())""")


@pytest.mark.viewports('desktop', 'minimum', reason='the close question must not be clipped at 960x640')
def test_a_large_trace_saves_and_a_failing_save_never_traps_the_author(atlas_page, tmp_path):
    page = open_create(atlas_page)
    large = _large_map(tmp_path / 'large-coast.png')
    # The importer takes 0.5% of the free space on the drive holding the
    # worlds; the journey's library must have room for this map, or the file
    # is refused before there is anything to trace.
    limit = page.evaluate("() => fetch('/api/import-workshop/limits').then(r => r.json())")
    assert limit['source_bytes'] > large.stat().st_size, limit
    page.locator('#terrain-heightfield-file').set_input_files(str(large))
    page.locator('[data-import-trace]').first.click()
    page.locator('#import-viewer').wait_for(state='visible', timeout=120_000)
    _detected(page)
    page.locator('#import-viewer-auto-trace').click()
    page.wait_for_function("document.querySelector('#import-viewer-apply').textContent.includes('Use traced coastline')",
                           timeout=120_000)
    # The picture is over the old cap, and the draft is kept all the same.
    page.wait_for_function("!tracingDraftsDomain.dirty()", timeout=120_000)
    assert _status(page) == 'Tracing draft saved on this device'

    # Now the local service stops answering: every save is refused.
    page.route(f'**{DRAFTS}', lambda route: route.abort('connectionrefused'))
    page.locator('#import-viewer-tool-water').click()
    stage = page.locator('#import-viewer-stage')
    stage.click(position={'x': 80, 'y': 80})
    stage.click(position={'x': 115, 'y': 95})
    page.locator('#tracing-draft-retry').click()
    page.wait_for_function(
        "document.getElementById('tracing-draft-status').textContent.startsWith('Draft not saved on this device')")
    assert page.evaluate('CartoVoxClose.check()') == ['A traced coastline in Import']
    said = _status(page)
    assert 'CartoVox’s local service did not answer' in said and 'Failed to fetch' not in said
    assert 'Save draft file keeps a copy' in said
    # Hover says what the draft file is and where it is opened again.
    tip = page.locator('#tracing-draft-download')
    assert 'Load draft file' in (tip.get_attribute('title') or tip.get_attribute('data-tip') or '')

    # Use the traced coastline, then close: the window asks, and closes.
    page.locator('#import-viewer-apply').click()
    page.locator('#import-viewer-close').click()
    modal = page.locator('#text-input-modal')
    modal.wait_for(state='visible')
    assert page.locator('#text-input-title').text_content() == 'This trace is not saved as a draft'
    assert 'local service did not answer' in page.locator('#text-input-description').text_content()
    assert _question_fits(page) == []
    page.locator('#text-input-alternative').click()
    page.locator('#import-viewer').wait_for(state='hidden')

    # Reopen the same map: the trace continues. Close again and keep a
    # draft file this time; the window closes once the file is saved.
    page.locator('[data-import-trace]').first.click()
    page.locator('#import-viewer').wait_for(state='visible', timeout=120_000)
    _detected(page)
    page.locator('#import-viewer-close').click()
    modal.wait_for(state='visible')
    with page.expect_download() as pending:
        page.locator('#text-input-submit').click()
    assert pending.value.suggested_filename == 'large-coast.cartovox-trace.json'
    page.locator('#import-viewer').wait_for(state='hidden')
    # What the app asks before it closes: nothing is left to keep.
    assert page.evaluate("tracingDraftsDomain.flush()") is True
    assert page.evaluate("CartoVoxClose.check()") == []

    # And the map goes on to be built: the coastline is confirmed and the
    # next page of the import opens.
    page.unroute(f'**{DRAFTS}')
    confirm = page.locator('[data-confirm-import]')
    confirm.wait_for(state='visible', timeout=120_000)
    page.wait_for_function("!document.querySelector('[data-confirm-import]').disabled", timeout=120_000)
    confirm.click()
    page.locator('#import-workshop .import-page[data-import-page="placement"]').wait_for(
        state='visible', timeout=60_000)

    # The refused saves were the point of this journey.
    failures = atlas_page.failures
    failures.request_failures[:] = [m for m in failures.request_failures if DRAFTS not in m]
    failures.console_errors[:] = [m for m in failures.console_errors
                                  if 'ERR_CONNECTION_REFUSED' not in m and 'Failed to load resource' not in m]

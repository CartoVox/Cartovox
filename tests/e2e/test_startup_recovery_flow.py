"""Startup failures need recovery before the normal ready-page fixture can run."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from urllib.parse import urlsplit

import pytest


pytestmark = pytest.mark.e2e


@pytest.mark.parametrize("asset,empty_response", [
    # The World controllers are deferred; break an actual startup dependency.
    pytest.param("app-settings.js", False, id="controller-download"),
    pytest.param("app.js", False, id="app-download"),
    pytest.param("vendor/marked.min.js", True, id="incomplete-vendor"),
])
def test_failed_startup_can_reload_without_losing_saved_work(
        browser_engine, atlas_server, viewport, request, asset, empty_response):
    from playwright.sync_api import expect

    context = browser_engine.new_context(
        viewport={"width": viewport["width"], "height": viewport["height"]})
    context.add_init_script("""
      window.atlasTestReady = false;
      window.addEventListener('atlas:ready', () => { window.atlasTestReady = true; });
      // Chromium can create an opaque blank document during navigation.
      // Test preferences only belong to the real local app document.
      if (location.protocol === 'http:') {
        localStorage.setItem('cartovox.capabilityTourDismissed.v1', 'true');
      }
    """)
    context.tracing.start(screenshots=True, snapshots=True, sources=False)
    page = context.new_page()
    errors = []
    failed_requests = []
    navigating = False
    page.on('pageerror', lambda error: errors.append(str(error)))
    page.on('console', lambda message: errors.append(message.text)
            if message.type == 'error' else None)
    def on_request_failed(failed):
        # The deliberately broken page may already be fetching its catalogs.
        # Reload cancels those requests; retain every other network failure.
        if navigating and 'ERR_ABORTED' in str(failed.failure):
            return
        failed_requests.append(failed.url)

    page.on('requestfailed', on_request_failed)
    artifact_root = Path(os.environ.get(
        'ATLAS_E2E_ARTIFACTS', 'out/test-artifacts/e2e'))
    artifacts = artifact_root / request.node.name
    manifest = atlas_server.world_dir / 'world.json'
    saved_manifest = json.loads(manifest.read_text())
    from world.manifest import AUTHORITATIVE_FILES
    protected = {name:(atlas_server.world_dir / name).read_bytes()
                 for name in (*AUTHORITATIVE_FILES,'world_data.npz')
                 if (atlas_server.world_dir / name).is_file()}
    pattern = re.compile(r'/' + re.escape(asset) + r'(?:\?[^#]*)?$')

    def break_asset(route):
        if empty_response:
            route.fulfill(status=200, content_type='application/javascript', body='')
        else:
            route.abort('failed')

    page.route(pattern, break_asset)
    try:
        page.goto(atlas_server.url, wait_until='domcontentloaded')
        dialog = page.get_by_role('dialog', name='CartoVox could not finish loading')
        expect(dialog).to_be_visible()
        retry = dialog.get_by_role('button', name='Reload CartoVox')
        expect(retry).to_be_focused()
        assert dialog.evaluate("element => element.matches(':modal')")
        page.keyboard.press('Escape')
        expect(dialog).to_be_visible()
        page.locator('#app-settings-launcher').evaluate('element => element.focus()')
        expect(retry).to_be_focused()
        bounds = dialog.bounding_box()
        assert bounds and bounds['x'] >= 0 and bounds['y'] >= 0
        assert bounds['x'] + bounds['width'] <= viewport['width']
        assert bounds['y'] + bounds['height'] <= viewport['height']
        assert all(urlsplit(url).path == '/' + asset for url in failed_requests)
        assert bool(failed_requests) is not empty_response
        page.evaluate("localStorage.setItem('cartovox.e2eStartupDraft', 'Keep this draft')")
        artifacts.mkdir(parents=True, exist_ok=True)
        page.screenshot(path=str(artifacts / 'recovery.png'))
        (artifacts / 'injected-failure.json').write_text(json.dumps({
            'asset': asset, 'empty_response': empty_response,
            'errors': errors, 'failed_requests': failed_requests,
        }, indent=2) + '\n')

        # Only the deliberate failure phase allows errors. Retry must use the
        # real local assets and complete with empty failure collectors.
        page.unroute(pattern, break_asset)
        errors.clear()
        failed_requests.clear()
        navigating = True
        try:
            with page.expect_navigation(wait_until='domcontentloaded'):
                retry.press('Enter')
        finally:
            navigating = False
        page.wait_for_function('window.atlasTestReady === true')
        expect(dialog).not_to_be_visible()
        menu = page.get_by_role('navigation', name='Main menu')
        if menu.is_visible():
            menu.get_by_role('button', name='Library', exact=True).click()
        expect(page.get_by_role(
            'button', name='Open Meridian Test World', exact=True)).to_be_visible()
        assert page.evaluate("localStorage.getItem('cartovox.e2eStartupDraft')") == 'Keep this draft'
        actual = json.loads(manifest.read_text())
        # First Library load can enroll a legacy fixture in its collection.
        # Only that explicit link may be added; all prior manifest data and
        # every saved authoritative file remain exact through the reload.
        if 'collection_card_id' not in saved_manifest:
            assert str(actual.pop('collection_card_id')).startswith('card_')
        assert actual == saved_manifest
        assert all((atlas_server.world_dir / name).read_bytes()==body
                   for name,body in protected.items())
        # Once startup finishes, operation faults must not replace the app
        # with the startup dialog. Those have their own recovery surfaces.
        page.evaluate("window.dispatchEvent(new ErrorEvent('error', {message: 'Later operation'}))")
        expect(dialog).not_to_be_visible()
        assert not errors, errors
        assert not failed_requests, failed_requests
        context.tracing.stop()
    except Exception:
        artifacts.mkdir(parents=True, exist_ok=True)
        page.screenshot(path=str(artifacts / 'failure.png'))
        context.tracing.stop(path=str(artifacts / 'trace.zip'))
        raise
    finally:
        context.close()

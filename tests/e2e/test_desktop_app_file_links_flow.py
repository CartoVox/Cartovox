"""In the installed app, a link to the app's own files is saved in the window.

pywebview hands a new-window link to the system browser, which has no window
credential, so the Map layers "Original" button (and Atlas plates' Original
and Poster PDF, Region's Open base PNG) opened Safari on
{"error": "This API requires the application window"} (1.1.1 and 1.1.2 on
macOS). web/app-shell.js now saves such a link from inside the window. Here
the page is told it is the installed app (window.pywebview), as pywebview
does, and "Original" must arrive as a download with no new window.
"""
import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e


@pytest.mark.viewports('desktop', reason='the link path is the same at every size')
def test_original_map_link_downloads_inside_the_installed_app(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_map_library()
    original = page.locator('#btn-open-current-map')
    expect(original).not_to_have_class('disabled')
    href = original.get_attribute('href')
    assert href.startswith('/api/'), href
    page.evaluate("window.pywebview = window.pywebview || {}")
    popups = []
    page.context.on('page', lambda popup: popups.append(popup))
    with page.expect_download(timeout=60_000) as saved:
        original.click()
    assert saved.value.suggested_filename.lower().endswith(('.png', '.webp', '.jpg')), \
        saved.value.suggested_filename
    assert not popups, [p.url for p in popups]

"""Release history stays in the app at desktop and compact sizes."""

import json

import pytest

from desktop.version import APP_VERSION


pytestmark = pytest.mark.e2e


def test_release_history_offline_navigation(atlas_page):
    page = atlas_page.page
    requests = []
    page.on("request", lambda request: requests.append(request.url))
    page.locator("[data-app-settings-launcher]:visible").click()
    page.locator('[data-settings-section="updates"]').click()
    page.get_by_role("button", name="Read release notes", exact=True).click()
    select = page.locator("#release-notes-version")
    page.wait_for_function("!document.getElementById('release-notes-version').disabled")
    assert select.input_value() == APP_VERSION
    assert "Current version" in page.locator("#release-notes-meta").inner_text()
    assert select.locator("option").count() >= 23
    assert page.locator("#release-notes-body h2").count() > 0
    assert "bundled with this build" in page.locator("#release-notes-status").inner_text()
    # The GitHub portal these notes were once refreshed from is retired: the
    # reader must reach nothing but its own bundled archive.
    assert not any("api.github.com" in url or url.endswith("/refresh")
                   for url in requests)
    assert page.locator("#release-notes-refresh").count() == 0
    page.locator("#release-notes-older").click()
    assert "Previous version" in page.locator("#release-notes-meta").inner_text()
    select.select_option("0.1.1")
    assert page.locator("#release-notes-older").is_disabled()
    select.select_option("unreleased")
    assert "not released" in page.locator("#release-notes-meta").inner_text()
    assert page.locator("#release-notes-newer").is_disabled()
    assert page.locator("#settings-panel-releases").evaluate(
        "node => node.scrollWidth <= node.clientWidth")
    page.keyboard.press("Escape")
    assert not page.locator("#app-settings").is_visible()


def test_release_note_bodies_cannot_script_or_phone_home(atlas_page):
    """Bundled notes are still rendered markdown, so the sanitiser still matters.

    Notes ship with the build rather than arriving from a network refresh, but
    they reach the page through the same markdown path, and that path is what
    keeps an image beacon, a script tag or a `javascript:` link inert.
    """
    page = atlas_page.page
    requests = []
    page.on("request", lambda request: requests.append(request.url))
    payload = {"current_version": APP_VERSION,
               "releases": [{"version": "99.0.0", "title": "Future published version",
                             "status": "newer", "published_at": "", "prerelease": True,
                             "body": '## Safe heading\n\n<img src="https://example.com/track" onerror="window.releaseNoteAttack=1">'
                                     '\n\n<script>window.releaseNoteAttack=1</script>'
                                     '\n\n[Bad](javascript:alert(1))\n\n[Good](https://github.com/)'}]}
    page.route("**/api/release-notes", lambda route: route.fulfill(
        content_type="application/json", body=json.dumps(payload)))
    page.locator("[data-app-settings-launcher]:visible").click()
    page.locator('[data-settings-section="updates"]').click()
    page.get_by_role("button", name="Read release notes", exact=True).click()
    page.wait_for_function(
        "document.getElementById('release-notes-version').value === '99.0.0'")
    assert "Newer version · Prerelease" in page.locator("#release-notes-meta").inner_text()
    assert page.locator("#release-notes-body h2").inner_text() == "Safe heading"
    assert page.locator("#release-notes-body img, #release-notes-body script").count() == 0
    assert page.locator('#release-notes-body a[href^="javascript:"]').count() == 0
    assert page.evaluate("window.releaseNoteAttack || null") is None
    assert not any("example.com/track" in url for url in requests)
    assert page.locator('#release-notes-body a[href="https://github.com/"]').get_attribute(
        "rel") == "noopener noreferrer"
    assert page.locator("#release-notes-article").is_visible()

"""Opening a world the app is already reopening shows one notice, not two.

At start the app reopens the last world by itself, with no button, so a slow
open holds a "Still opening" notice of its own. An author who clicks Resume
meanwhile asked for the same world: that request joins the open already
under way instead of starting a second one with a second, identical notice.
"""
from __future__ import annotations

import pytest

pytestmark = pytest.mark.e2e


def test_resume_while_the_app_reopens_the_world_shows_one_notice(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    world_id = page.evaluate("() => state.activeWorldId")
    details, held = [], []

    def slow_detail(route):
        # Only the world's own detail read, held until the notice is on show.
        details.append(route.request.url)
        held.append(route)

    page.route(f"**/api/worlds/{world_id}", slow_detail)
    atlas_page.reload()
    # The app is reopening the world on its own; Resume asks for it again.
    resume = page.locator(f'[data-ui-action="open-world"][data-world-id="{world_id}"]').first
    resume.wait_for(state="visible")
    resume.click()
    notices = page.locator(".interaction-notice", has_text="Still opening")
    notices.first.wait_for(state="visible", timeout=20_000)
    assert notices.count() == 1
    for route in held:
        route.continue_()
    page.locator("#tab-studio.active").wait_for(state="visible", timeout=60_000)
    page.wait_for_function("""() =>
      document.getElementById('active-world-title')?.textContent
        ?.includes('Meridian Test World')
    """)
    assert notices.count() == 0
    # One open, one detail read: the panels were not filled twice.
    assert len(details) == 1

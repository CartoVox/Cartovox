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
    heads, details, held = [], [], []
    detail_url = f"{atlas_page.server.url.rstrip('/')}/api/worlds/{world_id}"
    page.on("request", lambda req: details.append(req.url) if req.url == detail_url else None)

    def slow_detail(route):
        # Hold the first read before the map opens so Resume can join it.
        heads.append(route.request.url)
        held.append(route)

    page.route(detail_url + "?part=head*", slow_detail)
    atlas_page.reload(wait_for_settled=False)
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
    atlas_page.wait_until_settled()
    assert notices.count() == 0
    # One open, one detail read: the panels were not filled twice.
    assert len(heads) == len(details) == 1


def test_the_world_map_leaves_other_workspaces_to_read_on_open(atlas_page):
    page = atlas_page.page
    workspace_reads = {'historical-map': [], 'plates': [], 'calendars': []}

    def remember_read(request):
        route = request.url.rsplit('/', 1)[-1]
        if request.method == 'GET' and route in workspace_reads:
            workspace_reads[route].append(request.url)

    page.on('request', remember_read)
    atlas_page.open_fixture_world()
    atlas_page.wait_until_settled()
    assert workspace_reads == {"historical-map": [], "plates": [], "calendars": []}
    with page.expect_response(lambda response: response.url.endswith('/historical-map')) as read:
        atlas_page.open_workspace('write', 'chronicle')
    assert read.value.ok
    assert len(workspace_reads['historical-map']) == 1
    with page.expect_response(lambda response: response.url.endswith('/plates')) as read:
        atlas_page.open_workspace('world', 'atlas')
    assert read.value.ok

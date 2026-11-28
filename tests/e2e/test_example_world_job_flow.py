"""The starter world uses the same durable job surface as every other build."""

import pytest


pytestmark = pytest.mark.e2e


def test_example_build_shows_progress_immediately_and_reattaches_after_reload(
        atlas_page):
    from playwright.sync_api import expect

    page = atlas_page.page
    started = {"value": False}
    world_id = "world_example_browser"

    page.route("**/api/worlds", lambda route: route.fulfill(
        json={"worlds": []}))

    def example(route):
        if route.request.method == "POST":
            started["value"] = True
            route.fulfill(json={"status": "started", "world_id": world_id})
            return
        route.fulfill(json={
            "status": "building" if started["value"] else "absent",
            "world_id": world_id if started["value"] else None,
            "cost": {"seconds": [80, 300], "estimated_mb": 275},
        })

    def active(route):
        running = []
        if started["value"]:
            running.append({
                "kind": "generation", "world_id": world_id,
                "status": "running", "progress": 12,
                "current_step": "Carving example coastlines",
                "elapsed": 4, "eta": 80,
            })
        route.fulfill(json={"running": running, "finished": []})

    page.route("**/api/example-world", example)
    page.route("**/api/generate/active", active)
    hold_next_poll = {"value": False}
    held_polls = []

    def status(route):
        if hold_next_poll["value"]:
            hold_next_poll["value"] = False
            held_polls.append(route)
            # Request events precede route interception. Signal the retained
            # route itself so reload cannot race the handler's receipt.
            page.evaluate("window.__testHeldGenerationPoll = true")
            return
        route.fulfill(json={
            "kind": "generation", "world_id": world_id,
            "status": "running", "cancellable": True,
            "progress": 12, "current_step": "Carving example coastlines",
            "elapsed": 4, "eta": 80, "logs": ["Example recipe accepted"],
            "log_from": 0, "log_total": 1,
        })

    page.route("**/api/generate/status?*", status)

    atlas_page.failures.ignore_navigation_aborts = True
    try:
        page.reload(wait_until="domcontentloaded")
    finally:
        atlas_page.failures.ignore_navigation_aborts = False
    page.locator("#tab-archive.active").wait_for(state="visible")
    offer = page.locator("#archive-grid [data-example-world-action]")
    offer.wait_for(state="visible")
    expect(offer).to_have_text("Build the example world")
    offer.click()

    expect(page.locator("#generation-modal")).to_be_visible()
    expect(page.locator("#generation-dock")).to_be_visible()
    expect(page.locator("#generation-subtitle")).to_contain_text(
        "Example world")
    expect(page.locator("#generation-step-text")).to_have_text(
        "Carving example coastlines", timeout=5_000)
    expect(page.locator("#dock-step")).to_have_text(
        "Carving example coastlines")
    expect(page.locator("#btn-cancel-generation")).to_be_visible()
    assert page.evaluate(
        "sessionStorage.getItem('cartovox.lastJob')") == world_id

    page.locator("#btn-work-elsewhere").click()
    expect(page.locator("#generation-modal")).to_be_hidden()
    expect(page.locator("#generation-dock")).to_be_visible()

    # A reload must rediscover and reattach the same server-owned job rather
    # than falling back to a disabled card with no progress surface.
    # Keep one status GET in flight so navigation cancellation is exercised
    # every time, rather than only when the full suite happens to reload mid-poll.
    # The held route says so itself: waiting for a request event instead
    # missed a poll already sent when the hold was set (its event came
    # first, its route after), and no other poll follows a held one.
    hold_next_poll["value"] = True
    page.wait_for_function("window.__testHeldGenerationPoll === true",
                           timeout=30_000)
    assert len(held_polls) == 1
    atlas_page.failures.ignore_navigation_aborts = True
    try:
        page.reload(wait_until="domcontentloaded")
    finally:
        atlas_page.failures.ignore_navigation_aborts = False
    page.locator("#tab-archive.active").wait_for(state="visible")
    expect(page.locator("#generation-dock")).to_be_visible(timeout=5_000)
    expect(page.locator("#dock-step")).to_have_text(
        "Carving example coastlines")
    expect(page.locator("#archive-grid [data-example-world-action]")).to_have_text(
        "View build progress")
    page.locator("#archive-grid [data-example-world-action]").click()
    expect(page.locator("#generation-modal")).to_be_visible()
    expect(page.locator("#generation-dock")).to_contain_text("Carving example coastlines")
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")

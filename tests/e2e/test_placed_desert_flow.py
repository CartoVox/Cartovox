"""Browser journey: the tester's desert, from the sentence to the built world.

"One of the main things in my world is a large desert in the center of
continent. No matter how I prompt it, I never get a desert." The sentence
was read and offered as a placed climate, but a search started straight
after typing ignored it, no card showed it and nothing measured it. Now
Search candidates waits for the live reading, the cards apply and measure
the desert, and the built world is re-checked against its card
(world/card_climate.py, world/climate_zones.py, web/search-suggestions.js).
"""
from __future__ import annotations

import pytest

from e2e.candidate_helpers import BUILD_TIMEOUT, SEARCH_TIMEOUT, whole_search

from e2e.test_v082_flow import story_box

pytestmark = pytest.mark.e2e

SENTENCE = "A large desert in the center of the continent"
PLACED = "Placed desert, centre: share of the zone that is desert"


def _desert(card):
    return next((check for check in (card.get("contract") or {}).get("checks") or []
                 if check.get("label") == PLACED), None)


def test_the_testers_desert_is_applied_searched_shown_built_and_kept(atlas_page):
    page = atlas_page.page
    atlas_page.open_workspace("create", "explorer")
    if page.get_by_role("button", name="Generate a world").is_visible():
        page.get_by_role("button", name="Generate a world").click()
        page.get_by_role("button", name="Writing and world building").click()
    # A Quick search: 24 seeds.
    page.locator("#create-step-candidates").click()
    page.locator("#candidate-search-depth").select_option("24")
    page.locator("#create-step-describe").click()

    # Search immediately after typing. Its single request must carry the
    # live reading even if the debounce has not finished yet.
    sent = []
    page.on("request", lambda request: sent.append(request.post_data_json)
            if request.url.endswith("/api/search") and request.method == "POST" else None)
    with page.expect_response(lambda response: response.url.endswith("/api/search")
                              and response.json().get("status") == "completed",
                              timeout=SEARCH_TIMEOUT) as pending:
        story_box(page).fill(SENTENCE)
        page.locator("#btn-create-to-candidates").click()
    searched = next(body for body in sent if body and "brief" in body)
    assert searched["brief"]["climate_zones"] == [
        {"climate": "desert", "where": "centre", "size": "large"}]
    data = whole_search(atlas_page, pending.value.json())
    assert data["budget"] == 24 and data["results"]
    # Every card applied the desert and measured it.
    deserts = [_desert(card) for card in data["results"]]
    assert all(check is not None and check["value"] is not None for check in deserts)
    passing = [card for card, check in zip(data["results"], deserts) if check["passed"]]
    assert passing, [check["value"] for check in deserts]
    page.locator("#seed-grid .candidate-card").first.wait_for()
    assert page.evaluate("(state.activeBrief?.climate_zones || []).length") == 1

    # The card whose desert holds most surely, chosen, says so in its detail.
    best = max(passing, key=lambda card: _desert(card)["value"])
    seed = str(best["seed"])
    page.locator(f'#seed-grid .candidate-pick[data-seed="{seed}"]').click()
    page.locator("#candidate-detail-checks").filter(has_text="Placed desert").wait_for()

    page.locator("#btn-create-to-choose").click()
    page.locator("#create-stage-build").wait_for(state="visible")
    assert page.locator("#create-chosen-seed").inner_text() == seed
    # Measured again at the grid a Quick build simulates, desert included.
    page.wait_for_function(
        "document.getElementById('create-choose').dataset.checks === 'detail'",
        timeout=SEARCH_TIMEOUT)
    page.locator("#create-choose-checks").filter(has_text="Placed desert").wait_for()
    page.locator(".create-make-option:has(#create-make-quick)").click()
    generate = page.get_by_role("button", name="Create Quick world", exact=True)
    with page.expect_response(lambda response: response.url.endswith("/api/generate"),
                              timeout=60_000) as started:
        generate.click()
    payload = started.value.request.post_data_json
    assert payload["brief"]["climate_zones"] == searched["brief"]["climate_zones"]
    assert payload["candidate"]["inputs_hash"] == data["inputs_hash"]
    world_id = started.value.json()["world_id"]
    page.locator("#btn-view-generated-world").wait_for(state="visible", timeout=BUILD_TIMEOUT)
    # The folder took the world's name when its first build ended
    # (world/world_move.py); the page knows where it went.
    world_id = page.evaluate("id => window.AtlasWorldFolder.current(id)", world_id)
    page.wait_for_function("id => state.activeWorldId === id", arg=world_id,
                           timeout=60_000)

    # The built world has its desert, and the card's promise about it held.
    world = page.evaluate("id => fetch(`/api/worlds/${id}`).then(r => r.json())", world_id)
    promise = world["candidate_promise"]
    assert promise["inputs_match"] is True
    row = next(row for row in promise["checks"] if row["label"] == PLACED)
    assert row["card_passed"] is True and row["saved"] is not None
    assert row["held"] is True, row
    saved = next(check for check in world["story_checks"] if check["label"] == PLACED)
    assert saved["passed"] is True
    zones = (world.get("summary") or {}).get("climate_zones") or (
        world.get("stats") or {}).get("climate_zones")
    if zones:
        assert zones["zones"][0]["climate"] == "desert"
    # The world's own summary lists it among the saved-world checks.
    listed = page.locator(".saved-story-checks li").filter(has_text="Placed desert")
    listed.first.wait_for(state="attached")
    assert "Kept:" in listed.first.text_content()

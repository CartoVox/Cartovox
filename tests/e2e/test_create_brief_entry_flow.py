"""Set up a world by hand or from its story, and follow the settings from a candidate."""
import re

import pytest
from playwright.sync_api import expect

from test_brief_describe_choices_flow import _describe


pytestmark = pytest.mark.e2e


@pytest.mark.viewports("desktop", "compact")
def test_two_ways_into_create_share_the_same_controls(atlas_page):
    page = _describe(atlas_page)
    expect(page.locator("#btn-create-to-candidates")).to_have_text("Search with these settings")
    page.locator("#btn-brief-set").click()
    expect(page.locator("#brief-tab-planet")).to_have_attribute("aria-selected", "true")
    expect(page.locator("#brief-index")).to_contain_text("Every setting")
    expect(page.locator("#brief-wetness")).to_be_visible()
    page.locator("#btn-brief-write").click()
    expect(page.locator("#brief-story-privacy")).to_contain_text("uses no AI and sends nothing")
    story = page.locator("#brief-thesis")
    expect(story).to_be_focused()
    story.fill("A lush world of rainforests and a broken archipelago.")
    cue = page.locator("#brief-thesis-reading .thesis-chip.is-applied").filter(
        has=page.locator('[data-brief-control="brief-wetness"]'))
    cue.get_by_role("button", name=re.compile("Planet.*Rainfall")).click()
    wetness = page.locator("#brief-wetness")
    expect(wetness).to_be_focused()
    expect(wetness).to_have_value("lush")
    expect(page.locator("[data-brief-target-active]")).to_contain_text("From your story")
    expect(page.locator('#brief-tab-planet [data-brief-state="planet"]')).to_contain_text("from your story")
    wetness.select_option("arid")
    expect(page.locator('[data-brief-cue-source="yours"]')).to_contain_text("Your choice wins")
    expect(wetness).to_have_value("arid")

    def completed(route):
        body = {**route.request.post_data_json, "progressive": False, "width": 60, "height": 30}
        response = route.fetch(post_data=body, timeout=120_000)
        assert response.ok
        route.fulfill(json={**response.json(), "status": "completed"})

    page.route("**/api/search", completed)
    page.locator("#create-step-candidates").click()
    page.locator("#candidate-search-depth").select_option("24")
    page.locator("#btn-roll-batch").click()
    first = page.locator("#seed-grid .candidate-card").first
    expect(first).to_be_visible(timeout=120_000)
    first.locator(".candidate-pick").click()
    why = page.locator("#candidate-detail-why")
    expect(why).to_contain_text("Change these settings")
    why.get_by_role("button", name=re.compile("Land.*Shape")).click()
    expect(page.locator("#brief-tab-land")).to_have_attribute("aria-selected", "true")
    expect(page.locator("#preset-pills[data-brief-target-active], [data-brief-target-active] #preset-pills")).to_be_visible()
    expect(wetness).to_have_value("arid")
    page.unroute_all(behavior="wait")

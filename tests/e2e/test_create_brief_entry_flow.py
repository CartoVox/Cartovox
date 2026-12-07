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


@pytest.mark.viewports("desktop", "compact")
def test_brief_reference_inserts_examples_into_story_and_limits(atlas_page):
    page = _describe(atlas_page)
    page.locator("#btn-brief-write").click()
    story = page.locator("#brief-thesis")
    story.fill("A sea of liquid methane.")
    page.locator("#btn-brief-vocabulary").click()
    reference = page.locator("#brief-vocabulary")
    expect(reference).to_contain_text("Offers a 30° axial tilt for review.")
    reference.get_by_role("button", name="Insert Tilt 30°.", exact=True).click()
    expect(story).to_have_value("A sea of liquid methane. Tilt 30°.")
    expect(story).to_be_focused()
    page.wait_for_function("state.briefReading?.cues.some(cue => cue.field === 'settings.axial_tilt_deg')")
    expect(page.locator("#brief-thesis-reading")).to_contain_text("Methane or acid seas")

    story.fill("A chain of islands under twin suns with several moons.")
    page.wait_for_function("""state.briefReading?.cues.some(cue => cue.field === 'settings.star_system')
      && state.briefReading.cues.some(cue => cue.value === 'archipelago')""")
    expect(page.locator("#brief-thesis-reading")).to_contain_text("Sky setup")
    story.fill("A sea of liquid methane. Tilt 30°.")

    page.locator("#brief-tab-limits").click()
    prefer = page.locator("#brief-prefer")
    prefer.fill("many islands")
    page.locator("#btn-brief-limit-vocabulary").click()
    reference = page.locator("#brief-limit-vocabulary")
    for field, phrase, value in (
        ("must-have", "20 to 40 islands", "20 to 40 islands"),
        ("prefer", "highest peak 6 ± 1 km", "many islands, highest peak 6 ± 1 km"),
        ("avoid", "polar land at least 10%", "polar land at least 10%"),
    ):
        reference.get_by_role("button", name=f"Insert {phrase}", exact=True).click()
        expect(page.locator(f"#brief-{field}")).to_have_value(value)
    page.wait_for_function("""state.briefReading?.search_contract?.checks?.some(
      check => check.metric === 'polar_land_share' && check.mode === 'avoid' && check.outside)""")
    expect(story).to_have_value("A sea of liquid methane. Tilt 30°.")

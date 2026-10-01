"""The welcome's first panel: click a place on a finished map, read why.

The suite's start-up script marks the welcome as seen; this journey forgets
that, so the first run is the first run again.
"""

import pytest


pytestmark = pytest.mark.e2e


def _welcome(atlas_page):
    page = atlas_page.page
    page.evaluate("() => localStorage.removeItem('cartovox.tourSeenVersion.v1')")
    atlas_page.reload()
    page.locator("#tour-modal:not(.hidden)").wait_for(state="visible")
    page.locator("#tour-why").wait_for(state="visible")
    # The readings are baked; the buttons wake as soon as they have arrived.
    page.wait_for_function(
        "() => !document.querySelector('[data-tour-why-pick=\"dry\"]').disabled")
    return page


def _card(page):
    return page.evaluate("""() => JSON.stringify(
        document.querySelector('#tour-modal .tour-content').getBoundingClientRect())""")


def test_a_click_on_the_map_answers_why_without_moving_the_card(atlas_page):
    page = _welcome(atlas_page)
    if atlas_page.viewport["width"] < 900:
        pytest.skip("the narrow welcome is a scrolling sheet, not the card")
    before = _card(page)

    page.locator('[data-tour-why-pick="dry"]').click()
    reading = page.locator("#tour-why-reading")
    assert "why is it dry here?" in reading.inner_text().lower()
    assert "Annual rainfall is" in reading.inner_text()
    assert page.locator("#tour-why-mark").is_visible()
    assert _card(page) == before, "the answer grew or moved the card"

    # Now anywhere on the map: the answer changes, the card does not.
    image = page.locator("#tour-figure img[data-tour-why-map]")
    box = image.bounding_box()
    first = reading.inner_text()
    clicked = None
    for fx, fy in ((0.42, 0.45), (0.8, 0.3), (0.55, 0.75)):
        page.mouse.click(box["x"] + box["width"] * fx, box["y"] + box["height"] * fy)
        if reading.inner_text() != first:
            clicked = reading.inner_text()
            break
    assert clicked, "clicking the map never changed the answer"
    assert _card(page) == before

    # Close, Skip and Next are where they were.
    assert page.locator("#tour-next").is_visible()
    assert page.locator("#tour-skip").is_visible()
    page.locator("#tour-modal [data-close-tour]").click()
    page.locator("#tour-modal").wait_for(state="hidden")
    seen = page.evaluate("() => localStorage.getItem('cartovox.tourSeenVersion.v1')")
    assert seen


def test_the_rest_of_the_welcome_is_unchanged(atlas_page):
    page = _welcome(atlas_page)
    page.locator("#tour-next").click()
    page.locator("#tour-why").wait_for(state="hidden")
    assert page.locator("#tour-text").is_visible()
    page.keyboard.press("Escape")
    page.locator("#tour-modal").wait_for(state="hidden")
    assert page.evaluate(
        "() => Boolean(localStorage.getItem('cartovox.tourSeenVersion.v1'))")

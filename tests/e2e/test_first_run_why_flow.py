"""The welcome's map: click a place on a finished world, read why.

The suite's start-up script marks the welcome and the title screen as seen;
this journey forgets both and lists the Library empty, so the first run is
the first run again. Since 1.0
the welcome is a card on the title screen.
"""

import pytest


pytestmark = pytest.mark.e2e


def _welcome(atlas_page):
    page = atlas_page.page
    # A newcomer: no worlds saved (with any, the welcome steps aside).
    atlas_page.as_newcomer()
    page.evaluate("() => sessionStorage.removeItem('cartovox.titleScreenSeen')")
    atlas_page.reload()
    page.locator('[data-title-action="help"]').click()
    page.locator('[data-title-welcome-open]').click()
    page.locator("#title-welcome").wait_for(state="visible")
    # The readings are baked; the buttons wake as soon as they have arrived.
    page.wait_for_function(
        "() => !document.querySelector('[data-tour-why-pick=\"dry\"]').disabled")
    return page


def _inside_the_window(page):
    return page.evaluate("""() => {
      const box = document.getElementById('title-welcome').getBoundingClientRect();
      return box.top >= 0 && box.bottom <= innerHeight && box.left >= 0 && box.right <= innerWidth;
    }""")


@pytest.mark.viewports('desktop', 'laptop', reason='the narrow welcome flows under the menu')
def test_a_click_on_the_map_answers_why_and_back_brings_the_welcome(atlas_page):
    page = _welcome(atlas_page)

    page.locator('[data-tour-why-pick="dry"]').click()
    reading = page.locator("#tour-why-reading")
    assert "why is it dry here?" in reading.inner_text().lower()
    assert "Annual rainfall is" in reading.inner_text()
    assert page.locator("#tour-why-mark").is_visible()
    assert _inside_the_window(page)

    # Now anywhere on the map: the answer changes.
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
    assert _inside_the_window(page)

    # The three ways on never moved out of view.
    for way in ("#tour-example", "#tour-own", "#title-welcome-close"):
        assert page.locator(way).is_visible(), way
    page.locator("#tour-why-again").click()
    assert page.locator("#tour-text").is_visible()
    page.locator("#title-welcome-close").click()
    page.locator("#title-welcome").wait_for(state="hidden")
    assert page.locator("#title-screen").is_visible()
    seen = page.evaluate("() => localStorage.getItem('cartovox.tourSeenVersion.v1')")
    assert seen


def test_leaving_the_title_screen_counts_as_seeing_the_welcome(atlas_page):
    page = _welcome(atlas_page)
    page.locator('[data-title-action="library"]').click()
    page.wait_for_function("document.documentElement.dataset.titleScreen === 'left'")
    assert page.evaluate(
        "() => Boolean(localStorage.getItem('cartovox.tourSeenVersion.v1'))")
    assert page.evaluate("() => !document.documentElement.hasAttribute('data-title-welcome')")

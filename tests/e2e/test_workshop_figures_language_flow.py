"""The world-shape workshops write their figures as the reader's language does.

The 1.1.5 bug hunt opened the Flat world workshop in German: "Die Sonne
kreist 1,803 km von der Mitte", which a German reader takes for 1.8 km, and
a "2,000 km" scale. The workshops wrote every figure in the device's locale
(toLocaleString) whatever the interface language; they now use
web/formatting.js, as the rest of the app does.
"""
import re

import pytest

from browser_helpers import open_library_shape, open_world_shape, ring_step

pytestmark = pytest.mark.e2e


@pytest.mark.viewports("desktop", reason="the figures are the same at every size")
def test_the_flat_world_workshop_writes_german_figures(atlas_page):
    page = atlas_page.page
    page.evaluate("atlasAppSettings.set({appearance: {language: 'de'}})")
    atlas_page.reload()
    page.wait_for_function("document.documentElement.lang === 'de'")
    open_library_shape(page, "flat")
    dialog = page.locator("#flat-world-dialog")
    reading = dialog.locator(".ring-stage-reading")
    page.wait_for_function(
        "el => /\\d/.test(el.textContent)", arg=reading.element_handle())
    text = reading.inner_text()
    # Thousands are grouped with a point (or a thin space), never a comma.
    assert not re.search(r"\d,\d{3}\b", text), text
    assert re.search(r"\d[.\s]\d{3} km", text), text
    dialog.locator("header button").last.click()

    # The ringworld's cross-section ("1,910 km bis zur Drehachse") and its
    # readings below the ring.
    open_world_shape(page, "ringworld")
    ring = page.locator("#ringworld-dialog")
    page.wait_for_function("""() => [...document.querySelectorAll('#ringworld-dialog svg text')]
      .some(node => /\\d km/.test(node.textContent))""")
    words = ring.evaluate("el => [...el.querySelectorAll('svg text')].map(n => n.textContent).join(' | ')"
                          " + ' || ' + el.innerText")
    # The default ring: a 2,000 km floor 1,910 km from the axis, turning in
    # 0.7702 h, and air that halves every 5.846 km.
    for english in ("2,000 km", "1,910 km", "0.7702 h", "5.846 km"):
        assert english not in words, (english, words)
    assert "5,846 km" in words, words
    ring.locator("header button").last.click()

    # A doughnut candidate's card: its land share was "30.0%" in German.
    open_world_shape(page, "torus")
    torus = page.locator("#torus-dialog")
    ring_step(torus, "candidates")
    torus.locator("[name=seed]").fill("7")
    count = torus.locator("[name=count]")
    count.select_option(count.locator("option").first.get_attribute("value"))
    find = page.evaluate("AtlasInterfaceLanguage.t('Find candidates')")
    torus.get_by_role("button", name=find, exact=True).click()
    card = torus.locator(".ringworld-cards article").first
    card.wait_for(timeout=120_000)
    facts = card.locator("dd").all_inner_texts()
    assert re.fullmatch(r"\d+,\d%", facts[0]), facts

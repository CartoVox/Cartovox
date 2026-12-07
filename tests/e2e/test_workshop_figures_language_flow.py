"""The world-shape workshops write their figures as the reader's language does.

The 1.1.5 bug hunt opened the Flat world workshop in German: "Die Sonne
kreist 1,803 km von der Mitte", which a German reader takes for 1.8 km, and
a "2,000 km" scale. The workshops wrote every figure in the device's locale
(toLocaleString) whatever the interface language; they now use
web/formatting.js, as the rest of the app does.
"""
import re

import pytest

from browser_helpers import open_library_shape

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
    assert re.search(r"\d[.   ]\d{3} km", text), text

"""A climate plausibility finding is shown where it is, and explained there.

Author-experience audit, 22 October 2026: warnings as a repair workflow,
and "Explain this cell next step". The World overview's Project findings
include the climate checks that name places (world/climate_lab.py
plausibility). The fixture world has one: temperature its named causes do
not explain. Show on map frames and outlines the cells around its worst
place, as a Simulation health finding's Show on map does, and Explain this
cell opens the cell inspector's climate attribution at that worst cell.
"""
from __future__ import annotations

import pytest

pytestmark = pytest.mark.e2e


def _reveal(page, control):
    """The first finding is open; the rest wait behind "more"."""
    control.wait_for(state="attached")
    if not control.is_visible():
        page.locator(".project-findings-more > summary").click()
    control.scroll_into_view_if_needed()
    return control


@pytest.mark.viewports('desktop', reason='the finding and the map, not the layout, are the point')
def test_a_plausibility_finding_outlines_its_place_and_explains_its_worst_cell(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    page.wait_for_function("""() => (state.climatePlausibility?.checks || [])
      .some(check => check.id === 'climate.unexplained_temperature' && check.place)""")
    worst = page.evaluate("""() => state.climatePlausibility.checks
      .find(check => check.id === 'climate.unexplained_temperature').locations[0]""")
    atlas_page.open_world_panel()
    finding = page.locator(".project-finding").filter(has_text="Temperature the causes do not explain")
    show = _reveal(page, finding.locator('[data-ui-action="plausibility-focus"]'))
    clipped = page.evaluate("""() => [...document.querySelectorAll('.project-finding-actions button')]
      .filter(button => button.offsetParent && (button.scrollWidth > button.clientWidth + 1
        || button.scrollHeight > button.clientHeight + 1)).map(button => button.textContent.trim())""")
    assert not clipped, clipped
    assert "Explain this cell" in finding.inner_text()
    show.click()
    page.locator("#map-point-overlay .map-focus-area-edge").wait_for(state="attached")
    page.wait_for_function("state.mapZoom > 1")

    atlas_page.open_world_panel()
    _reveal(page, finding.locator('[data-ui-action="plausibility-explain"]')).click()
    page.locator("#cell-why .cell-why-block").first.wait_for(state="visible", timeout=60_000)
    # The inspector reads the finding's worst cell, not the outline's middle.
    place = page.evaluate("state.reportPlace")
    assert abs(float(place["latitude"]) - worst["latitude_deg"]) < 1e-6
    assert abs(float(place["longitude"]) - worst["longitude_deg"]) < 1e-6

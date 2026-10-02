"""Opening a world from the Library starts it clean.

A tester: "whenever I open a new world from library it opens in sculpt mode
with settlement or some markers on the map". The World panel manager
remembered the last tool panel (the Sculptor) in cartovox.collapsedPanels.v1
and reopened it -- with its settlement and landmark markers -- on every world
opened afterwards, even after a restart; the map also reopened on the layer
the last world was left on. An author's own open now shows the world's home
map with no tool panel and no overlay. A reload of the same world (an adopted
rebuild draft) still keeps where the author was.
"""
from __future__ import annotations

import pytest

pytestmark = pytest.mark.e2e

STATE = """() => ({
  sculptor: !!document.querySelector('#editor-toolbar[open]'),
  render: !!document.querySelector('#render-studio[open]'),
  markers: document.querySelectorAll('.lore-marker, .sculpt-landmark-overlay *').length,
  view: document.getElementById('map-view-name')?.textContent || '',
})"""


def _open_from_library(page):
    page.locator('.workspace-btn[data-workspace="home"]').click()
    page.locator('#archive-grid [data-ui-action="open-world"]').first.click()
    page.locator("#tab-studio.active").wait_for(state="visible")
    page.wait_for_function(
        "() => !document.querySelector('#active-world-badge:not([hidden])')"
        " || true")
    page.wait_for_timeout(1500)


def test_a_world_opened_from_the_library_shows_its_home_map_and_no_tools(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    home = page.evaluate(STATE)["view"]
    atlas_page.open_world_tool("#btn-open-sculptor")
    page.locator("#editor-toolbar[open]").wait_for(state="visible")
    page.evaluate("selectMapView('biomes')")
    page.wait_for_timeout(500)
    assert page.evaluate(STATE)["sculptor"] is True

    _open_from_library(page)
    opened = page.evaluate(STATE)
    assert opened["sculptor"] is False and opened["render"] is False
    assert opened["markers"] == 0
    assert opened["view"] == home

    # And after a restart nothing is waiting to reopen either.
    atlas_page.reload()
    _open_from_library(page)
    assert page.evaluate(STATE)["sculptor"] is False

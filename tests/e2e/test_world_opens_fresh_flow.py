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


def _open_from_library(atlas_page, home):
    page = atlas_page.page
    page.locator('.workspace-btn[data-workspace="home"]').click()
    button = page.locator('#archive-grid [data-ui-action="open-world"]').first
    world = button.get_attribute('data-world-id')
    with page.expect_response(f'**/api/worlds/{world}') as response:
        button.click()
    assert response.value.ok
    page.locator("#tab-studio.active").wait_for(state="visible")
    page.locator('#active-world-badge').wait_for(state='hidden')
    page.wait_for_function("name => document.getElementById('map-view-name')?.textContent === name", arg=home)
    atlas_page.wait_for_map_ready()


def test_a_world_opened_from_the_library_shows_its_home_map_and_no_tools(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    home = page.evaluate(STATE)["view"]
    atlas_page.open_world_tool("#btn-open-sculptor")
    page.locator("#editor-toolbar[open]").wait_for(state="visible")
    page.evaluate("selectMapView('biomes')")
    atlas_page.wait_for_map_ready()
    assert page.evaluate(STATE)["sculptor"] is True

    _open_from_library(atlas_page, home)
    opened = page.evaluate(STATE)
    assert opened["sculptor"] is False and opened["render"] is False
    assert opened["markers"] == 0
    assert opened["view"] == home

    # And after a restart nothing is waiting to reopen either.
    atlas_page.reload()
    # The reload reopens the world by itself; this open is the author's own.
    atlas_page.wait_until_settled()
    _open_from_library(atlas_page, home)
    assert page.evaluate(STATE)["sculptor"] is False

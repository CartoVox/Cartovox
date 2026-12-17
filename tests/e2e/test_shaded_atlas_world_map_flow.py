"""The Shaded atlas on the World map (FK-9): chosen from Map look, the World
map's close tiles are drawn in it at their own revision, with the look's
shore ink; going back to Natural draws Natural's tiles again; the saved
world is untouched."""
import hashlib

import pytest
from playwright.sync_api import expect

from world import map_tiles

pytestmark = pytest.mark.e2e

#: world/shaded_atlas.py RIM_INK (22, 56, 74).
ATLAS_SHORE = '#16384a'
NATURAL_SHORE = '#364a39'


def _choose(page, look):
    with page.expect_response(lambda r: r.request.method == 'PATCH'
                              and r.url.endswith('/presentation')) as saved:
        page.locator('#map-style-select').select_option(look)
    assert saved.value.ok
    expect(page.locator('#map-style-select')).to_have_value(look)
    page.wait_for_function("""look => state.mapPresentation?.map_style === look
      && document.querySelector('#map-viewport').getAttribute('aria-busy') !== 'true'""",
                           arg=look, timeout=90_000)


def _close_tiles(page, shore):
    """Zoom in until the sharp tiles on screen carry ``shore``'s ink."""
    page.evaluate('state.mapZoom = 6; updateMapTransform()')
    page.wait_for_function("""shore => {
      const inks = [...document.querySelectorAll(
        '.map-sharp-layer path[data-geography="coastline"]')].map(p => p.getAttribute('stroke'));
      return inks.length && inks.every(ink => ink === shore) && !state.mapDetailPending;
    }""", arg=shore, timeout=90_000)
    page.evaluate('state.mapZoom = 1; updateMapTransform()')


@pytest.mark.viewports('desktop', 'minimum', reason='the World map look is chosen at 960x640 too')
def test_the_world_map_s_close_tiles_are_drawn_in_the_shaded_atlas(atlas_page):
    page = atlas_page.page
    archive = atlas_page.server.world_dir / 'world_data.npz'
    before = hashlib.sha256(archive.read_bytes()).hexdigest()
    atlas_page.open_fixture_world()
    page.locator('#map-view-menu > summary').click()
    expect(page.locator('#map-style-select')).to_be_visible()

    answers = []
    page.on('response', lambda r: answers.append(r.status)
            if '/map-tile' in r.url and 'view=relief' in r.url else None)
    natural = map_tiles.revision(str(atlas_page.world_dir_now()))

    _choose(page, 'shaded_atlas')
    atlas = map_tiles.revision(str(atlas_page.world_dir_now()))
    _close_tiles(page, ATLAS_SHORE)
    assert answers and set(answers) == {200}, answers
    # Each look's tiles are kept under their own revision: never served for the other.
    assert atlas != natural

    _choose(page, 'natural')
    _close_tiles(page, NATURAL_SHORE)
    assert map_tiles.revision(str(atlas_page.world_dir_now())) == natural
    assert hashlib.sha256(archive.read_bytes()).hexdigest() == before

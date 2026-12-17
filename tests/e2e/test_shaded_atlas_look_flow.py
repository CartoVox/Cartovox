"""The Shaded atlas look: chosen from its picture in the Map look gallery,
the World map is drawn in it whole and in sharp tiles close up, nothing in
the gallery is cut off at any window size, and the saved world is untouched."""
import hashlib

import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e


def _clipped(page, selector):
    """Names whose text does not fit their box (the gallery scrolls, so a
    card below the fold is not clipped)."""
    return page.evaluate("""selector => [...document.querySelectorAll(selector)]
      .filter(el => el.offsetParent)
      .filter(el => el.scrollWidth > el.clientWidth + 1 || el.scrollHeight > el.clientHeight + 1)
      .map(el => el.textContent.trim())""", selector)


def _in_window(page, selector):
    return page.evaluate("""selector => {
      const box = document.querySelector(selector).getBoundingClientRect();
      return box.left >= 0 && box.top >= 0 && box.right <= innerWidth && box.bottom <= innerHeight;
    }""", selector)


@pytest.mark.viewports('desktop', 'minimum', reason='the gallery card and its name must fit at 960x640')
def test_the_shaded_atlas_is_chosen_from_its_picture_and_draws_the_map(atlas_page):
    page = atlas_page.page
    archive = atlas_page.server.world_dir / 'world_data.npz'
    before = hashlib.sha256(archive.read_bytes()).hexdigest()
    atlas_page.open_fixture_world()
    page.locator('#map-view-menu > summary').click()
    assert page.locator('#map-style-select option[value="shaded_atlas"]').text_content() == 'Shaded atlas'

    page.locator('[data-look-gallery-for="map-style-select"]').click()
    card = page.locator('#map-style-select-gallery [data-look="shaded_atlas"]')
    expect(card).to_be_visible()
    expect(card.locator('.map-look-name')).to_have_text('Shaded atlas')
    card.scroll_into_view_if_needed()
    page.wait_for_function("""() => {
      const img = document.querySelector('#map-style-select-gallery [data-look="shaded_atlas"] img');
      return img && img.complete && img.naturalWidth > 0;
    }""", timeout=30_000)
    assert _clipped(page, '#map-style-select-gallery .map-look-name') == []
    assert _in_window(page, '#map-style-select-gallery [data-look="shaded_atlas"]')

    with page.expect_response(lambda r: r.request.method == 'PATCH'
                              and r.url.endswith('/presentation')) as saved:
        card.click()
    assert saved.value.ok
    expect(page.locator('#map-style-select')).to_have_value('shaded_atlas')
    page.wait_for_function("""() => state.mapPresentation?.map_style === 'shaded_atlas'
      && document.querySelector('#map-viewport').getAttribute('aria-busy') !== 'true'
      && document.querySelector('#active-map-img').complete
      && document.querySelector('#active-map-img').naturalWidth > 0""", timeout=90_000)

    # Close up the map sharpens in tiles drawn in the look (the exact
    # surface and the carved light are drawn on the server).
    answers = []
    page.on('response', lambda r: answers.append(r.status) if '/map-tile' in r.url else None)
    page.evaluate('state.mapZoom = 6; updateMapTransform()')
    page.wait_for_function("""() => document.querySelector('.map-sharp-layer .map-sharp-tile svg image')
      && !state.mapDetailPending""", timeout=90_000)
    assert answers and set(answers) == {200}, answers
    page.evaluate('state.mapZoom = 1; updateMapTransform()')

    # Back to the default look: chosen as any look is.
    with page.expect_response(lambda r: r.request.method == 'PATCH'
                              and r.url.endswith('/presentation')) as saved:
        page.locator('#map-style-select').select_option('natural')
    assert saved.value.ok
    assert hashlib.sha256(archive.read_bytes()).hexdigest() == before

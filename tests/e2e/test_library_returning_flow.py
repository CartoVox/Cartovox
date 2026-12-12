"""A returning author sees their other worlds as the Library opens (hands-on U03).

The world to continue filled the first view on a laptop: a very large name,
its details, its map and its actions, so with six worlds saved none of the
others showed until the page was scrolled. On a laptop or wider it is now a
band beside a map sized to the window's height, and the shelf begins in the
first view; on a phone it stays the stacked card it was.
"""
from __future__ import annotations

import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e

OTHERS = [('world_returning_a', 'Returning Atlas'), ('world_returning_b', 'Second Shore')]


@pytest.fixture
def returning_page(atlas_page):
    from e2e.conftest import _build_saved_fixture, _remove_fixture_tree
    from world.manager import rebuild_index
    worlds = atlas_page.server.data_root / 'worlds'

    def remove():
        for world_id, _name in OTHERS:
            if (worlds / world_id).exists():
                _remove_fixture_tree(worlds / world_id)
        rebuild_index()

    remove()
    try:
        for world_id, name in OTHERS:
            _build_saved_fixture(world_id, name, 'Returning author fixture')
        atlas_page.reload()
        yield atlas_page
    finally:
        remove()


def test_other_worlds_show_beside_the_world_to_continue(returning_page):
    page = returning_page.page
    hero = page.locator('#library-continue')
    expect(hero).to_be_visible()
    resume = hero.locator('.library-continue-actions .btn-primary')
    expect(resume).to_be_in_viewport()
    continued = hero.locator('[data-world-id]').first.get_attribute('data-world-id')
    others = page.locator('#archive-grid article.world-card').filter(
        has_not=page.locator(f'[data-world-id="{continued}"]'))
    assert others.count() >= 2
    viewport = page.viewport_size
    # The navigation rail takes space outside Continue's container.
    width = hero.evaluate("""el => {
        const style = getComputedStyle(el);
        return el.clientWidth - parseFloat(style.paddingLeft) - parseFloat(style.paddingRight);
    }""")
    if viewport['width'] >= 900 and width > 780:
        # The shelf's first row starts in the first view, with room to read it.
        top = others.first.bounding_box()['y']
        assert top <= viewport['height'] - 100, (top, viewport)
        assert hero.bounding_box()['height'] <= viewport['height'] * 0.45
        # The map keeps its place beside the world's name: the illustrated
        # face of the world is still there, only sized to the window.
        media = hero.locator('.library-continue-media').bounding_box()
        name = hero.locator('#library-continue-name').bounding_box()
        assert media['x'] > name['x'] + name['width']
        assert media['height'] >= 150
    else:
        body = hero.locator('.library-continue-body').bounding_box()
        media = hero.locator('.library-continue-media').bounding_box()
        assert media['y'] >= body['y'] + body['height'] - 1
        others.first.scroll_into_view_if_needed()
        expect(others.first).to_be_in_viewport()
    # Nothing in the band is cut off at any width.
    assert hero.evaluate('''el => [...el.querySelectorAll('h2, p, dt, dd, .btn, .eyebrow, strong')]
        .every(part => part.scrollWidth <= part.clientWidth + 1)''')

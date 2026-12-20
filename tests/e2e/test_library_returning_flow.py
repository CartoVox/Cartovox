"""A returning author sees a full map and the first three worlds together."""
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
    media = hero.locator('.library-continue-media').bounding_box()
    name = hero.locator('#library-continue-name').bounding_box()
    assert media['x'] < name['x'] and name['y'] > media['y']
    assert media['height'] >= 150
    assert abs(media['width'] - hero.bounding_box()['width']) <= 1
    assert hero.bounding_box()['height'] <= viewport['height'] * 0.5
    for card in page.locator('#archive-grid .world-card').all():
        expect(card).to_be_in_viewport(ratio=1)
    # Nothing in the band is cut off at any width.
    assert hero.evaluate('''el => [...el.querySelectorAll('h2, p, dt, dd, .btn, .eyebrow, strong')]
        .every(part => part.scrollWidth <= part.clientWidth + 1)''')

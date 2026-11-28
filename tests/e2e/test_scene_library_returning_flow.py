"""A returning author's scenes come first, and each can be told apart (U03, U04).

The scene library opened on three large creation cards and the New blank
scene form, so saved scenes started near the bottom of the window; and a
saved scene was a text row, so two cards could both read "My scene ·
Ljosgardr". Saved scenes now lead, newest first, each with a picture of its
map, its world and when it was last edited, and the list says when it spans
several worlds; the ways to start another follow, compact.
"""
from __future__ import annotations

import shutil

import pytest
from playwright.sync_api import expect

from test_standalone_scene_flow import navigating

pytestmark = pytest.mark.e2e


def _library(atlas_page, query=''):
    page = atlas_page.page
    with navigating(atlas_page):
        page.goto(atlas_page.server.url.rstrip('/') + '/scene-studio.html' + query)
    expect(page.locator('#scene-create-submit')).to_be_enabled()
    return page


def test_saved_scenes_lead_with_their_picture_world_and_date(atlas_page):
    from world import scene_projects
    shutil.rmtree(atlas_page.server.data_root / 'scenes', ignore_errors=True)
    link = {'world_id': 'world_professionalization'}
    scene_projects.create('My scene', link=link)
    scene_projects.create('My scene', link=link)
    scene_projects.create('Tavern brawl', 'wide')
    page = _library(atlas_page)
    cards = page.locator('#scene-list .scene-card')
    expect(cards).to_have_count(3)
    # Saved work first: the list comes before the ways to start another.
    assert page.evaluate("""document.getElementById('scene-saved').compareDocumentPosition(
        document.getElementById('scene-start')) & Node.DOCUMENT_POSITION_FOLLOWING""")
    expect(page.get_by_role('heading', name='Start another scene', exact=True)).to_be_visible()
    first = cards.first.bounding_box()
    assert first['y'] < page.viewport_size['height'] - 120, first
    assert first['y'] < page.locator('.scene-starter').first.bounding_box()['y']
    # Each card shows its map, its world and when it was last edited.
    for index in range(3):
        card = cards.nth(index)
        picture = card.locator('.scene-card-media img')
        expect(picture).to_be_visible()
        page.wait_for_function('image => image.complete && image.naturalWidth > 0',
                               arg=picture.element_handle())
        assert card.locator('.scene-card-when time').get_attribute('datetime')
        expect(card.locator('.scene-card-world')).not_to_be_empty()
        expect(card.get_by_role('button', name='Play on tabletop:', exact=False)).to_have_text('Play on tabletop')
    worlds = cards.locator('.scene-card-world').all_inner_texts()
    assert worlds.count('Meridian Test World') == 2 and 'Independent scene' in worlds
    # The collection says it spans more than one world.
    expect(page.locator('#scene-library-scope')).to_have_text('From Meridian Test World and independent scenes')
    # Nothing on a card is cut off at this width.
    assert cards.first.evaluate('''card => [...card.querySelectorAll('h3, p, .btn')]
        .every(part => part.scrollWidth <= part.clientWidth + 1)''')
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth + 1')


def test_a_library_filtered_to_one_world_does_not_claim_several(atlas_page):
    from world import scene_projects
    shutil.rmtree(atlas_page.server.data_root / 'scenes', ignore_errors=True)
    scene_projects.create('Harbour', link={'world_id': 'world_professionalization'})
    page = _library(atlas_page, '?world_id=world_professionalization')
    expect(page.locator('#scene-list .scene-card')).to_have_count(1)
    expect(page.locator('#scene-filter')).to_be_visible()
    expect(page.locator('#scene-library-scope')).to_be_hidden()


def test_an_empty_library_still_leads_with_the_ways_to_start(atlas_page):
    shutil.rmtree(atlas_page.server.data_root / 'scenes', ignore_errors=True)
    page = _library(atlas_page)
    assert page.evaluate("""document.getElementById('scene-start').compareDocumentPosition(
        document.getElementById('scene-saved')) & Node.DOCUMENT_POSITION_FOLLOWING""")
    expect(page.get_by_role('heading', name='Start another scene', exact=True)).to_be_hidden()
    expect(page.get_by_text('No scenes yet. Create a canvas above.', exact=True)).to_be_visible()


@pytest.mark.viewports('desktop', reason='ship outline and VTT coordinates are independent of the viewport')
def test_preview_and_create_a_galleon_with_curved_decks(atlas_page):
    page = _library(atlas_page, '?generate=site&kind=galleon')
    page.locator('#scene-site-preview').click()
    pictures = page.locator('#scene-site-review figure img')
    expect(pictures).to_have_count(3)
    page.wait_for_function("""() => [...document.querySelectorAll('#scene-site-review figure img')]
        .every(image => image.complete && image.naturalWidth > 0)""")
    with navigating(atlas_page):
        page.locator('#scene-site-create').click()
        page.wait_for_url('**/scene-studio.html?scene=scene_*')
    from urllib.parse import parse_qs, urlparse
    from world import map_documents, scene_projects
    entrance = parse_qs(urlparse(page.url).query)['scene'][0]
    levels = [row for row in scene_projects.listing()['scenes'] if row['id'] == entrance
              or (row.get('parent') or {}).get('id') == entrance]
    assert len(levels) == 3
    for level in levels:
        sheet = map_documents.read_document(scene_projects.resolve(level['id']), 'composition')
        rail = next(item for item in sheet['settings']['appearance']['objects'] if item['id'] == 'ship-hull')
        assert rail['points'][0] == rail['points'][-1] and rail['height'] > 0

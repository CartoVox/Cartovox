"""A map-style preset on the coastline page: the review names the style a
parchment map looks like, its settings come in one click, and the Map style
menu switches to another style's reading.
"""
from __future__ import annotations

import pytest

from tests.e2e.test_v082_flow import open_create
from tests.test_import_ink_map import parchment

pytestmark = [pytest.mark.e2e, pytest.mark.viewports(
    'desktop', reason='one layout covers the style menu; the page layout has its own journeys')]


def _settled(page) -> None:
    page.wait_for_function(
        "document.querySelector('#import-workshop')?.getAttribute('aria-busy') !== 'true'")


def _reread(page, action):
    with page.expect_request('**/api/import-workshop/inspect', timeout=90_000) as request:
        with page.expect_response('**/api/import-workshop/inspect', timeout=90_000) as response:
            action()
    _settled(page)
    return request.value.post_data_json, response.value.json()


def test_a_parchment_map_is_offered_its_style_and_the_menu_switches_it(atlas_page):
    page = open_create(atlas_page)
    page.locator('.create-route-segment[data-create-segment="own"]').click()
    _asked, first = _reread(page, lambda: page.locator('#terrain-heightfield-file').set_input_files(
        {'name': 'parchment.png', 'mimeType': 'image/png', 'buffer': parchment()}))
    assert first['style_suggestion'] == 'parchment'
    assert first['map_rivers']['inked_strokes'] >= 1
    assert first['reading']['symbols']['ranges'] >= 1
    suggestion = page.locator('[data-import-style-suggestion]')
    suggestion.wait_for(state='visible')
    assert 'Parchment ink map' in suggestion.inner_text()

    asked, _seen = _reread(page, lambda: suggestion.locator('[data-import-style-use]').click())
    assert asked['import_rivers'] == 'author'
    assert page.locator('[data-import-style]').input_value() == 'parchment'
    assert not page.locator('[data-import-style-suggestion]').count()

    asked, seen = _reread(page, lambda: page.locator('[data-import-style]').select_option('mask'))
    assert asked['kind'] == 'land-water' and asked['import_rivers'] == 'water'
    assert seen['using_kind'] == 'land-water'
    assert page.locator('[data-import-kind]').input_value() == 'land-water'

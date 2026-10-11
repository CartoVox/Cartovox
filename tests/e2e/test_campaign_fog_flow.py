"""Fog on a campaign's world map: a seeing token clears the way; players see only what is revealed."""
import json
import pytest
from playwright.sync_api import expect
from test_campaign_table_flow import saved, status
pytestmark = pytest.mark.e2e


def player_pins(page):
    page.locator('#campaign-present').click()
    page.wait_for_function("document.body.classList.contains('campaign-player-presenting')")
    pins = page.locator('#campaign-map-overlay .campaign-pin').count()
    opaque = page.locator('#campaign-fog-layer rect.campaign-fog:not(.is-author)').count()
    page.locator('#campaign-exit-present').click()
    page.wait_for_function("!document.body.classList.contains('campaign-player-presenting')")
    return pins, opaque


def test_fog_hides_what_the_party_has_not_explored(atlas_page, tmp_path):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_tab('campaign')
    page.locator('#campaign-player-summary').wait_for(state='visible')
    panel = page.locator('#campaign-table-panel')
    # Show the players every kind of place, so there are pins for the fog to hide.
    page.locator('#campaign-lore-categories').evaluate("list => list.closest('details').open = true")
    for box in page.locator('#campaign-lore-categories input[type=checkbox]').all():
        box.check()
    page.get_by_role('button', name='Save campaign profile', exact=True).click()
    page.locator('#campaign-status').filter(has_text='Campaign profile saved.').wait_for(state='visible')
    everywhere, _ = player_pins(page)
    assert everywhere > 0

    panel.locator('summary', has_text="Fog on the players' map").click()
    page.locator('#campaign-fog-enabled').check()
    status(page, 'Fog is on')
    expect(page.locator('#campaign-fog-layer rect.campaign-fog.is-author')).to_have_count(1)
    assert player_pins(page) == (0, 1)                    # nothing revealed yet

    # A token that sees 900 km, placed and marched: the fog clears around it.
    page.get_by_role('button', name='Place a token', exact=True).click()
    layer = page.locator('#campaign-table-layer')
    layer.scroll_into_view_if_needed()
    box = layer.bounding_box()
    layer.click(position={'x': box['width'] * .45, 'y': box['height'] * .5})
    status(page, 'Token placed.')
    sees = page.locator('[data-token-field="reveal_km"]')
    sees.fill('900')
    sees.dispatch_event('change')
    status(page, 'Saved.')
    circle = page.locator('#campaign-table-layer [data-campaign-token] circle')
    circle.scroll_into_view_if_needed()
    box, mark = layer.bounding_box(), circle.bounding_box()
    page.mouse.move(mark['x'] + mark['width'] / 2, mark['y'] + mark['height'] / 2)
    page.mouse.down()
    page.mouse.move(mark['x'] + box['width'] * .15, mark['y'] + box['height'] * .03, steps=6)
    page.mouse.up()
    status(page, 'moved on')
    fog = saved(atlas_page)['fog']
    assert [step['kind'] for step in fog['steps']] == ['circle', 'path']
    assert page.locator('#campaign-fog-layer mask polygon').count() > 10
    page.locator('#campaign-map').screenshot(path=str(tmp_path / 'campaign-fog-author.png'))
    explored, opaque = player_pins(page)
    assert opaque == 1 and explored < everywhere

    # Reveal everything, then undo it: the players' map follows.
    page.get_by_role('button', name='Reveal everything', exact=True).click()
    status(page, 'Everything revealed.')
    assert player_pins(page)[0] == everywhere
    page.get_by_role('button', name='Undo fog change', exact=True).click()
    status(page, 'Fog change undone.')
    assert player_pins(page)[0] == explored

    # A covered area drawn by dragging.
    page.get_by_role('button', name='Cover an area', exact=True).click()
    layer.scroll_into_view_if_needed()
    box = layer.bounding_box()
    page.mouse.move(box['x'] + box['width'] * .3, box['y'] + box['height'] * .3)
    page.mouse.down()
    page.mouse.move(box['x'] + box['width'] * .6, box['y'] + box['height'] * .7, steps=5)
    page.mouse.up()
    status(page, 'Area covered again.')
    assert saved(atlas_page)['fog']['steps'][-1]['op'] == 'cover'
    page.locator('#campaign-present').click()
    page.wait_for_function("document.body.classList.contains('campaign-player-presenting')")
    page.locator('#campaign-map').screenshot(path=str(tmp_path / 'campaign-fog-players.png'))
    page.locator('#campaign-exit-present').click()
    with page.expect_download() as download:
        atlas_page.open_campaign_exports()
        page.locator('#campaign-handout').click()
    assert 'campaign-fog-mask' in download.value.path().read_text(encoding='utf-8')

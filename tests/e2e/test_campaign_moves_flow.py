"""Moving the party at the table: a move dragged too far is taken back with
the fog it cleared, so the players are shown nothing it passed."""
import pytest
from playwright.sync_api import expect
from test_campaign_table_flow import saved, status

pytestmark = pytest.mark.e2e


def place_seeing_token(page, km='600'):
    page.get_by_role('button', name='Place a token', exact=True).click()
    layer = page.locator('#campaign-table-layer')
    layer.scroll_into_view_if_needed()
    box = layer.bounding_box()
    layer.click(position={'x': box['width'] * .45, 'y': box['height'] * .5})
    status(page, 'Token placed.')
    sees = page.locator('[data-token-field="reveal_km"]')
    sees.fill(km)
    sees.dispatch_event('change')
    status(page, 'Saved.')


def drag_token(page, dx, dy):
    layer = page.locator('#campaign-table-layer')
    circle = page.locator('#campaign-table-layer [data-campaign-token] circle')
    circle.scroll_into_view_if_needed()
    box, mark = layer.bounding_box(), circle.bounding_box()
    page.mouse.move(mark['x'] + mark['width'] / 2, mark['y'] + mark['height'] / 2)
    page.mouse.down()
    page.mouse.move(mark['x'] + mark['width'] / 2 + box['width'] * dx,
                    mark['y'] + mark['height'] / 2 + box['height'] * dy, steps=6)
    page.mouse.up()


def test_undoing_a_move_covers_the_fog_it_cleared(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_tab('campaign')
    page.locator('#campaign-player-summary').wait_for(state='visible')
    panel = page.locator('#campaign-table-panel')
    panel.locator('summary', has_text="Fog on the players' map").click()
    page.locator('#campaign-fog-enabled').check()
    status(page, 'Fog is on')
    place_seeing_token(page)

    drag_token(page, .2, 0)
    status(page, 'moved on')
    assert [step['kind'] for step in saved(atlas_page)['fog']['steps']] == ['circle', 'path']
    undo = page.locator('#campaign-tokens [data-token-undo]')
    expect(undo).to_be_enabled()
    undo.click()
    status(page, 'the fog it cleared is back')
    record = saved(atlas_page)
    assert [step['kind'] for step in record['fog']['steps']] == ['circle']
    assert len(record['tokens'][0]['trail']) == 1
    expect(page.locator('#campaign-tokens [data-token-undo]')).to_be_disabled()

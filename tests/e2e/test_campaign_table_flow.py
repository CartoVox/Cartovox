"""The campaign table: a clock, sessions, a token dragged a day at a time, quests and arrows."""
import json
import re
import pytest
from playwright.sync_api import expect
from test_recent_ui_layout_flow import appearance
pytestmark = pytest.mark.e2e


def status(page, text):
    page.locator('#campaign-table-status').filter(has_text=text).wait_for(state='visible')


def saved(atlas_page):
    path = atlas_page.server.data_root / 'worlds' / 'world_professionalization' / 'campaigns.json'
    data = json.loads(path.read_text())
    return next(row for row in data['campaigns'] if row['id'] == data['active_id'])


@pytest.mark.parametrize('theme', ['dark', 'light'])
def test_the_table_keeps_time_tokens_quests_and_arrows(atlas_page, tmp_path, theme):
    page = atlas_page.page
    appearance(atlas_page, theme)
    atlas_page.open_fixture_world()
    atlas_page.open_tab('campaign')
    page.locator('#campaign-player-summary').wait_for(state='visible')
    panel = page.locator('#campaign-table-panel')
    expect(panel).to_be_visible()
    page.get_by_role('button', name='Start the next session', exact=True).click()
    status(page, 'Session 1 begins on Day 1')
    page.get_by_role('button', name='Next day', exact=True).click()
    expect(page.locator('#campaign-clock-label')).to_have_text(re.compile(r'^Day 2 · year 1'))

    # A token placed on the map, then dragged: its move is kept on day 2.
    page.get_by_role('button', name='Place a token', exact=True).click()
    layer = page.locator('#campaign-table-layer')
    layer.scroll_into_view_if_needed()
    box = layer.bounding_box()
    layer.click(position={'x': box['width'] * .5, 'y': box['height'] * .5})
    status(page, 'Token placed.')
    kind = page.locator('#campaign-tokens [data-token-field="kind"]')
    assert kind.bounding_box()['width'] >= 120
    kind.select_option('marker')
    status(page, 'Saved.')
    assert saved(atlas_page)['tokens'][0]['kind'] == 'marker'
    kind.select_option('party')
    status(page, 'Saved.')
    token = page.locator('#campaign-table-layer [data-campaign-token]')
    expect(token).to_have_count(1)
    mark = token.locator('circle').bounding_box()
    page.mouse.move(mark['x'] + mark['width'] / 2, mark['y'] + mark['height'] / 2)
    page.mouse.down()
    page.mouse.move(mark['x'] + 120, mark['y'] + 50, steps=6)
    page.mouse.up()
    status(page, 'moved on Day 2')
    record = saved(atlas_page)['tokens'][0]
    assert record['name'] == 'The party' and [step['day'] for step in record['trail']] == [1, 1]
    assert record['lon'] > 0 and record['lat'] < 0

    # A quest, kept from the players until ticked.
    panel.locator('summary', has_text='Quests').click()
    page.locator('#campaign-quest-title').fill('Find the ferryman')
    page.get_by_role('button', name='Add quest', exact=True).click()
    status(page, 'Quest added.')
    assert saved(atlas_page)['quests'][0]['player_visible'] is False

    # An arrow of three points.
    panel.locator('summary', has_text='Operation arrows').click()
    page.get_by_role('button', name='Draw an arrow', exact=True).click()
    box = layer.bounding_box()
    for fx, fy in ((.2, .3), (.3, .35), (.4, .3)):
        layer.click(position={'x': box['width'] * fx, 'y': box['height'] * fy})
    page.get_by_role('button', name='Finish the arrow (3 points)', exact=True).click()
    status(page, 'Arrow drawn.')
    expect(page.locator('#campaign-table-layer .campaign-operation-line')).to_have_count(1)
    page.locator('#campaign-map').screenshot(path=str(tmp_path / 'campaign-table.png'))
    panel.locator('summary', has_text='Tokens').scroll_into_view_if_needed()
    page.screenshot(path=str(tmp_path / 'campaign-table-panel.png'))

    # The next session closes the first and keeps it as a snapshot.
    page.get_by_role('button', name='Start the next session', exact=True).click()
    status(page, 'Session 2 begins')
    campaign = saved(atlas_page)
    assert [(row['number'], row['end_day']) for row in campaign['sessions']] == [(1, 1), (2, None)]
    assert campaign['snapshots'][-1]['label'] == 'End of session 1'

    # Players see the token but not the unticked arrow, and cannot drag it.
    page.locator('#campaign-present').click()
    page.wait_for_function("document.body.classList.contains('campaign-player-presenting')")
    expect(page.locator('#campaign-table-layer .campaign-token')).to_have_count(1)
    expect(page.locator('#campaign-table-layer [data-campaign-token]')).to_have_count(0)
    expect(page.locator('#campaign-table-layer .campaign-operation')).to_have_count(0)
    page.locator('#campaign-exit-present').click()
    page.wait_for_function("!document.body.classList.contains('campaign-player-presenting')")
    with page.expect_download() as download:
        atlas_page.open_campaign_exports()
        page.locator('#campaign-handout').click()
    handout = download.value.path().read_text(encoding='utf-8')
    assert 'The party' in handout and 'Find the ferryman' not in handout and 'Day 2' in handout

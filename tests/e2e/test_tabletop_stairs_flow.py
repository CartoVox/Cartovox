"""A token dragged onto a linked stair goes down to the other floor's table."""
import pytest
from playwright.sync_api import expect

from world import scene_projects as scenes, tabletop as table
from test_scene_fog import edit
from test_scene_stairs import LAYERS, _stair
from test_tabletop import act
from test_tabletop_flow import open_table

pytestmark = [pytest.mark.e2e, pytest.mark.viewports(
    'desktop', reason='one tabletop gesture; the table layout is covered by the tabletop journeys')]


def test_a_token_takes_the_stairs_to_the_cellar(atlas_page):
    identifier = scenes.create('Mill with a cellar')['id']

    def build(appearance):
        appearance['object_layers'] = LAYERS
        appearance['objects'] = [_stair('up', 'base', 25, 30, 'down'), _stair('down', 'cellar', 70, 60, 'up')]
    edit(identifier, build)
    act(identifier, 'options', snap=False)
    act(identifier, 'token', token=dict(id='hero', name='Aria', label='Aria', kind='party', x=60, y=60, hp=9))

    gm = open_table(atlas_page, identifier)
    expect(gm.locator('#tabletop-floor')).to_have_value('0')
    token = gm.locator('[data-token]')
    expect(token).to_have_count(1)
    token.scroll_into_view_if_needed()
    box = token.bounding_box()
    sheet = gm.locator('#tabletop-sheet').bounding_box()
    # Dragged onto the ground floor's stair, a quarter across and under a
    # third down the map.
    gm.mouse.move(box['x'] + box['width'] / 2, box['y'] + box['height'] / 2)
    gm.mouse.down()
    gm.mouse.move(sheet['x'] + sheet['width'] * .25, sheet['y'] + sheet['height'] * .30, steps=6)
    gm.mouse.up()
    expect(gm.locator('#tabletop-status')).to_have_text(
        'Aria took Stairs to floor -1. Choose that floor to see it.', timeout=15000)
    expect(gm.locator('[data-token]')).to_have_count(0)
    cellar = table.read(identifier, floor=-1)['state']['tokens']
    assert [(row['id'], row['x'], row['y'], row['hp']) for row in cellar] == [('hero', 70, 60, 9)]

    # The cellar's table has the token, standing on the partner stair.
    gm.locator('#tabletop-floor').fill('-1')
    gm.locator('#tabletop-floor').dispatch_event('change')
    expect(gm.locator('#tabletop-scale')).to_contain_text('Floor -1', timeout=15000)
    expect(gm.locator('[data-token]')).to_have_count(1)
    expect(gm.locator('#tabletop-token-list')).to_contain_text('Aria')

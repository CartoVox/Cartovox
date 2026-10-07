"""A native table is playable, saved, connected and safe for the display."""
import json
import pytest
from playwright.sync_api import expect
from world import scene_projects as scenes, tabletop as table
from test_scene_fog import house, room_points
from test_tabletop import act
from test_standalone_scene_flow import navigating

pytestmark = pytest.mark.e2e


def ready(page):
    expect(page.locator('#tabletop-sheet')).to_be_visible(timeout=30000)
    page.wait_for_function("document.getElementById('tabletop-map').naturalWidth>0")


def open_table(atlas_page, identifier):
    page = atlas_page.page
    with navigating(atlas_page): page.goto(atlas_page.server.url.rstrip('/') + '/tabletop.html?scene=' + identifier)
    ready(page)
    expect(page.locator('#tabletop-players')).to_be_enabled()
    return page


def player_window(page):
    with page.expect_popup() as popup: page.locator('#tabletop-players').click()
    players = popup.value
    errors = []
    players.on('pageerror', lambda e: errors.append(str(e)))
    ready(players)
    return players, errors


def test_tabletop_launch_tokens_turns_dice_and_recovery(atlas_page, tmp_path):
    identifier = scenes.create('Moonlit arena')['id']
    page = atlas_page.page
    with navigating(atlas_page): page.goto(atlas_page.server.url.rstrip('/') + '/scene-studio.html?scene=' + identifier)
    expect(page.locator('#scene-open-tabletop')).to_be_visible(timeout=30000)
    with page.expect_popup() as popup: page.locator('#scene-open-tabletop').click()
    gm = popup.value
    errors = []; gm.on('pageerror', lambda e: errors.append(str(e)))
    ready(gm)
    gm.locator('#tabletop-new-token').click()
    gm.locator('#tabletop-token-name').fill('Mira the secret queen')
    gm.locator('#tabletop-token-label').fill('Mira')
    gm.locator('#tabletop-token-kind').select_option('party')
    gm.locator('#tabletop-token-visible').check()
    gm.locator('#tabletop-token-hp').fill('12')
    gm.locator('#tabletop-token-initiative').fill('19')
    gm.locator('#tabletop-token-notes').fill('Secret royal identity')
    gm.locator('#tabletop-token-save').click()
    expect(gm.locator('#tabletop-status')).to_have_text('Token saved.')
    players, player_errors = player_window(gm)
    assert players.locator('[data-token]').count() == 0
    gm.get_by_role('button', name='Vision', exact=True).click()
    gm.locator('#tabletop-reveal-all').click()
    expect(players.locator('[data-token]')).to_have_count(1, timeout=10000)
    assert 'secret queen' not in players.locator('body').inner_text()
    assert 'Secret royal identity' not in players.locator('body').inner_text()
    # Dragging and keyboard movement save positions; reload resumes the table.
    token = gm.locator('[data-token]'); box = token.bounding_box()
    gm.mouse.move(box['x'] + box['width']/2, box['y'] + box['height']/2)
    gm.mouse.down(); gm.mouse.move(box['x'] + box['width']/2 + 45, box['y'] + box['height']/2 + 25, steps=4); gm.mouse.up()
    expect(gm.locator('#tabletop-status')).to_have_text('Token moved.')
    position = table.read(identifier)['state']['tokens'][0]
    assert position['x'] > 50
    gm.locator('#tabletop-board').focus(); gm.keyboard.press('ArrowRight')
    expect(gm.locator('#tabletop-status')).to_have_text('Token moved.')
    # The ruler measures using the scene scale without changing table state.
    before = table.read(identifier)['revision']
    gm.get_by_role('button', name='Measure', exact=True).click()
    sheet = gm.locator('#tabletop-sheet').bounding_box()
    gm.mouse.move(sheet['x'] + sheet['width']*.3, sheet['y'] + sheet['height']*.3)
    gm.mouse.down(); gm.mouse.move(sheet['x'] + sheet['width']*.5, sheet['y'] + sheet['height']*.3, steps=4); gm.mouse.up()
    expect(gm.locator('#tabletop-measure')).to_contain_text('40.0 ft')
    assert table.read(identifier)['revision'] == before
    gm.get_by_role('button', name='Turns & dice', exact=True).click()
    gm.locator('#tabletop-turn').click()
    expect(gm.locator('#tabletop-round')).to_contain_text('round 1')
    expect(players.locator('#tabletop-player-turn')).to_contain_text("Mira's turn", timeout=10000)
    gm.locator('#tabletop-dice').fill('2d6+3'); gm.locator('#tabletop-dice-public').check()
    gm.get_by_role('button', name='Roll dice', exact=True).click()
    expect(players.locator('#tabletop-player-rolls')).to_contain_text('2d6+3', timeout=10000)
    gm.get_by_role('button', name='Connections', exact=True).click()
    with gm.expect_download() as download: gm.locator('#tabletop-backup').click()
    assert json.loads(open(download.value.path()).read())['state']['tokens'][0]['hp'] == 12
    gm.screenshot(path=str(tmp_path/'native-tabletop-gm.png'))
    players.screenshot(path=str(tmp_path/'native-tabletop-player.png'))
    assert gm.evaluate('document.documentElement.scrollWidth<=innerWidth')
    gm.reload(); ready(gm)
    expect(gm.locator('#tabletop-token-list')).to_contain_text('HP 12')
    assert not errors and not player_errors
    players.close(); gm.close()


def test_live_sight_doors_child_scenes_and_floors_follow_in_player_window(atlas_page, tmp_path):
    identifier = house(); middle = room_points(identifier)[1]
    child = scenes.create('Below the cottage', parent_id=identifier)['id']
    act(identifier, 'options', snap=False, visibility='party')
    act(identifier, 'token', token=dict(name='Hero GM identity', label='Hero', kind='party', visible=True, vision=100, x=middle[0], y=middle[1]))
    page = open_table(atlas_page, identifier)
    players, errors = player_window(page)
    page.get_by_role('button', name='Vision', exact=True).click()
    doors = page.locator('#tabletop-doors select')
    assert doors.count() > 0
    before = players.evaluate("document.getElementById('tabletop-fog').getContext('2d').getImageData(0,0,1000,500).data.filter((v,i)=>i%4===3&&v<128).length")
    for index in range(doors.count()):
        doors.nth(index).select_option('open')
        expect(page.locator('#tabletop-status')).to_have_text('Door state saved.')
    players.wait_for_function("""before=>{const c=document.getElementById('tabletop-fog');return c.getContext('2d').getImageData(0,0,1000,500).data.filter((v,i)=>i%4===3&&v<128).length>before;}""", arg=before, timeout=10000)
    page.get_by_role('button', name='Connections', exact=True).click()
    page.get_by_role('button', name='Below the cottage · Child scene', exact=True).click()
    expect(page.locator('#tabletop-scene')).to_have_value(child)
    expect(players.locator('#tabletop-scale')).to_contain_text('Floor 0', timeout=10000)
    players.wait_for_function("document.getElementById('tabletop-scale').textContent.includes('Floor 0') && document.querySelectorAll('[data-token]').length===0")
    page.locator('#tabletop-copy-party').click()
    expect(page.locator('#tabletop-token-list')).to_contain_text('Hero GM identity')
    page.locator('#tabletop-floor').fill('2'); page.locator('#tabletop-floor').press('Tab')
    expect(page.locator('#tabletop-scale')).to_contain_text('Floor 2')
    expect(players.locator('#tabletop-scale')).to_contain_text('Floor 2', timeout=10000)
    assert page.locator('[data-token]').count() == 0
    page.locator('#tabletop-floor').fill('0'); page.locator('#tabletop-floor').press('Tab')
    expect(page.locator('#tabletop-token-list')).to_contain_text('Hero GM identity')
    page.screenshot(path=str(tmp_path/'tabletop-child-map.png'))
    assert not errors; players.close()

"""Marking the table at the game master's desk reaches the player window:
pen strokes and the eraser, the pointer, a pinned note shown to the players,
shared health bars and the players' turn order, and the session recap."""
import pytest
from playwright.sync_api import expect
from world import scene_projects as scenes, tabletop as table
from test_tabletop import act
from test_tabletop_flow import open_table, player_window

pytestmark = pytest.mark.e2e


def sheet_point(page, fx, fy):
    box = page.locator('#tabletop-sheet').bounding_box()
    return box['x'] + box['width'] * fx, box['y'] + box['height'] * fy


def tool(page, name):
    page.get_by_role('button', name=name, exact=True).click()
    expect(page.get_by_role('button', name=name, exact=True)).to_have_attribute('aria-pressed', 'true')


def test_drawings_pointer_notes_health_order_and_recap_reach_the_table(atlas_page, tmp_path):
    identifier = scenes.create('Ambush at the ford')['id']
    act(identifier, 'options', snap=False)
    act(identifier, 'fog', op='all')
    act(identifier, 'token', token=dict(name='Ogre brute', label='Ogre', visible=True, hp=40, max_hp=40, initiative=12,
                                        show_health=True, x=30, y=40))
    act(identifier, 'token', token=dict(name='Mira', label='Mira', kind='party', visible=True, hp=10, max_hp=10, initiative=18,
                                        x=60, y=40))
    gm = open_table(atlas_page, identifier)
    errors = []; gm.on('pageerror', lambda e: errors.append(str(e)))
    players, player_errors = player_window(gm)

    # A pen stroke is kept and the players' view carries it; the eraser takes it away.
    tool(gm, 'Draw')
    gm.mouse.move(*sheet_point(gm, .2, .7)); gm.mouse.down()
    gm.mouse.move(*sheet_point(gm, .5, .7), steps=8); gm.mouse.up()
    expect(gm.locator('#tabletop-status')).to_have_text('Drawing kept; players see it where they have explored.')
    assert len(table.read(identifier, player=True)['state']['drawings']) == 1
    players.wait_for_function("document.getElementById('tabletop-drawings').getContext('2d').getImageData(0,0,"
                              "document.getElementById('tabletop-drawings').width,document.getElementById('tabletop-drawings').height)"
                              ".data.some((v,i)=>i%4===3&&v>0)", timeout=10000)
    tool(gm, 'Erase drawing')
    gm.mouse.click(*sheet_point(gm, .35, .7))
    expect(gm.locator('#tabletop-status')).to_have_text('Drawing erased.')
    assert table.read(identifier)['state']['drawings'] == []

    # The pointer is shown on the player window without saving the table.
    revision = table.read(identifier)['revision']
    tool(gm, 'Pointer')
    gm.mouse.click(*sheet_point(gm, .5, .5))
    expect(gm.locator('#tabletop-status')).to_have_text('Pointed out on the player window.')
    expect(players.locator('.tabletop-ping.is-pointer')).to_have_count(1, timeout=10000)
    assert table.read(identifier)['revision'] == revision

    # A pinned note shown to the players opens on their window.
    tool(gm, 'Pin a note')
    gm.mouse.click(*sheet_point(gm, .7, .3))
    expect(gm.locator('#tabletop-pin-form')).to_be_visible()
    gm.locator('#tabletop-pin-title').fill('Carved warning')
    gm.locator('#tabletop-pin-text').fill('Turn back before the ford.')
    gm.locator('#tabletop-pin-shown').check()
    gm.locator('#tabletop-pin-save').click()
    expect(gm.locator('#tabletop-status')).to_have_text('Note saved and shown to the players.')
    expect(players.locator('#tabletop-player-note')).to_contain_text('Turn back before the ford.', timeout=10000)
    expect(players.locator('[data-pin]')).to_have_count(1)

    # An area marked as difficult terrain while the fight goes on.
    tool(gm, 'Area')
    gm.locator('#tabletop-area-label').fill('Difficult terrain')
    gm.mouse.move(*sheet_point(gm, .45, .2)); gm.mouse.down()
    gm.mouse.move(*sheet_point(gm, .55, .2), steps=4); gm.mouse.up()
    expect(gm.locator('#tabletop-status')).to_have_text('Area placed; players see it too. Remove it under Turns & dice.')
    assert table.read(identifier, player=True)['state']['templates'][0]['label'] == 'Difficult terrain'

    # The fight: the players see the order and the ogre's shared health, never Mira's.
    tool(gm, 'Move / pan')
    gm.get_by_role('button', name='Turns & dice', exact=True).click()
    gm.locator('#tabletop-turn').click()
    expect(gm.locator('#tabletop-round')).to_contain_text('round 1')
    ogre = next(row for row in table.read(identifier)['state']['tokens'] if row['name'] == 'Ogre brute')
    hp = gm.locator(f'[data-turn-hp="{ogre["id"]}"]')
    hp.fill('-30'); hp.press('Enter')
    expect(gm.locator('#tabletop-status')).to_have_text('Harm applied.')
    expect(players.locator('#tabletop-player-order li')).to_have_count(2, timeout=10000)
    expect(players.locator('#tabletop-player-order li.is-active')).to_have_text('Mira')
    expect(players.locator('.tabletop-token-hp')).to_have_count(1)
    expect(players.locator('.tabletop-token-hp')).to_have_attribute('data-health', 'bloodied')

    # The recap holds what happened, in order.
    gm.get_by_role('button', name='Connections', exact=True).click()
    with gm.expect_download() as download: gm.locator('#tabletop-recap').click()
    text = open(download.value.path(), encoding='utf-8').read()
    assert text.startswith('# Session recap · Ambush at the ford')
    assert text.index("Mira's turn.") < text.index('Ogre brute took 30 harm.')
    assert 'The players were shown “Carved warning”.' in text and '| Ogre brute | 30 | 0 |' in text
    # A round is a heading over what happened in it, not a prefix on every line.
    assert '### Round 1' in text and 'Round 1 · ' not in text and 'Round 1 began.' not in text
    gm.screenshot(path=str(tmp_path / 'tabletop-play-aids-gm.png'))
    players.screenshot(path=str(tmp_path / 'tabletop-play-aids-players.png'))
    assert not errors and not player_errors
    players.close()


def test_the_players_screen_is_held_and_moved_and_tokens_show_their_aura_and_height(atlas_page, tmp_path):
    identifier = scenes.create('Bridge of crows')['id']
    act(identifier, 'options', snap=False)
    act(identifier, 'fog', op='all')
    act(identifier, 'token', token=dict(name='Sir Brannoc', label='Brannoc', kind='party', visible=True, x=40, y=50,
                                        aura=10, elevation=30, facing=90, initiative=15))
    gm = open_table(atlas_page, identifier)
    errors = []; gm.on('pageerror', lambda e: errors.append(str(e)))
    players, player_errors = player_window(gm)

    # The aura, the height badge and the facing show on the player window.
    expect(players.locator('.tabletop-aura')).to_have_count(1, timeout=10000)
    expect(players.locator('.tabletop-token-elevation')).to_contain_text('+30')
    expect(players.locator('.tabletop-token-facing')).to_have_count(1)

    # The turn marker stands under the token whose turn it is.
    gm.get_by_role('button', name='Turns & dice', exact=True).click()
    gm.locator('#tabletop-turn').click()
    expect(players.locator('.tabletop-turn-marker')).to_have_count(1, timeout=10000)

    # Holding the screen covers the player window with its caption, until released.
    gm.get_by_role('button', name='Vision', exact=True).click()
    gm.locator('#tabletop-hold-caption').fill('Back in five minutes')
    gm.locator('#tabletop-hold').click()
    expect(gm.locator('#tabletop-status')).to_have_text("The players' screen is held.")
    expect(players.locator('#tabletop-player-hold')).to_be_visible(timeout=10000)
    expect(players.locator('#tabletop-player-hold-caption')).to_have_text('Back in five minutes')
    gm.locator('#tabletop-hold-release').click()
    expect(players.locator('#tabletop-player-hold')).to_be_hidden(timeout=10000)

    # Show players here moves the player window to the desk's view.
    gm.locator('#tabletop-show-here').click()
    expect(gm.locator('#tabletop-status')).to_have_text('The players now see what you see.')
    fitted = table.read(identifier, player=True)['display']['view']['span']
    gm.locator('#tabletop-zoom-in').click(); gm.locator('#tabletop-zoom-in').click()
    before = players.locator('#tabletop-sheet').evaluate('el => el.style.transform')
    gm.locator('#tabletop-status').evaluate("el => { el.textContent = ''; }")
    gm.locator('#tabletop-show-here').click()
    expect(gm.locator('#tabletop-status')).to_have_text('The players now see what you see.')
    players.wait_for_function("t => document.getElementById('tabletop-sheet').style.transform !== t", arg=before, timeout=10000)
    assert table.read(identifier, player=True)['display']['view']['span'] < fitted / 1.4
    players.screenshot(path=str(tmp_path / 'tabletop-display-players.png'))
    assert not errors and not player_errors
    players.close()

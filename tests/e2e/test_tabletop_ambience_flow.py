"""The game master turns the table's ambience on: the desk builds its sound
graph on the click, the players' screen is sent the choice, and the player
window plays it once asked to (web/tabletop-ambience.js)."""
import pytest
from playwright.sync_api import expect
from world import scene_projects as scenes
from test_tabletop_flow import open_table, player_window
from browser_helpers import wait_for_answer

pytestmark = pytest.mark.e2e


def test_ambience_plays_at_the_desk_and_on_the_player_window(atlas_page):
    identifier = scenes.create('Night camp')['id']
    gm = open_table(atlas_page, identifier)
    errors = []
    gm.on('pageerror', lambda e: errors.append(str(e)))
    gm.on('console', lambda m: errors.append(m.text) if m.type == 'error' else None)
    players, player_errors = player_window(gm)

    gm.bring_to_front()
    gm.locator('#tabletop-ambience-open').click()
    expect(gm.locator('#tabletop-ambience')).to_be_visible()
    expect(gm.locator('#tabletop-ambience-reading')).to_have_text(
        'This scene is linked to no place, so its sound comes from the map alone.')
    expect(gm.locator('[data-ambience-layer]')).to_have_count(9)
    gm.locator('#tabletop-ambience-on').check()
    gm.wait_for_function('window.CartoVoxTabletopSession.ambience()?.running === true')
    graph = gm.evaluate('window.CartoVoxTabletopSession.ambience()')
    assert graph['nodes'] > 60 and len(graph['layers']) == 9

    # A layer set by hand plays at that level, and the players are sent it.
    gm.locator('[data-ambience-layer="fire"]').select_option('high')
    expect(gm.locator('[data-ambience-level="fire"]')).to_have_text('90%')
    wait_for_answer(gm, '''async id => {
      const sent = (await (await fetch(`/api/scenes/${id}/tabletop/player`)).json()).display.ambience;
      return Boolean(sent?.on && sent.layers.fire === .9);
    }''', identifier, timeout=10)
    players.locator('#tabletop-hear').wait_for(state='visible', timeout=10000)

    players.locator('#tabletop-hear').click()
    expect(players.locator('#tabletop-hear')).to_have_attribute('aria-pressed', 'true')
    players.wait_for_function('window.CartoVoxTabletopSession.ambience()?.running === true')

    # Off at the desk stops the players' sound too.
    gm.locator('#tabletop-ambience-on').uncheck()
    players.locator('#tabletop-hear').wait_for(state='hidden', timeout=10000)
    players.wait_for_function('window.CartoVoxTabletopSession.ambience()?.running === false')
    assert errors == [] and player_errors == []

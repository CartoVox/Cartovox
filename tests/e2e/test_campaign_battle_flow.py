"""The battle simulator: two saved regiments meet at a ford in the rain; the
modifiers say why, the battle is kept, its losses applied and undone, and
the players see only the summary of a battle shown to them."""
import json

import pytest
from playwright.sync_api import expect

from e2e.clipped_text import format_rows, scan
from world import regiments
from world.manifest import atomic_write_json

pytestmark = pytest.mark.e2e

FORD = ('18.75', '-71.25')  # the fixture world's river, on open grassland


def status(page, text):
    page.locator('#campaign-battle-status').filter(has_text=text).wait_for(state='visible')


def saved(atlas_page):
    path = atlas_page.world_dir_now() / 'campaigns.json'
    data = json.loads(path.read_text())
    return next(row for row in data['campaigns'] if row['id'] == data['active_id'])


def confirm(page, title, button):
    page.locator('#text-input-title').filter(has_text=title).wait_for(state='visible')
    expect(page.locator('#text-input-submit')).to_have_text(button)
    page.locator('#text-input-submit').click()


def test_two_saved_regiments_fight_at_a_ford_and_the_losses_are_applied_and_undone(atlas_page, tmp_path):
    world = atlas_page.server.world_dir
    lore = json.loads((world / 'world_lore.json').read_text())
    summary = json.loads((world / 'world_summary.json').read_text())
    lore['regiments'] = regiments.generated(lore, summary, {'realm_0': ['C1'], 'realm_1': ['s1']})
    west, east = [row for row in lore['regiments'] if row['kind'] == 'army'][:2]
    # The west is a militia, so it reads as raw levies (world/force_quality.py).
    west['name'] = 'Border Militia'
    atomic_write_json(str(world / 'world_lore.json'), lore)
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_tab('campaign')
    page.locator('#campaign-player-summary').wait_for(state='visible')
    page.locator('#campaign-play-tab').click()
    page.locator('#campaign-battle-open').click()
    assert page.locator('#campaign-battle-add-side, #campaign-battle-pick, #campaign-battle-fight').evaluate_all(
        'controls => controls.every(el => AtlasUiHints.instance.explanationFor(el))')
    expect(page.locator('#campaign-battle')).to_be_visible()
    expect(page.locator('#campaign-map')).to_be_hidden()

    # Two saved regiments, one on each side; the second side defends.
    page.locator('[data-add-saved="0"]').select_option(west['id'])
    status(page, 'joins')
    page.locator('[data-add-saved="1"]').select_option(east['id'])
    expect(page.locator('[data-side-role="1"]')).to_have_value('defend')
    expect(page.locator('#campaign-battle-sides [data-force]')).to_have_count(2)
    # Each saved force starts at the quality read from its type, says why, and
    # says there is no Living History run to read its realm's wars from.
    expect(page.locator('[data-force-derived="0:0"]')).to_have_text(
        'Read as Raw levies (a levy) · No Living History run: read from its type alone.')
    expect(page.locator('[data-force-quality="0:0"]')).to_have_value('raw')
    expect(page.locator('[data-force-derived="1:0"]')).to_contain_text('Read as Regulars')
    expect(page.locator('[data-force-quality="1:0"]')).to_have_value('regular')
    # The game master's choice for this battle overrides it.
    page.locator('[data-force-quality="0:0"]').select_option('regular')

    # At the river: the ground is read, and the ford is suggested.
    page.locator('#campaign-battle-lat').fill(FORD[0])
    page.locator('#campaign-battle-lon').fill(FORD[1])
    page.locator('#campaign-battle-lon').press('Tab')
    expect(page.locator('#campaign-battle-place')).to_contain_text('a river crossing')
    expect(page.locator('#campaign-battle-ford')).to_be_checked()
    page.locator('#campaign-battle-weather').select_option('rain')

    page.locator('#campaign-battle-fight').click()
    status(page, 'Fought with seed')
    result = page.locator('#campaign-battle-result')
    expect(result).to_be_visible()
    modifiers = result.locator('.campaign-battle-modifiers')
    expect(modifiers).to_contain_text('Defenders on a ford: ×1.5')
    expect(modifiers).to_contain_text('Rain: archers ×0.7')
    expect(result.locator('.campaign-battle-narrative')).to_contain_text('holding the ford')
    first_seed = result.locator('.side-note').filter(has_text='Seed').text_content()
    # Fight again: another seed, still unkept.
    result.locator('[data-battle-again]').click()
    page.wait_for_function(
        "seed => ![...document.querySelectorAll('#campaign-battle-result .side-note')].some(n => n.textContent === seed)",
        arg=first_seed)
    assert saved(atlas_page).get('battles', []) == []

    result.locator('[data-battle-keep]').click()
    status(page, 'Kept in the battle log')
    kept = saved(atlas_page)['battles']
    assert len(kept) == 1 and not kept[0]['applied'] and not kept[0]['player_visible']
    expect(page.locator('#campaign-battle-log [data-battle-show]')).to_have_count(1)
    page.locator('#campaign-battle').screenshot(path=str(tmp_path / 'campaign-battle.png'))
    clipped = [row for row in scan(page) if 'campaign-battle' in row['selector']]
    assert not clipped, format_rows(clipped)

    # Apply, after a confirmation: the saved forces fight on with less.
    result.locator('[data-battle-apply]').click()
    confirm(page, 'Apply this battle', 'Apply losses')
    status(page, 'Losses applied')
    after = saved(atlas_page)
    assert after['battles'][0]['applied'] is True
    lost = next(row for row in after['battles'][0]['result']['sides'] if row['side'] == 'side_1')['lost_people']
    detail = page.locator('#campaign-battle-sides [data-force="0:0"] small').first
    expect(detail).to_contain_text('after 1 applied battle')
    assert sum(west['units'].values()) - lost > 0
    # Undo gives back exactly what it took.
    result.locator('[data-battle-undo]').click()
    status(page, 'Losses undone')
    assert saved(atlas_page)['battles'][0]['applied'] is False
    expect(detail).not_to_contain_text('applied battle')

    # Shown to players: player mode lists its summary and nothing else.
    result.locator('[data-battle-share]').check()
    status(page, 'Players see this battle now')
    page.locator('#campaign-battle-close').click()
    expect(page.locator('#campaign-map')).to_be_visible()
    page.locator('#campaign-present').click()
    page.wait_for_function("document.body.classList.contains('campaign-player-presenting')")
    page.locator('#campaign-battle-open').click()
    expect(page.locator('#campaign-battle-setup')).to_be_hidden()
    expect(page.locator('#campaign-battle-result')).to_be_hidden()
    entry = page.locator('#campaign-battle-log .campaign-battle-entry')
    expect(entry).to_have_count(1)
    expect(entry).to_contain_text('fought at a river crossing')
    expect(entry).not_to_contain_text('×')
    page.locator('#campaign-battle-close').click()
    page.locator('#campaign-exit-present').click()
    page.wait_for_function("!document.body.classList.contains('campaign-player-presenting')")


@pytest.mark.viewports('compact', reason='The empty saved-force choice must remain legible on a phone')
def test_empty_roster_explains_the_absence_on_both_campaign_maps(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_tab('campaign')
    page.locator('#campaign-player-summary').wait_for()
    for panel in ('battle', 'war'):
        page.locator(f'#campaign-{panel}-open').click()
        if panel == 'war':
            page.locator('#campaign-war-new').click()
        view = page.locator(f'#campaign-{panel}')
        expect(view.get_by_text('No saved regiments or fleets', exact=True).first).to_be_visible()
        expect(view.locator('select[data-add-saved]')).to_have_count(0)

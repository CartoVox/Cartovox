"""The war animator: two saved regiments march along the roads to a battle
kept in the battle log, the late arrival is warned, and the war is exported
as a short GIF whose ticker drops by the battle's losses."""
import json
from io import BytesIO
from urllib.parse import urljoin
from urllib.request import urlopen

import pytest
from PIL import Image
from playwright.sync_api import expect

from world import regiments
from world.manifest import atomic_write_json
from browser_helpers import wait_for_answer

pytestmark = pytest.mark.e2e

FORD = ('18.75', '-71.25')  # the fixture world's river, on open grassland


def saved(atlas_page):
    data = json.loads((atlas_page.world_dir_now() / 'campaigns.json').read_text())
    return next(row for row in data['campaigns'] if row['id'] == data['active_id'])


def plan_ready(page, test):
    page.wait_for_function(f"() => {{ const plan = campaignWarDomain.plan(); return Boolean(plan && ({test})); }}",
                           timeout=60000)
    return page.evaluate("() => campaignWarDomain.plan()")


def test_a_tiny_war_with_one_battle_plays_and_exports_a_gif(atlas_page, tmp_path):
    world = atlas_page.server.world_dir
    lore = json.loads((world / 'world_lore.json').read_text())
    summary = json.loads((world / 'world_summary.json').read_text())
    lore['regiments'] = regiments.generated(lore, summary, {'realm_0': ['C1'], 'realm_1': ['s1']})
    west, east = [row for row in lore['regiments'] if row['kind'] == 'army'][:2]
    atomic_write_json(str(world / 'world_lore.json'), lore)
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_tab('campaign')
    page.locator('#campaign-player-summary').wait_for(state='visible')

    # One battle kept in the log: the two regiments at the ford, on day 6.
    page.locator('#campaign-play-tab').click()
    page.locator('#campaign-battle-open').click()
    page.locator('[data-add-saved="0"]').select_option(west['id'])
    page.locator('[data-add-saved="1"]').select_option(east['id'])
    page.locator('#campaign-battle-lat').fill(FORD[0])
    page.locator('#campaign-battle-lon').fill(FORD[1])
    page.locator('#campaign-battle-day').fill('6')
    page.locator('#campaign-battle-day').press('Tab')
    page.locator('#campaign-battle-fight').click()
    page.locator('#campaign-battle-status').filter(has_text='Fought with seed').wait_for(state='visible')
    page.locator('#campaign-battle-result [data-battle-keep]').click()
    page.locator('#campaign-battle-status').filter(has_text='Kept in the battle log').wait_for(state='visible')
    battle = saved(atlas_page)['battles'][0]

    # The war animator takes the stage from the simulator.
    page.locator('#campaign-play-tab').click()
    page.locator('#campaign-war-open').click()
    expect(page.locator('#campaign-war')).to_be_visible()
    expect(page.locator('#campaign-battle')).to_be_hidden()
    expect(page.locator('#campaign-map')).to_be_hidden()
    new_war = page.locator('#campaign-war-new')
    assert new_war.evaluate('el => AtlasUiHints.instance.explanationFor(el)')
    new_war.click()
    editor = page.locator('#campaign-war-editor')
    editor.locator('[data-war-field="title"]').fill('The Ford War')
    editor.locator('[data-war-field="title"]').press('Tab')

    # Both regiments join, each standing at its station on the first day.
    editor.locator('[data-add-saved]').select_option(west['id'])
    expect(editor.locator('.campaign-war-unit')).to_have_count(1)
    editor.locator('[data-add-saved]').select_option(east['id'])
    expect(editor.locator('[data-unit-field="side_id"]')).to_have_count(2)
    editor.locator('[data-unit-field="side_id"][data-unit="0"]').select_option('side_1')
    editor.locator('[data-unit-field="side_id"][data-unit="1"]').select_option('side_2')
    plan = plan_ready(page, "plan.units.length === 2 && plan.places.length")

    # The western regiment marches to the eastern one's station: a click on
    # the stage near the town stands it there, one day later -- too soon.
    target = next(row for row in plan['places'] if row['id'] == east['station'])
    editor.locator('[data-frame-add="0"]').click()
    expect(page.locator('#campaign-war-pick')).to_be_visible()
    point = page.evaluate("([lon, lat]) => campaignWarDomain.stagePixel(lon, lat)", [target['lon'], target['lat']])
    page.locator('#campaign-war-canvas').click(position={'x': point['x'], 'y': point['y']})
    plan = plan_ready(page, "plan.units[0].legs.length === 1")
    leg = plan['units'][0]['legs'][0]
    assert leg['to']['place_id'] == east['station'] and leg['routed'] and leg['days'] > 1
    assert leg['late'] and any(row['kind'] == 'late' for row in plan['warnings'])
    expect(page.locator('.campaign-war-warnings')).to_contain_text('cannot reach')
    # Dated later, it arrives in time, and the editor says on which day.
    later = int(leg['days']) + 3
    editor.locator('[data-frame-day="0:1"]').fill(str(later + 1))
    editor.locator('[data-frame-day="0:1"]').press('Tab')
    plan = plan_ready(page, f"!plan.units[0].legs[0].late && plan.units[0].legs[0].due_day === {later}")
    expect(editor.locator('.campaign-war-frame-place small').filter(has_text='Arrives on')).to_have_count(1)

    # The kept battle joins the war: its losses come off each side's strength on its day.
    editor.locator(f'[data-battle-toggle="{battle["id"]}"]').check()
    plan = plan_ready(page, "plan.battles.length === 1")
    fought = plan['battles'][0]
    assert fought['day'] == 5
    for side in fought['sides']:
        ticker = next(row for row in plan['ticker'] if row['side_id'] == side['war_side'])
        assert ticker['steps'][0]['day'] == 5
        assert ticker['steps'][0]['strength'] == ticker['start'] - side['lost']
    page.locator('#campaign-war').screenshot(path=str(tmp_path / 'war-animator.png'))

    # Kept in the campaign: two units, the dated places, the battle.
    wait_for_answer(page, """async () => {
        const response = await fetch(`/api/worlds/${encodeURIComponent(state.activeWorldId)}/campaigns`);
        const data = await response.json();
        const war = (data.campaigns.find(row => row.id === data.active_id).wars || [])[0];
        return Boolean(war && war.battles.length && war.units[0].keyframes.length === 2);
    }""", timeout=30)
    war = saved(atlas_page)['wars'][0]
    assert war['title'] == 'The Ford War' and len(war['units']) == 2
    assert war['battles'][0]['battle_id'] == battle['id']

    # A short GIF: 3 seconds at 10 frames a second, 720p.
    editor.locator('#campaign-war-format').select_option('gif')
    editor.locator('#campaign-war-seconds').fill('3')
    editor.locator('#campaign-war-fps').select_option('10')
    editor.locator('#campaign-war-export').click()
    download = editor.locator('#campaign-war-download')
    download.wait_for(state='visible', timeout=180000)
    with urlopen(urljoin(page.url, download.get_attribute('href'))) as response:
        data = response.read()
    with Image.open(BytesIO(data)) as gif:
        assert gif.n_frames == 30 and gif.size == (1280, 720)
        for index in (0, 12, 29):
            gif.seek(index)
            gif.convert('RGB').save(tmp_path / f'war-{index}.png')
    expect(editor.locator('#campaign-war-export')).to_be_enabled()

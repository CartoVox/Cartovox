"""The campaign board: lanes and cards planned, a place linked, a card dragged
and moved from the keyboard, kept over a reload, and hidden from players."""
import json

import pytest
from playwright.sync_api import expect

from e2e.clipped_text import format_rows, scan

pytestmark = pytest.mark.e2e


def status(page, text):
    page.locator('#campaign-board-status').filter(has_text=text).wait_for(state='visible')


def board(atlas_page):
    path = atlas_page.world_dir_now() / 'campaigns.json'
    data = json.loads(path.read_text())
    return next(row for row in data['campaigns'] if row['id'] == data['active_id'])['board']


def card(page, title):
    return page.locator('#campaign-board-lanes [data-card]').filter(has_text=title)


def lane_of(atlas_page, title):
    saved = board(atlas_page)
    lane = next(row['lane'] for row in saved['cards'] if row['title'] == title)
    return next(row['title'] for row in saved['lanes'] if row['id'] == lane)


def add_card(page, lane, title):
    page.locator(f'#campaign-board-lanes [data-lane]').filter(
        has=page.locator(f'input[value="{lane}"]')).get_by_role('button', name='Add a card', exact=True).click()
    status(page, 'Card added.')
    field = page.locator('#campaign-board-editor [data-card-field="title"]')
    expect(field).to_be_focused()
    field.fill(title)
    field.press('Tab')
    expect(card(page, title)).to_have_count(1)


def test_a_game_master_plans_on_the_board_and_players_see_only_shown_cards(atlas_page, tmp_path):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_tab('campaign')
    page.locator('#campaign-player-summary').wait_for(state='visible')
    page.locator('#campaign-play-tab').click()
    page.locator('#campaign-board-open').click()
    expect(page.locator('#campaign-board')).to_be_visible()
    expect(page.locator('#campaign-map')).to_be_hidden()
    expect(page.locator('#campaign-board-lanes [data-lane]')).to_have_count(4)

    assert page.locator('#campaign-board-add-lane, [data-card-add]').evaluate_all(
        'controls => controls.every(el => AtlasUiHints.instance.explanationFor(el))')

    # A lane of the game master's own, named in its heading.
    page.get_by_role('button', name='Add a lane', exact=True).click()
    status(page, 'Lane added.')
    title = page.locator('#campaign-board-lanes [data-lane-title]').last
    title.fill('The drowned arc')
    title.press('Tab')
    status(page, 'Lane renamed')
    assert [row['title'] for row in board(atlas_page)['lanes']][-1] == 'The drowned arc'

    # A person, with a place of the world linked to the card.
    add_card(page, 'Ideas', 'The ferryman')
    editor = page.locator('#campaign-board-editor')
    editor.locator('[data-card-field="kind"]').select_option('npc')
    status(page, 'Saved.')
    editor.locator('[data-link-search]').fill('a')
    pick = editor.locator('[data-link-pick]').first
    pick.wait_for(state='visible')
    place = pick.locator('strong').text_content()
    # The found names start on one line, and Today stands beside its day.
    starts = editor.locator('[data-link-pick] strong').evaluate_all(
        'names => names.map(name => Math.round(name.getBoundingClientRect().left))')
    assert len(set(starts)) == 1, starts
    day, today = (editor.locator(css).bounding_box() for css in ('[data-card-field="day"]', '[data-card-today]'))
    assert abs(day['y'] + day['height'] - today['y'] - today['height']) < 1.5, (day, today)
    pick.click()
    status(page, f'Linked {place}.')
    expect(editor.locator('[data-link-open]')).to_have_count(1)
    ferryman = next(row for row in board(atlas_page)['cards'] if row['title'] == 'The ferryman')
    assert ferryman['kind'] == 'npc' and ferryman['player_visible'] is False
    assert ferryman['links'][0]['kind'] == 'place' and ':' in ferryman['links'][0]['id']

    # A session the players are told of.
    add_card(page, 'Next session', 'Into the marsh')
    editor.locator('[data-card-field="player_visible"]').check()
    status(page, 'Players see this card now.')
    editor.get_by_role('button', name='Done', exact=True).click()

    # Dragged from Ideas into In play, then moved on from the keyboard.
    card(page, 'The ferryman').drag_to(page.locator('[data-lane-cards="lane_play"]'))
    status(page, 'The ferryman moved to In play.')
    assert lane_of(atlas_page, 'The ferryman') == 'In play'
    card(page, 'Into the marsh').focus()
    page.keyboard.press('Alt+ArrowRight')
    status(page, 'Into the marsh moved to In play.')
    saved = board(atlas_page)
    assert [row['title'] for row in saved['cards'] if row['lane'] == 'lane_play'] == ['Into the marsh', 'The ferryman']
    card(page, 'The ferryman').click()
    expect(editor.locator('[data-card-field="title"]')).to_have_value('The ferryman')
    page.locator('#campaign-board').screenshot(path=str(tmp_path / 'campaign-board.png'))
    # Nothing on the board or in the card is cut off.
    clipped = [row for row in scan(page) if 'campaign-board' in row['selector']]
    assert not clipped, format_rows(clipped)

    # Everything is still there after a reload.
    atlas_page.reload()
    atlas_page.open_fixture_world()
    atlas_page.open_tab('campaign')
    page.locator('#campaign-play-tab').click()
    page.locator('#campaign-board-open').click()
    play = page.locator('#campaign-board-lanes [data-lane="lane_play"]')
    expect(play.locator('[data-card]')).to_have_count(2)
    expect(play.locator('[data-card]').first).to_contain_text('Into the marsh')
    expect(page.locator('#campaign-board-lanes [data-lane-title]').last).to_have_value('The drowned arc')
    page.locator('#campaign-board-close').click()
    expect(page.locator('#campaign-map')).to_be_visible()

    # Players see the shown card only, and cannot move it.
    page.locator('#campaign-present').click()
    page.wait_for_function("document.body.classList.contains('campaign-player-presenting')")
    page.locator('#campaign-board-open').click()
    expect(card(page, 'Into the marsh')).to_have_count(1)
    expect(card(page, 'The ferryman')).to_have_count(0)
    expect(page.locator('#campaign-board-lanes [draggable="true"]')).to_have_count(0)
    expect(page.locator('#campaign-board-add-lane')).to_be_hidden()
    page.locator('#campaign-board-close').click()
    page.locator('#campaign-exit-present').click()
    page.wait_for_function("!document.body.classList.contains('campaign-player-presenting')")

    # The handout carries the shown card and not the GM's.
    with page.expect_download() as download:
        atlas_page.open_campaign_exports()
        page.locator('#campaign-handout').click()
    handout = download.value.path().read_text(encoding='utf-8')
    assert 'Into the marsh' in handout and 'The ferryman' not in handout


def test_a_link_to_a_place_a_rebuild_did_not_find_stays_on_its_card_and_says_so(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_tab('campaign')
    page.locator('#campaign-player-summary').wait_for(state='visible')
    # What a rebuild leaves (world/name_continuity.py): the vanished place's
    # link marked released, beside a link that followed its place.
    path = atlas_page.world_dir_now() / 'campaigns.json'
    data = json.loads(path.read_text())
    active = next(row for row in data['campaigns'] if row['id'] == data['active_id'])
    active.setdefault('board', {}).setdefault('cards', []).append({'id': 'card_rebuilt', 'lane': 'lane_ideas', 'kind': 'scene',
                                     'title': 'The old ford', 'links': [
                                         {'kind': 'place', 'id': 'cities:t3', 'label': 'Ashby', 'released': True},
                                         {'kind': 'realm', 'id': 'C1', 'label': 'The first realm'}]})
    path.write_text(json.dumps(data))
    atlas_page.reload()
    atlas_page.open_fixture_world()
    atlas_page.open_tab('campaign')
    page.locator('#campaign-play-tab').click()
    page.locator('#campaign-board-open').click()
    face = card(page, 'The old ford')
    expect(face).to_contain_text('2 links')
    expect(face).to_contain_text('A linked place was not found when the world was rebuilt')
    face.click()
    editor = page.locator('#campaign-board-editor')
    released = editor.locator('.campaign-board-link.is-released')
    expect(released).to_contain_text('Place: Ashby')
    expect(released).to_contain_text('Not found when the world was rebuilt')
    # It opens nothing (its number may be another place's now); the realm still opens.
    expect(released.locator('[data-link-open]')).to_have_count(0)
    expect(editor.locator('[data-link-open]')).to_have_count(1)
    clipped = [row for row in scan(page) if 'campaign-board' in row['selector']]
    assert not clipped, format_rows(clipped)
    # Removing it is the author's choice, as with any link.
    released.get_by_role('button', name='Remove the link to Ashby', exact=True).click()
    status(page, 'Link removed.')
    saved = next(row for row in board(atlas_page)['cards'] if row['id'] == 'card_rebuilt')
    assert saved['links'] == [{'kind': 'realm', 'id': 'C1', 'label': 'The first realm'}]

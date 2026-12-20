"""A session's evening at the Campaign desk: start it, play a day, end it
with what happened, and plan the next one on the board."""
import json
import pytest
from playwright.sync_api import expect
pytestmark = pytest.mark.e2e


def saved(atlas_page):
    path = atlas_page.server.data_root / 'worlds' / 'world_professionalization' / 'campaigns.json'
    data = json.loads(path.read_text())
    return next(row for row in data['campaigns'] if row['id'] == data['active_id'])


def status(page, text):
    page.locator('#campaign-table-status').filter(has_text=text).wait_for(state='visible')


@pytest.mark.viewports('desktop', reason='the session flow is the same at every layout; the desk drawer has its own journey')
def test_a_session_starts_ends_with_its_recap_and_the_next_is_planned(atlas_page):
    page = atlas_page.page
    errors = []
    page.on('pageerror', lambda error: errors.append(str(error)))
    atlas_page.open_fixture_world()
    atlas_page.open_tab('campaign')
    page.locator('#campaign-player-summary').wait_for(state='visible')

    # The treasure map is one of the player exports.
    page.locator('#campaign-share-tab').click()
    page.locator('#campaign-player-exports > summary').click()
    expect(page.locator('#campaign-treasure-map')).to_be_enabled()
    page.locator('#campaign-player-exports > summary').click()

    end = page.locator('#campaign-session-end')
    page.get_by_role('button', name='Start the next session', exact=True).click()
    status(page, 'begins on Day 1')
    expect(end).to_be_visible()
    expect(page.locator('#campaign-session-plan')).to_be_hidden()
    page.get_by_role('button', name='Next day', exact=True).click()
    status(page, 'A day passes.')

    # End session asks what happened, the rewards and the hooks.
    end.click()
    expect(page.locator('#campaign-session-end-form')).to_be_visible()
    expect(page.locator('#campaign-session-summary')).to_be_focused()
    page.locator('#campaign-session-summary').fill('They crossed the marsh and woke the bell.')
    page.locator('#campaign-session-rewards').fill('40 gold and a silver key')
    page.locator('#campaign-session-hooks').fill('Who rang the bell under the water?')
    page.get_by_role('button', name='End the session', exact=True).click()
    status(page, 'What happened is in its log')
    expect(page.locator('#campaign-session-end-form')).to_be_hidden()
    expect(end).to_be_hidden()
    # The next step is offered where the focus already is.
    plan = page.locator('#campaign-session-plan')
    expect(plan).to_be_focused()
    session = max(saved(atlas_page)['sessions'], key=lambda row: row['number'])
    assert session['end_day'] == 1 and session['rewards'] == '40 gold and a silver key'
    page.locator('#campaign-table-panel summary', has_text='Sessions').click()
    expect(page.locator('.campaign-session-recap').first).to_contain_text('They crossed the marsh')
    expect(page.locator('.campaign-session-recap').first).to_contain_text('Next hooks: Who rang the bell')

    # Plan the next session: a session card on the board, carrying the hooks.
    plan.click()
    status(page, 'The next session is on the board')
    expect(page.locator('#campaign-board')).to_be_visible()
    title = page.locator('#campaign-board-editor [data-card-field="title"]')
    expect(title).to_have_value(f"Session {session['number'] + 1}")
    card = next(row for row in saved(atlas_page)['board']['cards'] if row['title'] == f"Session {session['number'] + 1}")
    assert card['lane'] == 'lane_next' and 'Who rang the bell under the water?' in card['body']
    assert not errors

"""A player joins the table from another browser, sees only what is shared, rolls, and is cut off."""
import pytest
from playwright.sync_api import expect
from world import scene_projects as scenes
from studio_routes import tabletop_lan
from test_tabletop import act
from test_tabletop_flow import open_table

pytestmark = pytest.mark.e2e


def test_players_join_by_link_see_the_shared_table_roll_and_are_revoked(atlas_page, browser_engine, monkeypatch, tmp_path):
    # The suite has no second machine; loopback stands in for the network.
    monkeypatch.setenv(tabletop_lan.HOST_ENV, '127.0.0.1')
    identifier = scenes.create('Online arena')['id']
    act(identifier, 'options', snap=False)
    act(identifier, 'token', token=dict(name='Mira the secret queen', label='Mira', kind='party', visible=True, x=30, y=30))
    act(identifier, 'token', token=dict(name='Lurker in the rafters', label='Lurker', visible=False, x=40, y=40))
    act(identifier, 'fog', op='all')
    gm = open_table(atlas_page, identifier)
    gm.get_by_role('button', name='Invite players', exact=True).click()
    panel = gm.locator('#tabletop-invite')
    expect(panel).to_be_visible()
    panel.get_by_role('button', name='Start inviting', exact=True).click()
    gm.wait_for_function("document.getElementById('tabletop-invite-url').value.includes('/t/')", timeout=15000)
    url = gm.locator('#tabletop-invite-url').input_value()
    assert url.startswith('http://127.0.0.1:') and gm.locator('#tabletop-invite-qr svg path').count() == 1
    expect(gm.locator('#tabletop-invite-players')).to_have_text('No one has joined yet.')

    context = browser_engine.new_context(viewport={'width': 390, 'height': 844}, locale='en-GB')
    try:
        player = context.new_page()
        errors = []
        player.on('pageerror', lambda error: errors.append(str(error)))
        player.goto(url)
        player.get_by_label('Your name').fill('Ada')
        player.get_by_role('button', name='Join table', exact=True).click()
        expect(player.locator('#tabletop-sheet')).to_be_visible(timeout=30000)
        player.wait_for_function("document.getElementById('tabletop-map').naturalWidth>0")
        expect(player.locator('[data-token]')).to_have_count(1)
        expect(player.locator('[data-token]')).to_have_attribute('aria-label', 'Mira')
        text = player.locator('body').inner_text()
        assert 'Lurker' not in text and 'secret queen' not in text
        expect(gm.locator('#tabletop-invite-players')).to_contain_text('Ada', timeout=10000)
        gm.screenshot(path=str(tmp_path / 'online-desk.png'))

        player.get_by_role('button', name='d20', exact=True).click()
        expect(player.locator('#table-rolls li')).to_have_count(1, timeout=10000)
        expect(player.locator('#table-rolls li').first).to_contain_text('Ada · d20:')
        gm.get_by_role('button', name='Close invite players', exact=True).click()
        expect(panel).to_be_hidden()
        gm.get_by_role('button', name='Turns & dice', exact=True).click()
        expect(gm.locator('#tabletop-rolls li').first).to_contain_text('Ada · d20:', timeout=10000)
        player.screenshot(path=str(tmp_path / 'online-player.png'))

        gm.get_by_role('button', name='Players invited', exact=True).click()
        gm.get_by_role('button', name='Revoke invitation', exact=True).click()
        expect(player.get_by_role('heading', name='This table is closed')).to_be_visible(timeout=10000)
        expect(gm.locator('#tabletop-invite-start')).to_be_visible()
        refused = player.evaluate("""async () => {
            try {return (await fetch('state')).status;} catch (error) {return 'unreachable';}
        }""")
        assert refused in (404, 410, 'unreachable')
        assert errors == []
    finally:
        context.close()
        tabletop_lan.close()

"""A native table is playable, saved, connected and safe for the display."""
import json
from io import BytesIO

import pytest
from PIL import Image
from playwright.sync_api import expect
from world import scene_projects as scenes, tabletop as table
from test_scene_fog import house, room_points
from test_tabletop import act
from test_standalone_scene_flow import navigating, studio_frame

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


def test_tabletop_and_blank_canvas_open_inside_the_app_and_resume(atlas_page, tmp_path):
    import shutil
    shutil.rmtree(atlas_page.server.data_root / 'scenes', ignore_errors=True)
    page = atlas_page.page
    count = len(page.context.pages)
    # One way into the studios: the Library's Studios menu (owner, 20 Dec).
    page.locator('#library-show-studios').click()
    page.locator('#library-studios [data-studio-href="/scene-studio.html"]').click()
    scene = studio_frame(atlas_page)
    expect(scene.locator('#scene-library-tabletop')).to_be_visible()
    scene.locator('#scene-library-tabletop').click()
    gm = studio_frame(atlas_page, 'tabletop')
    expect(gm.locator('#tabletop-empty')).to_be_visible()
    # With no map open the greyed tools say why on hover.
    expect(gm.locator('#tabletop-new-token')).to_have_attribute('data-tip', 'Choose a saved scene above.')
    gm.get_by_role('link', name='Create or import a scene', exact=True).click()
    scene = studio_frame(atlas_page)
    scene.locator('#scene-name').focus()
    expect(scene.locator('#scene-name')).to_be_focused()
    scene.locator('#scene-name').fill('Table in the app')
    scene.locator('#scene-create-submit').click()
    expect(scene.locator('#scene-title')).to_have_text('Table in the app')
    scene.wait_for_function("document.querySelector('#map-document-status').textContent.startsWith('Saved with')")
    scene.locator('#scene-open-tabletop').click()
    gm = studio_frame(atlas_page, 'tabletop'); ready(gm)
    expect(gm.locator('#tabletop-new-token')).not_to_have_attribute('data-tip', 'Choose a saved scene above.')
    sheet = gm.locator('#tabletop-sheet')
    fitted = sheet.evaluate('el => el.style.transform')
    gm.get_by_role('group', name='Map view', exact=True).get_by_role('button', name='Zoom in', exact=True).click()
    assert sheet.evaluate('el => el.style.transform') != fitted
    gm.get_by_role('button', name='Fit map', exact=True).click()
    assert sheet.evaluate('el => el.style.transform') == fitted
    assert len(page.context.pages) == count
    assert page.evaluate("document.body.dataset.activeWorkspace") == 'world'
    gm.locator('#tabletop-new-token').click()
    gm.locator('#tabletop-token-name').fill('Traveller')
    gm.get_by_text('Combat stats', exact=True).click()
    gm.locator('#tabletop-token-hp').fill('13')
    assert page.evaluate('async()=>await embeddedPagesDomain.flush()') is True
    expect(gm.locator('#tabletop-token-list')).to_contain_text('HP 13')
    gm.locator('#tabletop-token-name').fill('')
    assert page.evaluate('async()=>await embeddedPagesDomain.flush()') is False
    expect(gm.locator('#tabletop-token-name')).to_have_value('')
    gm.locator('#tabletop-token-cancel').click()
    page.locator('.workspace-btn[data-workspace="home"]').click()
    expect(page.locator('#tab-archive.active')).to_be_visible()
    page.locator('#library-show-studios').click()
    page.locator('#library-open-tabletop').click()
    gm = studio_frame(atlas_page, 'tabletop'); ready(gm)
    expect(gm.locator('#tabletop-token-list')).to_contain_text('HP 13')
    assert len(page.context.pages) == count
    page.screenshot(path=str(tmp_path/'tabletop-with-app-navigation.png'))
    gm.get_by_role('button', name='Connections', exact=True).click()
    gm.locator('#tabletop-edit-scene').click()
    scene = studio_frame(atlas_page)
    expect(scene.locator('#scene-title')).to_have_text('Table in the app')
    assert len(page.context.pages) == count


def test_tabletop_launch_tokens_turns_dice_and_recovery(atlas_page, tmp_path):
    identifier = scenes.create('Moonlit arena')['id']
    page = atlas_page.page
    with navigating(atlas_page): page.goto(atlas_page.server.url.rstrip('/') + '/scene-studio.html?scene=' + identifier)
    expect(page.locator('#scene-open-tabletop')).to_be_visible(timeout=30000)
    with navigating(atlas_page): page.locator('#scene-open-tabletop').click()
    gm = page
    errors = []; gm.on('pageerror', lambda e: errors.append(str(e)))
    ready(gm)
    gm.locator('#tabletop-new-token').click()
    gm.locator('#tabletop-token-name').fill('Mira the secret queen')
    gm.locator('#tabletop-token-label').fill('Mira')
    gm.locator('#tabletop-token-kind').select_option('party')
    gm.locator('#tabletop-token-visible').check()
    gm.get_by_text('Combat stats', exact=True).click()
    gm.locator('#tabletop-token-hp').fill('12')
    gm.locator('#tabletop-token-initiative').fill('19')
    gm.locator('.tabletop-form-section > summary').filter(has_text='GM notes').click()
    expect(gm.locator('#tabletop-name')).to_have_text('Moonlit arena')
    notes = gm.locator('#tabletop-token-notes')
    notes.fill('Secret royal identity')
    reload_table = gm.locator('#tabletop-reload')
    reload_table.click()
    expect(gm.locator('#tabletop-confirm')).to_contain_text('Replace unsaved token edits')
    gm.keyboard.press('Escape')
    expect(reload_table).to_be_focused()
    expect(notes).to_have_value('Secret royal identity')
    gm.locator('#tabletop-token-save').click()
    expect(gm.locator('#tabletop-status')).to_have_text('Token saved.')
    players, player_errors = player_window(gm)
    assert players.locator('[data-token]').count() == 0
    # All fog: the players' window says so rather than showing black (CS-3).
    expect(players.locator('#tabletop-player-empty')).to_have_text('Nothing revealed yet')
    expect(players.locator('#tabletop-player-empty')).to_be_visible()
    # The fog lies on part pixels at most sizes, and the map's edge showed
    # through them as two pale lines down the players' screen.
    size = players.viewport_size
    for width in (size['width'], size['width'] - 1, size['width'] - 3):
        players.set_viewport_size({'width': width, 'height': size['height']})
        players.wait_for_function("width => innerWidth === width", arg=width)
        players.wait_for_timeout(150)
        box = players.locator('#tabletop-sheet').bounding_box()
        strip = Image.open(BytesIO(players.screenshot(clip={
            'x': 0, 'y': box['y'] + box['height'] * .1, 'width': width, 'height': 20}))).convert('RGB')
        assert all(high - low <= 4 for low, high in strip.getextrema()), (width, box, strip.getextrema())
    players.set_viewport_size(size)
    monitor = gm.locator('#tabletop-monitor')
    expect(monitor).to_have_attribute('data-state', 'blank')
    # A disconnected GM must not mistake an old thumbnail for the live view.
    gm.evaluate("""() => {
      const send = window.fetch;
      window.fetch = (url, opts) => {
        if (String(url).includes('/tabletop') && !opts?.method) {
          window.fetch = send;
          return Promise.reject(new Error('Offline'));
        }
        return send(url, opts);
      };
    }""")
    expect(monitor).to_have_attribute('data-state', 'disconnected', timeout=10000)
    expect(monitor).to_have_attribute('data-state', 'blank', timeout=10000)
    gm.locator('#tabletop-to-vision').click()
    expect(gm.get_by_role('button', name='Vision', exact=True)).to_be_focused()
    reveal = gm.locator('#tabletop-reveal-all')
    reveal.click()
    expect(gm.locator('#tabletop-confirm')).to_contain_text('cannot undo')
    gm.keyboard.press('Escape')
    expect(reveal).to_be_focused()
    expect(players.locator('#tabletop-player-empty')).to_be_visible()
    reveal.click()
    gm.locator('#tabletop-confirm [value=accept]').click()
    expect(gm.locator('#tabletop-monitor')).to_have_attribute('data-state', 'ready')
    expect(players.locator('[data-token]')).to_have_count(1, timeout=10000)
    expect(players.locator('#tabletop-player-empty')).to_be_hidden()
    players.reload()
    ready(players)
    expect(players.locator('[data-token]')).to_have_count(1)
    assert 'secret queen' not in players.locator('body').inner_text()
    assert 'Secret royal identity' not in players.locator('body').inner_text()
    # Dragging and keyboard movement save positions; reload resumes the table.
    token = gm.locator('[data-token]'); token.scroll_into_view_if_needed(); box = token.bounding_box()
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
    # Measure exposes the Distance controls, changing the board height. Wait
    # for the real ResizeObserver fit before using its pixels for this drag.
    # A stale pre-fit box made this same 20% move measure 43.5 ft on laptop.
    gm.wait_for_function("""() => {
      const board=document.getElementById('tabletop-board');
      const image=document.getElementById('tabletop-map');
      const sheet=document.getElementById('tabletop-sheet').getBoundingClientRect();
      const scale=Math.min(board.clientWidth/image.naturalWidth,
        board.clientHeight/image.naturalHeight)*.96;
      return Math.abs(sheet.width-image.naturalWidth*scale)<.1
        && Math.abs(sheet.height-image.naturalHeight*scale)<.1;
    }""")
    sheet = gm.locator('#tabletop-sheet').bounding_box()
    gm.mouse.move(sheet['x'] + sheet['width']*.3, sheet['y'] + sheet['height']*.3)
    gm.mouse.down(); gm.mouse.move(sheet['x'] + sheet['width']*.5, sheet['y'] + sheet['height']*.3, steps=4); gm.mouse.up()
    expect(gm.locator('#tabletop-measure')).to_contain_text('40.0 ft')
    assert table.read(identifier)['revision'] == before
    gm.get_by_role('button', name='Turns & dice', exact=True).click()
    # Before the fight: one button starts it, with nothing to go back to or end.
    expect(gm.locator('#tabletop-turn')).to_have_text('Start combat')
    expect(gm.locator('#tabletop-turn-back')).to_be_hidden()
    expect(gm.locator('#tabletop-end-combat')).to_be_hidden()
    gm.locator('#tabletop-turn').click()
    expect(gm.locator('#tabletop-round')).to_contain_text('round 1')
    expect(gm.locator('#tabletop-turn')).to_have_text('Next turn')
    expect(gm.locator('#tabletop-end-combat')).to_be_visible()
    expect(players.locator('#tabletop-player-turn')).to_contain_text("Mira's turn", timeout=10000)
    gm.locator('#tabletop-dice').fill('2d6+3'); gm.locator('#tabletop-dice-public').check()
    gm.get_by_role('button', name='Roll dice', exact=True).click()
    expect(players.locator('#tabletop-player-rolls')).to_contain_text('2d6+3', timeout=10000)
    gm.get_by_role('button', name='Connections', exact=True).click()
    gm.get_by_text('Backup & restore', exact=True).click()
    with gm.expect_download() as download: gm.locator('#tabletop-backup').click()
    assert json.loads(open(download.value.path()).read())['state']['tokens'][0]['hp'] == 12
    gm.screenshot(path=str(tmp_path/'native-tabletop-gm.png'), full_page=True)
    players.screenshot(path=str(tmp_path/'native-tabletop-player.png'))
    assert gm.evaluate('document.documentElement.scrollWidth<=innerWidth')
    # The table polls every 1.5 s; a reload cancels the read in flight.
    with navigating(atlas_page): gm.reload()
    ready(gm)
    expect(gm.locator('#tabletop-token-list')).to_contain_text('HP 12')
    assert not errors and not player_errors
    players.close()


def test_live_sight_doors_child_scenes_and_floors_follow_in_player_window(atlas_page, tmp_path):
    identifier = house(); middle = room_points(identifier)[1]
    child = scenes.create('Below the cottage', parent_id=identifier)['id']
    act(identifier, 'options', snap=False, visibility='party')
    act(identifier, 'token', token=dict(name='Hero GM identity', label='Hero', kind='party', visible=True, vision=100, x=middle[0], y=middle[1]))
    page = open_table(atlas_page, identifier)
    players, errors = player_window(page)
    # The live window channel follows switches even when browser storage fails.
    players.evaluate("Object.defineProperty(window,'localStorage',{get(){throw Error('Storage unavailable for this display')}})")
    page.get_by_role('button', name='Vision', exact=True).click()
    expect(page.locator('#tabletop-reveal-all')).to_be_disabled()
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
    page.get_by_role('button', name='Tokens', exact=True).click()
    page.locator('#tabletop-token-list button').first.click()
    page.get_by_text('Combat stats', exact=True).click()
    page.locator('#tabletop-token-hp').fill('7'); page.locator('#tabletop-token-save').click()
    expect(page.locator('#tabletop-status')).to_have_text('Token saved.')
    page.get_by_role('button', name='Connections', exact=True).click()
    page.get_by_role('button', name='Inside the cottage · Parent scene', exact=True).click()
    expect(page.locator('#tabletop-copy-party')).to_be_visible()
    page.locator('#tabletop-copy-party').click()
    expect(page.locator('#tabletop-token-list')).to_contain_text('HP 7')
    returned = table.read(identifier)['state']['tokens']
    assert len(returned) == 1 and returned[0]['x'] == middle[0] and returned[0]['y'] == middle[1]
    assert not errors; players.close()


def test_world_campaign_characters_pins_and_close_flush_stay_connected(atlas_page, tmp_path):
    from world import campaign, scene_hotspots
    world = atlas_page.server.world_dir
    character = world/'codex'/'characters'/'Tabletop Mina.md'
    character.parent.mkdir(parents=True, exist_ok=True)
    character.write_text('---\nname: Mina\n---\nPrivate backstory', encoding='utf-8')
    campaign.save_campaigns(str(world), {'campaigns': [{'id': 'tabletop_campaign', 'name': 'Brass chronicle',
        'tokens': [{'id': 'travellers', 'name': 'Travellers', 'kind': 'party', 'colour': '#3a7bd5', 'lat': 10, 'lon': 15, 'player_visible': True}]}]})
    before = (world/'campaigns.json').read_bytes()
    identifier = scenes.create('Camp at the ford', link={'world_id': world.name})['id']
    child = scenes.create('The hidden cellar', parent_id=identifier)
    scene_hotspots.save(identifier, {'revision': 0, 'pins': [dict(id='cellar', document='composition', label='Step into cellar',
        x=20, y=20, target={'id': child['id'], 'created_at': child['created_at'], 'name': child['name']}, source_target=None)]})
    page = open_table(atlas_page, identifier)
    page.evaluate("AtlasAppSettings.write(localStorage,{appearance:{theme:'parchment-light'}});dispatchEvent(new StorageEvent('storage',{key:AtlasAppSettings.STORAGE_KEY}));")
    expect(page.locator('html')).to_have_attribute('data-app-theme', 'parchment-light')
    page.get_by_role('button', name='Connections', exact=True).click()
    expect(page.locator('#tabletop-open-world')).to_be_visible()
    page.locator('#tabletop-campaign').select_option('tabletop_campaign')
    expect(page.locator('#tabletop-status')).to_have_text('Campaign linked to this table.')
    page.locator('#tabletop-source').select_option('character:characters:Tabletop Mina')
    page.locator('#tabletop-add-source').click()
    expect(page.locator('#tabletop-token-name')).to_have_value('Mina')
    expect(page.locator('#tabletop-token-label')).to_have_value('Character')
    assert 'scene_page=codex%2Fcharacters%2FTabletop+Mina.md' in page.locator('#tabletop-token-lore').get_attribute('href')
    page.get_by_role('button', name='Connections', exact=True).click()
    page.locator('#tabletop-notes').fill('At the ford, the party heard of the hidden cellar.')
    assert page.evaluate('async()=>await CartoVoxTabletopSession.flush()') is True
    state = table.read(identifier)['state']
    assert state['tokens'][0]['source'] == 'characters:Tabletop Mina'
    assert state['notes'].startswith('At the ford')
    assert (world/'campaigns.json').read_bytes() == before
    page.screenshot(path=str(tmp_path/'tabletop-world-connections-light.png'), full_page=True)
    page.get_by_role('button', name='Connections', exact=True).click()
    page.get_by_text('Map pins & imported notes', exact=True).click()
    page.get_by_role('button', name='Step into cellar', exact=True).click()
    expect(page.locator('#tabletop-scene')).to_have_value(child['id'])

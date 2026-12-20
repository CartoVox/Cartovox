"""A reviewed world place becomes an empty, portable manuscript scene."""
import json
import shutil

import pytest
from playwright.sync_api import expect

def _open_town_card(atlas_page, name):
    atlas_page.open_world_tool('#btn-lore-overlay')
    atlas_page.page.locator(f'.lore-marker[aria-label="{name}"]').dispatch_event('dblclick')
    card = atlas_page.page.locator('#lore-feature-card')
    expect(card.locator('#lore-feature-name')).to_have_text(name)
    return card

pytestmark = pytest.mark.e2e


def test_solved_travel_inputs_survive_scene_handoff_checks_reload_and_route_reopen(atlas_page):
    from e2e.browser_helpers import open_manuscript_panel as open_panel
    page = atlas_page.page
    book = f"Travel handoff {atlas_page.viewport['name']}"
    directory = atlas_page.server.world_dir / 'codex' / 'novels' / book
    shutil.rmtree(directory, ignore_errors=True)
    try:
        atlas_page.open_fixture_world()
        atlas_page.open_fixture_journey_setup()
        page.locator('#travel-start').select_option('C1')
        page.locator('#travel-end').select_option('s1')
        page.locator('#travel-mode').select_option('horse')
        page.locator('#travel-assumptions summary').click()
        page.locator('#travel-profile').select_option('fastest')
        page.locator('#travel-party-size').fill('13')
        page.locator('#travel-season').select_option('midwinter')
        with page.expect_response(lambda response:'/travel/route' in response.url) as response:
            page.locator('#travel-solve').click()
        solved = response.value.json()
        button = page.locator('[data-travel-write-scene]')
        expect(button).to_be_visible()
        # An alternative is recalculated as the active journey; keep that result.
        alternatives = page.locator('[data-travel-choice]')
        if alternatives.count() > 1:
            with page.expect_response(lambda response:'/travel/route' in response.url) as response:
                alternatives.nth(1).click()
            solved = response.value.json()
            expect(button).to_be_visible()
        button.click()
        expect(page.locator('#scene-start-confirm')).to_be_enabled()
        for field, expected in [('travel-mode','horse'), ('travel-profile',solved['profile']),
                                ('travel-party-size','13'), ('travel-season','midwinter')]:
            expect(page.locator(f'#scene-start-{field}')).to_have_value(expected)
        page.locator('#scene-start-book').select_option('')
        page.locator('#scene-start-book-new').fill(book)
        page.locator('#scene-start-chapter-new').fill('Arrival')
        page.locator('#scene-start-pov').fill('Mara')
        page.locator('#scene-start-day').fill('150')
        page.locator('#scene-start-confirm').click()
        expect(page.locator('#scene-start-modal')).to_be_hidden()
        manifest = json.loads((directory / 'manuscript.json').read_text())
        card, = manifest['chapters'][0]['scenes']
        assert (card['location_id'], card['journey_from_id']) == ('cities:s1', 'cities:C1')
        assert (card['travel_profile'], card['travel_party_size'], card['travel_season']) == (solved['profile'],13,'midwinter')
        atlas_page.reload()
        atlas_page.open_fixture_world()
        atlas_page.open_workspace('write','manuscript')
        page.locator('#manuscript-book-select').select_option(book)
        open_panel(page,'plan')
        for field, expected in [('travel-mode','horse'), ('travel-profile',solved['profile']),
                                ('travel-party-size','13'), ('travel-season','midwinter')]:
            expect(page.locator(f'#manuscript-scene-{field}')).to_have_value(expected)
        route_button = page.locator('#manuscript-scene-world [data-world-route]')
        expect(route_button).to_be_visible(timeout=20_000)
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
        with page.expect_response(lambda response:'/travel/route' in response.url) as response:
            route_button.click()
        reopened = response.value.json()
        assert {key:reopened[key] for key in ('mode','profile','party_size','season','distance_km','travel_days')} == {
            key:solved[key] for key in ('mode','profile','party_size','season','distance_km','travel_days')}
        base = atlas_page.server.url.rstrip('/') + '/api/worlds/world_professionalization/manuscript/continuity?book=' + book.replace(' ','%20')
        response = page.request.get(base)
        assert response.ok
        report = response.json()
        measured, = report['chapters'][0]['journeys']
        assert measured['travel_days'] == solved['travel_days'] and measured['distance_km'] == solved['distance_km']
    finally:
        shutil.rmtree(directory, ignore_errors=True)


def test_place_review_cancel_create_reload_and_return(atlas_page):
    page = atlas_page.page
    book = f"Place handoff {atlas_page.viewport['name']}"
    directory = atlas_page.server.world_dir / 'codex' / 'novels' / book
    shutil.rmtree(directory, ignore_errors=True)
    try:
        atlas_page.open_fixture_world()
        page.evaluate("selectMapView('biomes')")
        expect(page.locator('#active-map-view-title')).to_contain_text('Biomes')
        page.locator('#btn-zoom-in').click()
        card = _open_town_card(atlas_page, 'Westhaven')
        # The camera the author leaves from is the one beside the open card:
        # docking the Places tool keeps the place the same size on screen,
        # so a zoomed map's zoom changes as the stage narrows (a164e5e89).
        source = page.evaluate('({zoom:state.mapZoom, layer:state.activeLayer})')
        assert source['zoom'] > 1
        card.get_by_role('button', name='Write a scene here', exact=True).click()
        modal = page.locator('#scene-start-modal')
        expect(modal).to_be_visible()
        expect(page.locator('#scene-start-confirm')).to_be_enabled()
        page.locator('#scene-start-cancel').click()
        expect(modal).to_be_hidden()
        assert not directory.exists()

        card.get_by_role('button', name='Write a scene here', exact=True).click()
        expect(page.locator('#scene-start-confirm')).to_be_enabled()
        page.locator('#scene-start-book').select_option('')
        page.locator('#scene-start-book-new').fill(book)
        page.locator('#scene-start-chapter-new').fill('The arrival')
        page.locator('#scene-start-title').fill('At the west gate')
        page.locator('#scene-start-pov').fill('Mara')
        page.locator('#scene-start-day').fill('150')
        page.locator('#scene-start-hour').fill('4')
        page.locator('#scene-start-travel-mode').select_option('courier')
        page.locator('#scene-start-travel-profile').select_option('trade')
        page.locator('#scene-start-travel-party-size').fill('19')
        page.locator('#scene-start-travel-season').select_option('annual')
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
        page.locator('#scene-start-confirm').click()
        expect(modal).to_be_hidden()
        page.locator('#tab-manuscript.active').wait_for(state='visible')
        expect(page.locator('#manuscript-title')).to_have_text('The arrival')
        page.evaluate("document.getElementById('write-chapter-menu').open = true")
        expect(page.locator('#manuscript-source-return')).to_be_visible()
        manifest = json.loads((directory / 'manuscript.json').read_text())
        chapter = manifest['chapters'][0]
        scene = chapter['scenes'][0]
        assert scene['location_id'] == 'cities:C1'
        assert scene['title'] == 'At the west gate' and scene['pov'] == 'Mara'
        assert scene['travel_mode'] == 'courier' and scene['day'] == 150
        assert (scene['travel_profile'], scene['travel_party_size'], scene['travel_season']) == ('trade', 19, 'annual')
        assert (directory / (chapter['file'] + '.md')).read_text().strip() == '<!-- atlas:scene id=s1 -->'

        atlas_page.reload()
        atlas_page.open_fixture_world()
        page.evaluate("selectMapView('relief')")
        atlas_page.open_workspace('write', 'manuscript')
        expect(page.locator('#manuscript-title')).to_have_text('The arrival')
        page.evaluate("document.getElementById('write-chapter-menu').open = true")
        expect(page.locator('#manuscript-source-return')).to_be_visible()
        page.locator('#manuscript-source-return').click()
        page.locator('#tab-studio.active').wait_for(state='visible')
        assert page.evaluate('({zoom:state.mapZoom, layer:state.activeLayer})') == source
    finally:
        shutil.rmtree(directory, ignore_errors=True)


@pytest.mark.viewports('laptop', reason='split save conflict is covered at laptop width')
def test_failed_split_save_blocks_handoff_then_retry_keeps_both_drafts(atlas_page):
    page = atlas_page.page
    book = 'Split handoff'
    directory = atlas_page.server.world_dir / 'codex' / 'novels' / book
    base = atlas_page.server.url.rstrip('/') + '/api/worlds/world_professionalization/manuscript'
    shutil.rmtree(directory, ignore_errors=True)
    def command(body):
        return page.evaluate("""async ({url,body}) => {
          const r = await fetch(url, {method:'PATCH', headers:{'Content-Type':'application/json'}, body:JSON.stringify(body)});
          const out = await r.json(); if (!r.ok) throw Error(out.error); return out;
        }""", {'url':base,'body':body})
    def fail_save(route):
        if route.request.method == 'PATCH' and json.loads(route.request.post_data or '{}').get('action') == 'save_chapter':
            route.fulfill(status=500, content_type='application/json', body=json.dumps({'error':'Injected save failure'}))
        else:
            route.continue_()
    try:
        command({'action':'create_book', 'title':book})
        for title in ('First', 'Second'):
            command({'action':'create_chapter', 'book':book, 'title':title, 'markdown':f'{title} prose.\n'})
        atlas_page.open_fixture_world()
        atlas_page.open_workspace('write', 'manuscript')
        page.locator('#manuscript-book-select').select_option(book)
        main = page.locator('#manuscript-editor-pane .manuscript-prose')
        expect(main).to_contain_text('First prose.')
        row = page.locator('#manuscript-chapter-list li[data-chapter-row="Second"]')
        row.hover(); row.locator('.manuscript-chapter-beside').click()
        beside = page.locator('#manuscript-beside-pane .manuscript-prose')
        expect(beside).to_contain_text('Second prose.')
        page.route('**/manuscript', fail_save)
        for editor, draft in ((main,' First retained.'), (beside,' Second retained.')):
            editor.locator('p').first.click()
            page.keyboard.press('End'); page.keyboard.type(draft)
        assert page.evaluate('CartoVoxClose.check()') == ['2 chapters in Write']
        # Opening the review does not switch worlds or chapters, so the
        # failed saves stay in their original panes until confirmation.
        page.evaluate("manuscriptHandoffDomain.open({id:'C1',gazetteerId:'cities:C1',name:'Westhaven'})")
        expect(page.locator('#scene-start-confirm')).to_be_enabled()
        page.locator('#scene-start-chapter').select_option('First')
        page.locator('#scene-start-confirm').click()
        expect(page.locator('#scene-start-status')).to_contain_text('not applied')
        expect(main).to_contain_text('First retained.')
        expect(beside).to_contain_text('Second retained.')
        assert not any(row.get('scenes') for row in json.loads((directory / 'manuscript.json').read_text())['chapters'])
        page.unroute('**/manuscript', fail_save)
        page.locator('#scene-start-confirm').click()
        expect(page.locator('#scene-start-modal')).to_be_hidden()
        assert 'First retained.' in (directory / 'First.md').read_text()
        assert 'Second retained.' in (directory / 'Second.md').read_text()
        assert (directory / 'First.md').read_text().count('<!-- atlas:scene id=') == 1
    finally:
        page.unroute('**/manuscript', fail_save)
        atlas_page.failures.console_errors[:] = [message for message in atlas_page.failures.console_errors if '500' not in message]
        shutil.rmtree(directory, ignore_errors=True)


@pytest.mark.viewports('laptop', reason='child-map return is covered at laptop width')
def test_child_map_handoff_returns_to_its_own_view_after_reload(atlas_page):
    page = atlas_page.page
    world = atlas_page.server.world_dir
    regional_file = world / 'regional_projects.json'
    original = regional_file.read_bytes() if regional_file.exists() else None
    book = 'Child map handoff'
    directory = world / 'codex' / 'novels' / book
    shutil.rmtree(directory, ignore_errors=True)
    try:
        atlas_page.open_fixture_world()
        project = page.evaluate("""async () => {
          const overlay = await (await fetch('/api/worlds/world_professionalization/lore-map')).json();
          const city = overlay.features.find(row => row.id === 'C1');
          await regionalProjectsDomain.command({action:'create',title:'Scene source county',lat:city.lat,lon:city.lon,radius_km:1200});
          switchTab('region-project');
          return regionalProjectsDomain.active().id;
        }""")
        def wait_for_region_picture(view):
            page.wait_for_function("""view => {
              const image = document.getElementById('region-project-image');
              return image?.complete && image.naturalWidth > 0
                && new URL(image.src).searchParams.get('view') === view;
            }""", arg=view)

        wait_for_region_picture('relief')
        page.locator('#region-project-view').select_option('biomes')
        wait_for_region_picture('biomes')
        page.locator('#region-project-inherited .place-actions[data-place-id="C1"]').get_by_role(
            'button',name='Write a scene here',exact=True).click()
        expect(page.locator('#scene-start-confirm')).to_be_enabled()
        page.locator('#scene-start-book').select_option('')
        page.locator('#scene-start-book-new').fill(book)
        page.locator('#scene-start-chapter-new').fill('Here')
        page.locator('#scene-start-confirm').click()
        expect(page.locator('#scene-start-modal')).to_be_hidden()
        atlas_page.reload()
        atlas_page.open_fixture_world()
        atlas_page.open_workspace('write','manuscript')
        page.evaluate("document.getElementById('write-chapter-menu').open = true")
        page.locator('#manuscript-source-return').click()
        page.locator('#tab-region-project.active').wait_for(state='visible')
        expect(page.locator('#region-project-select')).to_have_value(project)
        expect(page.locator('#region-project-view')).to_have_value('biomes')
        wait_for_region_picture('biomes')
    finally:
        shutil.rmtree(directory, ignore_errors=True)
        if original is None: regional_file.unlink(missing_ok=True)
        else: regional_file.write_bytes(original)

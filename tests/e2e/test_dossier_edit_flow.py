"""One editor follows the entity across the Compendium and its other tools."""
import json

import pytest
from playwright.sync_api import expect

from compendium_helpers import open_compendium_section
from conftest import FIXTURE_ID

pytestmark = pytest.mark.e2e


def article(session, entry):
    page = session.page
    session.open_fixture_world()
    session.open_workspace("write", "dossier")
    open_compendium_section(page, "gazetteer")
    page.locator('#gazetteer-search').fill(entry["name"])
    page.locator(f'#gazetteer-results [data-gazetteer-id="{entry["id"]}"]').first.click()
    expect(page.locator('.gazetteer-article header h3')).to_contain_text(entry["name"])
    return page.locator('.gazetteer-article')


def group(editor, key):
    section = editor.locator(f'[data-edit-section="{key}"]')
    if section.get_attribute('open') is None:
        section.locator(':scope > summary').click()
    return section


def save(editor):
    editor.get_by_role('button', name='Save', exact=True).click()
    expect(editor).to_have_count(0, timeout=45000)


@pytest.mark.viewports('compact', reason='the complete field editor must fit the compact page')
def test_settlement_edit_from_a_section_keeps_all_its_fields_together(atlas_page):
    page = atlas_page.page
    town = article(atlas_page, {"id": "cities:C1", "name": "Westhaven"})
    town.locator('[data-ms-section="senses"] [data-dossier-edit]').click()
    editor = page.locator('.dossier-editor')
    expect(editor.locator('input[type=number][data-field]').first).to_have_attribute(
        'data-tip', 'Set the value this entry will show after saving.')
    for selector, effect in (('[data-close]', 'Close the editor and discard unsaved changes.'),
                             ('[type=submit]', 'Save the edited fields on this entry.')):
        expect(editor.locator(selector)).to_have_attribute('data-tip', effect)
    assert editor.locator('[data-edit-section="senses"]').get_attribute('open') is not None
    group(editor, 'identity').get_by_label('Latitude', exact=True).fill('32')
    for key in ('market', 'armies', 'name', 'livelihood', 'foodways', 'people', 'story'):
        group(editor, key).get_by_label('Notes', exact=True).last.fill('Westhaven ' + key)
    group(editor, 'written').get_by_label('Known for', exact=True).fill('Carved portals')
    assert editor.evaluate('e=>e.scrollWidth <= e.clientWidth + 1')
    save(editor)
    expect(town).to_contain_text('Carved portals')
    for key in ('market', 'armies', 'name', 'livelihood', 'foodways', 'people', 'story'):
        expect(town.locator(f'[data-ms-section="{key}"]')).to_contain_text('Westhaven ' + key)
    town.locator('header [data-dossier-edit]').first.click()
    expect(editor.locator('[data-reset]').first).to_have_attribute(
        'data-tip', 'Use the generated value again when you save.')


@pytest.mark.viewports('desktop', reason='same editor reached from the realm and its quick edit')
def test_realm_page_and_lore_editor_edit_the_same_realm(atlas_page):
    page = atlas_page.page
    index = page.request.get(atlas_page.server.url.rstrip('/') + f'/api/worlds/{FIXTURE_ID}/gazetteer').json()
    realm = next(row for row in index['entries'] if row['kind'] == 'realms' and row.get('lore_id'))
    land = article(atlas_page, realm)
    land.locator('header [data-dossier-edit]').first.click()
    editor = page.locator('.dossier-editor')
    group(editor, 'realm').get_by_label('Motto', exact=True).fill('Hold the bridge')
    for key in ('armies', 'trade', 'foodways', 'story-capital'):
        group(editor, key).get_by_label('Notes', exact=True).last.fill('The realm ' + key)
    save(editor)
    expect(land).to_contain_text('Hold the bridge')
    for key in ('armies', 'trade', 'foodways', 'story-capital'):
        expect(land.locator(f'[data-ms-section="{key}"]')).to_contain_text('The realm ' + key)
    # Open the selected realm in the Lore editor without changing the current page.
    from test_write_flow import _open_lore_editor
    _open_lore_editor(page)
    page.get_by_label('Jump to a Lore editor section', exact=True).select_option('lore-section-le-realm-select')
    page.locator('#le-realm-select').select_option(realm['lore_id'])
    page.locator('.le-group').filter(has=page.locator('#le-realm-select')).locator('[data-dossier-edit]').first.click()
    expect(group(editor, 'realm').get_by_label('Motto', exact=True)).to_have_value('Hold the bridge')


@pytest.mark.viewports('desktop', reason='exercise a tongue with an actual page and connection')
def test_tongue_edit_renames_the_page_and_saves_a_working_connection(atlas_page):
    path = atlas_page.server.world_dir / 'world_summary.json'
    summary = json.loads(path.read_text())
    summary['names'].setdefault('tongues', {})['vahlen'] = {'label': 'East Vahlen', 'blurb': 'Short vowels'}
    path.write_text(json.dumps(summary))
    page = atlas_page.page
    tongue = article(atlas_page, {'id': 'tongues:vahlen', 'name': 'East Vahlen'})
    tongue.locator('header [data-dossier-edit]').first.click()
    editor = page.locator('.dossier-editor')
    group(editor, 'identity').get_by_label('Name', exact=True).fill('Harbour Vahlen')
    group(editor, 'tongue').get_by_label('Sound', exact=True).fill('Long open vowels')
    links = group(editor, 'connected')
    links.locator('select').select_option('cities:C1')
    links.get_by_role('button', name='Add connection').click()
    links.locator('[data-id="cities:C1"] textarea').fill('spoken on the quay')
    save(editor)
    expect(tongue.locator('header h3')).to_have_text('Harbour Vahlen', timeout=20000)
    expect(tongue).to_contain_text('Long open vowels')
    target = tongue.locator('[data-ms-section="connected"] [data-gazetteer-id="cities:C1"]')
    expect(target).to_contain_text('spoken on the quay')
    target.click()
    expect(tongue.locator('header h3')).to_have_text('Westhaven')


@pytest.mark.viewports('desktop', reason='follow one saved roster into a generated city')
def test_keep_a_town_roll_edit_its_sign_and_find_it_on_the_scene_city(atlas_page):
    path = atlas_page.server.world_dir / 'world_summary.json'
    summary = json.loads(path.read_text())
    summary['names']['languages'] = {'C1': 'vahlen'}
    path.write_text(json.dumps(summary))
    town = article(atlas_page, {"id": "cities:C1", "name": "Westhaven"})
    page = atlas_page.page
    town.locator('[data-place-action="services"]').click()
    sheet = page.locator('#town-services')
    with page.expect_response(lambda r: '/town-services?' in r.url and 'roll=1' in r.url):
        sheet.locator('#town-services-roll').click()
    sheet.locator('#town-services-save').click()
    expect(sheet.locator('#town-services-status')).to_have_text('Saved.', timeout=45000)
    sheet.locator('#town-services-edit').click()
    editor = page.locator('.dossier-editor')
    for key, name in [('inns', 'The Glass Lantern'), ('townsfolk', 'Linn of the Quay')]:
        section = editor.locator(f'[data-roster-group="{key}"]')
        section.locator('summary').click()
        section.get_by_label('Name', exact=True).first.fill(name)
    services = editor.locator('[data-roster-group="services"]')
    services.locator('summary').click()
    temples = services.locator('.dossier-roster-row').filter(has=page.locator('textarea[data-roster-key="what"]', has_text='temple'))
    temples.locator('[data-roster-key="count"]').fill('0')
    save(editor)
    expect(sheet).to_contain_text('The Glass Lantern')
    expect(sheet).to_contain_text('Linn of the Quay')
    sheet.locator('[data-panel-close]').click()
    expect(town.locator('[data-ms-section="roster"]')).to_contain_text('Linn of the Quay')
    town.locator('[data-place-action="city"]').click()
    iframe = page.locator('iframe[src*="city-builder.html"]')
    expect(iframe).to_be_visible()
    scene = iframe.element_handle().content_frame()
    scene.wait_for_function("""() => {
      const names=Object.values(globalThis.CartoVoxCityBuilder?.state.doc?.names?.names||{});
      return names.includes('The Glass Lantern') && names.includes('Linn of the Quay')
        && globalThis.CartoVoxCityBuilder.state.doc.header.recipe.settlement.temple === false;
    }""", timeout=180000)


@pytest.mark.viewports('compact', reason='long town names and editor controls must wrap in all six languages')
@pytest.mark.parametrize('code', ('en', 'de', 'es', 'fr', 'pl', 'pt'))
def test_map_edit_all_fields_fits_all_six_languages(atlas_page, code):
    from test_place_actions_flow import _open_town_card
    page = atlas_page.page
    atlas_page.open_fixture_world()
    card = _open_town_card(atlas_page, 'Westhaven')
    page.evaluate("code => window.atlasAppSettings.set({appearance:{language:code}})", code)
    expect(page.locator('html')).to_have_attribute('lang', code)
    card.locator('[data-dossier-edit="cities:C1"]').click()
    editor = page.locator('.dossier-editor')
    expect(editor.locator('[type=submit]')).to_be_enabled(timeout=30000)
    expected = page.evaluate("() => AtlasInterfaceLanguage.t('Edit {name}', {name:'Westhaven'})")
    expect(editor.get_by_role('heading')).to_have_text(expected)
    group(editor, 'identity').locator('textarea').first.fill('Aurelia' * 24)
    assert editor.evaluate("""element => [...element.querySelectorAll('summary, h2, button, textarea, label')]
        .filter(node => node.getClientRects().length).every(node => node.scrollWidth <= node.clientWidth + 2)""")
    editor.locator('[data-close]').click()


@pytest.mark.viewports('laptop', reason='Escape reads the same at every size')
def test_escape_asks_before_typed_fields_are_lost(atlas_page):
    page = atlas_page.page
    town = article(atlas_page, {"id": "cities:C1", "name": "Westhaven"})
    opener = town.locator('header [data-dossier-edit]').first
    editor, question = page.locator('.dossier-editor'), page.locator('#text-input-modal')
    # Nothing typed: Escape closes at once.
    opener.click()
    expect(editor.locator('[type=submit]')).to_be_enabled()
    page.keyboard.press('Escape')
    expect(editor).to_have_count(0)
    opener.click()
    notes = group(editor, 'market').get_by_label('Notes', exact=True).last
    notes.fill('Salt fair at midsummer')
    for _ in range(2):
        page.keyboard.press('Escape')
        expect(question).to_be_visible()
        page.keyboard.press('Escape')
        expect(question).to_be_hidden()
        expect(notes).to_have_value('Salt fair at midsummer')
        expect(notes).to_be_focused()
    page.keyboard.press('Escape')
    question.locator('#text-input-submit').click()
    expect(editor).to_have_count(0)


@pytest.mark.viewports('laptop', reason='Escape reads the same at every size')
def test_escape_asks_before_a_new_species_is_lost(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    page.wait_for_function('Boolean(globalThis.AtlasAuthorSpecies)')
    page.evaluate("""() => { AtlasAuthorSpecies.create({document, request: (...args) => fetch(...args),
        worldId: () => state.activeWorldId, escapeHtml: String, onApply() {}}).open('rules'); }""")
    panel, question = page.locator('#wildlife-editor'), page.locator('#text-input-modal')
    mode = panel.locator('[name=mode]')
    expect(mode).to_be_enabled()
    mode.focus()
    page.keyboard.press('ArrowRight')
    page.keyboard.press('Escape')
    expect(question).to_be_visible()
    page.keyboard.press('Escape')
    expect(panel).to_be_visible()
    page.keyboard.press('Escape')
    question.locator('#text-input-submit').click()
    expect(panel).to_be_hidden()


@pytest.mark.viewports('laptop', reason='the place card beside the map')
def test_a_rename_from_the_place_card_shows_on_it_at_once(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    entry = page.evaluate("""async () => (await (await fetch('/api/worlds/' + state.activeWorldId
        + '/gazetteer')).json()).entries.find(row => row.id === 'cities:C1')""")
    page.evaluate("([lat, lon, name]) => inspectMapCell(lat, lon, {selectionLabel: name})",
                  [entry['lat'], entry['lon'], entry['name']])
    card = page.locator('#cell-inspector')
    button = card.get_by_role('button', name='Edit all fields', exact=True)
    button.focus()
    page.keyboard.press('Enter')
    editor = page.locator('.dossier-editor')
    group(editor, 'identity').get_by_label('Name', exact=True).fill('Rosehaven')
    save(editor)
    expect(card.locator('.cell-map-selection')).to_contain_text('Rosehaven', timeout=20000)
    expect(card).not_to_contain_text(entry['name'])
    expect(button).to_be_focused()
    expect(page.locator('body')).to_contain_text('Undo canon edit takes it back.')
    # "undo" in Ask or do anything takes the rename back, and stays on Redo.
    page.keyboard.press('ControlOrMeta+k')
    page.locator('.cmdk-input').fill('undo')
    expect(page.locator('.cmdk-row').first).to_contain_text('Undo canon edit')
    page.keyboard.press('Enter')
    expect(page.locator('#lore-editor-status')).to_contain_text('undid', timeout=20000)
    expect(page.locator('#le-redo')).to_be_focused()
    names = page.evaluate("""async () => (await (await fetch('/api/worlds/' + state.activeWorldId
        + '/gazetteer')).json()).entries.map(row => row.name)""")
    assert entry['name'] in names and 'Rosehaven' not in names

"""The desktop Compendium keeps its real navigation and editing workflows."""
import json
from urllib.parse import parse_qs, urlsplit
import pytest
from compendium_helpers import open_compendium_section, open_compendium_transfers, open_gazetteer_entry

pytestmark = pytest.mark.e2e


def open_desk(atlas_page):
    if atlas_page.viewport['name'] == 'compact':
        pytest.skip('Desktop composition')
    atlas_page.open_fixture_world()
    atlas_page.open_workspace('write', 'dossier')
    return atlas_page.page


def test_section_finder_preserves_all_routes_and_the_original_text_search(atlas_page):
    page = open_desk(atlas_page)
    # UF20 merged World charts, World facts and the Physical dossier into
    # one World reference page: 25 sections became 23. UF24 folded Describe
    # everything into the Names and descriptions sheet (22); the Tags page is 23.
    # The Live vault added Your pages (39bf125fe).
    assert page.locator('.codex-nav-link').count() == 24
    original = page.locator('.codex-nav-link').evaluate_all('(links) => links.map(link => link.dataset.view)')
    assert len(set(original)) == 24
    assert {'world', 'maps', 'tags', 'your_pages'} <= set(original)
    assert not {'descriptions', 'realms'} & set(original)
    assert not {'charts', 'world_facts', 'raw_dossier'} & set(original)
    finder = page.locator('#compendium-section-search')
    finder.fill('Lexicon')
    assert page.locator('.compendium-section-status').inner_text() == '1 section found'
    assert page.locator('.codex-nav-link[data-view="lexicon"]').is_visible()
    assert page.locator('#codex-search').input_value() == ''
    finder.press('Escape')
    assert page.locator('.compendium-section-status').is_hidden()
    assert page.locator('.codex-nav-link').evaluate_all('(links) => links.map(link => link.dataset.view)') == original
    finder.fill('a section that does not exist')
    assert page.locator('.compendium-section-status').inner_text().startswith('No matching sections')
    finder.fill('Your canon')
    open_compendium_section(page, 'notes')
    page.locator('#dossier-content h1').filter(has_text='Your canon').wait_for(state='visible')
    assert finder.input_value() == ''
    assert page.locator('.codex-nav-link[data-view="notes"]').get_attribute('aria-current') == 'page'
    assert page.locator('.compendium-current-section').inner_text() == 'Your canon'
    open_compendium_section(page, 'overview')
    page.locator('#codex-search').fill('rain')
    page.locator('#dossier-content h1').filter(has_text='Search results for').wait_for(state='visible')
    finder.fill('Import lore')
    assert page.locator('.compendium-section-status').inner_text() == '1 section found'
    # Beside the section it found, the one box offers to search every page
    # for the same words (1.0.2, UI audit 3.9).
    every_page = page.locator('.compendium-every-page')
    assert every_page.is_visible() and 'Import lore' in every_page.inner_text()
    page.locator('.compendium-transfer-result:not(.compendium-every-page)').click()
    page.get_by_label('Choose lore files').wait_for(state='visible')
    assert finder.input_value() == ''


def test_sidebar_tools_stay_reachable_and_the_lore_draft_survives_closing(atlas_page):
    page = open_desk(atlas_page)
    footer = page.locator('.compendium-side-actions')
    original = footer.bounding_box()
    for group in page.locator('.compendium-section').all():
        if group.get_attribute('open') is None:
            group.locator(':scope > summary').click()
    assert footer.bounding_box() == original
    assert original['y'] + original['height'] <= page.viewport_size['height']
    editor = page.locator('#lore-editor')
    editor.locator(':scope > summary').click()
    field = page.locator('#le-world-name')
    assert field.bounding_box()['width'] > 300
    field.fill('An unsaved review draft')
    field.press('Escape')
    assert editor.get_attribute('open') is None
    assert editor.locator(':scope > summary').evaluate('el => el === document.activeElement')
    editor.locator(':scope > summary').press('Enter')
    assert field.input_value() == 'An unsaved review draft'
    open_compendium_transfers(page)
    page.wait_for_function("!document.getElementById('lore-editor').open")
    for control in ['#btn-export-obsidian-zip', '#btn-export-scrivener', '#btn-export-ellipsus',
                    '#btn-export-handbooks-zip', '#btn-export-markdown', '#btn-vault-sync-folder',
                    '#btn-vault-sync-zip', '#writing-import-source', '#btn-import-writing']:
        assert page.locator(control).count() == 1
    open_compendium_section(page, 'lore_import')
    assert page.locator('#compendium-transfers').get_attribute('open') is None
    assert page.get_by_label('Choose lore files').count() == 1
    desk = page.locator('.compendium-desk').bounding_box()
    page.locator('#tab-dossier .panel-collapse-toggle').click()
    assert page.locator('.compendium-desk').bounding_box()['width'] > desk['width'] + 150
    page.locator('#tab-dossier .panel-collapse-toggle').click()
    assert footer.is_visible()


def test_section_navigation_starts_at_the_top(atlas_page):
    page = open_desk(atlas_page)
    page.set_viewport_size({'width': page.viewport_size['width'], 'height': 600})
    content = page.locator('#dossier-content')
    # A short window makes the fixture's real realm page overflow.
    open_gazetteer_entry(page, 'realms:C1', 'Westreach')
    content.locator('.gazetteer-article h3').wait_for(state='visible')
    content.evaluate('el => { el.scrollTop = 250; }')
    assert content.evaluate('el => el.scrollTop') > 100
    open_compendium_section(page, 'lands')
    page.wait_for_function("document.querySelector('#dossier-content').scrollTop === 0")
    open_compendium_section(page, 'gazetteer')
    content.evaluate('el => { el.scrollTop = 250; }')
    assert content.evaluate('el => el.scrollTop') > 100
    # Reselecting the same page should also return to its heading.
    open_compendium_section(page, 'gazetteer')
    page.wait_for_function("document.querySelector('#dossier-content').scrollTop === 0")


def test_overview_questions_keep_their_context_and_inline_answer_actions(atlas_page):
    # The standard fixture has no question context. Supply real lore data
    # here so this journey exercises the disclosure as well as inline edits.
    originals = {}
    for name in ['world_lore.json', 'world_lore.generated.json']:
        path = atlas_page.server.world_dir / name
        originals[path] = path.read_text()
        lore = json.loads(originals[path])
        lore['author_questions'][0]['why_now'] = 'Both realms depend on the same road.'
        path.write_text(json.dumps(lore))
    try:
        _check_overview_question(atlas_page)
    finally:
        for path, original in originals.items():
            path.write_text(original)


def _check_overview_question(atlas_page):
    page = open_desk(atlas_page)
    card = page.locator('.compendium-question-grid .author-question-card').first
    card.wait_for(state='visible')
    detail = card.locator('.compendium-question-context')
    assert detail.count() == 1
    assert detail.locator('p').is_hidden()
    detail.locator('summary').click()
    assert detail.locator('p').is_visible()
    card.locator('a[href^="#atlas-question-edit-"]').click()
    form = card.locator('.author-answer')
    form.wait_for(state='visible')
    form.locator('textarea').fill('A draft answer in the new overview')
    assert form.locator('textarea').input_value() == 'A draft answer in the new overview'
    form.locator('a[href^="#atlas-answer-cancel-"]').click()
    assert card.locator('a[href^="#atlas-question-edit-"]').is_visible()


def test_featured_realm_waits_for_its_card_before_building_a_dossier(atlas_page):
    page = atlas_page.page
    held = []
    requests = []
    page.route('**/gazetteer/cards', lambda route: held.append(route))
    page.route('**/arms/test.svg', lambda route: route.fulfill(
        content_type='image/svg+xml', body='<svg xmlns="http://www.w3.org/2000/svg"/>'))
    page.on('request', lambda request: requests.append(request.url))
    page = open_desk(atlas_page)
    featured = page.locator('.compendium-home-featured[data-featured]')
    featured.wait_for()
    realm = featured.get_attribute('data-featured')
    assert held
    held[0].fulfill(json={'cards': {realm: {'arms': 'arms/test.svg', 'facts': []}}})
    featured.locator('img[src$="/arms/test.svg"]').wait_for(state='attached')
    assert not any('/gazetteer/entry?' in url and parse_qs(urlsplit(url).query).get('id') == [realm]
                   for url in requests)

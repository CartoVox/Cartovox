"""Sandbox journeys for the Compendium's reported dead ends."""
import json

import pytest
from playwright.sync_api import expect

from clipped_text import CANDIDATES, SCAN, format_rows
from compendium_helpers import open_compendium_section, open_gazetteer_entry

pytestmark = pytest.mark.e2e


def _amend_lore(atlas_page, **changes):
    for filename in ('world_lore.json', 'world_lore.generated.json'):
        path = atlas_page.server.world_dir / filename
        lore = json.loads(path.read_text())
        lore.update(changes)
        path.write_text(json.dumps(lore))


def _open(atlas_page):
    atlas_page.open_fixture_world()
    atlas_page.open_workspace('write', 'dossier')
    return atlas_page.page


def test_story_hooks_from_overview_to_a_saved_hook(atlas_page):
    page = _open(atlas_page)
    content = page.locator('#dossier-content')
    content.get_by_role('link', name='Story hooks', exact=True).click()
    expect(content.get_by_text('No story hooks recorded yet.')).to_be_visible()
    add = content.get_by_role('button', name='Add a story hook')
    add.click()
    title = page.locator('#le-hook-title')
    expect(title).to_be_focused()
    title.fill('The lost harbour bell')
    page.locator('#le-hook-synopsis').fill('At low tide the missing bell rings from below the pier.')
    page.locator('#le-apply-hook').click()
    expect(content.get_by_role('heading', name='1. The lost harbour bell')).to_be_attached(timeout=30000)
    page.get_by_role('button', name='Close lore editor').click()
    expect(content.get_by_text('At low tide the missing bell rings from below the pier.')).to_be_visible()


def test_lands_map_and_area_preview_have_distinct_destinations(atlas_page):
    path = atlas_page.server.world_dir / 'physiography.json'
    terrain = json.loads(path.read_text())
    terrain['regions'][0].update(landform='plains', label='temperate plains',
                                 centroid={'latitude_deg': 14, 'longitude_deg': -94})
    path.write_text(json.dumps(terrain))
    page = _open(atlas_page)
    content = page.locator('#dossier-content')
    open_compendium_section(page, 'lands')
    content.locator('[data-land-region="land_0"]').click()
    content.get_by_role('button', name='Show on natural-regions map').click()
    expect(page.locator('#tab-studio.active')).to_be_visible()
    expect(page.locator('.map-focus-marker')).to_have_count(1)
    expect(page.locator('#region-explorer')).to_be_hidden()
    assert page.evaluate('state.activeLayer') == 'natural_regions'

    atlas_page.open_workspace('write', 'dossier')
    content.get_by_role('button', name='Open area preview').click()
    expect(page.locator('#region-explorer')).to_be_visible()
    expect(page.locator('#region-map-image')).to_be_visible()
    assert page.evaluate('state.activeRegion.center') == {'lat': 14, 'lon': -94}


def test_realm_has_one_edit_for_the_realm_and_its_questions(atlas_page):
    page = _open(atlas_page)
    content = page.locator('#dossier-content')
    land = open_gazetteer_entry(page, 'realms:C1', 'Westreach')
    expect(content.get_by_text('What demeanor and private aim', exact=False).first).to_be_visible()
    westreach = land.locator('header [data-dossier-edit="realms:C1"]').first
    expect(westreach).to_have_count(1)
    westreach.click()
    editor = page.get_by_role('dialog', name='Edit Westreach')
    realm_group = editor.locator('[data-edit-section="realm"]')
    if realm_group.get_attribute('open') is None:
        realm_group.locator(':scope > summary').click()
    expect(editor.get_by_label('Ruler’s secret', exact=True)).to_be_visible()
    expect(editor.locator('[data-edit-section="armies"] > summary')).to_be_visible()
    editor.get_by_role('button', name='Back to Westreach').click()
    expect(westreach).to_be_focused()

    land = open_gazetteer_entry(page, 'realms:C2', 'Eastmark')
    eastmark = land.locator('header [data-dossier-edit="realms:C2"]').first
    expect(eastmark).to_have_count(1)
    eastmark.click()
    editor = page.get_by_role('dialog', name='Edit Eastmark')
    realm_group = editor.locator('[data-edit-section="realm"]')
    if realm_group.get_attribute('open') is None:
        realm_group.locator(':scope > summary').click()
    editor.get_by_label('Ruler’s secret', exact=True).fill('Keep the eastern road open.')
    editor.get_by_role('button', name='Save', exact=True).click()
    expect(editor).to_have_count(0)
    expect(content).to_contain_text('Keep the eastern road open.', timeout=30000)
    land.locator('header [data-dossier-edit="realms:C2"]').first.click()
    expect(editor.get_by_label('Ruler’s secret', exact=True)).to_have_value('Keep the eastern road open.')


def test_faith_question_leads_to_an_answer_and_back(atlas_page):
    _amend_lore(atlas_page, religions=[{
        'id': 'faith_test', 'name': 'Faith question for Westreach',
        'field_status': {'name': 'generated_suggestion'},
        'author_question': 'Who tends the tidal shrine?',
    }])
    page = _open(atlas_page)
    content = page.locator('#dossier-content')
    open_compendium_section(page, 'religions')
    content.get_by_role('button', name='Answer the question for Faith question for Westreach').click()
    expect(content.get_by_text('Who tends the tidal shrine?')).to_be_visible()
    name = content.locator('[data-describe-field$="|name"]')
    expect(name).to_be_focused()
    name.fill('Tidekeepers')
    name.press('Tab')
    doctrine = content.locator('[data-describe-field$="|primary_doctrine"]')
    doctrine.fill('Everyone tends the shrine at the turn of the tide.')
    doctrine.press('Tab')
    expect(content.get_by_text('Saved', exact=True)).to_be_visible(timeout=30000)
    content.get_by_role('button', name='Back to Religions').click()
    expect(content.get_by_text('Everyone tends the shrine at the turn of the tide.', exact=False)).to_be_visible()
    expect(content.get_by_role('button', name='Edit Tidekeepers')).to_be_visible()


def test_empty_faith_questions_leads_to_the_first_faith_form(atlas_page):
    page = _open(atlas_page)
    content = page.locator('#dossier-content')
    open_compendium_section(page, 'religions')
    expect(content.get_by_text('This world has no recorded faiths. Add a faith to begin.')).to_be_visible()
    content.get_by_role('button', name='Add a faith').click()
    expect(page.locator('#le-tree-kind')).to_have_value('religions')
    name = page.locator('#le-tree-name')
    expect(name).to_be_focused()
    name.fill('The First Lantern')
    page.locator('#le-tree-save').click()
    expect(page.locator('#le-tree-status')).to_contain_text('Saved The First Lantern', timeout=30000)
    # The trees are a studio: the desk is titled by it while it shows (UF23).
    page.get_by_role('button', name='Close Religion & language trees').click()
    expect(content.get_by_role('button', name='Edit The First Lantern')).to_be_visible()


def test_trade_missing_inputs_focus_their_fields_and_keep_calibration(atlas_page):
    _amend_lore(atlas_page, markets=[{
        'id': 'market_C1', 'name': 'Harbor Market', 'realm_id': 'realm_0', 'settlement': 'C1',
        'prices': {'grain': {'price': 2, 'word': 'cheap'},
                   'fish': {'price': None, 'method': 'no_recorded_route'}},
    }])
    page = _open(atlas_page)
    content = page.locator('#dossier-content')
    open_compendium_section(page, 'trade')
    expect(content.get_by_role('heading', name='Missing inputs for currency amounts')).to_be_visible()
    expect(content.get_by_text('salt fish: unpriced (no recorded route)')).to_be_visible()
    content.locator('.codex-price-inputs').scroll_into_view_if_needed()
    clipped = page.evaluate(SCAN, {'candidates': f'.codex-price-inputs :is({CANDIDATES})', 'userText': []})
    assert not clipped, format_rows(clipped)
    close = page.get_by_role('button', name='Close lore editor')

    name_link = content.get_by_role('button', name='Currency unit name')
    name_link.click()
    name = page.locator('#le-currency-name')
    expect(name).to_be_focused()
    name.fill('silver crowns')
    name.press('Escape')
    expect(name_link).to_be_focused()

    content.get_by_role('button', name='Currency units per relative index (defaults to 1)').click()
    scale = page.locator('#le-currency-scale')
    expect(scale).to_be_focused()
    scale.fill('3')
    close.click()

    content.get_by_role('button', name='Price basis for grain').click()
    lot = page.locator('[data-currency-basis="grain"]')
    expect(lot).to_be_focused()
    lot.fill('1 sack')
    page.locator('#le-markets-keep').click()
    expect(page.locator('#le-markets-status')).to_contain_text('Kept as the markets', timeout=30000)
    saved = json.loads((atlas_page.server.world_dir / 'lore_overrides.json').read_text())
    assert saved['markets']['currency'] == {'name': 'silver crowns', 'per_index': 3, 'bases': {'grain': '1 sack'}}


def test_trade_missing_route_opens_the_road_tool(atlas_page):
    _amend_lore(atlas_page, markets=[{
        'id': 'market_C1', 'name': 'Harbor Market', 'realm_id': 'realm_0', 'settlement': 'C1',
        'prices': {
            'fish': {'price': None, 'method': 'beyond_reach'},
            'grain': {'price': 2, 'suggested_currency': {
                'amount': 6, 'name': 'silver crowns', 'basis': '1 sack'}},
        },
        'currency': {'name': 'silver crowns', 'per_index': 3, 'bases': {'fish': '1 barrel', 'grain': '1 sack'}},
    }])
    page = _open(atlas_page)
    content = page.locator('#dossier-content')
    open_compendium_section(page, 'trade')
    expect(content.get_by_text('salt fish: Unpriced because the producer is beyond market reach.')).to_be_visible()
    expect(content.get_by_text('grain: 6 silver crowns per 1 sack')).to_be_visible()
    expect(content.locator('[data-ui-action="open-market-price-input"]')).to_have_count(0)
    content.get_by_role('button', name='Draw a road').click()
    expect(page.locator('#tab-studio.active')).to_be_visible()
    expect(page.locator('#editor-toolbar [data-tool="road"]')).to_have_attribute('aria-pressed', 'true')

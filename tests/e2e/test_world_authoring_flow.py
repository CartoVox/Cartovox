"""Saved canon trees and realm flags through the actual Compendium controls."""
import json
import xml.etree.ElementTree as ET

import pytest
from PIL import Image
from playwright.sync_api import expect

from compendium_helpers import open_gazetteer_entry

pytestmark = pytest.mark.e2e
WORLD_ID = 'world_professionalization'


def prepare(atlas_page, religions=None):
    world = atlas_page.server.data_root / 'worlds' / WORLD_ID
    for filename in ('world_lore.json', 'world_lore.generated.json'):
        lore = json.loads((world / filename).read_text())
        lore['religions'] = religions if religions is not None else [{'id': 'faith_old', 'name': 'Old Faith', 'kind': 'Folk',
                              'canon_status': 'author_canon', 'parent_ids': []}]
        (world / filename).write_text(json.dumps(lore))
    summary = json.loads((world / 'world_summary.json').read_text())
    summary['names']['languages'] = {'C1': 'vahlen', 'C2': 'shen'}
    (world / 'world_summary.json').write_text(json.dumps(summary))
    atlas_page.open_fixture_world()
    atlas_page.open_workspace('write', 'dossier')
    return world


def saved_lore(world):
    return json.loads((world / 'world_lore.json').read_text())


def open_tool(page, name):
    trigger = page.locator('#btn-open-' + name)
    group = trigger.locator('xpath=ancestor::details[1]')
    if group.count() and group.get_attribute('open') is None:
        group.locator(':scope > summary').click()
    trigger.click()


def reopen(atlas_page):
    atlas_page.reload()
    page = atlas_page.page
    page.locator('#archive-grid .card-media-open[data-world-id="world_professionalization"]').click()
    expect(page.locator('#tab-studio.active')).to_be_visible()
    expect(page.locator('#active-world-title')).to_contain_text('Meridian Test World')
    expect(page.locator('#active-world-badge')).to_be_hidden()
    atlas_page.open_workspace('write', 'dossier')


def test_tree_branches_save_reopen_export_remove_and_undo(atlas_page, tmp_path):
    page = atlas_page.page
    world = prepare(atlas_page)
    open_tool(page, 'lineages')
    expect(page.locator('#le-tree-name')).to_have_value('Old Faith')
    page.locator('#le-tree-new').click()
    page.locator('#le-tree-name').fill('Dawn Sect')
    page.locator('#le-tree-type').select_option('Sect')
    page.locator('[data-tree-parent="faith_old"]').check()
    page.locator('#le-tree-description').fill('A branch of the old faith.')
    page.locator('#le-tree-save').click()
    expect(page.locator('#le-tree-status')).to_have_text('Saved Dawn Sect.')
    branch = next(r for r in saved_lore(world)['religions'] if r['name'] == 'Dawn Sect')
    assert branch['parent_ids'] == ['faith_old']
    expect(page.locator('#le-tree-diagram g', has_text='Dawn Sect')).to_be_visible()
    with page.expect_download() as pending:
        page.locator('#le-tree-export').click()
    pending.value.save_as(tmp_path / 'religions.svg')
    assert 'Dawn Sect' in (tmp_path / 'religions.svg').read_text()
    assert 'var(--' not in (tmp_path / 'religions.svg').read_text()
    ET.parse(tmp_path / 'religions.svg')

    # Selecting a descendant as an origin rejects the loop and preserves canon.
    page.locator('#le-tree-node').select_option('faith_old')
    page.locator(f'[data-tree-parent="{branch["id"]}"]').check()
    page.locator('#le-tree-save').click()
    expect(page.locator('#le-tree-status')).to_contain_text('cannot contain a cycle')
    assert saved_lore(world)['religions'][0]['parent_ids'] == []
    page.locator('#le-tree-node').select_option(branch['id'])
    page.locator('#le-tree-remove').click()
    expect(page.locator('#le-tree-status')).to_contain_text('Removed Dawn Sect')
    assert not any(r['name'] == 'Dawn Sect' for r in saved_lore(world)['religions'])
    page.locator('#le-undo').click()
    expect(page.locator('#le-tree-diagram g', has_text='Dawn Sect')).to_be_visible()

    page.locator('#le-tree-kind').select_option('languages')
    expect(page.locator('#le-tree-node option', has_text='Vahlen').first).to_be_attached()
    page.locator('#le-tree-new').click()
    page.locator('#le-tree-name').fill('Harbour Speech')
    page.locator('#le-tree-type').select_option('Dialect')
    page.locator('[data-tree-parent="language:realm_0"]').check()
    page.locator('#le-tree-save').click()
    expect(page.locator('#le-tree-status')).to_have_text('Saved Harbour Speech.')
    assert any(r['name'] == 'Harbour Speech' for r in saved_lore(world)['lineages']['trees']['languages'])
    page.locator('#le-lineages').screenshot(path=str(tmp_path / 'language-tree.png'))
    assert page.locator('#le-tree-diagram').evaluate('n=>n.getBoundingClientRect().right') <= atlas_page.viewport['width']
    reopen(atlas_page)
    open_tool(page, 'lineages')
    page.locator('#le-tree-kind').select_option('languages')
    expect(page.locator('#le-tree-diagram g', has_text='Harbour Speech')).to_be_visible()
    assert (world / 'codex' / '_generated' / 'Lineages.md').exists()


def test_flag_preview_save_reopen_download_remove_and_undo(atlas_page, tmp_path):
    page = atlas_page.page
    world = prepare(atlas_page)
    open_tool(page, 'flags')
    expect(page.locator('#le-flag-keep')).to_be_enabled()
    page.locator('#le-flag-pattern').select_option('nordic')
    page.locator('#le-flag-ratio').select_option('2:1')
    page.locator('#le-flag-emblem').select_option('mullet')
    page.locator('#le-flag-position').select_option('hoist')
    expect(page.locator('#le-flag-keep')).to_be_enabled()
    page.locator('#le-flag-keep').click()
    expect(page.locator('#le-flag-status')).to_contain_text('Saved')
    flag = saved_lore(world)['realms'][0]['flag']
    assert flag['pattern'] == 'nordic' and flag['ratio'] == '2:1' and flag['emblem'] == 'mullet'
    summary = json.loads((world / 'world_summary.json').read_text())
    assert summary['flags'][0]['id'] == 'realm_0'
    page.locator('#le-flags').screenshot(path=str(tmp_path / 'flag-maker.png'))
    assert page.locator('#le-flags').evaluate('n=>n.getBoundingClientRect().right') <= atlas_page.viewport['width']
    for kind in ('svg', 'png'):
        with page.expect_download() as pending:
            page.locator('#le-flag-' + kind).click()
        pending.value.save_as(tmp_path / ('flag.' + kind))
    assert ET.parse(tmp_path / 'flag.svg').getroot().get('viewBox') == '0 0 400 200'
    with Image.open(tmp_path / 'flag.png') as image:
        assert image.size == (1200, 600)
    open_gazetteer_entry(page, 'realms:C1', 'Westreach')
    picture = page.locator('#dossier-content img[alt="Flag of Westreach"]').first
    expect(picture).to_be_visible()
    assert picture.evaluate('async image => { await image.decode(); return image.naturalWidth > 0; }')
    hidden_arms = []

    def watch_arms(request):
        if '/file/arms/realm_0.svg?v=' in request.url:
            hidden_arms.append(request.url)

    page.on('request', watch_arms)
    reopen(atlas_page)
    open_tool(page, 'flags')
    expect(page.locator('#le-flags')).to_be_visible()
    expect(page.locator('#le-arms')).to_be_hidden()
    expect(page.locator('#le-flag-pattern')).to_have_value('nordic')
    page.locator('#le-flag-realm-select').select_option('realm_1')
    expect(page.locator('#le-flag-realm')).to_have_text('Flag of Eastmark')
    page.locator('#le-flag-realm-select').select_option('realm_0')
    expect(page.locator('#le-flag-remove')).to_be_enabled()
    page.locator('#le-flag-remove').click()
    expect(page.locator('#le-flag-remove')).to_be_disabled()
    assert saved_lore(world)['realms'][0]['flag'] is None
    assert not (world / 'flags' / 'realm_0.svg').exists()
    page.locator('#le-undo').click()
    expect(page.locator('#le-flag-remove')).to_be_enabled()
    assert saved_lore(world)['realms'][0]['flag'] == flag
    assert hidden_arms == []
    page.remove_listener('request', watch_arms)

    # A deliberate jump to Arms does load that realm's artwork, and opening
    # the same editor again keeps this chosen section.
    jump = page.get_by_label('Jump to a Lore editor section', exact=True)
    with page.expect_response(lambda response: '/file/arms/realm_0.svg?v=' in response.url) as picture:
        jump.select_option('le-arms')
    assert picture.value.ok
    arms = page.locator('#le-arms-image')
    expect(arms).to_be_visible()
    assert arms.evaluate('async image => { await image.decode(); return image.naturalWidth > 0; }')
    summary = page.locator('#lore-editor > summary')
    summary.click()
    summary.click()
    expect(jump).to_have_value('le-arms')
    expect(arms).to_be_visible()

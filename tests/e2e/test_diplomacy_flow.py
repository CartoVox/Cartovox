"""Relations between realms: set in the lore editor, kept as canon, and read back from the dossier."""
import json
import pytest
from playwright.sync_api import expect
from test_write_flow import _open_lore_section
pytestmark = pytest.mark.e2e


def test_a_realm_goes_to_war_and_back(atlas_page, tmp_path):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_workspace("write", "dossier")
    _open_lore_section(page, 'Diplomacy')
    expect(page.locator('#le-diplomacy')).to_be_visible()
    # The realm is chosen in Realm details; Diplomacy then shows its relations.
    _open_lore_section(page, 'Realm details')
    page.locator('#le-realm-select').select_option('realm_0')
    _open_lore_section(page, 'Diplomacy')
    expect(page.locator('#le-diplomacy')).to_be_visible()
    toward = page.locator('select[data-stance="realm_1"]')
    expect(toward).to_be_visible()
    toward.select_option('war')
    expect(page.locator('#le-diplomacy-keep')).to_be_enabled()
    page.locator('#le-diplomacy').screenshot(path=str(tmp_path / 'diplomacy-editor.png'))
    page.locator('#le-diplomacy-keep').click()
    page.locator('#le-diplomacy-status').filter(has_text='Kept as the relations of Westreach').wait_for()
    world = atlas_page.server.data_root / 'worlds' / 'world_professionalization'
    lore = json.loads((world / 'world_lore.json').read_text())
    west, east = lore['realms'][0], lore['realms'][1]
    assert west['at_war'] == ['Eastmark'] and east['at_war'] == ['Westreach']
    expect(page.locator('select[data-stance="realm_1"]')).to_have_value('war')
    expect(page.locator('#le-diplomacy-rows')).to_contain_text('(yours)')
    dossier = page.evaluate("fetch('/api/worlds/world_professionalization/gazetteer/entry?id=realms:C1').then(r => r.json())")
    relations = next(section for section in dossier['sections'] if section['id'] == 'relations')
    # Labels carry their catalogue key so the dossier speaks the interface language (0d53e61dc).
    assert {'label': 'At war', 'value': 'Eastmark', 'status': 'authored',
            'i18n': {'label': {'key': 'At war', 'values': {}}}} in relations['facts']
    page.locator('#le-diplomacy-world').click()
    page.locator('#le-diplomacy-status').filter(has_text="has the world's relations again").wait_for()
    lore = json.loads((world / 'world_lore.json').read_text())
    assert lore['realms'][0]['at_war'] == []

"""Realm arms: drawn from the world, changed in the lore editor within heraldry's rules, kept as canon."""
import json
import re
import pytest
from playwright.sync_api import expect
from test_write_flow import _open_lore_section
pytestmark = pytest.mark.e2e


def test_arms_are_shown_changed_refused_and_kept(atlas_page, tmp_path):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_workspace("write", "dossier")
    _open_lore_section(page, 'Arms')
    arms = page.locator('#le-arms')
    expect(arms).to_be_visible()
    # The realm is chosen in Realm details; Arms then shows that realm's arms.
    _open_lore_section(page, 'Realm details')
    page.locator('#le-realm-select').select_option('realm_0')
    _open_lore_section(page, 'Arms')
    expect(arms).to_be_visible()
    blazon = page.locator('#le-arms-blazon')
    expect(blazon).not_to_be_empty()
    image = page.locator('#le-arms-image')
    expect(image).to_have_attribute('src', re.compile(r'/arms/realm_0\.svg\?v='))
    assert image.evaluate('async image => { await image.decode(); return image.naturalWidth > 0; }')
    # The section's own realm chooser updates the displayed saved design
    # without leaving the open Arms tool.
    realm = page.locator('#lore-desk-realm')
    realm.select_option('realm_1')
    expect(image).to_have_attribute('src', re.compile(r'/arms/realm_1\.svg\?v='))
    assert image.evaluate('async image => { await image.decode(); return image.naturalWidth > 0; }')
    realm.select_option('realm_0')
    assert "world's colour" not in page.locator('#le-arms-origin').inner_text()

    # A colour on a colour is refused, with the reason, and cannot be kept.
    page.locator('#le-arms-division').select_option('plain')
    page.locator('#le-arms-tincture').select_option('gules')
    page.locator('#le-arms-ordinary').select_option('')
    page.locator('#le-arms-charge').select_option('anchor')
    page.locator('#le-arms-arrangement').select_option('one')
    page.locator('#le-arms-charge-tincture').select_option('azure')
    page.locator('#le-arms-status').filter(has_text='rule of tincture').wait_for()
    expect(page.locator('#le-arms-keep')).to_be_disabled()

    # A metal on the colour is fine: drawn, blazoned, and kept as the realm's arms.
    page.locator('#le-arms-charge-tincture').select_option('or')
    expect(blazon).to_have_text('Gules, an anchor or.')
    page.evaluate("() => { void window.__atlasInterfaceLanguage.set('fr'); }")
    expect(blazon).to_have_text('De gueules à l’ancre d’or.')
    page.evaluate("() => { void window.__atlasInterfaceLanguage.set('en'); }")
    expect(blazon).to_have_text('Gules, an anchor or.')
    expect(page.locator('#le-arms-keep')).to_be_enabled()
    arms.screenshot(path=str(tmp_path / 'arms-editor.png'))
    # While the save is held, the button says it is working, then comes back.
    held = []

    def hold(route):
        if route.request.method == 'PATCH' and not held:
            held.append(route)
        else:
            route.continue_()

    page.route('**/api/worlds/*/lore_overrides', hold)
    keep = page.locator('#le-arms-keep')
    keep.click()
    page.wait_for_function("() => document.getElementById('le-arms-keep').classList.contains('is-busy')")
    assert keep.get_attribute('aria-busy') == 'true'
    assert keep.is_disabled()
    assert keep.locator('.busy-spinner').count() == 1
    assert keep.inner_text().strip() == 'Keeping…'
    held[0].fulfill(response=held[0].fetch())
    page.locator('#le-arms-status').filter(has_text='Kept as the arms of Westreach').wait_for()
    page.unroute('**/api/worlds/*/lore_overrides')
    assert keep.get_attribute('aria-busy') is None
    assert keep.locator('.busy-spinner').count() == 0
    assert keep.inner_text().strip() == 'Keep these arms'
    world = atlas_page.server.data_root / 'worlds' / 'world_professionalization'
    kept = {row['id']: row for row in json.loads((world / 'arms' / 'arms.json').read_text())['realms']}
    assert kept['realm_0']['authored'] and kept['realm_0']['blazon'] == 'Gules, an anchor or.'
    expect(page.locator('#le-arms-origin')).to_have_text('Your arms for this realm.')

    # The realm's dossier carries them, blazon and figure.
    dossier = page.evaluate("fetch('/api/worlds/world_professionalization/gazetteer/entry?id=realms:C1').then(r => r.json())")
    facts = [fact for section in dossier['sections'] for fact in section.get('facts') or []]
    assert {'label': 'Arms', 'value': 'Gules, an anchor or.'}.items() <= next(f for f in facts if f['label'] == 'Arms').items()
    # Drawn as a picture too, which is what a chapter inserts (batch 51).
    # The label carries its catalogue key for the interface language (0d53e61dc).
    assert dossier['figures'][0] == {'path': 'arms/realm_0.svg', 'label': 'Arms of Westreach', 'kind': 'arms',
                                     'insert_path': 'arms/realm_0.png',
                                     'i18n': {'label': {'key': 'Arms of {name}',
                                                        'values': {'name': 'Westreach'}}}}

    # And back to the world's own arms.
    page.locator('#le-arms-world').click()
    page.locator('#le-arms-status').filter(has_text="bears the world's arms again").wait_for()
    kept = {row['id']: row for row in json.loads((world / 'arms' / 'arms.json').read_text())['realms']}
    assert not kept['realm_0']['authored']

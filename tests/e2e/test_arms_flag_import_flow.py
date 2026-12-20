"""Imported pictures for arms and flags: kept, shown everywhere, and given back."""
import json
import re

import pytest
from PIL import Image
from playwright.sync_api import expect

from compendium_helpers import open_gazetteer_entry
from test_write_flow import _open_lore_section

pytestmark = pytest.mark.e2e
WORLD_ID = 'world_professionalization'


def crest(path, colour='#b0271f'):
    Image.new('RGB', (60, 40), colour).save(path)
    return path


def banner(path):
    path.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" width="90" height="60" viewBox="0 0 90 60">'
        '<rect width="90" height="60" fill="#1f4f8f"/>'
        '<path d="M20,10 H70 V50 H20 Z" fill="#d9a92e"/></svg>')
    return path


def world_folder(atlas_page):
    return atlas_page.server.data_root / 'worlds' / WORLD_ID


def test_a_realm_imports_arms_shows_them_and_goes_back(atlas_page, tmp_path):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_workspace('write', 'dossier')
    _open_lore_section(page, 'Realm details')
    page.locator('#le-realm-select').select_option('realm_0')
    _open_lore_section(page, 'Arms')
    expect(page.locator('#le-arms-image')).to_have_attribute('src', re.compile(r'/arms/realm_0\.svg\?v='))

    page.locator('#le-arms-import-file').set_input_files(str(crest(tmp_path / 'crest.png')))
    expect(page.locator('#le-arms-status')).to_contain_text('Imported a picture for Westreach')
    image = page.locator('#le-arms-image')
    expect(image).to_have_attribute('src', re.compile(r'/arms/realm_0\.svg\?v='))
    assert image.evaluate('async image => { await image.decode(); return image.naturalWidth > 0; }')
    assert page.locator('#le-arms-blazon').inner_text() == ''
    expect(page.locator('#le-arms-origin')).to_have_text('Your imported picture.')
    expect(page.locator('#le-arms-keep')).to_be_disabled()
    assert page.locator('#le-arms-shape').is_disabled()
    world = world_folder(atlas_page)
    assert b'data:image/png;base64,' in (world / 'arms' / 'realm_0.svg').read_bytes()
    assert (world / 'arms' / 'realm_0.png').read_bytes().startswith(b'\x89PNG\r\n\x1a\n')
    assert json.loads((world / 'lore_overrides.json').read_text())['realms']['realm_0']['arms_image']['file'] == \
        'arms/imported/realms/realm_0.png'

    # The dossier carries the imported picture, and no generated blazon.
    dossier = page.evaluate(
        "fetch('/api/worlds/world_professionalization/gazetteer/entry?id=realms:C1').then(r => r.json())")
    assert dossier['figures'][0]['path'] == 'arms/realm_0.svg'
    assert dossier['figures'][0]['insert_path'] == 'arms/realm_0.png'
    facts = [fact for section in dossier['sections'] for fact in section.get('facts') or []]
    assert not any(fact.get('label') == 'Arms' for fact in facts)
    # The Compendium's realm page shows it too.
    open_gazetteer_entry(page, 'realms:C1', 'Westreach')
    picture = page.locator('#dossier-content img[alt="Arms of Westreach"]').first
    expect(picture).to_be_visible()
    assert picture.evaluate('async image => { await image.decode(); return image.naturalWidth > 0; }')

    # And back to the world's drawn arms.
    atlas_page.open_workspace('write', 'dossier')
    _open_lore_section(page, 'Realm details')
    page.locator('#le-realm-select').select_option('realm_0')
    _open_lore_section(page, 'Arms')
    page.locator('#le-arms-world').click()
    expect(page.locator('#le-arms-status')).to_contain_text("bears the world's arms again")
    expect(page.locator('#le-arms-origin')).to_have_text("Drawn from the realm's colour, land and rule.")
    assert page.locator('#le-arms-blazon').inner_text() != ''
    assert page.locator('#le-arms-shape').is_enabled()
    assert b'data:image/png;base64,' not in (world / 'arms' / 'realm_0.svg').read_bytes()
    saved = json.loads((world / 'arms' / 'arms.json').read_text())['realms']
    westreach = next(row for row in saved if row['id'] == 'realm_0')
    assert not westreach['authored'] and not westreach.get('imported')


def test_a_realm_imports_a_flag_exports_it_and_returns_to_the_design(atlas_page, tmp_path):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_workspace('write', 'dossier')
    _open_lore_section(page, 'Flags')
    page.locator('#le-flag-import-file').set_input_files(str(banner(tmp_path / 'banner.svg')))
    expect(page.locator('#le-flag-status')).to_contain_text('Imported a picture for the flag of Westreach')
    image = page.locator('#le-flag-image')
    expect(image).to_have_attribute('src', re.compile(r'/file/flags/realm_0\.svg\?v='))
    assert image.evaluate('async image => { await image.decode(); return image.naturalWidth > 0; }')
    expect(page.locator('#le-flag-designed')).to_be_visible()
    expect(page.locator('#le-flag-keep')).to_be_disabled()
    assert page.locator('#le-flag-pattern').is_disabled()
    world = world_folder(atlas_page)
    drawn = (world / 'flags' / 'realm_0.svg').read_bytes()
    assert drawn.startswith(b'<svg') and b'fill="#1f4f8f"' in drawn
    assert b'script' not in drawn.lower()
    assert (world / 'flags' / 'realm_0.png').read_bytes().startswith(b'\x89PNG\r\n\x1a\n')
    assert json.loads((world / 'lore_overrides.json').read_text())['realms']['realm_0']['flag_image']['file'] == \
        'flags/imported/realm_0.svg'

    # The exports are the author's picture, not a drawing of the draft.
    for kind in ('svg', 'png'):
        with page.expect_download() as pending:
            page.locator('#le-flag-' + kind).click()
        pending.value.save_as(tmp_path / ('imported-flag.' + kind))
    assert b'fill="#1f4f8f"' in (tmp_path / 'imported-flag.svg').read_bytes()
    with Image.open(tmp_path / 'imported-flag.png') as picture:
        assert picture.size == (90, 60)
    open_gazetteer_entry(page, 'realms:C1', 'Westreach')
    flag = page.locator('#dossier-content img[alt="Flag of Westreach"]').first
    expect(flag).to_be_visible()
    assert flag.evaluate('async image => { await image.decode(); return image.naturalWidth > 0; }')

    # Back to the flag the author designs.
    atlas_page.open_workspace('write', 'dossier')
    _open_lore_section(page, 'Flags')
    page.locator('#le-flag-designed').click()
    expect(page.locator('#le-flag-status')).to_contain_text('bears the designed flag again')
    expect(page.locator('#le-flag-designed')).to_be_hidden()
    assert page.locator('#le-flag-pattern').is_enabled()
    assert 'flag_image' not in json.loads((world / 'lore_overrides.json').read_text())['realms']['realm_0']


def test_a_towns_imported_arms_are_kept_and_given_back(atlas_page, tmp_path):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_workspace('write', 'dossier')
    _open_lore_section(page, 'Arms')
    page.locator('#le-arms-more > summary').click()
    edit = page.locator('#le-arms-more-list [data-edit-arms][data-arms-group="places"]').first
    edit.wait_for()
    town = edit.get_attribute('data-edit-arms')
    edit.click()
    page.locator('#le-arms-import-file').set_input_files(str(crest(tmp_path / 'town.png')))
    expect(page.locator('#le-arms-status')).to_contain_text('Imported a picture for')
    expect(page.locator('#le-arms-origin')).to_contain_text('Your imported picture for')
    expect(page.locator('#le-arms-keep')).to_be_disabled()
    world = world_folder(atlas_page)
    assert b'data:image/png;base64,' in (world / 'arms' / 'places' / f'{town}.svg').read_bytes()
    overrides = json.loads((world / 'lore_overrides.json').read_text())
    assert overrides['arms_images']['places'][town]['file'] == f'arms/imported/places/{town}.png'
    expect(page.locator('#le-arms-more-list')).to_contain_text('Your imported picture')

    _open_lore_section(page, 'Arms')
    if page.locator('#le-arms-more').get_attribute('open') is None:
        page.locator('#le-arms-more > summary').click()
    card = page.locator(f'#le-arms-more-list [data-edit-arms="{town}"]')
    card.click()
    page.locator('#le-arms-world').click()
    expect(page.locator('#le-arms-status')).to_contain_text("bears the world’s arms again")
    overrides = json.loads((world / 'lore_overrides.json').read_text())
    assert town not in (overrides.get('arms_images') or {}).get('places', {})
    assert town not in (overrides.get('arms') or {}).get('places', {})
    assert b'data:image/png;base64,' not in (world / 'arms' / 'places' / f'{town}.svg').read_bytes()


@pytest.mark.viewports("minimum", "desktop", reason="Translated flag controls wrap beside the Compendium rail")
def test_flag_actions_leave_room_for_downloads_and_return_to_the_realm(atlas_page):
    page = atlas_page.page
    page.set_viewport_size(dict(width=960, height=640) if atlas_page.viewport["name"] == "minimum"
                           else dict(width=1440, height=900))
    atlas_page.open_fixture_world()
    atlas_page.open_workspace("write", "dossier")
    page.evaluate("atlasAppSettings.set({appearance:{language:'de', textScale:1.25}})")
    article = open_gazetteer_entry(page, "realms:C2", "Eastmark")
    launch = article.locator('[data-record-studio="flags"]')
    launch.click()
    page.locator("#le-flag-random").click()
    assert page.locator("#le-flags .realm-design-footer").evaluate("""footer => {
        const actions = footer.querySelector('.realm-design-actions');
        const downloads = footer.querySelector('.realm-design-exports').getBoundingClientRect();
        return [...actions.querySelectorAll('button')].every(b => {
            const rect = b.getBoundingClientRect();
            return rect.right <= downloads.left || rect.bottom <= downloads.top;
        });
    }""")
    with page.expect_file_chooser() as chooser:
        page.locator("#le-flag-import").click()
    chooser.value.set_files([])
    page.locator("#le-flag-keep").click()
    expect(page.locator("#le-flag-keep")).to_be_hidden(timeout=20000)
    expect(launch).to_be_visible()
    expect(article.locator("header h3").first).to_contain_text("Eastmark")

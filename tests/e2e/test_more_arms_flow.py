"""A town's arms: edited from the arms gallery, kept as the author's, and given back."""
import json
import pytest
from playwright.sync_api import expect
from test_write_flow import _open_lore_section
pytestmark = pytest.mark.e2e


def test_a_towns_arms_are_edited_kept_and_given_back(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_workspace("write", "dossier")
    _open_lore_section(page, 'Arms')
    expect(page.locator('#le-arms')).to_be_visible()
    page.locator('#le-arms-more > summary').click()
    edit = page.locator('#le-arms-more-list [data-edit-arms][data-arms-group="places"]').first
    edit.wait_for()
    town = edit.get_attribute('data-edit-arms')
    edit.click()
    blazon = page.locator('#le-arms-blazon')
    expect(page.locator('#le-arms-origin')).to_have_text("Drawn from its realm’s colour and its own charge.")

    # A charge of its own, drawn under heraldry's rules, then kept.
    page.locator('#le-arms-charge').select_option('anchor')
    expect(blazon).to_contain_text('anchor')
    expect(page.locator('#le-arms-keep')).to_be_enabled()
    page.locator('#le-arms-keep').click()
    page.locator('#le-arms-status').filter(has_text='Kept as the arms of').wait_for()
    world = atlas_page.server.data_root / 'worlds' / 'world_professionalization'
    saved = json.loads((world / 'lore_overrides.json').read_text())['arms']['places']
    assert saved[town]['charge']['kind'] == 'anchor'
    expect(page.locator('#le-arms-origin')).to_contain_text('Your arms for')
    assert 'anchor' in (world / 'arms' / 'places' / f'{town}.svg').read_text()

    # And back to the world's.
    page.locator('#le-arms-world').click()
    page.locator('#le-arms-status').filter(has_text='bears the world’s arms again').wait_for()
    assert town not in json.loads((world / 'lore_overrides.json').read_text())['arms']['places']

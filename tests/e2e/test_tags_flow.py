"""Author tags: make one, put it on a realm, see it on its page and the web."""
import pytest
from playwright.sync_api import expect

from compendium_helpers import open_compendium_section

pytestmark = pytest.mark.e2e


def _realm_name(page):
    row = page.locator('.gazetteer-az-entry').first
    row.wait_for(state='visible')
    return row.evaluate('el => el.firstChild.textContent.trim()')


def test_make_a_tag_put_it_on_a_realm_and_see_it_everywhere(atlas_page):
    if atlas_page.viewport['name'] == 'compact':
        pytest.skip('Desktop composition')
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_workspace('write', 'dossier')

    # Make the tag: its name, colour and the line that explains it.
    open_compendium_section(page, 'tags')
    expect(page.locator('.author-tags-head h2')).to_contain_text('Tags')
    page.locator('#author-tag-new').click()
    page.locator('#author-tag-name').fill('sea-magic')
    page.locator('#author-tag-colour').evaluate(
        "el => { el.value = '#4f8fba'; }")
    page.locator('#author-tag-explanation').fill('Magic drawn from the tide.')
    page.locator('#author-tag-form button[type=submit]').click()
    card = page.locator('.author-tag-card', has_text='sea-magic')
    expect(card).to_be_visible()
    expect(card).to_contain_text('Magic drawn from the tide.')

    # Put it on a realm from the realm's own page in the Gazetteer.
    open_compendium_section(page, 'gazetteer')
    page.locator('.gazetteer-kind[data-gazetteer-kind="realms"]').click()
    name = _realm_name(page)
    page.locator('.gazetteer-az-entry').first.click()
    article = page.locator('.gazetteer-article')
    expect(article.locator('header h3')).to_contain_text(name)
    article.locator('[data-gazetteer-tag-edit]').click()
    article.locator('.author-tag-add').select_option(label='sea-magic')
    expect(article.locator('[data-gazetteer-tags]')).to_contain_text('sea-magic')

    # The tag's page lists the realm under its kind.
    open_compendium_section(page, 'tags')
    page.locator('.author-tag-open', has_text='sea-magic').click()
    detail = page.locator('.author-tag-detail')
    expect(detail).to_contain_text('Realms and peoples')
    expect(detail.locator('.author-tag-group', has_text='Realms and peoples')).to_contain_text(name)

    # Search finds the tag and the thing that carries it, and says the tag.
    page.keyboard.press('ControlOrMeta+k')
    page.locator('.cmdk-input').fill('sea-magic')
    expect(page.locator('.cmdk-row', has_text='sea-magic').first).to_be_visible()
    carried = page.locator('.cmdk-row', has_text=name).first
    expect(carried).to_be_visible()
    expect(carried).to_contain_text('#sea-magic')
    page.keyboard.press('Escape')

    # The web of relations shows the tag and can narrow to it.
    open_compendium_section(page, 'relations')
    chip = page.locator('[data-relations-tag="sea-magic"]')
    expect(chip).to_be_visible()
    chip.click()
    expect(chip).to_have_attribute('aria-pressed', 'true')
    expect(page.locator('#relations-graph')).to_be_visible()

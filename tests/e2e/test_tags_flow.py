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


@pytest.mark.viewports('desktop', reason='preserves form fields and the insertion point across tag list updates')
def test_tag_validation_keeps_the_draft_and_search_keeps_its_caret(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_workspace('write', 'dossier')
    open_compendium_section(page, 'tags')
    page.locator('#author-tag-new').click()
    name = page.locator('#author-tag-name')
    note = page.locator('#author-tag-explanation')
    colour = page.locator('#author-tag-colour')
    name.fill('   ')
    note.fill('The winter harbour tolls.')
    colour.fill('#287a96')
    page.locator('#author-tag-form button[type=submit]').click()
    expect(page.locator('.author-tags-view')).to_contain_text('Give the tag a name first.')
    expect(note).to_have_value('The winter harbour tolls.')
    expect(colour).to_have_value('#287a96')
    name.fill('Winter')
    page.locator('#author-tag-form button[type=submit]').click()
    expect(page.locator('[data-author-tag-open]').filter(has_text='Winter')).to_be_visible()
    # Correct a misspelling in the middle of the query in two keystrokes.
    query = page.locator('#author-tags-search')
    query.fill('Wier')
    query.evaluate('e=>e.setSelectionRange(2,2)')
    page.keyboard.type('nt')
    expect(query).to_have_value('Winter')
    assert query.evaluate('e=>e.selectionStart') == 4
    expect(page.locator('[data-author-tag-open]').filter(has_text='Winter')).to_be_visible()


@pytest.mark.viewports('desktop', reason='tag choices must have a single keyboard action and respect read-only mode')
def test_tag_picker_has_one_remove_action_per_choice_and_respects_disabled(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_workspace('write', 'dossier')
    open_compendium_section(page, 'tags')
    expect(page.locator('#author-tag-new')).to_be_visible()
    for disabled in (False, True):
        page.evaluate("""disabled => {
          document.querySelector('#qa-picker')?.remove();
          const tags = [{id: 'pilots', name: 'Pilots', colour: '#287a96'}];
          const {element} = AtlasAuthorTags.picker(document, {tags, selected: ['Pilots'], disabled});
          element.id = 'qa-picker';
          document.querySelector('#dossier-content').prepend(element);
        }""", disabled)
        choice = page.locator('#qa-picker .author-tag-choice')
        expect(choice.get_by_role('button')).to_have_count(1)
        remove = choice.get_by_role('button', name='Take Pilots off')
        if disabled:
            expect(remove).to_be_disabled()
        else:
            remove.click()
            expect(choice).to_have_count(0)


@pytest.mark.viewports('desktop', reason='a delayed tag save can finish after the author opens another section')
def test_tag_save_finishing_in_the_background_leaves_the_reading_page_open(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_workspace('write', 'dossier')
    open_compendium_section(page, 'tags')
    page.locator('#author-tag-new').click()
    page.locator('#author-tag-name').fill('Harbour watch')
    page.evaluate("""() => {
      const fetch = window.fetch;
      window.fetch = async (...args) => {
        const response = await fetch(...args);
        if (String(args[0]).endsWith('/tags') && args[1]?.method === 'PATCH') {
          await new Promise(resolve => { window.resumeTagSave = resolve; });
        }
        return response;
      };
    }""")
    page.locator('#author-tag-form button[type=submit]').click()
    page.wait_for_function('typeof window.resumeTagSave === "function"')
    open_compendium_section(page, 'gazetteer')
    search = page.locator('#gazetteer-search')
    search.fill('Westhaven')
    page.evaluate("""() => {
      document.addEventListener('cartovox:tags-saved', () => { window.tagSaved = true; }, {once:true});
      window.resumeTagSave();
    }""")
    page.wait_for_function('window.tagSaved')
    expect(search).to_be_visible()
    expect(search).to_have_value('Westhaven')
    open_compendium_section(page, 'tags')
    page.locator('[data-author-tag-open]').filter(has_text='Harbour watch').click()
    detail = page.locator('.author-tag-detail')
    expect(detail.get_by_text('Nothing carries this tag yet.', exact=False)).to_be_visible()
    back = detail.locator('[data-author-tag-all]').bounding_box()
    assert back['width'] < detail.bounding_box()['width'] / 2

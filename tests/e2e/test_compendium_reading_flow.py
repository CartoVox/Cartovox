"""A reader browses the Compendium: a kind A to Z, a page with its trail,
infobox and neighbours, a hover card, and back to the shelf."""
import pytest
from playwright.sync_api import expect
from compendium_helpers import open_compendium_section

pytestmark = pytest.mark.e2e


def test_a_reader_browses_a_kind_reads_a_page_and_previews_its_neighbour(atlas_page):
    if atlas_page.viewport['name'] == 'compact':
        pytest.skip('Desktop composition')
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_workspace('write', 'dossier')
    open_compendium_section(page, 'gazetteer')

    # The shelf: every kind with how many, the realms among them.
    kind = page.locator('.gazetteer-kinds .gazetteer-kind[data-gazetteer-kind="cities"]')
    kind.wait_for(state='visible')
    kind.click()
    listing = page.locator('.gazetteer-az')
    expect(listing).to_be_visible()
    entries = listing.locator('.gazetteer-az-entry')
    assert entries.count() >= 2
    first = entries.first.evaluate('el => el.firstChild.textContent.trim()')
    entries.first.click()

    # The page: its trail back to the kind, an infobox, the next entry.
    article = page.locator('.gazetteer-article')
    expect(article.locator('header h3')).to_have_text(first)
    crumbs = article.locator('.gazetteer-crumbs')
    expect(crumbs.locator('[aria-current="page"]')).to_have_text(first)
    expect(article.locator('.gazetteer-infobox')).to_be_visible()
    following = article.locator('.gazetteer-pager-link.is-next')
    expect(following).to_be_visible()

    # Pointing at the next entry names it before it is opened.
    following.hover()
    card = page.locator('#gazetteer-preview')
    expect(card).to_be_visible()
    name = following.locator('span').inner_text()
    expect(card.locator('.gazetteer-preview-name')).to_have_text(name)
    following.click()
    expect(article.locator('header h3')).to_have_text(name)
    expect(card).to_be_hidden()

    # The trail's kind returns to the A-to-Z list.
    page.locator('.gazetteer-crumbs [data-gazetteer-kind="cities"]').click()
    expect(page.locator('.gazetteer-az')).to_be_visible()


@pytest.mark.viewports('compact', reason='the section list and reading pane stack on a phone')
def test_selecting_a_compendium_section_reveals_the_page_on_a_phone(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_workspace('write', 'dossier')
    open_compendium_section(page, 'tags')
    heading = page.locator('#author-tags-title')
    expect(heading).to_be_in_viewport()
    expect(page.locator('.compendium-current-section')).to_be_focused()
    expect(page.locator('.codex-nav-link[data-view="tags"]')).to_have_attribute('aria-current', 'page')


@pytest.mark.viewports('desktop', reason='checks the shared hover reader on real static and rebuilt writing controls')
def test_writing_and_compendium_actions_explain_their_effect(atlas_page):
    from test_manuscript_split_flow import _book

    page = atlas_page.page
    book = 'Harbour journal'
    _book(atlas_page, book)
    atlas_page.open_fixture_world()
    atlas_page.open_workspace('write', 'manuscript')
    page.locator('#manuscript-book-select').select_option(book)

    def help_for(selector):
        return page.locator(selector).first.evaluate('el => AtlasUiHints.instance.explanationFor(el)')

    for lang in ('en', 'de'):
        page.evaluate("lang => atlasAppSettings.set({appearance: {language: lang}})", lang)
        expect(page.locator('html')).to_have_attribute('lang', lang)
        assert help_for('#manuscript-book-select') == (
            'Open the selected book and its chapters.' if lang == 'en' else
            'Das gewählte Buch mit seinen Kapiteln öffnen.')
    atlas_page.open_workspace('write', 'dossier')
    for view, controls in [
        ('gazetteer', ['[data-gazetteer-group]', '[data-gazetteer-kind]', '[data-gazetteer-action="random"]']),
        ('species', ['[data-species-species]']),
        ('renames', ['[data-rename-suggest]']),
        ('tags', ['#author-tag-new']),
    ]:
        open_compendium_section(page, view)
        for css in controls:
            assert len(help_for(css).split()) >= 4
    page.locator('#author-tag-new').click()
    assert help_for('#author-tag-colour') == 'Die Farbe für dieses Tag überall in der Welt wählen.'


@pytest.mark.viewports('compact', reason='German picker values need their full width beside other controls')
def test_compact_chart_and_tag_selects_fit_the_selected_german_text(atlas_page):
    from clipped_text import scan

    page = atlas_page.page
    page.evaluate("atlasAppSettings.set({appearance:{language:'de'}})")
    atlas_page.open_fixture_world()
    atlas_page.open_workspace('write', 'dossier')
    open_compendium_section(page, 'world')
    metric = page.locator('#world-chart-metric')
    metric.scroll_into_view_if_needed()
    assert not [r for r in scan(page) if r['selector'] == '#world-chart-metric']
    open_compendium_section(page, 'tags')
    expect(page.locator('#author-tag-new')).to_be_visible()
    page.evaluate("""() => {
      const control = AtlasAuthorTags.picker(document, {tags: [{name: 'Hafen'}], selected: ['Hafen']});
      document.querySelector('#dossier-content').prepend(control.element);
    }""")
    select = page.locator('.author-tag-add')
    select.scroll_into_view_if_needed()
    assert not [problem for row in scan(page) if 'author-tag-add' in row['selector']
                for problem in row['problems'] if problem.startswith('shows ')]


@pytest.mark.viewports('compact', reason='the translated rename button shares a row with each land name')
def test_compact_lands_gives_each_name_and_rename_action_a_full_row(atlas_page):
    page = atlas_page.page
    page.evaluate("atlasAppSettings.set({appearance: {language: 'de'}})")
    atlas_page.open_fixture_world()
    atlas_page.open_workspace('write', 'dossier')
    open_compendium_section(page, 'lands')
    regions = page.locator('.land-region-list').first
    regions.scroll_into_view_if_needed()
    assert regions.evaluate("e => getComputedStyle(e).gridTemplateColumns.split(' ').length") == 1
    for button in regions.locator('.land-region-button').all():
        expect(button).to_be_visible()
        assert button.evaluate("e => e.scrollWidth <= e.clientWidth + 1")

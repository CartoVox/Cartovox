"""One World reference page in Write (UF20): World charts, World facts and
the Physical dossier in place, with a short contents list. Every old door --
the section finder, the action links and saved Back entries -- lands on the
merged page at the section it names."""
import pytest
from playwright.sync_api import expect

from clipped_text import CANDIDATES, SCAN, format_rows
from compendium_helpers import open_compendium_section

pytestmark = pytest.mark.e2e


def _open(atlas_page):
    atlas_page.open_fixture_world()
    atlas_page.open_workspace('write', 'dossier')
    return atlas_page.page


def _scan(page):
    clipped = page.evaluate(SCAN, {
        'candidates': f'#world-reference :is({CANDIDATES})', 'userText': []})
    assert not clipped, format_rows(clipped)


def test_one_world_page_holds_charts_facts_and_the_physical_dossier(atlas_page):
    page = atlas_page.page
    (atlas_page.server.world_dir / 'WORLDBOOK.md').write_text(
        '# Meridian Test World\n\n'
        'The physical dossier of the test world, with its measured ground.\n\n'
        '## Climate\n\nA temperate coast under a warm current.\n',
        encoding='utf-8')
    _open(atlas_page)
    world = page.locator('.codex-nav-link[data-view="world"]')
    expect(world).to_have_count(1)
    expect(page.locator(
        '.codex-nav-link[data-view="charts"], '
        '.codex-nav-link[data-view="world_facts"], '
        '.codex-nav-link[data-view="raw_dossier"]')).to_have_count(0)
    open_compendium_section(page, 'world')
    article = page.locator('#world-reference')
    expect(article.locator(':scope > h1')).to_have_text('World')
    for label in ('World charts', 'World facts', 'Physical dossier'):
        expect(article.get_by_role('link', name=label)).to_be_visible()
    expect(page.locator('#world-reference-charts #world-chart-status')
           ).to_contain_text('Charts read the saved world')
    expect(page.locator('#world-reference-facts #compendium-world-facts')
           ).to_be_visible()
    expect(page.locator('#world-reference-facts [role="tab"]')
           ).to_have_count(5, timeout=30000)
    dossier = page.locator('#world-reference-dossier')
    expect(dossier.get_by_role('heading', name='Physical dossier')).to_be_visible()
    expect(dossier).to_contain_text('The physical dossier of the test world')
    # The contents list moves within the page; it never leaves Write.
    article.get_by_role('link', name='Physical dossier').click()
    expect(page.locator('#tab-dossier.active')).to_be_visible()
    page.wait_for_function("state.codexWorldSection === 'dossier'")
    expect(dossier).to_be_in_viewport()
    expect(page.locator('.world-reference-contents a[aria-current="true"]')
           ).to_have_text('Physical dossier')
    _scan(page)


def test_the_old_pages_open_the_world_page_at_their_section(atlas_page):
    page = _open(atlas_page)
    for view, section in (('charts', 'charts'), ('world_facts', 'facts'),
                          ('raw_dossier', 'dossier')):
        page.evaluate(f"openCodexView('{view}')")
        page.wait_for_function(
            "section => state.activeCodexView === 'world' "
            "&& state.codexWorldSection === section", arg=section)
        expect(page.locator('#tab-dossier.active')).to_be_visible()
        expect(page.locator(f'#world-reference-{section}')).to_be_in_viewport()
    # A section chosen from the finder after the merge lands there too.
    finder = page.locator('#compendium-section-search')
    finder.fill('World facts')
    expect(page.locator('.compendium-section-status')).to_have_text('1 section found')
    page.locator('.codex-nav-link[data-view="world"]').click()
    page.wait_for_function("state.codexWorldSection === 'facts'")
    finder.press('Escape')
    # Back returns to the section an old door named, not the top of the page.
    open_compendium_section(page, 'overview')
    page.locator('#app-back').click()
    page.wait_for_function(
        "state.activeCodexView === 'world' && state.codexWorldSection === 'facts'")
    expect(page.locator('#world-reference-facts')).to_be_in_viewport()

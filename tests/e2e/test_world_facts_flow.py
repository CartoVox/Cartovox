"""World facts: a world's records and statistics, read on its map.

An author opens the panel from the dock's Tools or reads facts in the
Compendium. They read a section at a time, sort a table by any column, send a
row to the map; takes a table away as CSV in their own units and the whole
read as JSON. Nothing the panel does writes to the world.
"""
import hashlib
import json

import pytest
from playwright.sync_api import expect

from clipped_text import CANDIDATES, SCAN, format_rows

pytestmark = pytest.mark.e2e


def _digest(folder):
    return {name: hashlib.sha256((folder / name).read_bytes()).hexdigest()
            for name in ('world_data.npz', 'world_summary.json', 'world_lore.json')}


def _opened(atlas_page, folder):
    """Open the fixture world; its saved files once its first read answered.

    That read (`GET /api/worlds/<id>`) completes the world's political
    documents before it answers, so nothing is left to settle after it."""
    page = atlas_page.page
    with page.expect_response(
            lambda response: response.request.method == 'GET'
            and response.url.split('?')[0].endswith(f'/api/worlds/{folder.name}')
            and response.ok):
        atlas_page.open_fixture_world()
    return _digest(folder)


def _sorted_by(table):
    """The table's sort, as its picker states it (`key:up` or `key:down`)."""
    return table.locator('[data-facts-sort-picker]')


def _sort(table, heading, choice):
    """Sort the way an author can at this width: by the column heading, or,
    where a narrow drawer lays the rows out as cards, by the picker."""
    if 'is-stacked' in (table.get_attribute('class') or ''):
        table.locator('[data-facts-sort-picker]').select_option(choice)
        return
    header = table.locator('th', has_text=heading)
    header.locator('button').click()
    expect(header).to_have_attribute(
        'aria-sort', 'descending' if choice.endswith(':down') else 'ascending')


def _section(page, label):
    page.locator('#world-facts-body [role="tab"]', has_text=label).click()
    expect(page.locator('#world-facts-body [role="tab"][aria-selected="true"]')).to_have_text(label)


def test_world_facts_read_sort_locate_and_download(atlas_page):
    page = atlas_page.page
    folder = atlas_page.server.world_dir
    # The first open completes the world's political documents; what the
    # panel does after that must write nothing.
    before = _opened(atlas_page, folder)
    atlas_page.open_world_tool('#btn-world-facts')
    panel = page.locator('#world-facts-panel')
    expect(panel).to_be_visible()
    expect(page.locator('#btn-world-facts')).to_have_attribute('aria-pressed', 'true')
    tabs = page.locator('#world-facts-body [role="tab"]')
    expect(tabs).to_have_count(5, timeout=30000)
    assert tabs.all_inner_texts() == ['Land', 'Water', 'Climate', 'Peoples', 'Economy']

    # Land: the fixture's ridge is its one summit, prominent by its height.
    tallest = page.locator('[data-facts-table="tallest_peaks"]')
    expect(tallest.locator('tbody tr')).to_have_count(1)
    expect(tallest.locator('tbody tr').first).to_contain_text('1')
    expect(_sorted_by(tallest)).to_have_value('height_m:down')

    # Peoples: both realms, sortable by name, each one a click from the map.
    _section(page, 'Peoples')
    realms = page.locator('[data-facts-table="realms"]')
    expect(realms.locator('tbody tr')).to_have_count(2)
    expect(realms.locator('tbody tr').first.locator('td').first).to_have_text('Westreach')
    _sort(realms, 'Realm', 'name:up')
    expect(_sorted_by(realms)).to_have_value('name:up')
    expect(realms.locator('tbody tr').first.locator('td').first).to_have_text('Eastmark')
    _sort(realms, 'Realm', 'name:down')
    expect(realms.locator('tbody tr').first.locator('td').first).to_have_text('Westreach')
    # What the model does not compute is said, not shown as a number.
    expect(page.locator('#world-facts-section')).to_contain_text('Settlement populations are not modelled')
    view = '() => [state.mapZoom, state.mapPan.x, state.mapPan.y]'
    start = page.evaluate(view)
    realms.get_by_role('button', name='Show Westreach on the map').click()
    expect(page.locator('.map-focus-marker')).to_have_count(1)
    expect(panel).to_be_visible()

    assert start != page.evaluate(view)
    panel.get_by_role('button', name='Previous map view', exact=True).click()
    expect(page.locator('.map-focus-marker')).to_have_count(0)
    assert start == page.evaluate(view)
    expect(realms.get_by_role('button', name='Show Westreach on the map')).to_be_focused()

    # A table as CSV, in the author's units; the read as JSON, metric.
    with page.expect_download() as event:
        realms.get_by_role('button', name='Download Realms as CSV').click()
    download = event.value
    assert download.suggested_filename.endswith('Realms.csv')
    lines = open(download.path(), encoding='utf-8').read().splitlines()
    assert lines[0].startswith('Realm,Capital,Area (km²),Share of land (%)')
    assert lines[0].endswith('Latitude,Longitude')
    assert len(lines) == 3
    with page.expect_download() as event:
        page.get_by_role('button', name='Download every World facts table as JSON').click()
    payload = json.loads(open(event.value.path(), encoding='utf-8').read())
    assert [section['key'] for section in payload['sections']] == [
        'land', 'water', 'climate', 'peoples', 'economy']

    # Imperial units redraw the tables and the CSV in feet and square miles.
    page.evaluate("""() => {
      document.documentElement.setAttribute('data-unit-system', 'imperial');
      window.dispatchEvent(new CustomEvent('atlas:preferences-changed',
        { detail: { preferences: { appearance: { units: 'imperial' } } } }));
    }""")
    _section(page, 'Land')
    # A table names its unit once, in the heading; its cells are figures.
    expect(tallest.locator('th', has_text='Height')).to_contain_text('ft')
    expect(tallest.locator('tbody tr').first.locator('td').nth(1)).to_have_text('5 741')
    with page.expect_download() as event:
        tallest.get_by_role('button', name='Download Tallest summits as CSV').click()
    header_line = open(event.value.path(), encoding='utf-8').read().splitlines()[0]
    assert 'Height (ft)' in header_line

    page.locator('#btn-close-world-facts').click()
    expect(panel).to_be_hidden()
    expect(page.locator('#btn-world-facts')).to_have_attribute('aria-pressed', 'false')
    assert _digest(folder) == before


def test_world_facts_open_from_the_compendium(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_workspace('write', 'dossier')
    # UF20: the section finder still answers to the old page's name; the
    # World reference page opens at its facts section, in place.
    finder = page.locator('#compendium-section-search')
    finder.fill('World facts')
    expect(page.locator('.compendium-section-status')).to_have_text('1 section found')
    page.locator('.codex-nav-link[data-view="world"]').click()
    page.wait_for_function("state.activeCodexView === 'world' && state.codexWorldSection === 'facts'")
    facts = page.locator('#compendium-world-facts')
    expect(facts.get_by_role('heading', name='World facts')).to_be_visible()
    expect(facts.get_by_role('tab')).to_have_count(5, timeout=30000)
    expect(page.locator('#world-reference-facts')).to_be_in_viewport()
    expect(page.locator('#tab-dossier.active')).to_be_visible()
    expect(page.locator('#world-facts-panel')).to_be_hidden()
    # On the page, not on a dark map panel: a light theme reads in its own ink.
    page.evaluate("atlasAppSettings.set({appearance: {theme: 'atlas-light'}})")
    ink = page.locator('#dossier-content').evaluate("node => getComputedStyle(node).color")
    expect(facts.get_by_role('tab', selected=True)).to_have_css('color', ink)
    facts.get_by_role('tab', name='Peoples').click()
    realms = facts.locator('[data-facts-table="realms"]')
    expect(realms.locator('tbody tr').first.locator('td').first).to_have_text('Westreach')
    if 'is-stacked' in (realms.get_attribute('class') or ''):
        realms.get_by_text('Sort Realms', exact=True).click()
        clipped = page.evaluate(SCAN, {'candidates': f'#compendium-world-facts :is({CANDIDATES})', 'userText': []})
        assert not clipped, format_rows(clipped)
        realms.get_by_role('button', name='Realm, A to Z').click()
    else:
        realms.get_by_role('button', name='Sort by Realm').click()
    expect(realms.locator('tbody tr').first.locator('td').first).to_have_text('Eastmark')
    with page.expect_download() as pending:
        realms.get_by_role('button', name='Download Realms as CSV').click()
    assert pending.value.suggested_filename.endswith('Realms.csv')
    expect(page.locator('#tab-dossier.active')).to_be_visible()
    realms.get_by_role('button', name='Show Westreach on the map').click()
    expect(page.locator('#tab-studio.active')).to_be_visible()
    expect(page.locator('.map-focus-marker')).to_have_count(1)

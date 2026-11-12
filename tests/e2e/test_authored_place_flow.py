"""A story pin the author placed: found by every search, and read as theirs."""
import json
from types import SimpleNamespace

import pytest
from playwright.sync_api import expect

from compendium_helpers import open_compendium_section
from e2e.browser_helpers import open_manuscript_panel as open_panel
from test_sculpt_protection_flow import raise_sculptor

pytestmark = pytest.mark.e2e

PROSE = 'A stone observatory above the cloud forest, where navigators compare lunar sightings.'


def _rebuilt_with_pin(world, *, magical=False):
    """What a rebuild that placed the pin saves: the summary's site, its name
    and its lore record (world/override.py, world/lore.py)."""
    from world.lore import LoreForge
    summary = json.loads((world / 'world_summary.json').read_text())
    capital = summary['cradles'][0]
    pin = {'name': 'Lantern Observatory', 'kind': 'Observatory', 'lat': capital['lat'] + 3,
           'lon': capital['lon'] + 3, 'area_km2': 150000.0, 'area_set': False,
           'magical': magical, 'why': 'an author-placed story pin', 'custom_lore': PROSE}
    summary['places_of_power'] = [pin]
    summary['names']['powers'] = {'P1': 'Lantern Observatory'}
    (world / 'world_summary.json').write_text(json.dumps(summary))
    forge = LoreForge(7, {}, SimpleNamespace(cradles=[]), None, SimpleNamespace(regions=[pin]),
                      None, {'planet': {'radius_km': 6100.0}})
    for name in ('world_lore.json', 'world_lore.generated.json'):
        lore = json.loads((world / name).read_text())
        lore['places_of_power'] = forge._generate_places_of_power_lore()
        (world / name).write_text(json.dumps(lore))


def test_the_manuscript_world_panel_finds_a_pin_the_rebuild_placed(atlas_page):
    from world.manuscript import create_book, create_chapter
    page, world = atlas_page.page, atlas_page.server.world_dir
    book = f"Lantern field stories {atlas_page.viewport['name']}"
    create_book(str(world), book)
    create_chapter(str(world), book, 'The Monsoon Road', markdown='By dusk the road was gone.\n')
    atlas_page.open_fixture_world()
    atlas_page.open_workspace('write', 'manuscript')
    page.locator('#manuscript-book-select').select_option(book)
    page.locator('#manuscript-title').filter(has_text='The Monsoon Road').wait_for()
    open_panel(page, 'world')
    search = page.locator('#manuscript-side-search')
    results = page.locator('#manuscript-side-results')
    search.fill('Lantern Observatory')
    expect(results).to_contain_text('Nothing in the world or the vault answers')

    # The rebuild that placed the pin saves it and gives the world a new
    # revision, which is all the open panel can see of it.
    _rebuilt_with_pin(world)
    page.evaluate("state.activeWorldData.active_revision = 'r0002'")
    search.fill('')
    search.fill('Lantern Observatory')
    expect(results.locator('[data-gazetteer-id="powers:P1"]')).to_be_visible()
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')


def test_a_story_pin_asks_whether_it_is_magic_and_its_dossier_reads_as_the_authors(atlas_page):
    page, world = atlas_page.page, atlas_page.server.world_dir
    atlas_page.open_fixture_world()
    raise_sculptor(page)
    page.evaluate('() => { window.mapEditor.promptStoryPin(10, 20); }')
    modal = page.locator('#text-input-modal')
    form = modal.locator('#story-pin-form')
    form.get_by_label('Name', exact=True).fill('Lantern Observatory')
    form.get_by_label('What it is').fill('Observatory')
    # Landmark or place of magic is asked in the same form; a landmark unless chosen.
    expect(form.get_by_label('A landmark')).to_be_checked()
    expect(form.get_by_label('A place of magic')).not_to_be_checked()
    form.get_by_label('Lore in your words').fill(PROSE)
    expect(page.locator('#text-input-submit')).to_have_text('Save story pin')
    page.locator('#text-input-submit').click()
    expect(modal).to_be_hidden()
    page.wait_for_function('window.mapEditor.unbuiltStoryPins.size === 1')
    pin = json.loads((world / 'overrides.json').read_text())['custom_pois'][-1]
    assert (pin['name'], pin['kind'], pin['magical'], pin['description']) == (
        'Lantern Observatory', 'Observatory', False, PROSE)

    # The dossier of the place that rebuild saves.
    _rebuilt_with_pin(world)
    atlas_page.reload()
    atlas_page.open_fixture_world()
    atlas_page.open_workspace('write', 'dossier')
    open_compendium_section(page, 'gazetteer')
    page.locator('#gazetteer-search').fill('Lantern Observatory')
    row = page.locator('#gazetteer-results [data-gazetteer-id="powers:P1"]')
    expect(row).to_contain_text('Landmark')
    row.click()
    expect(page.locator('.gazetteer-article header h3')).to_have_text('Lantern Observatory')
    dossier = page.locator('.gazetteer-article')
    expect(dossier).to_contain_text('The landmark')
    assert 'Place of power' not in dossier.inner_text()
    # The landmark's own facts lead the page in its At a glance box
    # (2e940c17f): each thing said once, with no holes in it.
    section = dossier.locator('aside.gazetteer-infobox')
    expect(section.locator('.gazetteer-infobox-heading')).to_have_text('The landmark')
    text = section.evaluate('el => el.textContent')
    assert text.count(PROSE) == 1 and 'In your words' in text and 'Observatory' in text
    for absent in ('None', '—', 'Cost', 'Source of power', 'Magic in this world', 'Footprint'):
        assert absent not in text, absent
    assert 'None' not in dossier.evaluate('el => el.textContent')
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')

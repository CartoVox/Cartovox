"""The City builder's Showcase and "About this city" (City catch-up batch 3).

The Showcase opens from the Library's Studios menu, steps through the finished
cities that ship with CartoVox with the arrows and the arrow keys, and "Open a
copy" makes a standalone city the reader owns and can edit. A city's About text
is written in its settings column, saved with it and read back after a reload.
"""
import json
from pathlib import Path

import pytest
from playwright.sync_api import expect

from clipped_text import format_rows, scan
from test_city_builder_flow import BUILDER, tiles_settled
from test_city_builder_tools import open_builder
from test_standalone_scene_flow import studio_frame

pytestmark = pytest.mark.e2e

ROOT = Path(__file__).resolve().parents[2]
CATALOGUE = json.loads((ROOT / 'web/assets/city-showcase/catalogue.json').read_text(encoding='utf-8'))
NAMES = [row['name'] for row in CATALOGUE['cities']]


def open_showcase_from_the_library(atlas_page):
    page = atlas_page.page
    page.locator('[popovertarget=library-studios]').click()
    entry = page.locator('#library-studios [data-studio-href$="showcase=1"]')
    expect(entry).to_be_visible()
    assert entry.locator('use').get_attribute('href') == '#i-star'
    entry.click()
    frame = studio_frame(atlas_page, 'settlement')
    expect(frame.locator('#city-showcase')).to_be_visible()
    return frame


def picture_drawn(frame):
    frame.wait_for_function("""() => {
      const img = document.getElementById('city-showcase-picture');
      return img.complete && img.naturalWidth > 0;
    }""")


@pytest.mark.viewports('desktop', 'minimum')
def test_showcase_steps_through_the_shipped_cities_and_opens_an_editable_copy(atlas_page):
    frame = open_showcase_from_the_library(atlas_page)
    dialog = frame.locator('#city-showcase')
    expect(frame.locator('#city-showcase-name')).to_have_text(NAMES[0])
    expect(frame.locator('#city-showcase-count')).to_have_text(f'1 of {len(NAMES)}')
    picture_drawn(frame)
    # The map's facts and the town's, from the city's own data, in the reader's units.
    expect(frame.locator('#city-showcase-map dt')).to_have_count(6)
    expect(frame.locator('#city-showcase-town dt')).to_have_count(7)
    expect(frame.locator('#city-showcase-map')).to_contain_text('Terrain grid')
    expect(frame.locator('#city-showcase-map')).to_contain_text(' km')
    expect(frame.locator('#city-showcase-about')).to_have_text(CATALOGUE['cities'][0]['about'])
    for control in ('#city-showcase-prev', '#city-showcase-next', '#city-showcase-copy', '#city-showcase [data-panel-close]'):
        # Every control says what it does in the app's tooltip (ui-hints.js takes the title).
        assert frame.locator(control).evaluate("e => e.getAttribute('data-tip') || e.title"), control
    assert not scan(frame), format_rows(scan(frame))
    # The arrows and the arrow keys step through every city and round again.
    frame.locator('#city-showcase-next').click()
    expect(frame.locator('#city-showcase-name')).to_have_text(NAMES[1])
    dialog.press('ArrowRight')
    expect(frame.locator('#city-showcase-name')).to_have_text(NAMES[2])
    dialog.press('ArrowLeft')
    dialog.press('ArrowLeft')
    dialog.press('ArrowLeft')
    expect(frame.locator('#city-showcase-name')).to_have_text(NAMES[-1])
    frame.locator('#city-showcase-prev').click()
    expect(frame.locator('#city-showcase-name')).to_have_text(NAMES[-2])
    picture_drawn(frame)
    chosen = CATALOGUE['cities'][-2]
    # Open a copy: a standalone city of the reader's own, opened to edit.
    frame.locator('#city-showcase-copy').click()
    expect(dialog).to_be_hidden()
    frame.wait_for_function(f"{BUILDER}.state.doc?.header.name === {json.dumps(chosen['name'])} && !{BUILDER}.state.busy")
    tiles_settled(frame)
    header = frame.evaluate(f'{BUILDER}.state.doc.header')
    assert header['id'].startswith('city_') and header['revision'] >= 1
    assert header['author']['about'] == chosen['about']
    assert header['population']['placed'] == chosen['facts']['people']
    assert header['frame']['site'] is None
    expect(frame.locator('#city-save-state')).to_contain_text('Saved')
    expect(frame.locator('#city-saved')).to_have_value(header['id'])
    # It is the reader's to edit: the tools are live and a change can be saved.
    expect(frame.locator('[data-tool=district]')).to_be_enabled()
    frame.locator('#city-settings-toggle').click()
    name = frame.locator('#city-about-name')
    expect(name).to_have_value(chosen['name'])
    name.fill(chosen['name'] + ' Copy')
    name.press('Tab')
    frame.wait_for_function(f"{BUILDER}.state.doc.header.name === {json.dumps(chosen['name'] + ' Copy')}")
    expect(frame.locator('#city-save')).to_be_enabled()
    frame.locator('#city-save').click()
    frame.wait_for_function(f"{BUILDER}.state.saved && {BUILDER}.state.doc.header.revision === {header['revision'] + 1}")
    # The shipped city itself is untouched: the Showcase opens again where the reader
    # left it, still by its own name.
    frame.locator('#city-showcase-open').click()
    expect(frame.locator('#city-showcase')).to_be_visible()
    expect(frame.locator('#city-showcase-name')).to_have_text(chosen['name'])
    frame.locator('#city-showcase [data-panel-close]').click()
    expect(frame.locator('#city-showcase')).to_be_hidden()


@pytest.mark.viewports('minimum')
@pytest.mark.parametrize('theme', ['light', 'dark'])
def test_showcase_reads_whole_in_german_at_the_largest_text(atlas_page, theme):
    page = atlas_page.page
    atlas_page.set_theme(theme)
    page.evaluate("atlasAppSettings.set({appearance:{language:'de', textScale:1.25}})")
    page.wait_for_function("document.documentElement.lang === 'de'")
    frame = open_showcase_from_the_library(atlas_page)
    frame.wait_for_function("document.documentElement.lang === 'de'")
    for index in range(len(NAMES)):
        expect(frame.locator('#city-showcase-name')).to_have_text(NAMES[index])
        picture_drawn(frame)
        expect(frame.locator('#city-showcase-map')).to_contain_text('Geländeraster')
        rows = scan(frame, also='#city-showcase dt, #city-showcase dd, #city-showcase h4, #city-showcase-about')
        assert not rows, format_rows(rows)
        # The dialog stays inside the window, its facts scrolling when they must.
        assert frame.locator('#city-showcase').evaluate("""el => {
          const r = el.getBoundingClientRect();
          return r.top >= 0 && r.left >= 0 && r.bottom <= innerHeight && r.right <= innerWidth;
        }""")
        frame.locator('#city-showcase').press('ArrowRight')


@pytest.mark.viewports('desktop', 'minimum')
def test_about_this_city_is_saved_with_it_and_read_back(atlas_page):
    page = open_builder(atlas_page)
    page.locator('#city-quick [data-palette=plan]').click()
    tiles_settled(page)
    if not page.locator('#city-about-text').is_visible():
        page.locator('#city-settings-toggle').click()
    expect(page.locator('#city-about-text')).to_be_visible()
    expect(page.locator('#city-about-text')).to_have_value('')
    expect(page.locator('#city-about-count')).to_have_text('1,000 of 1,000 characters left')
    text = 'A quiet town where the old road fords the river.\nThe mill wheel still turns.'
    page.locator('#city-about-text').fill(text)
    page.locator('#city-about-text').press('Tab')
    page.wait_for_function(f"{BUILDER}.state.doc.header.author?.about === {json.dumps(text)}")
    # Undo takes the description back like any other edit, and Redo returns it.
    page.locator('#city-undo').click()
    page.wait_for_function(f"!{BUILDER}.state.doc.header.author?.about")
    expect(page.locator('#city-about-text')).to_have_value('')
    page.locator('#city-redo').click()
    page.wait_for_function(f"{BUILDER}.state.doc.header.author?.about === {json.dumps(text)}")
    page.locator('#city-save').click()
    page.wait_for_function(f"{BUILDER}.state.saved && {BUILDER}.state.doc.header.revision >= 1")
    city_id = page.evaluate(f'{BUILDER}.state.doc.header.id')
    page.goto(atlas_page.server.url.rstrip('/') + f'/city-builder.html?city={city_id}')
    page.wait_for_function(f"{BUILDER}?.state.doc?.header.id === {json.dumps(city_id)} && !{BUILDER}.state.busy")
    if not page.locator('#city-about-text').is_visible():
        page.locator('#city-settings-toggle').click()
    expect(page.locator('#city-about-text')).to_have_value(text)
    # The gazetteer saved beside it carries the description for the World Bible.
    markdown = page.evaluate(f'{BUILDER}.gazetteer.forSave()')
    assert '> A quiet town where the old road fords the river.' in markdown

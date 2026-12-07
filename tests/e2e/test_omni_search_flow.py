"""The command palette searches the whole open world (world/omni_search.py).

An author types a word from a chapter into ⌘K: the chapter is listed under
Manuscript beside the commands, its preview shows the words around the match,
and Enter opens the chapter with that word selected. A town's name typed with
a slip is still found, as a place, with the world's own picture behind it.
"""
import re

import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e


def _palette(page, words):
    page.locator("body").click(position={"x": 5, "y": 5})
    page.keyboard.press("ControlOrMeta+k")
    field = page.locator(".cmdk-input")
    field.wait_for(state="visible")
    field.fill(words)
    return field


@pytest.mark.viewports("desktop")
def test_release_search_opens_workshops_story_reference_and_sky_setup(atlas_page):
    page = atlas_page.page

    def run(words, command):
        field = _palette(page, words)
        result = page.locator(f'.cmdk-row[data-cmd-id="{command}"]')
        expect(result).to_be_visible()
        field.press("Enter")

    run("Doughnut planet workshop", "act:workshop-torus")
    expect(page.locator("#torus-dialog")).to_be_visible()
    page.locator("#torus-dialog [data-panel-close], #torus-dialog .close-modal").first.click()
    run("Story keywords", "act:brief-vocabulary")
    expect(page.locator("#brief-vocabulary")).to_be_visible()
    expect(page.locator("#btn-brief-vocabulary")).to_have_attribute("aria-expanded", "true")
    atlas_page.open_workspace("home", "archive")
    atlas_page.open_fixture_world()
    run("Add more moons", "act:sky-moons")
    expect(page.locator('#sky-setup [data-sky-add="moons"]')).to_be_visible(timeout=30000)


def test_a_word_from_a_chapter_opens_the_chapter_at_it(atlas_page):
    from world.manuscript import create_book, create_chapter
    page, world = atlas_page.page, atlas_page.server.world_dir
    book = f"Fen ledgers {atlas_page.viewport['name']}"
    create_book(str(world), book)
    create_chapter(str(world), book, "Low Water", markdown=(
        "The ferry left at dusk.\n\nBy the weir she found quillwort growing in the drowned bell.\n"))
    atlas_page.open_fixture_world()

    _palette(page, "quillwort")
    row = page.locator('.cmdk-section[data-group="Manuscript"] .cmdk-row').first
    expect(row).to_contain_text("Low Water")
    # The preview of the answer under the cursor: the words around the match.
    row.hover()
    expect(row).to_have_class(re.compile(r"\bis-cursor\b"))
    expect(page.locator(".cmdk-preview-snippet mark")).to_have_text("quillwort")
    page.keyboard.press("Enter")
    expect(page.locator("#manuscript-title")).to_contain_text("Low Water")
    page.wait_for_function("() => String(document.getSelection()).toLowerCase() === 'quillwort'")

    # A place, typed with one slip, is found as a place.
    name = page.evaluate("""async id => {
      const response = await fetch(`/api/worlds/${encodeURIComponent(id)}/gazetteer?kind=cities&limit=1`);
      return (await response.json()).entries[0].name;
    }""", atlas_page.page.evaluate("state.activeWorldId"))
    slipped = name[:2] + name[3:] if len(name) >= 5 else name
    _palette(page, slipped)
    place = page.locator('.cmdk-section[data-group="Place"] .cmdk-row', has_text=name).first
    expect(place).to_be_visible()
    page.keyboard.press("Escape")
    expect(page.locator(".cmdk")).to_be_hidden()

"""A chapter opens a Part from its card: the chapter list and the Outline
show the divider and Read prints its title page. Read shows a paperback's
facing heads, the Glossary page of linked world pages, and its Dialogue
only lens fades the narration. The scene card maps where the scene is, and
the Outline's corkboard keeps a dragged card's place."""
import json

import pytest
from playwright.sync_api import expect

from e2e.browser_helpers import open_book_menu, wait_until
from e2e.browser_helpers import open_manuscript_panel as open_panel

pytestmark = [pytest.mark.e2e, pytest.mark.viewports(
    'desktop', reason='one writing workflow; the Write layout is covered elsewhere')]


def test_parts_facing_heads_glossary_and_dialogue_lens(atlas_page):
    from world.manuscript import create_book, create_chapter, set_book_style, update_manuscript
    page, world = atlas_page.page, atlas_page.server.world_dir
    book = f"Salt road {atlas_page.viewport['name']}"
    pages_dir = world / 'codex' / 'cities'
    pages_dir.mkdir(parents=True, exist_ok=True)
    (pages_dir / 'Brinemoor.md').write_text('# Brinemoor\n\nBrinemoor is a salt town on a grey shore.\n',
                                            encoding='utf-8')
    create_book(str(world), book)
    create_chapter(str(world), book, 'The Ford', markdown='Ilse crossed at dawn.\n\n“Wait,” she said.\n')
    create_chapter(str(world), book, 'The Coast', markdown='They reached [[Brinemoor]] at dusk.\n\n'
                   '<!-- atlas:scene id=s2 -->\n\nNight fell on the salt pans.\n')
    # A long summary makes its card tall: the next card stands below it.
    update_manuscript(str(world), {'action': 'set_scene', 'book': book, 'chapter': 'The Coast', 'scene': 'open',
                                   'details': {'summary': 'The road ends at the shore. ' * 30}})
    set_book_style(str(world), book, {'header': 'paperback-title', 'author': 'Ana Vel', 'glossary': True})
    update_manuscript(str(world), {'action': 'set_scene', 'book': book, 'chapter': 'The Ford', 'scene': 'open',
                                   'details': {'location_id': 'cities:C1', 'location': 'Westhaven', 'day': 150}})
    manifest = world / 'codex' / 'novels' / book / 'manuscript.json'
    rows = lambda: json.loads(manifest.read_text(encoding='utf-8'))['chapters']
    atlas_page.open_fixture_world()
    atlas_page.open_workspace('write', 'manuscript')
    page.locator('#manuscript-book-select').select_option(book)
    page.locator('#manuscript-title').filter(has_text='The Ford').wait_for()

    # The chapter card opens a Part; the scene's place is on its little map.
    open_panel(page, 'plan')
    expect(page.locator('#manuscript-scene-world .ms-where .ms-where-here')).to_have_count(1, timeout=20_000)
    page.locator('#manuscript-plan-part').fill('The Road North')
    assert wait_until(lambda: rows()[0].get('part') == 'The Road North', 'the part saved', timeout=15)
    expect(page.locator('#manuscript-chapter-list .manuscript-part-divider')).to_have_text('Part I: The Road North')
    open_book_menu(page)
    page.locator('#manuscript-outline-toggle').click()
    expect(page.locator('.ms-outline-part')).to_have_text('Part I: The Road North')
    # The corkboard: a card dragged by its strip keeps its new place.
    page.locator('#manuscript-outline-corkboard').click()
    tall = page.locator('[data-cork-chapter="The Coast"][data-cork-scene="open"]')
    after = page.locator('[data-cork-chapter="The Coast"][data-cork-scene="s2"]')
    tall_box = tall.bounding_box()
    assert tall_box['height'] > 200
    assert after.bounding_box()['y'] >= tall_box['y'] + tall_box['height']
    grip = tall.locator('.ms-cork-grip')
    box = grip.bounding_box()
    page.mouse.move(box['x'] + 20, box['y'] + 8)
    page.mouse.down()
    page.mouse.move(box['x'] + 120, box['y'] + 208, steps=4)
    page.mouse.up()
    # The card's place is kept under the chapter's own id, not its name.
    card = rows()[1]['uid'] + '/open'
    board = lambda: json.loads(manifest.read_text(encoding='utf-8')).get('corkboard') or {}
    assert wait_until(lambda: card in board(), 'the card placed', timeout=15)
    assert board()[card][1] >= 190
    page.locator('#manuscript-outline-chapters').click()
    page.locator('#manuscript-outline-close').click()

    open_book_menu(page)
    page.locator('#manuscript-read-toggle').click()
    pages = page.locator('#manuscript-read-pages')
    expect(pages.locator('.manuscript-part-page .manuscript-part-label')).to_have_text('Part I')
    expect(pages.locator('.manuscript-part-page .manuscript-part-title')).to_have_text('The Road North')
    head = pages.locator('.manuscript-read-chapter').first.locator('.ms-running-facing')
    expect(head.locator('.ms-running-verso')).to_have_text('Ana Vel')
    expect(head.locator('.ms-running-recto')).to_have_text(book)
    expect(pages.locator('.manuscript-matter-glossary')).to_contain_text('Brinemoor is a salt town on a grey shore.')

    # Dialogue only: the speech stays, a paragraph with none folds away.
    page.locator('#manuscript-read-lens').select_option('dialogue')
    expect(pages).to_have_attribute('data-lens', 'dialogue')
    expect(pages.locator('.ms-said').first).to_have_text('“Wait,”')
    expect(pages.locator('.manuscript-read-chapter p.ms-no-said').first).to_be_hidden()
    page.locator('#manuscript-read-lens').select_option('')
    expect(pages.locator('.manuscript-read-chapter p.ms-no-said').first).to_be_visible()

    # Read aloud: the system's voice (a stand-in here) reads a paragraph at a
    # time, the one it reads marked; a click on another reads on from there.
    page.evaluate("""() => {
      window.__spoken = [];
      Object.defineProperty(window, 'speechSynthesis', {configurable: true,
        value: {speak: u => window.__spoken.push(u), cancel() {}}});
    }""")
    aloud = page.locator('#manuscript-read-aloud')
    aloud.click()
    expect(aloud).to_have_attribute('aria-pressed', 'true')
    speaking = pages.locator('.ms-speaking')
    expect(speaking).to_have_count(1)
    first = speaking.evaluate("n => n.textContent.replace(/\\s+/g, ' ').trim()")
    assert page.evaluate('window.__spoken[0].text') == first
    page.evaluate('window.__spoken[0].onend()')
    expect(speaking).not_to_have_text(first)
    pages.locator('.manuscript-read-chapter p', has_text='They reached').click()
    expect(speaking).to_contain_text('They reached Brinemoor')
    assert page.evaluate('window.__spoken.at(-1).lang') == 'en'
    # A new speed reads on from the same paragraph, and is kept.
    page.locator('#manuscript-read-rate').select_option('1.5')
    page.wait_for_function('window.__spoken.at(-1).rate === 1.5')
    expect(speaking).to_contain_text('They reached Brinemoor')
    assert page.evaluate("JSON.parse(localStorage.getItem('cartovox.manuscriptReadAloud.v1')).rate") == 1.5
    aloud.click()
    expect(aloud).to_have_attribute('aria-pressed', 'false')
    expect(speaking).to_have_count(0)

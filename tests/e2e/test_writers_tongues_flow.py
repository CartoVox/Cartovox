"""Writers and tongues: Chronicle lifelines, a line said in a tongue,
setup-and-payoff threads in the Outline, and a book's research shelf."""
import base64
import json

import pytest
from playwright.sync_api import expect

from compendium_helpers import open_compendium_section
from e2e.browser_helpers import open_book_menu
from e2e.browser_helpers import open_manuscript_panel as open_panel

pytestmark = pytest.mark.e2e
PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8DwHwAFBQIAX8jx0gAAAABJRU5ErkJggg==")


def test_the_chronicle_draws_lifelines_with_ages(atlas_page):
    from world.manuscript.characters import create_character
    folder = atlas_page.server.world_dir
    create_character(str(folder), "Mara Venn", {"born": "Year 2", "house": "Venn"})
    create_character(str(folder), "Old Tam", {"born": "Year 1", "died": "Year 9"})
    (folder / "historical_map.json").write_text(json.dumps({"schema_version": 1, "active_era_id": "early", "eras": [
        {"id": "early", "title": "Early", "start_year": 0, "end_year": 40, "events": [
            {"id": "fair", "title": "First Fair", "year": 12, "type": "politics", "participants": ["Mara Venn", "Old Tam"],
             "geometry": {"type": "point", "coordinates": [0, 0]}}]}]}))
    atlas_page.open_fixture_world()
    atlas_page.open_workspace("write", "dossier")
    atlas_page.open_tab("chronicle")
    page = atlas_page.page
    page.locator("#chronicle-date-views > summary").click()
    content = page.locator("#chronicle-date-content")
    # Mara is ten at the fair; Old Tam died before it, so has no age.
    expect(content.locator(".date-event-ages")).to_have_text("Mara Venn, aged 10")
    page.locator("#chronicle-date-view").select_option("lifelines")
    expect(content.locator(".date-lifelines > li")).to_have_count(2)
    content.locator("[data-lifelines-house]").select_option("Venn")
    expect(content.locator(".date-lifelines > li")).to_have_count(1)
    # Its tooltip (ui-hints moves a title into data-tip) gives her age there.
    page.wait_for_function("""() => { const dot = document.querySelector('#chronicle-date-content .lifeline-event');
      return dot && (dot.title || dot.dataset.tip) === 'First Fair, aged 10'; }""")


def test_a_tongue_page_says_a_line_in_the_tongue(atlas_page):
    folder = atlas_page.server.world_dir
    summary_path = folder / "world_summary.json"
    original = summary_path.read_text()
    summary = json.loads(original)
    summary["names"]["tongues"] = {"vahlen": {"label": "Vahlen", "hearth_names": ["Westhaven"], "loans": []}}
    summary_path.write_text(json.dumps(summary))
    try:
        atlas_page.open_fixture_world()
        atlas_page.open_workspace("write", "dossier")
        page = atlas_page.page
        open_compendium_section(page, "gazetteer")
        page.locator("#gazetteer-search").fill("Vahlen")
        page.locator('#gazetteer-results [data-gazetteer-id="tongues:vahlen"]').click()
        box = page.locator('[data-tongue-say="vahlen"]')
        box.locator("[data-tongue-say-text]").fill("We guard the road of Westhaven")
        with page.expect_response("**/tongues/say?*") as said:
            box.get_by_role("button", name="Say it").click()
        body = said.value.json()
        result = page.locator("[data-tongue-say-result]")
        spoken = result.locator(".tongue-say-line")
        expect(spoken).to_be_visible()
        # Folded Help notes can add an Explain button beside the words.
        assert spoken.evaluate("""line => {
          const prose = line.cloneNode(true);
          prose.querySelectorAll('button.hint-mark').forEach(mark => mark.remove());
          return prose.textContent;
        }""") == body["line"]
        expect(result.locator(".tongue-say-words li")).to_have_count(len(body["words"]))
        expect(result).to_contain_text("Westhaven")
        image = result.locator(".ms-tongue-figure img")
        expect(image).to_be_visible()
        page.wait_for_function("img => img.complete && img.naturalWidth > 0", arg=image.element_handle())
    finally:
        summary_path.write_text(original)


def _book(atlas_page, title, chapters):
    from world.manuscript import create_book, create_chapter
    world = atlas_page.server.world_dir
    book = f"{title} {atlas_page.viewport['name']}"
    create_book(str(world), book)
    for name, text in chapters:
        create_chapter(str(world), book, name, markdown=text)
    return world, book


def test_the_outline_draws_a_thread_from_setup_to_payoff(atlas_page):
    from world.manuscript.books import update_manuscript
    world, book = _book(atlas_page, "Threads", [
        ("Door", "The <!-- atlas:note id=n1 -->door was locked<!-- /atlas:note -->.\n"),
        ("Key", "The <!-- atlas:note id=n1 -->key turned<!-- /atlas:note -->.\n")])
    update_manuscript(str(world), {"action": "set_note", "book": book, "chapter": "Door", "note": "n1",
                                   "text": "", "thread": "Locked door", "role": "setup"})
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_workspace("write", "manuscript")
    page.locator("#manuscript-book-select").select_option(book)
    page.locator("#manuscript-title").filter(has_text="Door").wait_for()
    open_book_menu(page)
    page.locator("#manuscript-outline-toggle").click()
    page.locator("#manuscript-outline-threads").click()
    lane = page.locator(".ms-thread-lane")
    expect(lane).to_have_attribute("data-thread-state", "open")
    expect(lane).to_contain_text("Never paid off")
    page.locator("#manuscript-outline-close").click()
    # The payoff, marked from the comment on the words in chapter Key.
    page.locator("#manuscript-chapter-list").get_by_text("Key", exact=True).click()
    page.locator("#manuscript-title").filter(has_text="Key").wait_for()
    open_panel(page, "plan")
    note = page.locator('#manuscript-notes-list [data-note="n1"]')
    note.locator('[data-note-role="n1"]').select_option("payoff")
    note.locator('[data-note-thread="n1"]').fill("Locked door")
    with page.expect_response("**/manuscript") as saved:
        note.locator('[data-note-thread="n1"]').press("Tab")
    assert saved.value.ok
    open_book_menu(page)
    page.locator("#manuscript-outline-toggle").click()
    page.locator("#manuscript-outline-threads").click()
    expect(page.locator(".ms-thread-lane")).to_have_attribute("data-thread-state", "kept")
    expect(page.locator(".ms-thread-mark")).to_have_count(2)


def test_a_research_picture_opens_beside_the_chapter(atlas_page, tmp_path):
    world, book = _book(atlas_page, "Research", [("Opening", "She studied the harbour.\n")])
    picture = tmp_path / "Harbour sketch.png"
    picture.write_bytes(PNG)
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_workspace("write", "manuscript")
    page.locator("#manuscript-book-select").select_option(book)
    page.locator("#manuscript-editor-pane .manuscript-prose").filter(has_text="She studied").wait_for()
    open_panel(page, "draft")
    shelf = page.locator("#manuscript-research")
    expect(shelf).to_contain_text("No research yet")
    shelf.locator("[data-research-input]").set_input_files(str(picture))
    item = shelf.locator(".ms-research-item")
    expect(item).to_contain_text("Harbour sketch")
    assert (world / "codex" / "novels" / book / "research" / "Harbour sketch.png").read_bytes() == PNG
    item.locator("[data-research-open]").click()
    viewer = page.locator("#manuscript-research-viewer")
    expect(viewer).to_be_visible()
    expect(viewer.locator(".ms-research-picture")).to_be_visible()
    expect(page.locator("#manuscript-editor-pane")).to_be_visible()
    viewer.get_by_role("button", name="Close research").click()
    expect(viewer).to_be_hidden()

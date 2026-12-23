"""What an author types stays theirs, and stays in the world they typed it in.

Each journey here slows or refuses one save, then does what an author does
meanwhile: opens another world, starts a build, tries again.
"""
from __future__ import annotations

from compendium_helpers import open_compendium_section
from playwright.sync_api import expect
import pytest

from conftest import _build_saved_fixture
from test_lexicon_flow import _seed_vahlen_names

pytestmark = pytest.mark.e2e

FIRST_ID = "world_professionalization"
SECOND_ID = "world_stays_second"


@pytest.fixture
def second_world(isolated_library):
    from world.manager import rebuild_index

    world = _build_saved_fixture(SECOND_ID, "Second Kept World", "Second baseline")
    rebuild_index()
    return world


def _open(atlas_page, world_id):
    page = atlas_page.page
    page.evaluate("switchTab('archive')")
    page.locator(f'#archive-grid button.card-media-open[data-world-id="{world_id}"]').click()
    page.wait_for_function("id => state.activeWorldId === id", arg=world_id)
    atlas_page.wait_for_map_ready()


def _open_lexicon(atlas_page):
    atlas_page.open_workspace("write", "dossier")
    open_compendium_section(atlas_page.page, "lexicon")
    lexicon = atlas_page.page.locator("[data-lexicon]")
    expect(lexicon.locator("[data-lexicon-family]")).to_be_visible()
    return lexicon


def _build_says(page, status, generating):
    page.evaluate("""([status, generating]) => {
      state.isGenerating = generating;
      document.dispatchEvent(new CustomEvent('cartovox:build-status', { detail: { status } }));
      state.isGenerating = false;
    }""", [status, generating])


def test_a_lexicon_answer_never_lands_in_the_world_opened_since(atlas_page, second_world):
    page = atlas_page.page
    _seed_vahlen_names(atlas_page.server.data_root / "worlds" / FIRST_ID)
    _seed_vahlen_names(second_world)
    atlas_page.reload()
    _open(atlas_page, FIRST_ID)
    lexicon = _open_lexicon(atlas_page)
    held = []
    page.route(f"**/api/worlds/{FIRST_ID}/lexicon", lambda route: (
        held.append(route) if route.request.method == "PATCH" else route.continue_()))
    lexicon.locator('[data-lexicon-select="stein"]').click()
    lexicon.locator('[data-lexicon-field="meaning"]').fill("only in the first world")
    lexicon.locator('[data-lexicon-action="meaning"]').click()
    _open(atlas_page, SECOND_ID)
    lexicon = _open_lexicon(atlas_page)
    # The first world's save does not hold the second world's buttons.
    expect(lexicon.locator('[data-lexicon-action="rename-preview"]')).to_be_enabled()
    assert len(held) == 1
    with page.expect_response(f"**/api/worlds/{FIRST_ID}/lexicon"):
        held[0].continue_()
    page.wait_for_timeout(300)
    expect(lexicon.locator('[data-lexicon-row="stein"]')).to_contain_text("stone")
    expect(lexicon).not_to_contain_text("only in the first world")
    # It was saved where it was typed.
    _open(atlas_page, FIRST_ID)
    expect(_open_lexicon(atlas_page).locator('[data-lexicon-row="stein"]')).to_contain_text(
        "only in the first world")


def test_words_typed_in_the_lexicon_survive_a_refusal_and_a_build(atlas_page):
    page = atlas_page.page
    _seed_vahlen_names(atlas_page.server.data_root / "worlds" / FIRST_ID)
    atlas_page.open_fixture_world()
    lexicon = _open_lexicon(atlas_page)
    lexicon.get_by_role("button", name="Add a root").click()
    form = lexicon.locator('[data-lexicon-new="form"]')
    meaning = lexicon.locator('[data-lexicon-new="meaning"]')
    form.fill("Stein")
    meaning.fill("a meaning worth keeping")
    lexicon.get_by_role("button", name="Add root", exact=True).click()
    expect(lexicon.locator(".lexicon-status")).to_contain_text("already a root of this tongue")
    expect(form).to_have_value("Stein")
    expect(meaning).to_have_value("a meaning worth keeping")
    atlas_page.failures.console_errors.clear()

    form.fill("vora")
    rename = lexicon.locator('[data-lexicon-action="rename-preview"]')
    _build_says(page, "running", True)
    expect(rename).to_be_disabled()
    expect(form).to_have_value("vora")
    expect(form).to_be_focused()
    # A build's last word comes while the app is still putting it away.
    _build_says(page, "completed", True)
    expect(rename).to_be_enabled()
    expect(form).to_have_value("vora")
    lexicon.get_by_role("button", name="Add root", exact=True).click()
    expect(lexicon.locator(".lexicon-status")).to_contain_text("Vora added to Vahlen")
    expect(lexicon.locator('[data-lexicon-row="vora"]')).to_contain_text("a meaning worth keeping")


def test_a_lexicon_that_cannot_be_read_says_so_once_and_tries_again(atlas_page):
    page = atlas_page.page
    _seed_vahlen_names(atlas_page.server.data_root / "worlds" / FIRST_ID)
    atlas_page.open_fixture_world()
    asked = []

    def refuse(route):
        asked.append(route.request.url)
        route.fulfill(status=503, json={"error": "The lexicon file is damaged."})

    page.route("**/lexicon", refuse)
    atlas_page.open_workspace("write", "dossier")
    open_compendium_section(page, "lexicon")
    expect(page.locator("#dossier-content")).to_contain_text("The lexicon file is damaged.")
    page.wait_for_timeout(400)
    assert len(asked) == 1
    page.unroute("**/lexicon", refuse)
    page.locator('[data-lexicon-action="reload"]').click()
    expect(page.locator('[data-lexicon-row="stein"]')).to_be_visible()
    atlas_page.failures.console_errors.clear()


def _book(atlas_page, title, text):
    page = atlas_page.page
    for body in ({"action": "create_book", "title": title},
                 {"action": "create_chapter", "book": title, "title": f"{title} opening", "markdown": text}):
        page.evaluate("""async ([url, body]) => {
          const answer = await fetch(url, {method: 'PATCH', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});
          if (!answer.ok) throw Error(await answer.text());
        }""", [f"/api/worlds/{FIRST_ID}/manuscript", body])


def _days(atlas_page, title):
    books = atlas_page.page.request.get(
        f"{atlas_page.server.url.rstrip("/")}/api/worlds/{FIRST_ID}/manuscript").json()["books"]
    return list(next(row for row in books if row["title"] == title)["goals"].get("log", {}).values())


def test_words_count_for_the_book_they_were_written_in(atlas_page):
    page = atlas_page.page
    _book(atlas_page, "Tally One", "The tide came in.\n")
    _book(atlas_page, "Tally Two", "The hills were dry.\n")
    atlas_page.open_fixture_world()
    atlas_page.open_workspace("write", "manuscript")
    page.locator("#manuscript-book-select").select_option("Tally One")
    prose = page.locator("#manuscript-editor-pane .manuscript-prose")
    expect(prose).to_contain_text("The tide came in.")
    prose.click()
    page.keyboard.press("End")
    page.keyboard.type(" Nobody had told the harbour")
    page.locator("#manuscript-book-select").select_option("Tally Two")
    expect(prose).to_contain_text("The hills were dry.")
    assert _days(atlas_page, "Tally One") == [5]
    prose.click()
    page.keyboard.press("End")
    page.keyboard.type(" Rain fell")
    page.locator("#manuscript-book-select").select_option("Tally One")
    expect(prose).to_contain_text("Nobody had told the harbour")
    assert _days(atlas_page, "Tally Two") == [2]
    assert _days(atlas_page, "Tally One") == [5]


def test_a_search_left_behind_does_not_go_on_in_the_next_book(atlas_page):
    page = atlas_page.page
    _book(atlas_page, "Search One", "The tide came in.\n")
    _book(atlas_page, "Search Two", "The hills were dry.\n")
    atlas_page.open_fixture_world()
    atlas_page.open_workspace("write", "manuscript")
    page.locator("#manuscript-book-select").select_option("Search One")
    prose = page.locator("#manuscript-editor-pane .manuscript-prose")
    expect(prose).to_contain_text("The tide came in.")
    prose.click()
    page.keyboard.press("ControlOrMeta+F")
    held = []
    page.route("**/manuscript/search?**", lambda route: held.append(route))
    page.locator("#manuscript-find-scope").select_option("book")
    page.locator("#manuscript-book-search").fill("tide")
    summary = page.locator("#manuscript-search-summary")
    expect(summary).to_have_text("Searching…")
    page.locator("#manuscript-book-select").select_option("Search Two")
    expect(prose).to_contain_text("The hills were dry.")
    for route in held:
        route.continue_()
    page.unroute("**/manuscript/search?**")
    expect(summary).to_have_text("")


def test_the_website_dialog_never_offers_another_worlds_file(atlas_page, second_world):
    page = atlas_page.page
    atlas_page.reload()
    _open(atlas_page, FIRST_ID)
    page.route("**/web-exports", lambda route: route.fulfill(json={"export_id": "webexport_kept"}))
    page.route("**/api/generate/status?world_id=webexport_kept", lambda route: route.fulfill(json={
        "status": "completed", "outputs": {"web_export": {"name": "first.zip", "url": "/kept/first.zip"}}}))
    page.route("**/kept/first.zip", lambda route: route.fulfill(
        body=b"zip", headers={"Content-Disposition": "attachment; filename=first.zip"}))
    dialog = page.locator("#world-website-dialog")
    link = page.locator("#world-website-file")
    page.evaluate("document.getElementById('btn-dl-world-website').click()")
    expect(dialog).to_be_visible()
    with page.expect_download():
        page.locator("#world-website-download").click()
    expect(link).to_have_text("Download first.zip")
    page.locator("#world-website-close").click()
    # The same world may save its finished file again.
    page.evaluate("document.getElementById('btn-dl-world-website').click()")
    expect(link).to_be_visible()
    page.locator("#world-website-close").click()
    _open(atlas_page, SECOND_ID)
    page.evaluate("document.getElementById('btn-dl-world-website').click()")
    expect(dialog).to_be_visible()
    expect(link).to_be_hidden()


def test_the_time_strip_tells_only_the_open_worlds_history(atlas_page, second_world):
    """Read again at each opening, a slow answer was added to the next one's:
    the Chronicle twice, or another world's in this one."""
    page = atlas_page.page
    _open(atlas_page, FIRST_ID)
    held = []
    page.route(f"**/api/worlds/{FIRST_ID}/historical-map", lambda route: held.append(route))
    button = page.locator("#btn-map-timeline")
    button.evaluate("node => node.click()")
    page.wait_for_function("() => document.querySelector('.map-timeline-title')?.textContent")
    _open(atlas_page, SECOND_ID)
    lanes = page.locator(".map-timeline-lane option")
    second = {"title": "A history of the second world", "eras": [
        {"id": "only", "title": "The second world's era", "year_label": "Years 0-9", "events": []}]}
    page.route(f"**/api/worlds/{SECOND_ID}/historical-map", lambda route: route.fulfill(json=second))
    if page.locator(".map-timeline").is_visible():
        page.locator(".map-timeline-close").evaluate("node => node.click()")
    button.evaluate("node => node.click()")
    assert len(held) == 1
    with page.expect_response(f"**/api/worlds/{FIRST_ID}/historical-map"):
        held[0].fulfill(json={"eras": [{"id": "old", "title": "The first world's era",
                                        "year_label": "Years 0-9", "events": []}]})
    expect(page.locator(".map-timeline-title")).to_have_text("The second world's era")
    page.wait_for_timeout(300)
    # Opened again, the strip still has the one history it read.
    page.locator(".map-timeline-close").evaluate("node => node.click()")
    page.evaluate("""() => { const b = document.getElementById('btn-map-timeline');
      b.click(); document.querySelector('.map-timeline-close').click(); b.click(); }""")
    expect(page.locator(".map-timeline-title")).to_have_text("The second world's era")
    page.wait_for_timeout(300)
    expect(lanes).to_have_count(1)

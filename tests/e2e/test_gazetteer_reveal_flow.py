"""A name clicked in the Codex gazetteer brings its dossier into sight.

The desktop app reported: "While in Codex, in Gazetteer section, while
clicking on any name, it doesn't scroll down to show its information."
With a group chosen the result list stays above the dossier, and in a real
world that list is forty names deep, so the dossier opened below the fold
and the keyboard focus fell to the page body. These journeys hold every
way in: the result list, the search, a chip at the foot of a dossier, a
vault page, and Back to the index.

The fixture world names nine things. A world of a few hundred is simulated
by answering the index with extra settlements, each of which reads as the
fixture's own Eastmere dossier under its new name.
"""
import json
import re
from urllib.parse import quote

from compendium_helpers import open_compendium_section
import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e

EXTRA = 120


def _many_places(page):
    """Serve the fixture's index with EXTRA more settlements in it."""
    eastmere = {}

    def index(route):
        response = route.fetch()
        body = response.json()
        eastmere["id"] = next(row["id"] for row in body["entries"] if row["name"] == "Eastmere")
        body["entries"] += [{
            "id": f"cities:X{n}", "kind": "cities", "kind_label": "Settlement", "group": "places",
            "name": f"Harbour {n:03d}", "subtitle": "Village · Eastmark", "rank": 50 + n, "search": "",
        } for n in range(EXTRA)]
        route.fulfill(response=response, body=json.dumps(body))

    def entry(route):
        # Every synthetic place reads as Eastmere's dossier under its own name.
        number = int(re.search(r"id=cities%3AX(\d+)", route.request.url).group(1))
        real = route.request.url.split("?")[0] + "?id=" + quote(eastmere["id"])
        response = route.fetch(url=real)
        body = response.json()
        body["id"] = f"cities:X{number}"
        body["name"] = f"Harbour {number:03d}"
        route.fulfill(response=response, body=json.dumps(body))

    page.route(re.compile(r"/api/worlds/[^/]+/gazetteer$"), index)
    page.route(re.compile(r"/api/worlds/[^/]+/gazetteer/entry\?id=cities%3AX\d+"), entry)


def _open_gazetteer(atlas_page, *, many=False):
    page = atlas_page.page
    if many:
        _many_places(page)
    atlas_page.open_fixture_world()
    atlas_page.open_workspace("write", "dossier")
    open_compendium_section(page, "gazetteer")
    page.locator("#gazetteer-results [data-gazetteer-id]").first.wait_for()
    return page


def _heading(page):
    return page.locator(".gazetteer-article header h3")


def _assert_revealed(page, name):
    heading = _heading(page)
    expect(heading).to_have_text(name)
    # Smooth scrolling takes a moment; the assertion retries until it lands.
    expect(heading).to_be_in_viewport()
    expect(heading).to_be_focused()
    # The Codex column scrolls, never the window behind the app.
    assert page.evaluate("window.scrollY") == 0


def _scroll_box_to_bottom(page):
    page.evaluate("""() => {
      const heading = document.querySelector('.gazetteer-article header h3');
      const box = window.AtlasGazetteer.scrollParent(heading, window);
      box.scrollTop = box.scrollHeight;
    }""")


def _places(page):
    page.locator("#gazetteer-groups [data-gazetteer-group='places']").click()
    rows = page.locator("#gazetteer-results [data-gazetteer-id]")
    expect(rows).to_have_count(40)
    return rows


def test_a_name_deep_in_a_long_list_opens_its_dossier_in_sight(atlas_page):
    page = _open_gazetteer(atlas_page, many=True)
    last = _places(page).last
    name = last.locator(".manuscript-link-title").inner_text()
    last.scroll_into_view_if_needed()
    last.click()
    _assert_revealed(page, name)
    # The list the author chose from is still there above the dossier.
    expect(page.locator("#gazetteer-results [data-gazetteer-id]")).to_have_count(40)


def test_a_name_at_the_top_of_a_long_list_opens_its_dossier_in_sight(atlas_page):
    page = _open_gazetteer(atlas_page, many=True)
    first = _places(page).first
    name = first.locator(".manuscript-link-title").inner_text()
    first.click()
    _assert_revealed(page, name)


def test_a_search_result_opens_in_sight_and_back_returns_to_it(atlas_page):
    page = _open_gazetteer(atlas_page, many=True)
    page.locator("#gazetteer-search").fill("Harbour 07")
    page.locator("#gazetteer-results [data-gazetteer-id]", has_text="Harbour 077").click()
    _assert_revealed(page, "Harbour 077")
    page.locator("#gazetteer-more-button").click()
    page.get_by_role("menuitem", name="Back to the index").click()
    focused = page.locator(":focus")
    expect(focused).to_be_in_viewport()
    assert page.evaluate("document.activeElement.id") == "gazetteer-search"


def test_back_to_the_index_returns_to_the_entry_left(atlas_page):
    page = _open_gazetteer(atlas_page, many=True)
    rows = _places(page)
    rows.nth(30).click()
    name = _heading(page).inner_text()
    _assert_revealed(page, name)
    page.locator("#gazetteer-more-button").click()
    page.get_by_role("menuitem", name="Back to the index").click()
    focused = page.locator(":focus")
    expect(focused).to_have_attribute("data-gazetteer-id", re.compile(r"cities:"))
    expect(focused).to_contain_text(name)
    expect(focused).to_be_in_viewport()


def test_a_chip_at_the_foot_of_a_dossier_opens_the_next_one_in_sight(atlas_page):
    page = _open_gazetteer(atlas_page)
    page.locator("#gazetteer-groups [data-gazetteer-group='places']").click()
    page.locator("#gazetteer-results [data-gazetteer-id]", has_text="Eastmere").click()
    _assert_revealed(page, "Eastmere")
    # Read to the end of the dossier, then follow the last chip there.
    _scroll_box_to_bottom(page)
    page.locator(".gazetteer-article .manuscript-dossier [data-gazetteer-id]").last.click()
    expect(_heading(page)).not_to_have_text("Eastmere")
    expect(_heading(page)).to_be_in_viewport()
    expect(_heading(page)).to_be_focused()


def test_revealing_respects_reduced_motion(atlas_page):
    page = atlas_page.page
    page.emulate_media(reduced_motion="reduce")
    _open_gazetteer(atlas_page, many=True)
    last = _places(page).last
    page.evaluate("""() => { window.__scrollBehaviours = [];
      const original = Element.prototype.scrollTo;
      Element.prototype.scrollTo = function (options) {
        window.__scrollBehaviours.push(options && options.behavior);
        return original.apply(this, arguments);
      }; }""")
    last.scroll_into_view_if_needed()
    last.click()
    expect(_heading(page)).to_be_in_viewport()
    behaviours = page.evaluate("window.__scrollBehaviours")
    # With less motion the jump is immediate rather than a glide.
    assert behaviours and set(behaviours) == {"auto"}


# The Manuscript's world panel shows the same dossiers beside the chapter,
# under the same kind of result list, in its own scrolling side panel.

def _manuscript_world_panel(atlas_page):
    from e2e.browser_helpers import _remove_manuscript_fixture, _submit_text, open_manage_books, open_manuscript_panel as open_panel

    page = atlas_page.page
    book = f"Reveal {atlas_page.viewport['name']}"
    _remove_manuscript_fixture(atlas_page, book)
    _many_places(page)
    atlas_page.open_fixture_world()
    atlas_page.open_workspace("write", "manuscript")
    open_manage_books(page)
    page.locator("#manuscript-new-book").click()
    _submit_text(page, "Create book", book)
    page.locator("#manuscript-new-chapter").click()
    _submit_text(page, "Create chapter", "The harbours")
    open_panel(page, "world")
    page.locator("#manuscript-side-groups [data-group='places']").click()
    rows = page.locator("#manuscript-side-results [data-gazetteer-id]")
    expect(rows).to_have_count(30)
    return page, rows, book


def _side_heading(page):
    return page.locator("#manuscript-side-title")


def _assert_side_revealed(page, name):
    heading = _side_heading(page)
    expect(heading).to_have_text(name)
    expect(heading).to_be_in_viewport()
    expect(heading).to_be_focused()
    # Not tucked under the panel's sticky top bar either.
    page.wait_for_function("""async () => {
      const panel = document.getElementById('manuscript-side');
      const start = panel.scrollTop;
      for (let frame = 0; frame < 3; frame++) {
        await new Promise(requestAnimationFrame);
        if (Math.abs(panel.scrollTop - start) > 1) return false;
      }
      const title = document.getElementById('manuscript-side-title').getBoundingClientRect();
      const bar = panel.querySelector('.manuscript-side-top').getBoundingClientRect();
      return title.top >= bar.bottom - 1 && title.bottom <= panel.getBoundingClientRect().bottom + 1;
    }""", timeout=5000)
    assert page.evaluate("window.scrollY") == 0


def test_the_manuscript_world_panel_opens_a_dossier_in_sight(atlas_page):
    from e2e.browser_helpers import _remove_manuscript_fixture

    page, rows, book = _manuscript_world_panel(atlas_page)
    try:
        for index in (0, 29):
            row = rows.nth(index)
            name = row.locator(".manuscript-link-title").inner_text()
            row.scroll_into_view_if_needed()
            row.click()
            _assert_side_revealed(page, name)
        # A chip at the foot of that dossier opens the next one in sight too.
        page.evaluate("""() => { const side = document.getElementById('manuscript-side');
          side.scrollTop = side.scrollHeight; }""")
        chip = page.locator("#manuscript-side-dossier [data-gazetteer-id]").last
        previous = _side_heading(page).inner_text()
        chip.click()
        expect(_side_heading(page)).not_to_have_text(previous)
        _assert_side_revealed(page, _side_heading(page).inner_text())
    finally:
        _remove_manuscript_fixture(atlas_page, book)

"""The arrows walk the Library shelf from one card's picture to the next."""
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[1] / "web"


@pytest.fixture
def shelf(playwright_browser):
    page = playwright_browser.new_page(viewport={"width": 1000, "height": 800})
    page.set_content("""<!doctype html><html><body>
      <ul id="trash-list"></ul>
      <div id="archive-grid" style="display:grid;grid-template-columns:repeat(3, 300px);gap:10px"></div>
    </body></html>""")
    for name in ("shared-helpers.js", "formatting.js", "manuscript-design.js", "library.js"):
        page.add_script_tag(content=(WEB / name).read_text(encoding="utf-8"))
    page.evaluate("""() => {
      const worlds = ['A', 'B', 'C', 'D', 'E'].map((name, index) => ({
        id: `w${index}`, name, project_status: 'committed', stats: {}, updated_at: 1700000000 - index}));
      const controller = AtlasLibrary.create({
        document, state: {savedWorlds: worlds},
        elements: {archiveGrid: document.getElementById('archive-grid')},
        fetch: () => Promise.resolve({ok: true, json: () => ({})}),
        value: value => String(value), displayUnit: (_kind, value) => String(value),
      });
      controller.init();
      controller.render(worlds);
    }""")
    try:
        yield page
    finally:
        page.close()


def focused(page):
    return page.evaluate("document.activeElement.closest('.world-card').querySelector('.card-title').textContent.trim()")


def test_the_arrows_walk_the_shelf(shelf):
    shelf.locator(".card-media-open").first.focus()
    shelf.keyboard.press("ArrowRight")
    assert focused(shelf).startswith("B")
    shelf.keyboard.press("ArrowDown")
    assert focused(shelf).startswith("E")
    shelf.keyboard.press("ArrowUp")
    assert focused(shelf).startswith("B")
    shelf.keyboard.press("End")
    assert focused(shelf).startswith("E")
    shelf.keyboard.press("Home")
    assert focused(shelf).startswith("A")
    # Nothing to the left of the first world: focus stays where it is.
    shelf.keyboard.press("ArrowLeft")
    assert focused(shelf).startswith("A")

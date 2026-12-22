"""The Lexicon's pinned search bar hides everything that scrolls under it.

A tester saw the table's header row flash above the pinned bar while the
Lexicon scrolled: the Compendium page keeps a padding band above its
content, the bar pinned below that band, and rows slid through the gap.
Nothing may show above or through the bar, at both window sizes, in both
colour schemes, in English and in German at 125% text, for a built-in
tongue and for Enochian.
"""
from pathlib import Path

from compendium_helpers import open_compendium_section
from test_lexicon_flow import WORLD_ID, _seed_vahlen_names
import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e

SHOTS = Path("out/e2e-shots/lexicon-pinned-bar")

# Every point between the scrolling page's top edge and the bar's bottom
# edge must land on the bar (or the page itself, never a row beneath it);
# the pinned detail pane starts below the bar.
LEAKS = """() => {
  const page = document.getElementById('dossier-content');
  const bar = page.querySelector('.lexicon-bar');
  const lexicon = page.querySelector('[data-lexicon]');
  const box = page.getBoundingClientRect();
  const pinned = bar.getBoundingClientRect();
  const sticky = getComputedStyle(bar).position === 'sticky';
  // Pinned: the bar sits lower than its place in the flow, which is just
  // below what precedes it (and that one's bottom margin).
  const before = bar.previousElementSibling;
  const flow = before.getBoundingClientRect().bottom + parseFloat(getComputedStyle(before).marginBottom);
  const stuck = sticky && pinned.top > flow + 1;
  const result = { sticky, stuck, gap: Math.round(pinned.top - box.top), leaks: [], detail: null };
  if (!stuck) return result;
  const leaks = [];
  for (let y = box.top + 1; y < pinned.bottom - 1; y += 2) {
    for (const fx of [0.1, 0.3, 0.5, 0.7, 0.9]) {
      const x = pinned.left + pinned.width * fx;
      const hit = document.elementFromPoint(x, y);
      if (!hit || bar.contains(hit) || hit === page) continue;
      if (lexicon.contains(hit) && hit !== lexicon) {
        leaks.push(`${Math.round(y - box.top)}px: ${hit.tagName.toLowerCase()}.${hit.className}`);
      }
    }
  }
  result.leaks = [...new Set(leaks)].slice(0, 8);
  // A pinned detail pane (not yet pushed up by the end of its column).
  const detail = lexicon.querySelector('.lexicon-detail');
  const column = detail && detail.parentElement.getBoundingClientRect();
  const pane = detail && detail.getBoundingClientRect();
  if (detail && getComputedStyle(detail).position === 'sticky' && pane.bottom < column.bottom - 1) {
    result.detail = Math.round(pane.top - pinned.bottom);
  }
  return result;
}"""


# The search field's hint must fit the room inside the field.
HINT_ROOM = """() => {
  const field = document.querySelector('[data-lexicon-search]');
  const style = getComputedStyle(field);
  const pen = document.createElement('canvas').getContext('2d');
  pen.font = `${style.fontWeight} ${style.fontSize} ${style.fontFamily}`;
  return field.clientWidth - parseFloat(style.paddingLeft) - parseFloat(style.paddingRight)
    - pen.measureText(field.placeholder).width;
}"""


def _scroll_through(page, label):
    assert page.evaluate(HINT_ROOM) >= 0, f"{label}: the search hint is cut"
    scroller = page.locator("#dossier-content")
    total = scroller.evaluate("el => el.scrollHeight - el.clientHeight")
    assert total > 200, "the Lexicon must be long enough to scroll"
    seen = []
    for step in (37, 120, 333, 611, total // 2, total - 5):
        scroller.evaluate("(el, y) => { el.scrollTop = y; }", min(step, total))
        page.wait_for_timeout(60)
        result = page.evaluate(LEAKS)
        seen.append(result)
        if not result["stuck"]:
            continue
        assert not result["leaks"], f"{label} at {step}px: {result}"
        assert result["gap"] <= 1, f"{label}: the bar pins {result['gap']}px below the page top"
        if result["detail"] is not None:
            assert result["detail"] >= 0, f"{label} at {step}px: the detail pane slides under the bar {result}"
    if seen[0]["sticky"]:
        assert sum(1 for row in seen if row["stuck"]) >= 4, seen
    else:
        # Narrower than the table's words the bar is not pinned on purpose
        # (its wrapped rows would hold half a short window): nothing can
        # scroll above it, and the table reads as entries without a header.
        assert not page.locator(".lexicon-table thead").is_visible()
    SHOTS.mkdir(parents=True, exist_ok=True)
    page.locator("#tab-dossier").screenshot(path=str(SHOTS / f"{label}.png"))
    return seen


def _open_lexicon(atlas_page):
    page = atlas_page.page
    if page.viewport_size["width"] == 1440:
        page.set_viewport_size({"width": 1440, "height": 900})
    _seed_vahlen_names(atlas_page.server.data_root / "worlds" / WORLD_ID)
    atlas_page.open_fixture_world()
    atlas_page.open_workspace("write", "dossier")
    open_compendium_section(page, "lexicon")
    lexicon = page.locator("[data-lexicon]")
    used = lexicon.locator("[data-lexicon-used]")
    if used.is_checked():
        used.uncheck()
    expect(lexicon.locator(".lexicon-table tbody tr").first).to_be_visible()
    return lexicon


def _add_enochian(page, lexicon):
    button = lexicon.locator('[data-lexicon-shipped="enochian"]')
    expect(button).to_be_visible()
    button.click()
    expect(lexicon.locator(".lexicon-tongue-head h2")).to_contain_text("Enochian", timeout=20_000)


@pytest.mark.viewports("desktop", "minimum", reason="1440x900 and 960x640")
@pytest.mark.parametrize("theme", ["light", "dark"])
def test_nothing_scrolls_above_or_through_the_pinned_search(atlas_page, theme):
    page = atlas_page.page
    atlas_page.set_theme(theme)
    lexicon = _open_lexicon(atlas_page)
    viewport = page.viewport_size["width"]
    _scroll_through(page, f"builtin-{theme}-{viewport}")
    _add_enochian(page, lexicon)
    _scroll_through(page, f"enochian-{theme}-{viewport}")


@pytest.mark.viewports("desktop", "minimum", reason="1440x900 and 960x640")
def test_german_at_125_percent_keeps_the_bar_whole(atlas_page):
    page = atlas_page.page
    page.evaluate("atlasAppSettings.set({appearance: {language: 'de', textScale: 1.25}})")
    atlas_page.reload()
    page.wait_for_function("document.documentElement.lang === 'de'")
    lexicon = _open_lexicon(atlas_page)
    viewport = page.viewport_size["width"]
    _scroll_through(page, f"builtin-de125-{viewport}")
    _add_enochian(page, lexicon)
    _scroll_through(page, f"enochian-de125-{viewport}")

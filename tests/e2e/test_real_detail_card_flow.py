"""The offer of real detail ("Magnified: one cell is 251 px") fits its words.

Docked at the map's right edge it took the whole column: a sentence and a
button in a 300 x 609 px slab at 1440 x 900. It is as tall as its content.
"""
from pathlib import Path

import pytest

from tests.e2e.map_shell import tick
from tests.e2e.test_map_zoom_seamless_flow import CENTRE

pytestmark = pytest.mark.e2e
SHOTS = Path("out/e2e-shots/real-detail")

CARD = """() => {
  const card = document.querySelector('.map-real-detail'), box = card.getBoundingClientRect();
  const view = document.getElementById('map-viewport').getBoundingClientRect();
  const kids = [...card.children].filter(k => k.getClientRects().length).map(k => k.getBoundingClientRect());
  const rows = [...card.querySelectorAll('.map-instrument-heading, .map-real-detail-show')]
    .filter(k => k.getClientRects().length).map(k => k.getBoundingClientRect());
  const show = card.querySelector('.map-real-detail-show');
  const text = document.createRange(); text.selectNodeContents(show);
  const words = text.getBoundingClientRect(), key = show.getBoundingClientRect();
  return { air: show.hidden ? 4 : Math.min(words.top - key.top, key.bottom - words.bottom), height: box.height, words: rows.at(-1).bottom - rows[0].top, dock: card.dataset.panelDock,
    top: rows[0].top - box.top, foot: box.bottom - rows.at(-1).bottom,
    inside: kids.every(r => r.left >= box.left - 1 && r.right <= box.right + 1
      && r.top >= box.top - 1 && r.bottom <= box.bottom + 1),
    seen: box.left >= view.left && box.right <= view.right && box.bottom <= view.bottom,
    clipped: card.scrollHeight > card.clientHeight + 1 || card.scrollWidth > card.clientWidth + 1 };
}"""


@pytest.mark.viewports("desktop", "minimum", reason="1440x900 and 960x640")
@pytest.mark.parametrize("language,scale", [("en", 1), ("de", 1.25)])
def test_the_magnified_card_is_as_tall_as_its_words(atlas_page, language, scale):
    page = atlas_page.page
    if page.viewport_size["width"] == 1440:
        page.set_viewport_size({"width": 1440, "height": 900})
    page.evaluate("([l, s]) => atlasAppSettings.set({appearance: {language: l, textScale: s}})",
                  [language, scale])
    atlas_page.reload()
    page.wait_for_function("l => document.documentElement.lang === l", arg=language)
    atlas_page.failures.ignore_navigation_aborts = True
    atlas_page.open_fixture_world()
    tick(page, "#map-sharpen-zoom", False)
    page.evaluate("() => selectMapView('biomes')")
    atlas_page.wait_for_map_ready()
    SHOTS.mkdir(parents=True, exist_ok=True)
    # Too wide for one window (words only), then close enough for the button.
    for zoom, button in ((5, False), (9, True)):
        page.evaluate(CENTRE, [0.42, 0.45, zoom])
        page.wait_for_function("""button => {
          const card = document.querySelector('.map-real-detail');
          const show = card?.querySelector('.map-real-detail-show');
          return card && !card.hidden && card.dataset.panelDock && !show.hidden === button;
        }""", arg=button, timeout=30_000)
        page.wait_for_timeout(200)
        # What the map is waiting for stands below the two-row task rail.
        covered = page.evaluate("""() => {
          const note = document.getElementById('map-tile-progress');
          if (!note || note.hidden) return null;
          return document.getElementById('world-task-rail').getBoundingClientRect().bottom
            - note.getBoundingClientRect().top;
        }""")
        assert covered is None or covered <= 0, f"the task rail covers {covered}px of the progress note"
        card = page.evaluate(CARD)
        page.screenshot(path=str(SHOTS / f"{language}-{page.viewport_size['width']}-{zoom}.png"))
        assert card["dock"] == "right" and card["inside"] and card["seen"] and not card["clipped"], card
        assert card["top"] <= 12 and card["foot"] <= 12, card
        assert card["air"] >= 3, card
        assert card["height"] <= card["words"] + 24, card

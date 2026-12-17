"""The Tree canopy view on a continent map (FK-7).

On a Sketch world's smallest continent, Map appearance's Tree canopy fold
shows the view; close up its tiles are drawn, a new opacity asks for new
tiles and the map redraws in them, the fold's words fit at desktop and at
960x640, pressing the button again goes back to the view before, and the
saved world is untouched.
"""
import hashlib

import pytest
from playwright.sync_api import expect

from tests.e2e.test_continent_map_flow import WORLD_NAME, _build_world, _nothing_clipped

pytestmark = pytest.mark.e2e

SETTLED = """view => {
  const stage = document.getElementById('continent-stage');
  return stage && !stage.hidden && stage.dataset.view === view
    && stage.getAttribute('aria-busy') === 'false' && !stage.hasAttribute('data-flying');
}"""

# A sum of the map canvas's pixels on a grid: changes when the map redraws.
CANVAS_SUM = """() => {
  const canvas = document.getElementById('continent-canvas');
  const ctx = canvas.getContext('2d');
  let sum = 0;
  for (let y = 0; y < 32; y += 1) {
    for (let x = 0; x < 32; x += 1) {
      const px = ctx.getImageData(Math.floor((x + 0.5) * canvas.width / 32),
        Math.floor((y + 0.5) * canvas.height / 32), 1, 1).data;
      sum += px[0] * 3 + px[1] * 5 + px[2] * 7;
    }
  }
  return sum;
}"""


def _settled(page, view):
    page.wait_for_function(SETTLED, arg=view, timeout=180_000)


def _in_window(page, selector):
    return page.evaluate("""selector => {
      const box = document.querySelector(selector).getBoundingClientRect();
      return box.width > 0 && box.left >= 0 && box.top >= 0
        && box.right <= innerWidth && box.bottom <= innerHeight;
    }""", selector)


@pytest.mark.viewports('desktop', 'minimum', reason='the fold and its slider must fit at 960x640')
def test_the_tree_canopy_is_shown_and_a_new_opacity_redraws_the_map(atlas_page):
    from world import continent_generation as gen
    from world import continents as cn
    page = atlas_page.page
    world_dir = _build_world()
    rows = cn.analyse(str(world_dir))["continents"]
    number = min(rows, key=lambda c: c["frames"]["standard"].frame.w
                 * c["frames"]["standard"].frame.h)["number"]
    if cn.continent_record(str(world_dir), number).get("status") != "generated":
        gen.generate(str(world_dir), number, workers=1)
    archive = world_dir / "world_data.npz"
    before = hashlib.sha256(archive.read_bytes()).hexdigest()

    atlas_page.reload()
    page.get_by_role("button", name=f"Open {WORLD_NAME}", exact=True).click()
    page.locator("#tab-studio.active").wait_for(state="visible", timeout=240_000)
    atlas_page.wait_for_map_ready()
    page.evaluate("() => localStorage.removeItem('cartovox.submapLook')")
    assert page.evaluate("n => AtlasContinentMaps.instance.openContinent(n)", number)
    _settled(page, "relief")

    # Map appearance › Tree canopy: the way in and the opacity, all in view.
    page.locator("#map-view-menu > summary").click()
    fold = page.locator("#continent-canopy")
    fold.locator("summary").click()
    show = page.locator("#continent-canopy-show")
    show.scroll_into_view_if_needed()
    expect(show).to_be_visible()
    expect(show).to_have_attribute("aria-pressed", "false")
    expect(page.locator("#continent-canopy-value")).to_have_text("70%")
    _nothing_clipped(page, "#continent-canopy")
    page.locator("#continent-canopy-opacity").scroll_into_view_if_needed()
    assert _in_window(page, "#continent-canopy-opacity")
    assert _in_window(page, "#continent-canopy-show")

    answers = []
    # The view's tiles (its key, &kind=key, reads no opacity).
    page.on("response", lambda r: answers.append((r.url, r.status))
            if "continent-tile" in r.url and "view=tree_canopy" in r.url
            and "kind=" not in r.url else None)
    show.click()
    _settled(page, "tree_canopy")
    expect(show).to_have_attribute("aria-pressed", "true")
    expect(page.locator("#active-map-view-title")).to_have_text("Tree canopy")

    # Close up, where the crowns are drawn.
    info = page.evaluate("""n => fetch(`/api/worlds/${state.activeWorldId}/continent-map?number=${n}`)
      .then(r => r.json())""", number)
    deepest = info["base_pixels_per_cell"] * 2 ** info["max_level"]
    page.evaluate("s => AtlasContinentMaps.instance.flyTo(0.5, 0.5, s, 1)", deepest)
    _settled(page, "tree_canopy")
    assert answers and all(status == 200 for _url, status in answers), answers
    assert all("co=70" in url for url, _status in answers)
    drawn = page.evaluate(CANVAS_SUM)

    # A fainter canopy: new tiles at 30%, and the map redraws in them.
    with page.expect_response(lambda r: "view=tree_canopy" in r.url and "co=30" in r.url,
                              timeout=120_000) as fainter:
        page.locator("#continent-canopy-opacity").evaluate("""node => {
          node.value = '30';
          node.dispatchEvent(new Event('input', { bubbles: true }));
        }""")
    assert fainter.value.status == 200
    expect(page.locator("#continent-canopy-value")).to_have_text("30%")
    _settled(page, "tree_canopy")
    page.wait_for_function(f"() => ({CANVAS_SUM})() !== {drawn}", timeout=60_000)
    assert page.evaluate("() => JSON.parse(localStorage.getItem('cartovox.submapLook')).canopy") == 30

    # Pressed again, the view before it.
    show.scroll_into_view_if_needed()
    show.click()
    _settled(page, "relief")
    expect(show).to_have_attribute("aria-pressed", "false")
    assert hashlib.sha256(archive.read_bytes()).hexdigest() == before

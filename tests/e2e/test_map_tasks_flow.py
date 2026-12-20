"""Maps by question, and the next step from a large rainfall residual.

Two author paths from the 22 October 2026 experience audit, at every width:

* The layer browser holds about a hundred views. An author asking "what does
  the climate do" opens Maps by question, picks Climate & seasons, reads a
  line on each of its views and opens one, and the full list below still
  holds every view.
* "Explain this cell" on a cell watered mostly by recycled moisture says so
  in plain words and links the moisture provenance map, which opens on the
  recycled share.
"""
from __future__ import annotations

import numpy as np
import pytest
import re
from playwright.sync_api import expect

from clipped_text import format_rows, scan


pytestmark = pytest.mark.e2e

#: A wet inland patch on the fixture's continent, watered by recycling: its
#: rain is far above what latitude, wind fetch and terrain explain.
PATCH = (slice(14, 18), slice(9, 14))
CELL = (15, 11)


def _wait_until_in_view(page, selector: str) -> None:
    """The row settles in view (the library scrolls to it smoothly)."""
    page.wait_for_function('''selector => {
      const el = document.querySelector(selector);
      if (!el) return false;
      const r = el.getBoundingClientRect();
      return r.width > 0 && r.left >= 0 && r.right <= innerWidth
        && r.top >= 0 && r.bottom <= innerHeight
        && el.contains(document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2));
    }''', arg=selector, timeout=5_000)


def _not_clipped(page, within: str) -> None:
    rows = [row for row in scan(page)
            if page.locator(row["selector"]).first.evaluate(
                "(el, within) => Boolean(el.closest(within))", within)]
    assert not rows, "Clipped text:\n" + format_rows(rows)


def _recycled_rain(world_dir) -> tuple[float, float]:
    """Give the fixture saved moisture tracers and a wet recycled patch."""
    path = world_dir / "world_data.npz"
    with np.load(path, allow_pickle=False) as saved:
        fields = {key: saved[key] for key in saved.files}
    land = fields["land"]
    rain = fields["precip_annual"].astype(np.float32).copy()
    rain[PATCH] = 3000.0
    recycled = np.where(land, 0.7 * rain, 0.0).astype(np.float32)
    fields.update(
        precip_annual=rain,
        precip_recycled_source_mm=recycled,
        precip_unresolved_source_mm=np.zeros_like(rain),
        precip_ocean_source_mm=(rain - recycled).astype(np.float32))
    np.savez_compressed(path, **fields)
    height, width = land.shape
    row, col = CELL
    return 90 - (row + 0.5) * 180 / height, -180 + (col + 0.5) * 360 / width


def test_climate_question_lists_its_views_and_opens_one(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_map_library()
    tasks = page.locator("#map-tasks")
    expect(tasks).to_be_visible()
    # Everything is the default depth: the shortlist waits folded, one line.
    assert tasks.evaluate("el => el.open") is False
    drawer = page.locator("#generated-map-library")
    # Wait for the current layer's initial reveal before scrolling away from it.
    atlas_page.wait_for_map_ready()
    drawer.evaluate("""el => new Promise(resolve => {
      let previous = -1, stable = 0;
      function step() {
        stable = previous === el.scrollTop ? stable + 1 : 0;
        previous = el.scrollTop;
        if (stable >= 5) resolve(); else requestAnimationFrame(step);
      }
      step();
    })""")
    saved = drawer.evaluate("el => {el.scrollTo({top:480,behavior:'instant'}); return el.scrollTop}")
    assert saved > 0
    page.locator("#map-tasks > summary").click()
    expect(drawer).to_have_class(re.compile(r"choosing-layer"))
    page.locator("#map-all-layers").click()
    assert drawer.evaluate("el => el.scrollTop") == saved
    page.locator("#map-tasks > summary").click()
    questions = page.locator("#map-task-row [data-map-task]")
    # Only questions this world answers with a view it has are offered (the
    # small fixture has no roads or drawn sheets to travel or print by).
    answered = page.evaluate("""() => state.mapCatalogTasks
      .filter(task => task.views.some(row => state.mapCatalog.some(
        view => view.id === row.id && view.available)))
      .map(task => task.title)""")
    assert questions.all_inner_texts() == answered
    assert answered[:3] == ["Terrain & water", "Climate & seasons", "Life & land use"]
    assert len(answered) < len(page.evaluate("state.mapCatalogTasks"))
    # Plain looking picks no question for the author.
    expect(page.locator('#map-task-row [aria-pressed="true"]')).to_have_count(0)

    climate = page.locator('[data-map-task="climate"]')
    climate.click()
    expect(climate).to_have_attribute("aria-pressed", "true")
    rows = page.locator("#map-task-views .map-task-view")
    # Up to eight, fewer where this world lacks some of them.
    assert 1 <= rows.count() <= 8
    lines = page.locator("#map-task-views .map-task-view-line").all_inner_texts()
    assert len(lines) == rows.count() and all(lines)
    assert "How much rain falls in a year, and where the rain shadows lie" in lines
    _not_clipped(page, "#map-tasks")

    rainfall = page.locator('[data-map-task-view="precipitation"]')
    rainfall.click()
    page.wait_for_function("state.activeLayer === 'precipitation'")
    atlas_page.wait_for_map_ready()
    expect(rainfall).to_have_attribute("aria-pressed", "true")
    # The choice stays in view where the author made it.
    _wait_until_in_view(page, '[data-map-task-view="precipitation"]')

    # The full list still holds every view, each in its own category.
    reach = page.evaluate("""() => {
      const groups = new Set(state.mapCatalogGroups.map(group => group.id));
      const shortlisted = state.mapCatalogTasks.flatMap(task => task.views.map(row => row.id));
      const listed = new Set(state.mapCatalog.map(view => view.id));
      return {orphans: state.mapCatalog.filter(view => !groups.has(view.group)).map(view => view.id),
              missing: shortlisted.filter(id => !listed.has(id))};
    }""")
    assert reach == {"orphans": [], "missing": []}
    expect(page.locator('[data-map-group="climate"]')).to_be_hidden()
    page.locator('#map-all-layers').click()
    assert page.evaluate("state.activeLayer") == "precipitation"
    page.locator("#map-tasks > summary").click()
    expect(page.locator('#map-task-views [data-map-task-view="precipitation"]')).to_have_attribute("aria-pressed", "true")
    page.locator('#map-all-layers').click()
    page.locator('[data-map-group="climate"]').click()
    expect(page.locator('#layer-bar [data-layer="precipitation"]')).to_have_count(1)

    # Asking the same question again puts the list away.
    page.locator("#map-tasks > summary").click()
    climate.click()
    expect(page.locator("#map-task-views")).to_be_hidden()


def test_the_work_in_hand_picks_the_question_and_the_choice_is_kept(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    # Sculpting, then looking for a map: the shortlist opens on the ground.
    atlas_page.open_world_tool("#btn-open-sculptor")
    page.locator("#editor-toolbar[open]").wait_for(state="visible")
    atlas_page.open_map_library()
    tasks = page.locator("#map-tasks")
    if not tasks.evaluate("el => el.open"):
        page.locator("#map-tasks > summary").click()
    terrain = page.locator('[data-map-task="terrain_water"]')
    expect(terrain).to_have_attribute("aria-pressed", "true")
    expect(page.locator("#map-task-views")).to_be_visible()
    # Every view listed is one this world has.
    assert page.evaluate("""() => [...document.querySelectorAll('#map-tasks [data-map-task-view]')]
      .every(button => state.mapCatalog.some(view => view.id === button.dataset.mapTaskView
        && view.available))""")

    # Two maps opened from it come back under "Opened lately".
    first = page.locator('#map-task-views .map-task-view').nth(0)
    first_id = first.get_attribute("data-map-task-view")
    first.click()
    page.wait_for_function("id => state.activeLayer === id", arg=first_id)
    atlas_page.wait_for_map_ready()
    second = page.locator('#map-task-views .map-task-view').nth(1)
    second_id = second.get_attribute("data-map-task-view")
    second.click()
    page.wait_for_function("id => state.activeLayer === id", arg=second_id)
    atlas_page.wait_for_map_ready()
    recent = page.locator(f'#map-task-recent [data-map-task-view="{first_id}"]')
    expect(recent).to_be_visible()
    expect(page.locator(f'#map-task-recent [data-map-task-view="{second_id}"]')).to_have_count(0)
    _not_clipped(page, "#map-tasks")

    # The author asks what grows instead while sculpting; that is what
    # sculpting opens on from now on.
    page.locator('[data-map-task="life_land"]').click()
    expect(page.locator('[data-map-task="life_land"]')).to_have_attribute("aria-pressed", "true")
    stored = page.evaluate("JSON.parse(localStorage.getItem('cartovox.mapTaskChoice.v1'))")
    assert stored == {"sculpt": "life_land"}

    # A climate tool opens Climate & seasons.
    atlas_page.open_world_tool("#btn-climate-lab")
    page.locator("#climate-lab-panel:not(.hidden)").wait_for(state="visible")
    atlas_page.open_map_library()
    expect(page.locator('[data-map-task="climate"]')).to_have_attribute("aria-pressed", "true")

    # Campaigning would open Travel & trade, which this small world cannot
    # answer: back on the map no question is picked and no list is shown.
    page.locator('.tab-btn[data-tab="campaign"]').click()
    page.locator("#tab-campaign.active").wait_for()
    page.locator('.tab-btn[data-tab="studio"]').click()
    page.locator("#tab-studio.active").wait_for()
    atlas_page.open_map_library()
    expect(page.locator('#map-task-row [aria-pressed="true"]')).to_have_count(0)
    expect(page.locator("#map-task-views")).to_be_hidden()

    # Sculpting again opens on the author's own choice.
    atlas_page.open_world_tool("#btn-open-sculptor")
    page.locator("#editor-toolbar[open]").wait_for(state="visible")
    atlas_page.open_map_library()
    expect(page.locator('[data-map-task="life_land"]')).to_have_attribute("aria-pressed", "true")


def test_essentials_opens_on_the_questions(atlas_page):
    page = atlas_page.page
    page.evaluate("atlasAppSettings.set({workspace: {surface: 'essentials'}})")
    atlas_page.open_fixture_world()
    atlas_page.open_map_library()
    tasks = page.locator("#map-tasks")
    expect(tasks).to_be_visible()
    assert tasks.evaluate("el => el.open") is True
    # It comes before the full list.
    assert tasks.evaluate("""el => Boolean(el.compareDocumentPosition(
      document.getElementById('map-category-bar')) & Node.DOCUMENT_POSITION_FOLLOWING)""")
    # A question crosses the depth, as search does: Seasonal range is not
    # one of the views Essentials keeps, and it opens here all the same.
    page.locator('[data-map-task="climate"]').click()
    seasonal = page.locator('[data-map-task-view="seasonal_range"]')
    expect(seasonal).to_be_enabled()
    seasonal.click()
    page.wait_for_function("state.activeLayer === 'seasonal_range'")
    atlas_page.wait_for_map_ready()


def test_recycled_rain_explains_itself_and_traces_its_moisture(atlas_page):
    page = atlas_page.page
    lat, lon = _recycled_rain(atlas_page.server.world_dir)
    atlas_page.open_fixture_world()
    page.evaluate("([lat, lon]) => inspectMapCell(lat, lon)", [lat, lon])
    page.locator("#cell-inspector").wait_for(state="visible")
    page.locator("#cell-why-run").click()
    note = page.locator("[data-cell-rain-source]")
    note.wait_for(state="visible", timeout=60_000)
    expect(note).to_contain_text("Most of this rain is recycled: 70% of it evaporated")
    link = note.locator("[data-cell-trace-moisture]")
    expect(link).to_have_text("Trace where this moisture comes from")
    link.scroll_into_view_if_needed()
    _not_clipped(page, "[data-cell-rain-source]")

    link.click()
    page.wait_for_function("state.activeLayer === 'moisture_provenance'")
    atlas_page.wait_for_map_ready()
    assert "variant=recycled" in page.locator("#active-map-img").get_attribute("src")

    # Ordinary ground on the same world has no such note.
    page.evaluate("([lat, lon]) => inspectMapCell(lat, lon)", [26.25, 11.25])
    page.locator("#cell-why-run").click()
    page.locator("#cell-why .cell-why-block").first.wait_for(state="visible", timeout=60_000)
    expect(page.locator("[data-cell-rain-source]")).to_have_count(0)


@pytest.mark.viewports("minimum", "desktop", reason="Keep the translated layer header and first question readable")
def test_scaled_layer_questions_start_in_view_and_return_to_the_list(atlas_page):
    page = atlas_page.page
    page.set_viewport_size(dict(width=960, height=640) if atlas_page.viewport["name"] == "minimum"
                           else dict(width=1440, height=900))
    atlas_page.open_fixture_world()
    atlas_page.wait_for_map_ready()
    page.evaluate("atlasAppSettings.set({appearance:{language:'de', textScale:1.25, motion:'reduced'}})")
    atlas_page.open_map_library()
    drawer = page.locator("#generated-map-library")
    title = drawer.locator("#active-map-view-title")
    expect(title).to_contain_text("Relief")
    assert title.evaluate("e => e.offsetHeight <= 2 * parseFloat(getComputedStyle(e).lineHeight) + 1")
    assert drawer.locator(".map-view-copy .map-panel-control").evaluate_all(
        "nodes => nodes.length && nodes.every(n => n.offsetWidth >= 32 && n.offsetHeight >= 32)")
    layer = page.evaluate("state.activeLayer")
    saved = drawer.evaluate("e => { e.scrollTop = 600; return e.scrollTop }")
    _not_clipped(page, "#map-discovery")
    page.locator("#map-tasks > summary").click()
    _wait_until_in_view(page, "#map-task-row [data-map-task]")
    page.locator('[data-map-task="climate"]').click()
    page.locator("#map-all-layers").click()
    assert drawer.evaluate("e => e.scrollTop") == saved
    assert page.evaluate("state.activeLayer") == layer

"""The Chronicle read by year: a dated war drawn, scrubbed through and compared across two years."""
import io
import json

import pytest
from playwright.sync_api import expect
from pypdf import PdfReader

from test_provinces_flow import WORLD_ID, province_page  # noqa: F401 (a world of its own)

from tests.e2e.feature_baselines import compare_feature

pytestmark = pytest.mark.e2e


def open_chronicle_with_a_war(province_page):
    """The province world's Chronicle, its era dated 1 to 100, with a salt war from year 20 to 35."""
    page = province_page.page
    page.get_by_role("button", name="Open Province Test World", exact=True).click()
    page.wait_for_function("""() => document.getElementById('active-world-title')?.textContent
      ?.includes('Province Test World')""")
    page.locator("#active-world-badge").wait_for(state="hidden")
    page.locator("#world-dashboard .eyebrow[data-active-revision='r0001']").wait_for(state="attached")
    province_page.show_map_tasks()
    page.locator('#tab-studio [data-open-tab="chronicle"]').click()
    # Selecting the era being read opens its editor.
    province_page.open_chronicle_era_editor()
    expect(page.locator("#chronicle-era-title")).to_have_value("Founding Era")
    # "Year 1" on the era's label dates it; an end makes room for a war.
    expect(page.locator("#chronicle-era-start")).to_have_value("1")
    page.locator("#chronicle-era-end").fill("100")
    page.get_by_role("button", name="Save era", exact=True).click()
    page.locator("#chronicle-status").filter(has_text="Historical era saved.").wait_for()

    province_page.open_chronicle_event_editor()
    expect(page.locator("#chronicle-event-heading")).to_have_text("New event")
    page.locator("#chronicle-event-type").select_option("war")
    page.locator("#chronicle-event-title").fill("The Salt War")
    page.locator("#chronicle-event-year").fill("20")
    page.locator("#chronicle-event-end").fill("35")
    page.locator("#chronicle-event-renames").fill("Westhaven → Saltmere")
    page.locator("#chronicle-start-drawing").click()
    overlay = page.locator("#chronicle-map-overlay")
    box = overlay.bounding_box()
    # The fixture has no whole-world base map, so its empty-state card lies
    # over the sheet; the drawing is handed to the overlay directly.
    for fx, fy in ((0.2, 0.35), (0.3, 0.35), (0.25, 0.5)):
        overlay.dispatch_event("pointerdown", {"clientX": box["x"] + box["width"] * fx,
                                               "clientY": box["y"] + box["height"] * fy})
    expect(page.locator("#chronicle-draw-status")).to_contain_text("3 points placed")
    page.locator("#chronicle-save-event").click()
    page.locator("#chronicle-status").filter(has_text="Historical event saved").wait_for()
    # Saved, the Chronicle goes back to reading.
    expect(page.locator("#chronicle-read")).to_be_visible()
    return page


def test_a_war_is_dated_scrubbed_and_compared(province_page, tmp_path):
    page = open_chronicle_with_a_war(province_page)
    overlay = page.locator("#chronicle-map-overlay")
    world = province_page.server.data_root / "worlds" / WORLD_ID
    saved = json.loads((world / "historical_map.json").read_text())
    war = next(row for row in saved["eras"][0]["events"] if row["title"] == "The Salt War")
    assert (war["year"], war["end_year"]) == (20, 35) and saved["eras"][0]["end_year"] == 100
    assert war["renames"] == [{"from": "Westhaven", "to": "Saltmere"}]

    page.locator("#chronicle-scale").select_option("year")
    timeline = page.locator("#chronicle-timeline")
    expect(timeline).to_have_attribute("min", "1")
    timeline.fill("25")
    expect(page.locator("#chronicle-position")).to_have_text("Year 25")
    expect(page.locator("#chronicle-events")).to_contain_text("The Salt War")
    expect(page.locator("#chronicle-events")).to_contain_text("Meridian Road opened")
    expect(overlay.locator(".chronicle-war")).to_have_count(1)
    page.locator(".chronicle-stage").screenshot(path=str(tmp_path / "chronicle-war.png"))
    compare_feature(province_page, "chronicle-history-playback", locator=page.locator(".chronicle-stage"))
    page.locator('[data-chronicle-step="1"]').click()
    expect(page.locator("#chronicle-position")).to_have_text("Year 26")
    page.locator('[data-chronicle-step="-1"]').click()
    expect(page.locator("#chronicle-position")).to_have_text("Year 25")
    timeline.fill("40")
    expect(page.locator("#chronicle-events")).not_to_contain_text("The Salt War")
    page.locator("#chronicle-compare").fill("25")
    changes = page.locator("#chronicle-changes")
    expect(changes).to_contain_text("Ended: The Salt War")
    expect(page.locator("#chronicle-changes-heading")).to_have_text("Between year 25 and year 40")
    expect(overlay.locator(".chronicle-war.is-ended")).to_have_count(1)
    page.locator(".chronicle-stage").screenshot(path=str(tmp_path / "chronicle-by-year.png"))


def test_the_realms_grow_from_their_seats(province_page, tmp_path):
    page = open_chronicle_with_a_war(province_page)
    overlay = page.locator("#chronicle-map-overlay")
    page.locator("#chronicle-scale").select_option("year")
    expect(page.locator(".chronicle-growth-controls")).to_be_visible()
    page.locator("#chronicle-growth-start").fill("1")
    page.locator("#chronicle-growth-end").fill("90")
    page.locator("#chronicle-realm-growth").check()
    page.locator("#chronicle-status").filter(has_text="The realms grow from year 1 to year 90").wait_for()
    world = province_page.server.data_root / "worlds" / WORLD_ID
    saved = json.loads((world / "historical_map.json").read_text())
    assert saved["realm_growth"] == {"enabled": True, "start_year": 1, "end_year": 90}

    timeline = page.locator("#chronicle-timeline")
    timeline.fill("25")
    growth = overlay.locator(".chronicle-growth")
    expect(growth).to_have_count(1)
    expect(growth.locator(".chronicle-unheld")).to_have_count(1)
    expect(growth.locator(".chronicle-held")).to_have_count(2)
    assert int(growth.get_attribute("data-reach-km")) > 0
    expect(page.locator("#chronicle-growth-note")).to_contain_text("of their seats")
    page.locator(".chronicle-stage").screenshot(path=str(tmp_path / "realms-growing.png"))
    reach_early = int(growth.get_attribute("data-reach-km"))
    timeline.fill("75")
    expect(growth).not_to_have_attribute("data-reach-km", str(reach_early))
    assert int(growth.get_attribute("data-reach-km")) > reach_early
    # From the end year on the realms stand at their borders and nothing is drawn.
    timeline.fill("95")
    expect(growth).to_have_count(0)
    expect(page.locator("#chronicle-growth-note")).to_have_text("The realms stand at their borders.")


def test_the_player_chronicle_downloads_a_pdf(province_page):
    page = open_chronicle_with_a_war(province_page)
    link = page.locator('#chronicle-player-chronicle')
    expect(link).to_be_visible()
    with page.expect_download() as download:
        link.click()
    data = download.value.path().read_bytes()
    assert data.startswith(b'%PDF')
    text = "\n".join(page_text.extract_text() or "" for page_text in PdfReader(io.BytesIO(data)).pages)
    assert "The Salt War" in text and "Founding Era" in text

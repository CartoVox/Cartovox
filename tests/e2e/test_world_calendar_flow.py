"""World calendar eras (FK-12): the history's years in the world's own reckoning.

A century of Living History is run; with no world calendar every year reads
as it always has. Chronicle › Run history › World calendar sets year 0 of the
history as 1204 of the Third Age: the run's summary, the era's heading, the
events' years and a trade preview's year read "… TA", and a German reader
sees the fold in German with nothing cut off at desktop or 960x640. A place's
dossier open in the Compendium reads its Chronicle years in the calendar
without being opened again (FK-12b). Cleared, every year reads as before and
the world's saved files are as they were.
"""
import hashlib
import json

import pytest
from playwright.sync_api import expect

from compendium_helpers import open_gazetteer_entry
from test_living_history_flow import WORLD_ID, _open_chronicle, _wait_for_the_run, history_page  # noqa: F401
from tests.e2e.test_continent_map_flow import _nothing_clipped
from world.calendar_eras import load as load_reckoning
from world.history_years import told

pytestmark = pytest.mark.e2e

SAVED = ("history_run.json", "historical_map.json", "history_pins.json", "world_data.npz", "world_lore.json",
         "world_summary.json", "overrides.json")


def _place_with_a_timeline(page):
    """A settlement or realm whose dossier lists the run's events ("In the Chronicle")."""
    return page.evaluate("""async id => {
      const base = `/api/worlds/${encodeURIComponent(id)}/gazetteer`;
      const index = await (await fetch(base)).json();
      const rows = (index.entries || []).filter(row => row.kind === 'cities' || row.kind === 'realms');
      for (const row of rows.slice(0, 80)) {
        const dossier = await (await fetch(`${base}/entry?id=${encodeURIComponent(row.id)}`)).json();
        const section = (dossier.sections || []).find(s => s.id === 'chronicle');
        const first = section?.items?.find(item => item.chronicle_event);
        if (first) return {id: row.id, name: row.name, title: first.title};
      }
      return null;
    }""", WORLD_ID)


def _dossier_years(page):
    return page.locator(".gazetteer-article [data-ms-section='chronicle'] [data-gazetteer-chronicle]")


def _texts(page):
    return page.evaluate("""() => ({
      summary: document.getElementById('chronicle-history-summary').textContent,
      heading: document.getElementById('chronicle-heading').textContent,
      events: [...document.querySelectorAll('#chronicle-events small')].map(n => n.textContent).slice(0, 6),
    })""")


@pytest.mark.viewports('desktop', 'minimum', reason='the calendar fold must fit at 960x640')
def test_the_history_reads_in_the_world_calendar_and_clearing_it_restores_every_year(history_page, viewport):
    page = _open_chronicle(history_page)
    world = history_page.server.data_root / "worlds" / WORLD_ID
    page.locator("#chronicle-history-span").fill("100")
    page.locator("#chronicle-history-run").click()
    page.get_by_role("dialog").get_by_role("button", name="Run history", exact=True).click()
    _wait_for_the_run(page)

    def saved():
        return {name: hashlib.sha256((world / name).read_bytes()).hexdigest()
                for name in SAVED if (world / name).exists()}

    before_files = saved()
    before = _texts(page)
    assert "from year 0" in before["summary"], before
    assert not (world / "calendar_eras.json").exists()

    # A place's dossier in the Compendium lists the run's events by history year.
    place = _place_with_a_timeline(page)
    assert place and place["title"].startswith("Year "), place
    plain_year = int(place["title"].split(":")[0].split("–")[0].removeprefix("Year "))
    history_page.open_tab("dossier")
    article = open_gazetteer_entry(page, place["id"], place["name"])
    expect(article.locator("header h3")).to_have_text(place["name"])
    expect(_dossier_years(page).first).to_have_text(place["title"])
    dossier_before = _dossier_years(page).all_text_contents()
    history_page.open_tab("chronicle")
    history_page.open_chronicle_context("run")

    fold = page.locator("#chronicle-calendar")
    fold.locator("summary").click()
    expect(page.locator("#chronicle-calendar-preview")).to_have_text("Years are written as the history counts them.")
    page.locator("#chronicle-calendar-add").click()
    era = page.locator(".chronicle-calendar-era").first
    era.locator('[data-era="name"]').fill("the Third Age")
    era.locator('[data-era="short"]').fill("TA")
    era.locator('[data-era="start"]').fill("0")
    era.locator('[data-era="first"]').fill("1204")
    expect(page.locator("#chronicle-calendar-preview")).to_have_text("History year 0 is written 1204 TA.")
    _nothing_clipped(page, "#chronicle-calendar")
    assert fold.evaluate("e => e.scrollWidth <= e.clientWidth + 1"), viewport
    page.locator("#chronicle-calendar-save").click()
    expect(page.locator("#chronicle-calendar-status")).to_have_text("World calendar saved")
    assert (world / "calendar_eras.json").exists()

    # Every year the run panel and the Read view show is in the calendar.
    expect(page.locator("#chronicle-history-summary")).to_contain_text("from year 1204 TA")
    history_page.open_chronicle_context("read")
    expect(page.locator("#chronicle-heading")).to_contain_text("1204")
    expect(page.locator("#chronicle-heading")).to_contain_text("TA")
    reckoned = _texts(page)
    assert any(" TA" in text for text in reckoned["events"]), reckoned

    # So does the era's own story, whose years the run marked as it wrote them.
    era = page.evaluate("() => state.historicalMapData.eras[state.historicalEraIndex]")
    story = told(era, "summary", load_reckoning(str(world)))
    assert " TA" in story and story != era["summary"], era
    expect(page.locator("#chronicle-summary")).to_have_text(story)

    # The open dossier reads its years in the calendar too, without being opened again.
    history_page.open_tab("dossier")
    expect(article.locator("header h3")).to_have_text(place["name"])
    expect(_dossier_years(page).first).to_contain_text(f"Year {1204 + plain_year}")
    assert all(" TA" in text for text in _dossier_years(page).all_text_contents())
    _nothing_clipped(page, ".gazetteer-article [data-ms-section='chronicle']")
    history_page.open_tab("chronicle")

    # A trade preview's year too.
    history_page.open_chronicle_context("run")
    page.locator("#trade-panel > summary").click()
    page.locator("#trade-seed").fill("17")
    page.locator("#trade-run").click()
    expect(page.locator("#trade-status")).to_have_text("Trade preview ready", timeout=120_000)
    slider = page.locator("#trade-year")
    expect(page.locator("#trade-date")).to_have_text(f"Year {1204 + int(slider.input_value())} TA")
    slider.press("Home")
    expect(page.locator("#trade-date")).to_have_text(f"Year {1204 + int(slider.input_value())} TA")
    page.locator("#trade-discard").click()
    expect(page.locator("#trade-result")).to_be_hidden()
    page.locator("#trade-panel > summary").click()

    # In German, the fold is German and still fits.
    page.evaluate("() => window.atlasAppSettings.set({appearance: {language: 'de'}})")
    expect(page.locator("html")).to_have_attribute("lang", "de")
    expect(fold.locator("summary")).to_have_text("Weltkalender · wie Jahre geschrieben werden")
    expect(page.locator("#chronicle-calendar-save")).to_have_text("Kalender speichern")
    _nothing_clipped(page, "#chronicle-calendar")
    assert fold.evaluate("e => e.scrollWidth <= e.clientWidth + 1"), viewport
    # The open era stays named, and its story keeps the calendar's years.
    expect(page.locator("#chronicle-heading")).to_contain_text("TA")
    expect(page.locator("#chronicle-summary")).to_have_text(story)
    page.evaluate("() => window.atlasAppSettings.set({appearance: {language: 'en'}})")
    expect(page.locator("html")).to_have_attribute("lang", "en")

    # Cleared: the years read as before, and the world is as it was.
    page.locator("#chronicle-calendar-clear").click()
    expect(page.locator("#chronicle-calendar-status")).to_have_text("World calendar cleared")
    expect(page.locator("#chronicle-history-summary")).to_have_text(before["summary"])
    assert not (world / "calendar_eras.json").exists()
    history_page.open_chronicle_context("read")
    expect(page.locator("#chronicle-heading")).to_have_text(before["heading"])
    expect(page.locator("#chronicle-summary")).to_have_text(era["summary"])
    assert _texts(page)["events"] == before["events"]
    # The dossier gives back the very years it showed before.
    history_page.open_tab("dossier")
    expect(_dossier_years(page).first).to_have_text(place["title"])
    assert _dossier_years(page).all_text_contents() == dossier_before
    assert saved() == before_files


def _fields_fit(page, block):
    """The year fields show every letter written in them."""
    return page.locator(f"{block} .chronicle-years input").evaluate_all(
        "inputs => inputs.every(input => input.scrollWidth <= input.clientWidth + 1)")


@pytest.mark.viewports('desktop', 'minimum', reason='the edit forms must fit at 960x640')
def test_the_edit_forms_show_the_calendar_and_save_the_year_they_showed(history_page, viewport):
    page = _open_chronicle(history_page)
    world = history_page.server.data_root / "worlds" / WORLD_ID
    page.locator("#chronicle-history-span").fill("100")
    page.locator("#chronicle-history-run").click()
    page.get_by_role("dialog").get_by_role("button", name="Run history", exact=True).click()
    _wait_for_the_run(page)
    fold = page.locator("#chronicle-calendar")
    fold.locator("summary").click()
    page.locator("#chronicle-calendar-add").click()
    calendar_era = page.locator(".chronicle-calendar-era").first
    for field, text in (("name", "the Third Age"), ("short", "TA"), ("start", "0"), ("first", "1204")):
        calendar_era.locator(f'[data-era="{field}"]').fill(text)
    page.locator("#chronicle-calendar-save").click()
    expect(page.locator("#chronicle-calendar-status")).to_have_text("World calendar saved")

    def era():
        data = json.loads((world / "historical_map.json").read_text())
        wanted = page.evaluate("() => state.historicalMapData.eras[state.historicalEraIndex].id")
        return next(row for row in data["eras"] if row["id"] == wanted)

    def kept(row):
        return {key: value for key, value in row.items() if key != "updated_at"}

    # The era's form: its years read in the calendar, and saving what was shown changes nothing.
    history_page.open_chronicle_era_editor()
    before = era()
    expect(page.locator("#chronicle-era-start")).to_have_value(f"{1204 + before['start_year']} TA")
    _nothing_clipped(page, "#chronicle-era-block")
    assert _fields_fit(page, "#chronicle-era-block")
    page.screenshot(path=f"out/calendar-era-{viewport['name']}.png")
    with page.expect_response(lambda r: "/historical-map" in r.url and r.request.method != "GET") as answer:
        page.locator("#chronicle-save-era").click()
    assert answer.value.ok, answer.value.text()
    assert kept(era()) == kept(before)

    # A new event, dated as a reader of the calendar would write it.
    history_page.open_chronicle_event_editor()
    year = before["start_year"] + 3
    page.locator("#chronicle-event-title").fill("The bell is cast")
    page.locator("#chronicle-event-year").fill(str(1204 + year))
    page.locator("#chronicle-event-title").click()
    expect(page.locator("#chronicle-event-year")).to_have_value(f"{1204 + year} TA")
    _nothing_clipped(page, "#chronicle-event-block .chronicle-years")
    assert _fields_fit(page, "#chronicle-event-block")
    page.screenshot(path=f"out/calendar-event-{viewport['name']}.png")
    with page.expect_response(lambda r: "/historical-map" in r.url and r.request.method != "GET") as answer:
        page.locator("#chronicle-save-event").click()
    assert answer.value.ok, answer.value.text()
    event = next(row for row in era()["events"] if row["title"] == "The bell is cast")
    assert event["year"] == year, event

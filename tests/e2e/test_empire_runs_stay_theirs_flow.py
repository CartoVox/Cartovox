"""An Empire Builder run belongs to the world it grew in, and to itself: a world
that cannot be read never takes it, and a new run never replaces the last one's
Compendium pages."""
import pytest
from playwright.sync_api import expect

from conftest import FIXTURE_ID, _build_saved_fixture

pytestmark = pytest.mark.e2e

OTHER_ID = "world_empire_other"


@pytest.fixture
def other_world(isolated_library):
    from world.manager import rebuild_index

    world = _build_saved_fixture(OTHER_ID, "Other World", "Other baseline")
    rebuild_index()
    return world


def _builder(atlas_page):
    page = atlas_page.page
    # The builder on its own page: the app's reads end with the one before.
    atlas_page.failures.ignore_navigation_aborts = True
    page.goto(f"{atlas_page.server.url}empire-sim.html?world={FIXTURE_ID}")
    expect(page.locator("#status-line")).to_contain_text("Ready", timeout=60000)
    return page


def _grow(page):
    page.locator("#btn-seed-cradles").click()
    page.wait_for_function("() => document.body.classList.contains('has-run')")
    expect(page.locator("#btn-commit-lore")).to_be_enabled()


def test_a_run_is_never_saved_into_a_world_that_did_not_open(atlas_page, other_world):
    def named(route):
        answer = route.fetch()
        body = answer.json()
        body["regions"] = [{"number": 1, "name": "Isle of <b>Ash</b> & Elm", "width": 9, "height": 9}]
        route.fulfill(response=answer, json=body)

    atlas_page.page.route(f"**/api/worlds/{FIXTURE_ID}/empire-overview*", named)
    page = _builder(atlas_page)
    _grow(page)
    held, saved = [], []
    page.route(f"**/api/worlds/{OTHER_ID}/empire-overview*", lambda route: held.append(route))
    page.route("**/empire-lore", lambda route: (saved.append(route.request.url), route.fulfill(status=500, json={"error": "full"}))
               if route.request.method == "POST" else route.continue_())
    page.locator("#world-select").select_option(OTHER_ID)
    page.locator("#run-proceed").click()
    page.wait_for_function("() => document.getElementById('status-line').textContent.startsWith('Loading the overview')")
    # Between two worlds there is nowhere to save the run.
    expect(page.locator("#btn-commit-lore")).to_be_disabled()
    held[0].fulfill(status=500, json={"error": "unreadable"})
    expect(page.locator("#status-line")).to_contain_text("Could not load")
    expect(page.locator("#world-select")).to_have_value(FIXTURE_ID)
    page.locator("#btn-commit-lore").click()
    page.locator("#btn-commit-confirm").click()
    expect(page.locator("#commit-result-msg")).to_be_visible()
    assert [url.split("/worlds/")[1].split("/")[0] for url in saved] == [FIXTURE_ID]
    expect(page.locator('#region-select option[value="1"]')).to_have_text("Isle of <b>Ash</b> & Elm (9×9)")
    atlas_page.failures.console_errors.clear()


def test_a_new_run_keeps_the_last_runs_pages(atlas_page):
    page = _builder(atlas_page)
    titles = []
    for _ in range(2):
        _grow(page)
        if page.locator("#btn-play").text_content() == "Pause":
            page.locator("#btn-play").click()
        page.locator("#btn-commit-lore").click()
        expect(page.locator("#commit-title-input")).not_to_have_value("")
        titles.append(page.locator("#commit-title-input").input_value())
        with page.expect_response(lambda r: r.url.endswith("/empire-lore") and r.request.method == "POST") as answer:
            page.locator("#btn-commit-confirm").click()
        assert answer.value.ok, answer.value.text()
        expect(page.locator("#btn-commit-confirm")).to_be_enabled()
        page.locator("#btn-commit-cancel").click()
        page.locator(".run-menu summary").click()
        page.locator("#btn-reset").click()
        page.locator("#run-proceed").click()
        expect(page.locator("#btn-commit-lore")).to_be_disabled()
    assert titles[0] != titles[1]
    assert titles[0].startswith("Empires of Meridian Test World")
    kept = page.evaluate("id => fetch(`/api/worlds/${id}/empire-lore`).then(r => r.json())", FIXTURE_ID)
    assert sorted(row["run_title"] for row in kept["vaults"]) == sorted(titles)


def test_a_simulated_town_opens_in_the_city_builder_as_itself(atlas_page):
    page = _builder(atlas_page)
    _grow(page)
    if page.locator("#btn-play").text_content() == "Pause":
        page.locator("#btn-play").click()
    page.locator("#empire-telemetry [data-focus-gi]").first.dispatch_event("click")
    link = page.locator('#town-inspector a[href^="/city-builder.html"]')
    expect(link).to_be_attached()
    name = page.locator("#town-inspector .insp-title strong").first.text_content()
    page.goto(atlas_page.server.url.rstrip("/") + link.get_attribute("href"))
    page.wait_for_function("() => globalThis.CartoVoxCityBuilder")
    expect(page.locator("#city-name")).to_have_value(name)
    expect(page.locator("#city-population")).not_to_have_value("3000")

"""Follow one display units choice from Settings through the maps and weather."""

import re

import pytest
from playwright.sync_api import expect

from test_continent_map_flow import WORLD_NAME, _build_world


pytestmark = pytest.mark.e2e
METRIC = re.compile(r"°C|\bmm(?:/year)?\b|\bkm(?:²|³)?\b")
IMPERIAL = re.compile(r"°F|\bmi(?:²|³)?\b|\bft\b")


def _assert_imperial_temperature_and_rain(reading):
    expect(reading).to_contain_text("°F")
    expect(reading).to_contain_text(re.compile(r"\d(?:[.,]\d+)? in(?:/year)?\b"), use_inner_text=True)
    expect(reading).not_to_contain_text(METRIC)


@pytest.mark.viewports("desktop")
def test_display_units_follow_settings_across_world_continent_region_and_weather(atlas_page):
    from world import continent_generation, continents, region_generation, region_maps

    page = atlas_page.page
    work = _build_world()
    smallest = min(continents.analyse(str(work))["continents"],
                   key=lambda row: row["frames"]["standard"].frame.w * row["frames"]["standard"].frame.h)
    number = smallest["number"]
    frame = smallest["frames"]["standard"].frame
    continent_generation.generate(str(work), number, workers=2)
    rid = region_maps.create_region(str(work), {
        "kind": "centre", "lat": frame.lat0, "lon": frame.lon0, "width": 50, "height": 50, "unit": "mi",
    }, "Unit check")["id"]
    region_generation.generate(str(work), rid, "standard")

    # A deterministic storm supplies a distance and a temperature even when
    # this fixture's real Weather Year does not pass a storm through the cell.
    def today(route):
        if "kind=at&" not in route.request.url:
            return route.continue_()
        route.fulfill(json={"available": True, "step": 0, "date": "Day 1", "season": "summer",
                            "temperature_c": 27.1, "wet": True, "wind_ms": 10, "wind_toward": "E",
                            "storms": [{"name": "Aster", "kind": "cyclone", "distance_km": 16.1}],
                            "spells": [{"kind": "heatwave", "temperature_c": 35}]})

    page.route(re.compile(r"/(continent|region)-weather\?"), today)
    atlas_page.reload()
    page.get_by_role("button", name=f"Open {WORLD_NAME}", exact=True).click()
    page.locator("#tab-studio.active").wait_for(state="visible", timeout=240_000)
    atlas_page.wait_for_map_ready()
    atlas_page.open_world_tool("#btn-weather-year")
    page.locator("#weather-year-layer").select_option("temperature")
    legend = page.locator("#weather-year-legend")
    expect(legend).to_contain_text("°C")

    page.locator("#app-settings-launcher").click()
    page.locator('[data-settings-section="performance"]').click()
    page.locator('label:has(input[name="unit-system"][value="imperial"])').click()
    page.locator("[data-app-settings-close]").click()
    expect(page.locator("html")).to_have_attribute("data-unit-system", "imperial")
    expect(legend).to_contain_text("°F")
    expect(legend).not_to_contain_text(METRIC)

    canvas = page.locator("#weather-year-canvas")
    canvas.hover()
    page.wait_for_function("""() => performance.getEntriesByType('resource')
        .some(row => row.name.includes('layer=temperature') && row.name.includes('values=1'))""")
    canvas.hover(position={"x": 85, "y": 45})
    expect(page.locator("#weather-year-reading")).to_contain_text("°F")
    expect(page.locator("#weather-year-reading")).not_to_contain_text(METRIC)
    page.locator("#btn-close-weather-year").click()

    point = [frame.lat0, frame.lon0]
    page.evaluate("([lat, lon]) => inspectMapCell(lat, lon, {focusSection:'cell-section-climate'})", point)
    world_climate = page.locator("#cell-section-climate")
    _assert_imperial_temperature_and_rain(world_climate)
    expect(page.locator("#map-distance-scale .map-distance-label")).to_contain_text(IMPERIAL)

    for subject, target in (("continent", number), ("region", rid)):
        if subject == "continent":
            assert page.evaluate("n => AtlasContinentMaps.instance.openContinent(n)", target)
        else:
            assert page.evaluate("r => AtlasContinentMaps.instance.openRegion(r, 'standard')", target)
        expect(page.locator("#continent-stage")).to_have_attribute("data-subject", subject, timeout=120_000)
        assert page.evaluate("([lat, lon]) => AtlasContinentMaps.instance.focusPlace(lat, lon)", point)
        body = page.locator("#cell-inspector-body")
        _assert_imperial_temperature_and_rain(body)
        weather = body.locator(".continent-weather-today")
        expect(weather).to_contain_text("80.8 °F")
        expect(weather).to_contain_text("95 °F")
        expect(weather).to_contain_text("10 mi")
        expect(weather).not_to_contain_text(METRIC)
        expect(page.locator("#map-distance-scale .map-distance-label")).to_contain_text(IMPERIAL)

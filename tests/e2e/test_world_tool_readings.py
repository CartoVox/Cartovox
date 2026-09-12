"""Saved tectonics, Weather icon and usable class controls in the real app."""

import json
import shutil

import pytest


pytestmark = pytest.mark.e2e


def test_generated_tectonics_and_weather_icon(atlas_page):
    world = atlas_page.server.world_dir
    # Supply the same saved products as a normal generated world, without intent.
    shutil.copyfile(world / "01_relief.png", world / "04_tectonics.png")
    (world / "tectonic_provenance.json").write_text(json.dumps({
        "model_scope": {"kind": "single kinematic snapshot"},
        "plates": [{"id": 3, "angular_speed_deg_per_myr": 0.25,
                    "continental_crust_share": 0.4}],
        "boundaries": [{"type": "ridge", "cells": 24,
                        "approx_length_km": 850}],
    }))
    page = atlas_page.page
    atlas_page.open_fixture_world()
    page.locator("#map-tools-menu > summary").click()
    weather = page.locator("#btn-weather-year")
    assert weather.is_visible()
    assert weather.evaluate("el => getComputedStyle(el, '::before').maskImage") != "none"
    page.locator("#btn-director-audit").click()
    overview = page.locator("#director-world-tectonics")
    overview.get_by_text("Recorded when this world was generated.", exact=True).wait_for()
    assert "ridge" in overview.inner_text()
    assert "850 km" in overview.inner_text()
    page.wait_for_function("""() => {
      const image = document.querySelector('.director-world-map');
      return image?.complete && image.naturalWidth > 0;
    }""")
    overview.locator("summary").click()
    assert "0.25°/Myr" in overview.inner_text()
    assert overview.evaluate("el => el.scrollWidth <= el.clientWidth + 1")
    overview.get_by_role("button", name="Show tectonic plates on map").click()
    page.wait_for_function("state.activeLayer === 'tectonics'")


def test_many_classes_wrap_without_horizontal_scrolling(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    page.evaluate("selectMapView('biomes')")
    options = page.locator("#map-filter-class-options")
    options.wait_for()
    toggle = page.locator('[data-map-filter-action="collapse"]')
    if toggle.get_attribute("aria-expanded") == "true":
        toggle.click()
    toggle.click()
    more = page.locator('[data-map-filter-action="expand"]')
    if more.count():
        more.click()
    # Exercise long generated/custom class labels as well as many normal ones.
    options.locator('.map-filter-chip span').last.evaluate(
        "el => el.textContent = 'Very long geological province and coastal transition class'")
    legend = page.locator("#map-layer-legend")
    assert legend.evaluate("el => el.scrollWidth <= el.clientWidth + 1")
    for action in ["all", "none", "collapse"]:
        button = page.locator(f'[data-map-filter-action="{action}"]')
        button.scroll_into_view_if_needed()
        assert button.is_visible()
        assert button.evaluate("""el => {
          const box = el.getBoundingClientRect();
          const panel = el.closest('#map-layer-legend').getBoundingClientRect();
          return box.left >= panel.left && box.right <= panel.right;
        }""")
    options.locator('.map-filter-chip').last.scroll_into_view_if_needed()
    assert options.locator('.map-filter-chip').last.is_visible()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")

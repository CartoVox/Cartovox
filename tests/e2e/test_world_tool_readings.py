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
    atlas_page.open_world_tool('#btn-director-audit')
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
    page.locator(
        '#world-task-rail button[data-world-task="maps"]').click()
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


def test_map_library_and_hover_reading_survive_class_legend_changes(atlas_page):
    if atlas_page.viewport["width"] < 900:
        pytest.skip("compact World uses a bounded bottom sheet")
    page = atlas_page.page
    atlas_page.open_fixture_world()
    library = page.locator("#generated-map-library")
    if not library.is_visible():
        page.locator(
            '#world-task-rail button[data-world-task="maps"]').click()
        library.wait_for(state="visible")

    def choose(view_id):
        page.evaluate("view => selectMapView(view)", view_id)
        page.wait_for_function(
            "view => state.activeLayer === view", arg=view_id)
        page.evaluate("""() => new Promise(resolve => requestAnimationFrame(
          () => requestAnimationFrame(resolve)))""")

    def frame():
        return page.evaluate("""() => {
          const box = document.getElementById('generated-map-library')
            .getBoundingClientRect();
          const layout = document.querySelector('.studio-layout');
          return {
            top: Math.round(box.top), bottom: Math.round(box.bottom),
            left: Math.round(box.left), right: Math.round(box.right),
            width: Math.round(box.width), height: Math.round(box.height),
            dockClearance: layout.style.getPropertyValue('--world-bar-clearance'),
          };
        }""")

    choose("relief")
    baseline = frame()
    choose("biomes")
    toggle = page.locator('[data-map-filter-action="collapse"]')
    classes_open = toggle.get_attribute("aria-expanded") == "true"
    if not classes_open:
        toggle.click()
    expanded = frame()

    def same_column(now, then):
        # The drawer keeps its column and top edge; only its foot moves,
        # because it stops above the key, which grows with a class list.
        return all(now[key] == then[key] for key in ("top", "left", "right", "width"))

    def clear_of_readout():
        return page.evaluate("""() => {
          const readout = document.getElementById('map-dock-readout')
            .getBoundingClientRect();
          const library = document.getElementById('generated-map-library')
            .getBoundingClientRect();
          return readout.right <= library.left || library.right <= readout.left
            || readout.bottom <= library.top || library.bottom <= readout.top;
        }""")

    assert same_column(expanded, baseline), {
        "simple_map": baseline, "class_map": expanded}
    assert clear_of_readout()
    map_box = page.locator("#active-map-img").bounding_box()
    page.mouse.move(
        map_box["x"] + map_box["width"] * 0.52,
        map_box["y"] + map_box["height"] * 0.45,
    )
    page.wait_for_function("""() => {
      const reading = document.getElementById('map-hover-reading');
      return reading && !reading.hidden && reading.textContent
        && reading.textContent !== '…';
    }""")
    reading = page.locator("#map-hover-reading")
    reading_text = reading.text_content()
    expanded_reading = reading.bounding_box()
    expanded_readout = page.locator("#map-dock-readout").bounding_box()
    toggle.click()
    page.evaluate("""() => new Promise(resolve => requestAnimationFrame(
      () => requestAnimationFrame(resolve)))""")
    collapsed = frame()
    collapsed_reading = reading.bounding_box()
    collapsed_readout = page.locator("#map-dock-readout").bounding_box()
    assert reading.is_visible()
    assert reading.text_content() == reading_text
    assert same_column(collapsed, baseline), {
        "simple_map": baseline, "collapsed_classes": collapsed}
    assert clear_of_readout()
    assert collapsed_reading["width"] == expanded_reading["width"]
    assert collapsed_reading["height"] == expanded_reading["height"]
    assert collapsed_readout["width"] == expanded_readout["width"]
    assert page.evaluate("""() => {
      const readout = document.getElementById('map-dock-readout')
        .getBoundingClientRect();
      const library = document.getElementById('generated-map-library')
        .getBoundingClientRect();
      return readout.right <= library.left || library.right <= readout.left
        || readout.bottom <= library.top || library.bottom <= readout.top;
    }""")
    library_box = library.bounding_box()
    page.mouse.move(
        library_box["x"] + library_box["width"] / 2,
        library_box["y"] + min(40, library_box["height"] / 2),
    )
    assert reading.is_visible()
    assert reading.text_content() == reading_text
    title_box = page.locator("#world-task-rail").bounding_box()
    page.mouse.move(
        title_box["x"] + title_box["width"] / 2,
        title_box["y"] + title_box["height"] / 2,
    )
    page.wait_for_function(
        "document.getElementById('map-hover-reading').hidden")

"""Release-blocking saved-world journeys in desktop and compact layouts."""

from __future__ import annotations

import re

import pytest


pytestmark = pytest.mark.e2e


def test_library_world_and_primary_workspace_routing(atlas_page):
    page = atlas_page.page
    assert page.locator("#workspace-context-label").inner_text() == "Library"
    assert page.get_by_text("Meridian Test World", exact=True).count() >= 1

    atlas_page.open_fixture_world()
    assert page.locator("#active-world-title").inner_text() == "Meridian Test World"
    assert re.search(r"r0001.*1 revision", page.locator(
        "#active-world-badge").inner_text())
    page.locator("#active-map-img").wait_for(state="visible")
    page.wait_for_function(
        "document.querySelector('#active-map-img').naturalWidth > 0")

    atlas_page.open_workspace("write", "dossier")
    page.locator("#dossier-content h1").filter(
        has_text="Meridian Test World").wait_for(state="visible")
    atlas_page.open_tab("chronicle")
    assert page.locator("#chronicle-heading").inner_text() == "Founding Era"

    atlas_page.open_workspace("create", "explorer")
    page.locator("#create-start").wait_for(state="visible")
    assert page.locator("#create-start-choices button").count() >= 1
    atlas_page.open_workspace("home", "archive")
    page.get_by_role(
        "button", name="Open Meridian Test World", exact=True).wait_for(
            state="visible")
    atlas_page.open_workspace("world", "studio")
    assert page.locator("#active-world-title").inner_text() == "Meridian Test World"


def test_map_travel_and_fullscreen_controls(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()

    map_stage = page.locator("#map-container")
    initial_transform = map_stage.evaluate("element => element.style.transform")
    page.get_by_role("button", name="Zoom in", exact=True).click()
    assert map_stage.evaluate("element => element.style.transform") != initial_transform
    page.get_by_role("button", name="Actual size", exact=True).click()
    assert "scale(1)" in map_stage.evaluate(
        "element => element.style.transform")

    library_toggle = page.locator("#btn-toggle-map-library")
    expanded = library_toggle.get_attribute("aria-expanded")
    library_toggle.click()
    assert library_toggle.get_attribute("aria-expanded") != expanded
    library_toggle.click()
    assert library_toggle.get_attribute("aria-expanded") == expanded

    fullscreen = page.locator(
        "#map-viewport > .map-hud .map-fullscreen-toggle")
    # Headless Chromium exposes the native API but cannot reliably create a
    # display fullscreen. Atlas desktop shells use the app's supported
    # fallback path, which is the deterministic contract to exercise here.
    page.evaluate("""
        Object.defineProperty(document, 'fullscreenEnabled', {
          configurable: true, value: false
        })
    """)
    fullscreen.click()
    page.wait_for_function("""
        document.querySelector(
          '#map-viewport > .map-hud .map-fullscreen-toggle'
        ).getAttribute('aria-pressed') === 'true'
    """)
    page.keyboard.press("Escape")
    page.wait_for_function("""
        document.querySelector(
          '#map-viewport > .map-hud .map-fullscreen-toggle'
        ).getAttribute('aria-pressed') === 'false'
    """)

    atlas_page.open_tab("travel")
    start = page.locator("#travel-start")
    start.wait_for(state="visible")
    page.wait_for_function(
        "!document.querySelector('#travel-start').disabled")
    start.select_option("C1")
    page.locator("#travel-end").select_option("s1")
    page.locator("#travel-mode").select_option("foot")
    page.locator("#travel-season").select_option("annual")
    page.locator("#travel-profile").select_option("balanced")
    page.get_by_role("button", name="Calculate journey", exact=True).click()
    page.locator("#travel-results").get_by_text(
        "Estimated time", exact=True).wait_for(state="visible")
    assert "Westhaven" in page.locator("#travel-title").inner_text()
    assert "Eastmere" in page.locator("#travel-title").inner_text()


def test_campaign_and_chronicle_persist_across_reload(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_tab("campaign")

    summary = page.locator("#campaign-player-summary")
    summary.wait_for(state="visible")
    original_summary = summary.input_value()
    saved_summary = (
        f"Browser persistence check ({atlas_page.viewport['name']}).")
    summary.fill(saved_summary)
    page.get_by_role(
        "button", name="Save campaign profile", exact=True).click()
    page.locator("#campaign-status").filter(
        has_text="Campaign profile saved.").wait_for(state="visible")

    atlas_page.reload()
    # The remembered active project is restored without forcibly changing the
    # author's current lifecycle surface.
    page.locator("#active-world-badge").filter(
        has_text="r0001").wait_for(state="attached")
    atlas_page.open_workspace("world", "studio")
    atlas_page.open_tab("campaign")
    summary.wait_for(state="visible")
    assert summary.input_value() == saved_summary

    # Restore the baseline so viewport parametrization and reruns remain
    # independent even if CI changes their execution order.
    summary.fill(original_summary)
    page.get_by_role(
        "button", name="Save campaign profile", exact=True).click()
    page.locator("#campaign-status").filter(
        has_text="Campaign profile saved.").wait_for(state="visible")

    atlas_page.open_workspace("write", "dossier")
    atlas_page.open_tab("chronicle")
    assert page.locator("#chronicle-era-title").input_value() == "Founding Era"
    assert page.locator("#chronicle-events").get_by_text(
        "Meridian Road opened", exact=True).count() == 1

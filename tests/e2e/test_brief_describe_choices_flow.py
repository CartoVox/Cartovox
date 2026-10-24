"""Describe's three approved choices, in a real browser.

Rule words suggest a Rainfall and never set one; Prefer is a box of its own
whose checks score without ruling a world out; and a new land shape brings
its own starter values to every field the author has not set, and says so.
"""

from __future__ import annotations

import pytest

from world.brief import starter_brief


pytestmark = pytest.mark.e2e


def _describe(atlas_page):
    """Describe with its reading showing: the start chooser answered."""
    page = atlas_page.page
    atlas_page.open_workspace("create", "explorer")
    generate = page.get_by_role("button", name="Generate a new world")
    if generate.is_visible():
        generate.click()
        page.get_by_role("button", name="Writing and world building").click()
    page.locator("#brief-tab-limits").wait_for(state="visible")
    page.locator("#brief-reading").wait_for(state="visible")
    return page


def test_a_rule_offers_its_rainfall_and_only_apply_sets_it(atlas_page):
    page = _describe(atlas_page)
    page.locator("#brief-tab-limits").click()
    page.locator("#brief-avoid").fill("jungles")
    cue = page.locator("#brief-thesis-reading .thesis-cue").filter(
        has_text="Rainfall: Arid (from “Avoid: jungles”)")
    cue.wait_for(state="visible")
    # The reading changed nothing: Rainfall is what the page says it is.
    assert page.locator("#brief-wetness").input_value() == "auto"
    cue.get_by_role("button", name="Apply").click()
    page.wait_for_function(
        "document.getElementById('brief-wetness').value === 'arid'")
    cue.locator("em", has_text="set").wait_for(state="visible")


def test_prefer_is_a_box_whose_checks_score_and_it_survives_a_reload(atlas_page):
    page = _describe(atlas_page)
    page.locator("#brief-tab-limits").click()
    page.locator("#brief-prefer").fill("many islands")
    checks = page.locator("#brief-thesis-reading .thesis-checklist")
    checks.locator("li.is-measured", has_text="Prefer: many islands").wait_for(
        state="visible")
    atlas_page.reload()
    page = _describe(atlas_page)
    page.locator("#brief-tab-limits").click()
    assert page.locator("#brief-prefer").input_value() == "many islands"


def test_a_new_land_shape_brings_its_own_values_and_keeps_the_authors(atlas_page):
    fjordland, drowned = starter_brief("fjordland"), starter_brief("drowned")
    page = _describe(atlas_page)
    page.locator("#brief-tab-land").click()
    page.locator('#preset-pills .pill-btn[data-preset="fjordland"]').click()
    page.wait_for_function(
        "value => document.getElementById('brief-coasts').value === value",
        arg=fjordland["geology"]["coasts"])
    note = page.locator("#brief-geography-note")
    note.wait_for(state="visible")
    assert note.inner_text().startswith("Fjordland")
    # One choice of the author's own, then another shape.
    page.locator("#brief-tab-planet").click()
    page.locator("#brief-wetness").select_option("lush")
    page.locator("#brief-tab-land").click()
    page.locator('#preset-pills .pill-btn[data-preset="drowned"]').click()
    page.wait_for_function(
        "value => document.getElementById('brief-mountains').value === value",
        arg=drowned["geology"]["mountains"])
    assert page.locator("#brief-coasts").input_value() == drowned["geology"]["coasts"]
    assert page.locator("#brief-wetness").input_value() == "lush"
    if drowned["climate"]["wetness"] != "lush":
        note.filter(has_text="Your own Rainfall (Lush) stays as you set it.").wait_for(
            state="visible")


def test_planet_selection_applies_only_unset_starters_and_rebases_advanced(atlas_page):
    page = _describe(atlas_page)
    page.locator('#brief-tab-planet').click()
    page.locator('#planet-pills [data-profile="glaciated"]').click()
    page.wait_for_function("state.activeBrief.geology.coasts === 'fjorded'")
    assert page.locator('#brief-temperature').input_value() == 'auto'
    # The Ice age is a glacial maximum since 3783e915: tropics 2 °C cooler.
    page.wait_for_function("state.settingsBaseline.equator_sst_c === 27.5")
    page.locator('#brief-tab-land').click()
    page.locator('#brief-coasts').select_option('broken')
    page.locator('#brief-tab-planet').click()
    page.locator('#planet-pills [data-profile="tropical"]').click()
    page.wait_for_function("state.settingsBaseline.equator_sst_c === 32")
    assert page.locator('#brief-coasts').input_value() == 'broken'
    assert page.locator('#brief-temperature').input_value() == 'auto'
    atlas_page.reload()
    page = _describe(atlas_page)
    assert page.locator('#brief-coasts').input_value() == 'broken'
    page.wait_for_function("planetClassificationDomain.currentProfile() === 'tropical'")
    # A fresh reset must compose its starter after the planet returns to Earth.
    page.locator('#brief-tab-planet').click()
    page.locator('#planet-pills [data-profile="glaciated"]').click()
    page.locator('#btn-reset-create-defaults').click()
    page.locator('#text-input-modal').get_by_role('button', name='Start a new brief', exact=True).click()
    page.wait_for_function("planetClassificationDomain.currentProfile() === 'earthlike' && state.activeBrief.geology.coasts === 'auto'")
    page.wait_for_function("state.settingsBaseline.equator_sst_c === 29.5")

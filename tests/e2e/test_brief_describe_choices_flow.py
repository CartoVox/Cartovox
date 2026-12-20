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
    generate = page.get_by_role("button", name="Generate a world")
    if generate.is_visible():
        generate.click()
        page.get_by_role("button", name="Writing and world building").click()
    page.locator("#brief-tab-limits").wait_for(state="visible")
    page.locator("#brief-reading").wait_for(state="visible")
    return page


def test_a_rainfall_chip_applies_the_rule_and_can_restore_the_previous_value(atlas_page):
    page = _describe(atlas_page)
    page.locator("#brief-tab-limits").click()
    page.locator("#brief-avoid").fill("jungles")
    cue = page.locator('#brief-thesis-reading .thesis-chip.is-applied').filter(has_text='Rainfall')
    cue.wait_for()
    assert page.locator('#brief-wetness').input_value() == 'arid'
    cue.locator('[data-thesis-chip-remove]').click()
    page.wait_for_function("document.getElementById('brief-wetness').value === 'auto'")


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
    assert note.inner_text().startswith("Choosing Fjordland")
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
    page.locator('#brief-actions').click()
    page.locator('#btn-reset-create-defaults').click()
    page.locator('#text-input-modal').get_by_role('button', name='Start a new brief', exact=True).click()
    page.wait_for_function("planetClassificationDomain.currentProfile() === 'earthlike' && state.activeBrief.geology.coasts === 'auto'")
    page.wait_for_function("state.settingsBaseline.equator_sst_c === 29.5")


@pytest.mark.viewports("desktop", "minimum", reason="Check the full and short Create layouts")
def test_source_draft_variation_and_returning_to_advanced(atlas_page):
    from playwright.sync_api import expect

    page = _describe(atlas_page)
    page.locator("#create-route-change").click()
    expect(page.locator('[data-route-choice="generate"]')).to_be_focused()
    page.get_by_role("button", name="Use current brief").click()
    page.locator("#btn-brief-write").click()
    words = "Three continents with an inland sea, cold mountains and two moons."
    page.locator("#brief-thesis").fill(words)
    reading = page.locator("#brief-thesis-reading")
    expect(reading.locator(".thesis-unsupported")).to_contain_text("dominant moon")
    reading.locator('[data-brief-control="brief-temperature"]').first.click()
    expect(page.locator("#brief-temperature")).to_be_focused()
    page.locator("#brief-temperature").select_option(index=1)
    expect(page.locator("#brief-thesis")).to_have_value(words)
    page.locator("#brief-tab-land").click()
    lock = page.locator("#land-required")
    expect(lock).to_contain_text("3 major continents")
    page.locator("#brief-coasts").select_option(index=2)
    page.locator("#reset-brief-land").click()
    expect(lock).to_contain_text("3 major continents")

    page.locator("#brief-tab-planet").click()
    expect(page.locator("#planet-pills button:visible")).to_have_count(5)
    page.locator("#planet-show-all").click()
    page.locator('[data-planet="dim_star"]').click()
    expect(page.locator("#planet-pills button:visible").first).to_have_attribute("data-profile", "dim_star")
    capture = """() => [JSON.parse(localStorage.getItem('fantasymap.worldBrief')),
        AtlasEditorBridge.briefTouched(), document.querySelector('#preset-pills .active').dataset.preset,
        document.querySelector('#planet-pills .active').dataset.profile]"""
    before = page.evaluate(capture)
    page.locator("#btn-create-surprise").click()
    page.locator("#btn-create-undo-surprise").click()
    expect(page.locator("#btn-create-undo-surprise")).to_be_hidden()
    assert page.evaluate(capture) == before

    page.locator("#brief-tab-peoples").click()
    page.locator("#brief-density").select_option("dense")
    expect(page.locator("#brief-section-peoples .brief-town-dots i")).to_have_count(14)
    page.locator("#brief-tab-tongues").click()
    page.locator('[data-family-rule="motu"][data-rule="allowed"]').click()
    expect(page.locator("#brief-section-tongues [data-town-examples]")).to_contain_text("Motu ·")
    page.locator("#brief-tab-advanced").click()
    radius = page.locator('#settings-body [data-setting="radius_km"]')
    radius.press("ArrowUp")
    radius.press("Tab")
    page.locator("#brief-tab-land").click()
    page.locator("#brief-tab-advanced").click()
    expect(page.locator("#settings-changed-only")).to_be_checked()
    expect(radius).to_be_visible()
    expect(page.locator('#settings-body [data-setting-row]:not(.dirty):visible')).to_have_count(0)
    page.locator("#settings-changed-only").uncheck()
    expect(page.locator('#settings-body [data-setting-row]:not(.dirty):visible').first).to_be_visible()


@pytest.mark.viewports("minimum", "desktop", reason="Translated Create strip and short Advanced pane")
def test_route_and_land_constraints_leave_room_to_edit(atlas_page):
    from playwright.sync_api import expect

    page = _describe(atlas_page)
    page.set_viewport_size(dict(width=960, height=640) if atlas_page.viewport["name"] == "minimum"
                           else dict(width=1440, height=900))
    page.locator("#btn-brief-write").click()
    page.locator("#brief-thesis").fill("Three continents, an inland sea, cold mountains and two moons.")
    lock = page.locator("#land-required")
    expect(lock).to_contain_text("3 major continents")
    page.locator("#brief-tab-land").click()
    lock.scroll_into_view_if_needed()
    expect(lock).to_be_in_viewport(ratio=0.99)
    assert lock.evaluate("e => e.closest('.brief-panel').scrollWidth <= e.closest('.brief-panel').clientWidth + 1")
    page.evaluate("atlasAppSettings.set({appearance:{language:'de', textScale:1.25}})")
    title = page.locator("#create-route-title")
    expect(title).to_contain_text("Welt")
    assert title.evaluate("e => e.clientWidth > 0 && e.offsetHeight < 4 * parseFloat(getComputedStyle(e).lineHeight)")
    page.locator("#brief-tab-advanced").click()
    radius = page.locator('#settings-body [data-setting="radius_km"]')
    radius.click()
    expect(radius).to_be_in_viewport()
    radius.press("ArrowUp")
    radius.press("Tab")
    expect(page.locator("#btn-settings-undo")).to_be_enabled()

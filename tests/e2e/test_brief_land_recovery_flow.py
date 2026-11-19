"""Explicit land-target recovery keeps ambiguous drafts and authored ranges."""
import json
import os
from pathlib import Path

import pytest

from e2e.test_v082_flow import open_create

pytestmark = pytest.mark.e2e


def _restore_offline_storage(atlas_page, script, arg=None):
    """Seed the saved session while the editor and its autosave are closed."""
    try:
        atlas_page.leave()
    finally:
        atlas_page.failures.ignore_navigation_aborts = False
    atlas_page.page.evaluate(script, arg)
    atlas_page.page.goto(atlas_page.server.url, wait_until="domcontentloaded")
    atlas_page.wait_until_settled()


def test_restored_target_release_starter_and_reload_are_deliberate(atlas_page, tmp_path):
    from playwright.sync_api import expect
    from world.brief import starter_brief

    page = open_create(atlas_page)
    shots = Path(os.environ.get("CARTOVOX_BRIEF_LAND_SHOTS", str(tmp_path)))
    shots.mkdir(parents=True, exist_ok=True)
    suffix = atlas_page.viewport["name"]
    authored = "Keep the named islands as authored lore."
    page.wait_for_function("state.activeBrief && state.briefStarters?.length > 0")
    # Seed a legacy autosave with deliberately absent ownership provenance.
    # The app must restore the range, not silently assume it was a default.
    legacy = starter_brief()
    legacy.update(schema_version=2, thesis=authored)
    legacy["topology"]["land_fraction"] = [.26, .36]
    _restore_offline_storage(atlas_page, """brief => {
      localStorage.setItem('fantasymap.worldBrief',JSON.stringify(brief));
      localStorage.removeItem('fantasymap.worldBriefTouched');
      localStorage.setItem('fantasymap.planetProfile','thin_cold');
    }""", legacy)
    open_create(atlas_page)
    page.locator("#brief-tab-land").click()
    page.wait_for_function("planetClassificationDomain.currentProfile()==='thin_cold'")
    land = page.get_by_role("combobox", name="Land coverage", exact=True)
    expect(land).to_have_value("balanced")
    note = page.locator("#brief-land-source-note")
    release = page.get_by_role("button", name="Use land shape & planet", exact=True)
    expect(note).to_contain_text("targets 31% land")
    expect(release).to_be_visible()
    assert page.evaluate("state.activeBrief.topology.land_fraction") == [.26, .36]
    assert page.locator("#brief-thesis").input_value() == authored
    assert "brief-land-source-note" in land.get_attribute("aria-describedby").split()
    release.scroll_into_view_if_needed()
    release.click(trial=True)
    assert release.evaluate("""el => {
      const r=el.getBoundingClientRect();
      return r.left>=0 && r.right<=innerWidth && r.top>=0 && r.bottom<=innerHeight;
    }""")
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.screenshot(path=str(shots / f"restored-target-{suffix}.png"))

    # Only this click releases the target; the source text survives it.
    release.click()
    expect(land).to_have_value("auto")
    expect(release).to_be_hidden()
    expect(note).to_have_text("Land coverage follows the land shape and planet.")
    assert land.evaluate("el=>el===document.activeElement")
    released = page.evaluate("JSON.parse(localStorage.getItem('fantasymap.worldBrief'))")
    assert released["topology"]["land_fraction"] is None
    assert released["thesis"] == authored
    assert "brief-land" in page.evaluate("JSON.parse(localStorage.getItem('fantasymap.worldBriefTouched'))")

    # A deliberate geography change must retain the automatic coverage choice.
    page.locator('#preset-pills [data-preset="pangaea"]').click()
    page.wait_for_function("state.activePreset==='pangaea'")
    assert page.evaluate("state.activeBrief.topology.land_fraction") is None
    page.evaluate("collectBrief()")
    atlas_page.reload()
    open_create(atlas_page)
    page.locator("#brief-tab-land").click()
    expect(land).to_have_value("auto")
    expect(release).to_be_hidden()
    assert page.locator("#brief-thesis").input_value() == authored
    page.screenshot(path=str(shots / f"released-reloaded-{suffix}.png"))

    # Returning to Balanced coverage is a fresh, deliberate authored choice;
    # it remains explicit after reload, despite matching the historical default.
    land.select_option("balanced")
    deliberate = page.evaluate("JSON.parse(localStorage.getItem('fantasymap.worldBrief'))")
    assert deliberate["topology"]["land_fraction"] == [.26, .36]
    atlas_page.reload()
    open_create(atlas_page)
    page.locator("#brief-tab-land").click()
    expect(land).to_have_value("balanced")
    expect(release).to_be_visible()

    # An API/recipe range between named bands stays exact across prose edits.
    _restore_offline_storage(atlas_page, """() => {
      const brief=JSON.parse(localStorage.getItem('fantasymap.worldBrief'));
      brief.topology.land_fraction=[.285,.325];
      localStorage.setItem('fantasymap.worldBrief',JSON.stringify(brief));
    }""")
    open_create(atlas_page)
    page.locator("#brief-tab-land").click()
    expect(note).to_contain_text("targets 30.5% land")
    page.locator("#brief-tab-story").click()
    page.locator("#brief-thesis").fill(authored + " Another authored sentence.")
    exact = page.evaluate("JSON.parse(localStorage.getItem('fantasymap.worldBrief'))")
    assert exact["topology"]["land_fraction"] == [.285, .325]
    assert exact["thesis"] == authored + " Another authored sentence."
    page.locator("#brief-tab-land").click()
    page.screenshot(path=str(shots / f"custom-range-{suffix}.png"))
    (shots / f"lifecycle-{suffix}.json").write_text(json.dumps({
        "released": released, "deliberate": deliberate, "custom_after_prose": exact,
        "control_name": "Land coverage", "action_name": "Use land shape & planet",
    }, indent=2) + "\n")

"""Real-browser coverage for shared status and prerequisite communication."""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone

import pytest
from playwright.sync_api import expect


pytestmark = pytest.mark.e2e


def test_destructive_settings_reset_uses_the_atlas_confirmation(atlas_page):
    page = atlas_page.page
    page.locator("#app-settings-launcher").click()
    settings = page.locator("#app-settings")
    settings.wait_for(state="visible")
    page.locator('[data-settings-section="data"]').click()
    settings.locator("[data-settings-reset-all]").scroll_into_view_if_needed()
    settings.locator("[data-settings-reset-all]").click()

    confirmation = page.locator("#text-input-modal")
    confirmation.wait_for(state="visible")
    assert "Reset every app setting" in confirmation.locator(
        "#text-input-title").inner_text()
    description = confirmation.locator("#text-input-description").inner_text()
    # The copy says "saved history" now; the promise is the same one.
    assert "worlds, maps, lore, saved history, named recipes and project backups" in description
    assert confirmation.get_by_role(
        "button", name="Reset app settings", exact=True).is_visible()
    assert settings.get_attribute("inert") is not None
    assert settings.get_attribute("aria-hidden") == "true"
    confirmation.get_by_role("button", name="Cancel", exact=True).last.click()
    confirmation.wait_for(state="hidden")
    assert settings.is_visible()
    assert settings.get_attribute("inert") is None
    assert settings.get_attribute("aria-hidden") is None


def test_tracked_work_shows_itself_and_hands_the_control_back(atlas_page):
    page = atlas_page.page
    atlas_page.open_workspace("home", "archive")
    # The assertions measure exactly 67 seconds. Time spent by the driver
    # between run_for calls must not add another tick on a busy machine.
    now = datetime.now(timezone.utc)
    page.clock.install(time=now)
    page.clock.pause_at(now + timedelta(seconds=5))
    # A control of the page's own, enabled and with an icon, so the restore
    # has children and a tooltip to hand back exactly.
    page.evaluate("""() => {
      const button = document.createElement('button');
      button.id = 'track-probe'; button.className = 'btn';
      button.title = 'Probe tooltip';
      button.innerHTML = '<svg class="icon" width="8" height="8"></svg> Probe';
      document.body.appendChild(button);
      window.restingProbe = button.innerHTML;
      window.releaseProbe = null;
      window.probeDone = window.AtlasInteractionState.track(document,
        () => new Promise(resolve => { window.releaseProbe = resolve; }),
        { control: button, working: 'Probing…',
          notice: { title: 'Still probing', detail: 'Held for the test.' } });
    }""")
    probe = page.locator("#track-probe")
    assert probe.get_attribute("aria-busy") == "true"
    assert probe.is_disabled()
    assert probe.locator(".busy-spinner").count() == 1
    assert probe.inner_text().strip() == "Probing…"
    assert "Working on it" in probe.get_attribute("data-disabled-reason")
    page.clock.run_for(1000)
    bar = page.locator("#app-activity-bar")
    # A Library request may already own the shared reveal timer, started
    # before the clock was installed. Let that real timer fire as well.
    expect(bar).to_have_class(re.compile(r"\bis-active\b"))
    page.clock.run_for(2000)
    assert probe.inner_text().strip() == "Probing… 3 s"
    notice = page.locator(".interaction-notice.is-loading", has_text="Still probing")
    assert notice.count() == 0
    page.clock.run_for(4000)
    notice.wait_for(state="visible")
    page.clock.run_for(60000)
    assert notice.is_visible()
    assert probe.inner_text().strip() == "Probing… 1 min 07 s"
    page.clock.resume()
    page.evaluate("async () => { window.releaseProbe(); await window.probeDone; }")
    assert notice.count() == 0
    assert not probe.is_disabled()
    assert probe.get_attribute("aria-busy") is None
    assert probe.get_attribute("aria-disabled") != "true"
    assert page.evaluate(
        "() => document.getElementById('track-probe').innerHTML === window.restingProbe")
    assert probe.get_attribute("data-disabled-reason") is None
    # Idle workspace reads share the bar. The probe has handed back its
    # control, and the bar clears when the remaining requests finish.
    page.locator("#app-activity-bar.is-active").wait_for(state="detached")


@pytest.mark.parametrize("first_finished", ["first", "second"])
@pytest.mark.parametrize("reject_first", [False, True])
def test_overlapping_reads_release_regions_only_when_both_finish(
        atlas_page, first_finished, reject_first):
    page = atlas_page.page
    held = {}

    def hold(route):
        key = route.request.url.rsplit("=", 1)[-1]
        held[key] = route

    page.route("**/api/settings?busy-region=*", hold)
    with page.expect_request("**/api/settings?busy-region=first"), \
            page.expect_request("**/api/settings?busy-region=second"):
        page.evaluate("""rejectFirst => {
          const regions = ["world-dashboard", "atlas-pack-list"]
            .map(id => document.getElementById(id));
          window.busyRegionTasks = {};
          for (const key of ["first", "second"]) {
            window.busyRegionTasks[key] = window.AtlasInteractionState.track(
              document, async () => {
                const response = await fetch("/api/settings?busy-region=" + key);
                const value = await response.json();
                if (rejectFirst && value.reject) throw new Error("read failed");
                return value;
              }, {region: regions, notice: false}
            ).then(value => ({value}), error => ({error: error.message}));
          }
        }""", reject_first)

    regions = [page.locator("#world-dashboard"), page.locator("#atlas-pack-list")]
    for region in regions:
        assert region.get_attribute("aria-busy") == "true"
        assert "busy-region" in region.get_attribute("class").split()

    held[first_finished].fulfill(
        status=200, content_type="application/json",
        body='{"reject": true}' if reject_first else '{"read": "first"}')
    result = page.evaluate(
        "async key => await window.busyRegionTasks[key]", first_finished)
    if reject_first:
        assert result == {"error": "read failed"}
    for region in regions:
        assert region.get_attribute("aria-busy") == "true"
        assert "busy-region" in region.get_attribute("class").split()

    remaining = "second" if first_finished == "first" else "first"
    held[remaining].fulfill(status=200, content_type="application/json",
                            body='{"read": "second"}')
    page.evaluate("async key => await window.busyRegionTasks[key]", remaining)
    for region in regions:
        assert region.get_attribute("aria-busy") is None
        assert "busy-region" not in region.get_attribute("class").split()
    page.unroute("**/api/settings?busy-region=*")


def test_opening_draws_the_saved_preview_before_the_full_map(atlas_page):
    page = atlas_page.page
    atlas_page.open_workspace("home", "archive")
    held = []
    holding = True
    match = "**/api/worlds/*/file/01_relief.png*"
    record = "**/api/worlds/world_professionalization"
    catalog = re.compile(r"/api/worlds/world_professionalization/maps(?:\?part=opening)?$")
    held_catalog = []

    def hold(route):
        if holding:
            held.append(route)
        else:
            route.continue_()

    def hold_catalog(route):
        if holding:
            held_catalog.append(route)
        else:
            route.continue_()

    page.route(match, hold)
    page.route(record, hold)
    page.route(catalog, hold_catalog)
    try:
        page.locator('#archive-grid button.card-media-open[data-world-id="world_professionalization"]').click()
        page.locator("#tab-studio.active").wait_for(state="visible")
        expect(page.locator("#home-map-preview")).to_be_visible(timeout=15_000)
        page.wait_for_function("""() => {
          const preview = document.querySelector('#home-map-preview img');
          return preview?.naturalWidth === 640 && preview?.naturalHeight === 320
            && !document.getElementById('active-map-img')?.naturalWidth;
        }""")
        assert held_catalog, "the preview is visible while the catalogue is still held"
        # A region world's busy card over its preview stands clear of the
        # map's toolbar. This world opens without the card, so it is shown
        # here as openSubject (continent-maps.js) shows it.
        card, rail = page.evaluate("""() => {
          const card = document.getElementById('map-loading-state');
          card.classList.remove('hidden');
          const top = card.getBoundingClientRect().top;
          card.classList.add('hidden');
          return [top, document.getElementById('world-task-rail').getBoundingClientRect().bottom];
        }""")
        assert card >= rail
        active_notice = page.locator("#interaction-notices .interaction-notice").filter(has_text="Still opening")
        expect(active_notice.first).to_be_visible(timeout=10_000)
        page.wait_for_function("""() => {
          const toast = document.querySelector('#interaction-notices .interaction-notice');
          const fit = document.getElementById('btn-zoom-reset');
          return toast?.getBoundingClientRect().bottom < fit?.getBoundingClientRect().top;
        }""")
    finally:
        holding = False
        for route in held + held_catalog:
            route.continue_()
        page.unroute(catalog)
        page.unroute(match)
        page.unroute(record)
    atlas_page.wait_for_map_ready(timeout=60_000)
    expect(page.locator("#home-map-preview")).to_be_hidden()


@pytest.mark.viewports("desktop", "minimum", reason="the hint's place against the window's end")
def test_a_blocked_controls_reason_never_covers_the_control(atlas_page):
    # Cancel run stands at the foot of the window: its reason was drawn on it.
    page = atlas_page.page
    for edge in ("top", "bottom"):
        page.evaluate("""edge => {
          document.getElementById('foot-button')?.remove();
          const button = document.createElement('button');
          button.id = 'foot-button';
          button.textContent = 'Cancel run';
          button.style.cssText = `position:fixed;${edge}:12px;right:200px;z-index:2147483000`;
          document.body.append(button);
          AtlasInteractionState.setDisabled(button, true, 'The run stops at the next safe point.');
        }""", edge)
        page.locator("#foot-button").hover(force=True)
        reason = page.locator("#disabled-action-tooltip")
        expect(reason).to_contain_text("next safe point")
        tip, button = reason.bounding_box(), page.locator("#foot-button").bounding_box()
        assert tip["y"] >= button["y"] + button["height"] or tip["y"] + tip["height"] <= button["y"], (edge, tip, button)
        assert tip["y"] >= 0 and tip["y"] + tip["height"] <= page.viewport_size["height"]
        page.mouse.move(5, 300)

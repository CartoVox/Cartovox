"""Real-browser coverage for shared status and prerequisite communication."""

from __future__ import annotations

import pytest
from playwright.sync_api import expect


pytestmark = pytest.mark.e2e


def test_empty_states_disabled_reasons_and_notices_are_actionable(atlas_page):
    page = atlas_page.page

    atlas_page.open_workspace("create", "explorer")
    page.get_by_role("button", name="Generate a new world").click()
    page.get_by_role(
        "button", name="Writing and world building").click()
    # Candidates owns the search controls, even before the first result.
    step = page.locator("#create-step-candidates")
    assert step.get_attribute("aria-disabled") == "false"
    step.click()
    assert page.locator("#btn-roll-batch").is_visible()
    empty = page.locator('#seed-grid [data-interaction-state="empty"]')
    empty.wait_for(state="attached")
    assert "Ready to search" in empty.text_content()
    assert "Your recent searches will stay available here" in empty.text_content()
    assert empty.get_by_role("button").count() == 0

    atlas_page.open_workspace("world", "studio")
    atlas_page.open_tab("travel")
    solve = page.locator("#travel-solve")
    assert solve.is_disabled()
    reason = solve.get_attribute("data-disabled-reason")
    assert "Open a committed world" in reason
    assert solve.get_attribute("aria-description") == reason
    solve.hover()
    tooltip = page.locator("#disabled-action-tooltip")
    tooltip.wait_for(state="visible")
    assert tooltip.inner_text() == reason

    atlas_page.open_workspace("write", "dossier")
    obsidian = page.locator("#btn-export-obsidian-zip")
    assert obsidian.is_disabled()
    assert "Open a committed world" in obsidian.get_attribute(
        "data-disabled-reason")

    # Exercise the notice through a real recoverable operation failure. The
    # fixture remains untouched because the request never reaches Studio.
    atlas_page.open_workspace("home", "archive")
    atlas_page.open_fixture_world()
    page.route(
        "**/api/worlds/*/checkpoint",
        lambda route: route.fulfill(
            status=200,
            content_type="application/json",
            body="simulated malformed response",
        ),
    )
    # The dashboard lives in the World drawer, which the map-first shell
    # keeps collapsed until an author opens it.
    atlas_page.open_world_panel()
    page.get_by_role("button", name="Create named checkpoint").click()
    page.locator("#text-input-value").fill("Notice recovery check")
    page.get_by_role("button", name="Create checkpoint", exact=True).click()
    notice = page.locator("#interaction-notices .interaction-notice").last
    notice.wait_for(state="visible")
    assert "Checkpoint was not created" in notice.inner_text()
    assert "active revision is unchanged" in notice.inner_text()


def test_destructive_settings_reset_uses_the_atlas_confirmation(atlas_page):
    page = atlas_page.page
    page.locator("#app-settings-launcher").click()
    settings = page.locator("#app-settings")
    settings.wait_for(state="visible")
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
    page.clock.install()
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
    assert "is-active" in bar.get_attribute("class")
    page.clock.run_for(2000)
    assert probe.inner_text().strip() == "Probing… 3 s"
    notice = page.locator(".interaction-notice.is-loading", has_text="Still probing")
    assert notice.count() == 0
    page.clock.run_for(4000)
    notice.wait_for(state="visible")
    page.clock.run_for(60000)
    assert notice.is_visible()
    assert probe.inner_text().strip() == "Probing… 1 min 07 s"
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


def test_a_slow_request_raises_the_activity_bar(atlas_page):
    page = atlas_page.page
    atlas_page.open_workspace("home", "archive")
    held = []

    def hold_probe(route):
        held.append(route)
        page.evaluate("window.activityProbeHeld = true")

    # Let the idle workspace load its own settings and help requests.
    page.route(lambda url: url.endswith("/api/settings?probe=1"), hold_probe)
    page.evaluate("() => { window.slowRequest = fetch('/api/settings?probe=1'); }")
    page.wait_for_function("window.activityProbeHeld === true")
    bar = page.locator("#app-activity-bar.is-active")
    bar.wait_for(state="attached", timeout=5000)
    held[0].fulfill(status=200, content_type="application/json", body="{}")
    page.evaluate("async () => { await window.slowRequest; }")
    page.wait_for_function(
        "() => !document.getElementById('app-activity-bar').classList.contains('is-active')")


def test_opening_a_world_shows_it_on_the_button_that_started_it(atlas_page):
    page = atlas_page.page
    atlas_page.open_workspace("home", "archive")
    # Hold the world's detail request so the wait is long enough to see.
    held = []

    def hold(route):
        if held:
            route.continue_()
        else:
            held.append(route)
            page.evaluate("window.__testHeldWorldDetails = true")

    page.route("**/api/worlds/*", hold)
    card = page.locator("#archive-grid article.world-card").filter(
        has_text="Meridian Test World")
    # By its action, not its name: the name reads "Opening…" while it works.
    button = card.locator('.card-actions button[data-ui-action="open-world"]')
    with page.expect_request("**/api/worlds/*"):
        button.click()
    page.wait_for_function(
        "() => document.querySelector('#archive-grid .card-actions button.is-busy') !== null")
    assert button.get_attribute("aria-busy") == "true"
    assert button.is_disabled()
    assert button.locator(".busy-spinner").count() == 1
    assert button.inner_text().strip() == "Opening…"
    assert page.locator("#world-dashboard").get_attribute("aria-busy") == "true"
    # The button becomes busy before lazy World assets finish loading.
    # Wait for the held request itself before releasing that operation.
    page.wait_for_function("window.__testHeldWorldDetails === true")
    assert len(held) == 1, "opening a world must hold its saved details"
    held[0].fulfill(response=held[0].fetch())
    page.locator("#tab-studio.active").wait_for(state="visible")
    page.wait_for_function("""() =>
      document.getElementById('active-world-title')?.textContent
        ?.includes('Meridian Test World')
    """)
    page.wait_for_function(
        "() => document.getElementById('world-dashboard').getAttribute('aria-busy') === null")
    page.unroute("**/api/worlds/*")
    # The dashboard releases once it is drawn. The initiating button stays
    # busy until the open also finishes reading the other world panels.
    expect(button).not_to_have_attribute("aria-busy", "true", timeout=30_000)
    assert button.get_attribute("aria-busy") is None
    assert not button.is_disabled()
    assert button.inner_text().strip() == "Open"
    assert button.locator(".busy-spinner").count() == 0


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


def test_controls_added_during_loading_unlock_with_their_fieldset(atlas_page):
    page = atlas_page.page
    page.evaluate('''async () => {
      const group = document.createElement('fieldset');
      group.id = 'loading-example'; group.disabled = true;
      document.querySelector('main').prepend(group);
      const button = document.createElement('button');
      button.id = 'loading-choice'; button.textContent = 'Choose the loaded map';
      button.addEventListener('click', () => button.textContent = 'Map chosen');
      group.append(button);
      // Let the real disabled-explanation observer see the inherited state.
      await new Promise(resolve => setTimeout(resolve, 0));
    }''')
    choice = page.locator('#loading-choice')
    assert choice.is_disabled()
    assert choice.evaluate('(node) => node.disabled') is False
    page.locator('#loading-example').evaluate('(node) => node.disabled = false')
    choice.click()
    assert choice.inner_text() == 'Map chosen'
    assert choice.get_attribute('aria-disabled') != 'true'


def test_opening_draws_the_saved_preview_before_the_full_map(atlas_page):
    page = atlas_page.page
    atlas_page.open_workspace("home", "archive")
    held = []
    holding = True
    match = "**/api/worlds/*/file/01_relief.png*"
    record = "**/api/worlds/world_professionalization"
    catalog = "**/api/worlds/world_professionalization/maps"
    held_catalog = []

    def hold(route):
        if holding:
            held.append(route)
        else:
            route.continue_()

    page.route(match, hold)
    page.route(record, hold)
    page.route(catalog, held_catalog.append)
    try:
        page.locator('#archive-grid button.card-media-open[data-world-id="world_professionalization"]').click()
        page.locator("#tab-studio.active").wait_for(state="visible")
        expect(page.locator("#home-map-preview")).to_be_visible(timeout=15_000)
        page.wait_for_function("""() => {
          const preview = document.querySelector('#home-map-preview img');
          return preview?.naturalWidth === 160 && preview?.naturalHeight === 80
            && !document.getElementById('active-map-img')?.naturalWidth;
        }""")
        assert held_catalog, "the preview is visible while the catalogue is still held"
        held_catalog.pop().continue_()
        page.wait_for_function("""() =>
          document.getElementById('active-map-img')?.getAttribute('src')?.includes('01_relief.png')
        """)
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

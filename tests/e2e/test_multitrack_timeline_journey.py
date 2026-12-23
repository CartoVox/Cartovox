"""Browser journey for B11 Multi-track timeline (swimlanes, zoom scales, causal links, alerts)."""

from __future__ import annotations

import json

import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e


def test_multitrack_timeline_opens_zooms_and_toggles_swimlanes(atlas_page):
    page = atlas_page.page
    history = {"schema_version": 1, "active_era_id": "early", "eras": [{
        "id": "early", "title": "Early", "start_year": 0, "end_year": 40, "events": [
            {"id": "fair", "title": "First Fair", "year": 5, "type": "politics",
             "geometry": {"type": "point", "coordinates": [0, 0]}},
        ]}]}
    (atlas_page.server.world_dir / "historical_map.json").write_text(json.dumps(history))
    atlas_page.open_fixture_world()
    atlas_page.open_workspace("write", "chronicle")

    trigger = page.locator("#btn-open-multitrack-timeline")
    group = trigger.locator("xpath=ancestor::details[1]")
    if group.count() and group.get_attribute("open") is None:
        group.locator(":scope > summary").click()
    trigger.click()

    dialog = page.locator("#multitrack-timeline-dialog")
    expect(dialog).to_be_visible()

    # All 6 swimlane toggles appear once loaded.
    for lane_id in ("realms", "wars", "characters", "faiths", "chapters", "cities"):
        expect(page.locator(f'input[data-mt-lane-toggle="{lane_id}"]')).to_be_visible(timeout=15_000)

    # SVG timeline renders swimlanes and responds to scale changes (millennia -> days) and zoom.
    svg = page.locator("#mt-svg")
    expect(svg).to_be_visible()
    fair = svg.locator('[data-mt-item="ev:fair"]')
    fair.press("Enter")
    selected = page.locator("#mt-selection")
    expect(selected).to_contain_text("First Fair")
    lane = page.locator('input[data-mt-lane-toggle="realms"]')
    lane.uncheck()
    expect(selected).to_be_hidden()
    lane.check()
    selected.locator("[data-mt-year]").click()
    expect(dialog).to_be_hidden()
    expect(page.locator("#chronicle-scale")).to_have_value("year")
    expect(page.locator("#chronicle-timeline")).to_have_value("5")
    trigger.click()
    expect(selected).to_contain_text("First Fair")
    page.locator("#mt-scale").select_option("millennia")
    expect(svg).to_contain_text("Realms")
    page.locator("#mt-scale").select_option("days")
    page.locator("#mt-zoom-in").click()
    expect(svg.locator(".mt-axis-label").first).to_contain_text("d")

    # Dock observers must settle even when their map is behind the chart.
    # Removing an absent class on every frame wakes the observer again.
    assert page.evaluate("""async () => {
      const panels = document.querySelectorAll('.world-panel-external');
      let writes = 0;
      const observer = new MutationObserver(records => { writes += records.length; });
      for (const panel of panels) observer.observe(panel, {attributeFilter: ['class']});
      for (let i = 0; i < 4; i++) await new Promise(requestAnimationFrame);
      observer.disconnect();
      return writes;
    }""") == 0

    # A trackpad can deliver several deltas before the display advances.
    # All affect the time range, with one SVG rebuild for that frame.
    first, final, rebuilds, inserted = svg.evaluate("""async chart => {
      const axis = () => [...chart.querySelectorAll('.mt-axis-label')].map(node => node.textContent).join();
      const first = axis();
      let rebuilds = 0, inserted = 0;
      const observer = new MutationObserver(changes => {
        rebuilds += changes.length;
        for (const change of changes) inserted += change.addedNodes.length;
      });
      observer.observe(chart, {childList: true});
      for (let i = 0; i < 6; i++)
        chart.parentElement.dispatchEvent(new WheelEvent('wheel', {deltaY: 80, cancelable: true}));
      await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
      observer.disconnect();
      return [first, axis(), rebuilds, inserted];
    }""")
    assert first != final
    assert rebuilds == 1
    assert inserted == 1  # Page-wide observers receive one drawing per frame.

    # Toggling a swimlane off removes it from the rendered SVG.
    page.locator('input[data-mt-lane-toggle="faiths"]').uncheck()
    expect(svg).not_to_contain_text("Faiths")

    # Close cleanly.
    page.locator("#mt-close").click()
    expect(dialog).not_to_be_visible()


@pytest.mark.viewports("laptop", reason="whose entries are shown does not depend on the window")
def test_a_timeline_that_cannot_be_read_does_not_offer_the_last_worlds_entries(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_workspace("write", "chronicle")
    trigger = page.locator("#btn-open-multitrack-timeline")
    group = trigger.locator("xpath=ancestor::details[1]")
    if group.count() and group.get_attribute("open") is None:
        group.locator(":scope > summary").click()
    trigger.click()
    options = page.locator("#mt-link-source option")
    expect(options).not_to_have_count(0, timeout=15_000)
    page.route("**/api/worlds/another-world/**", lambda route: route.fulfill(status=500, json={"error": "Not readable."}))
    page.evaluate("""() => {
      document.getElementById('multitrack-timeline-dialog').close();
      window.lastWorld = state.activeWorldId;
      state.activeWorldId = 'another-world';
      document.getElementById('btn-open-multitrack-timeline').click();
    }""")
    expect(page.locator("#mt-status")).to_have_text("Not readable.")
    # A resized window draws the chart again: it drew the last world's.
    page.evaluate("dispatchEvent(new Event('resize'))")
    expect(options).to_have_count(0)
    expect(page.locator("#mt-svg [data-mt-item]")).to_have_count(0)
    page.evaluate("state.activeWorldId = lastWorld")
    atlas_page.failures.console_errors.clear()

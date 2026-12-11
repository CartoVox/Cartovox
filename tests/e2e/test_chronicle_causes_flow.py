"""An event's connections say what led to it and what it led to, and follow either way."""
import pytest
from playwright.sync_api import expect

from test_provinces_flow import WORLD_ID, province_page  # noqa: F401 (a world of its own)

pytestmark = pytest.mark.e2e


def test_a_cause_and_its_consequence_lead_to_each_other(province_page):
    from world.historical_maps import load_historical_map, update_historical_map
    page = province_page.page
    world = str(province_page.server.data_root / "worlds" / WORLD_ID)
    update_historical_map(world, {"action": "add_era", "era": {
        "title": "The salt years", "start_year": 0, "end_year": 40}})
    era = next(row["id"] for row in load_historical_map(world)["eras"] if row["title"] == "The salt years")
    update_historical_map(world, {"action": "save_event", "era_id": era, "event": {
        "id": "event_salt", "type": "war", "title": "The Salt War", "year": 10}})
    update_historical_map(world, {"action": "save_event", "era_id": era, "event": {
        "id": "event_winter", "type": "disaster", "title": "The Long Winter", "year": 12,
        "led_from": ["event_salt"]}})
    page.get_by_role("button", name="Open Province Test World", exact=True).click()
    page.wait_for_function("""() => document.getElementById('active-world-title')?.textContent
      ?.includes('Province Test World')""")
    province_page.open_workspace("write", "dossier")
    province_page.open_tab("chronicle")
    page.locator("#chronicle-events [data-chronicle-connect-event='event_winter']").click()
    host = page.locator("#chronicle-connections")
    expect(host.locator("h2")).to_have_text("The Long Winter")
    because = host.locator(".chronicle-connection-causes section").filter(has_text="Because of")
    expect(because.locator("[data-connection-follow]")).to_have_count(1)
    expect(because).to_contain_text("Year 10")
    expect(host.locator(".chronicle-connection-causes")).not_to_contain_text("What it led to")
    # Nothing is clipped: the cause reads whole on its own line.
    cause = because.locator("[data-connection-follow]")
    assert cause.evaluate("node => node.scrollWidth <= node.clientWidth + 1")
    cause.click()
    expect(host.locator("h2")).to_have_text("The Salt War")
    followed = host.locator(".chronicle-connection-causes section").filter(has_text="What it led to")
    expect(followed).to_contain_text("The Long Winter")
    expect(host.locator(".chronicle-connection-causes")).not_to_contain_text("Because of")
    followed.locator("[data-connection-follow]").click()
    expect(host.locator("h2")).to_have_text("The Long Winter")

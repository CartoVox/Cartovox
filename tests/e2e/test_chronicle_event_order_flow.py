"""Chronicle events read by era are dragged into order, or moved with Alt+Up/Down."""
import json

import pytest
from playwright.sync_api import expect

from test_provinces_flow import WORLD_ID, province_page  # noqa: F401 (a world of its own)

pytestmark = pytest.mark.e2e


def _saved_order(world):
    saved = json.loads((world / "historical_map.json").read_text())
    return [row["title"] for row in saved["eras"][0]["events"]]


def test_events_are_reordered_by_keyboard_and_by_drag(province_page):
    from world.historical_maps import load_historical_map, update_historical_map
    page = province_page.page
    world = province_page.server.data_root / "worlds" / WORLD_ID
    if not load_historical_map(str(world))["eras"]:
        update_historical_map(str(world), {"action": "add_era", "era": {"title": "Founding Era", "year_label": "Year 1"}})
    era = load_historical_map(str(world))["eras"][0]["id"]
    for index, title in enumerate(("The Salt War", "The Long Winter", "The Bridge Pact")):
        update_historical_map(str(world), {"action": "save_event", "era_id": era, "event": {
            "id": f"event_order_{index}", "type": "war", "title": title}})
    page.get_by_role("button", name="Open Province Test World", exact=True).click()
    page.wait_for_function("""() => document.getElementById('active-world-title')?.textContent
      ?.includes('Province Test World')""")
    province_page.open_workspace("write", "dossier")
    province_page.open_tab("chronicle")
    rows = page.locator("#chronicle-events article[draggable='true']")
    expect(rows.filter(has_text="The Salt War")).to_have_count(1)
    titles = [title for title in _saved_order(world) if title in ("The Salt War", "The Long Winter", "The Bridge Pact")]
    assert titles == ["The Salt War", "The Long Winter", "The Bridge Pact"]

    page.locator("#chronicle-events [data-chronicle-edit-event='event_order_0']").focus()
    page.keyboard.press("Alt+ArrowDown")
    expect(page.locator("#chronicle-status")).to_contain_text("Moved “The Salt War”")
    order = [title for title in _saved_order(world) if title.startswith("The ")]
    assert order.index("The Long Winter") < order.index("The Salt War") < order.index("The Bridge Pact")

    # At 960 the event list lives in a short scrollport, and the pointer
    # journey can land on the Read panel above it. Dispatch the browser's
    # own drag sequence on the rows, as the Chronicle's handlers receive it.
    page.evaluate("""() => {
      const source = document.querySelector("article[data-chronicle-order='event_order_2']");
      const target = document.querySelector("article[data-chronicle-order='event_order_1']");
      const data = new DataTransfer();
      source.dispatchEvent(new DragEvent('dragstart', {bubbles: true, dataTransfer: data}));
      target.dispatchEvent(new DragEvent('dragover', {bubbles: true, cancelable: true,
        dataTransfer: data, clientY: target.getBoundingClientRect().top + 2}));
      target.dispatchEvent(new DragEvent('drop', {bubbles: true, cancelable: true,
        dataTransfer: data, clientY: target.getBoundingClientRect().top + 2}));
      source.dispatchEvent(new DragEvent('dragend', {bubbles: true, dataTransfer: data}));
    }""")
    expect(page.locator("#chronicle-status")).to_contain_text("Moved “The Bridge Pact”")
    order = [title for title in _saved_order(world) if title.startswith("The ")]
    assert order.index("The Bridge Pact") < order.index("The Long Winter")

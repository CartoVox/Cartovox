"""The author's own deposits: edit one from its card, move it, remove it,
restore it, undo, and add one of a kind of the author's own."""
import json

import numpy as np
import pytest
from playwright.sync_api import expect

from world import deposits

pytestmark = pytest.mark.e2e


def _land_near(world, lat, lon, steps=3):
    """A land cell centre a few cells east of a point."""
    with np.load(world / "world_data.npz") as data:
        land = data["land"]
    rows, cols = land.shape
    r = int((90 - lat) / 180 * rows)
    c = int((lon + 180) / 360 * cols)
    for dc in list(range(steps, 0, -1)) + list(range(-1, -steps - 1, -1)):
        if land[r, (c + dc) % cols]:
            return 90 - (r + .5) * 180 / rows, -180 + ((c + dc) % cols + .5) * 360 / cols
    raise AssertionError("no land beside the deposit")


def _click_map(page, lat, lon):
    """Click the World map at a point, placed by the pins on screen: each
    pin's centre and its degrees fit the sheet's straight lines."""
    marks = page.locator("#deposit-map-overlay .deposit-pin").evaluate_all("""nodes => nodes.map(node => {
      const box = node.getBoundingClientRect();
      return [Number(node.dataset.lat), Number(node.dataset.lon), box.x + box.width / 2, box.y + box.height / 2];
    })""")
    rows = np.asarray(marks, dtype=float)
    ax, bx = np.polyfit(rows[:, 1], rows[:, 2], 1)
    ay, by = np.polyfit(rows[:, 0], rows[:, 3], 1)
    page.mouse.click(ax * lon + bx, ay * lat + by)


@pytest.mark.viewports("desktop")
def test_edit_move_remove_restore_undo_and_add(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    world = atlas_page.server.data_root / "worlds/world_professionalization"
    view = page.locator("#map-view-menu")
    if view.get_attribute("open") is None:
        page.locator("#map-view-menu > summary").click()
    page.locator("#map-view-menu #world-view-aids #btn-deposits").click()
    expect(page.locator("#deposits-summary")).to_contain_text("Showing", timeout=20_000)
    pins = page.locator("#deposit-map-overlay .deposit-pin")
    expect(pins.first).to_be_attached()
    total = pins.count()
    pin = page.locator("#deposit-map-overlay .deposit-pin:not(.is-worked)").first
    deposit_id = pin.get_attribute("data-deposit-id")
    pin.dispatch_event("click")
    card = page.locator("#deposit-card")

    # Edit: a name, worked, hidden from the players.
    card.get_by_role("button", name="Edit", exact=True).click()
    form = card.locator("[data-deposit-form]")
    form.locator('input[name="name"]').fill("The Abbot's Seam")
    form.locator('select[name="status"]').select_option("worked")
    form.locator('input[name="secret"]').check()
    form.get_by_role("button", name="Save").click()
    expect(page.locator("#deposit-card-name")).to_contain_text("The Abbot's Seam", timeout=20_000)
    expect(card).to_contain_text("Hidden from players")
    saved = json.loads((world / "deposit_edits.json").read_text())
    assert saved["edits"][0]["secret"] is True and saved["edits"][0]["status"] == "worked"

    # Move: the next click on the map is its spot.
    lat, lon = float(pin.get_attribute("data-lat")), float(pin.get_attribute("data-lon"))
    to_lat, to_lon = _land_near(world, lat, lon)
    card.get_by_role("button", name="Move", exact=True).click()
    expect(page.locator('[data-deposit-edit="add"]')).to_be_visible()
    _click_map(page, to_lat, to_lon)
    expect(page.locator("#deposits-edit-status")).to_have_text("Deposit moved.", timeout=20_000)
    moved = page.locator(f'#deposit-map-overlay [data-deposit-id="{deposit_id}"]')
    with np.load(world / "world_data.npz") as data:
        cell = 360 / data["land"].shape[1]
    # Where the click fell, within the cell clicked.
    assert abs(float(moved.get_attribute("data-lon")) - to_lon) < 1.5 * cell
    assert abs(float(moved.get_attribute("data-lon")) - lon) > 0.5 * cell

    # Remove, then restore it from Removed, then undo the restore.
    card.get_by_role("button", name="Remove", exact=True).click()
    expect(pins).to_have_count(total - 1, timeout=20_000)
    removed = page.locator("[data-deposits-removed]")
    expect(removed).to_contain_text("Removed (1)")
    removed.locator("summary").click()
    removed.get_by_role("button", name="Restore", exact=True).click()
    expect(pins).to_have_count(total, timeout=20_000)
    expect(page.locator("#deposit-card-name")).to_contain_text("The Abbot's Seam")
    page.locator('[data-deposit-edit="undo"]').click()
    expect(pins).to_have_count(total - 1, timeout=20_000)
    expect(page.locator("[data-deposits-removed]")).to_contain_text("Removed (1)")

    # Add one of a kind of the author's own where the map is clicked.
    page.locator('[data-deposit-edit="add"]').click()
    _click_map(page, to_lat, to_lon)
    form = card.locator("[data-deposit-form]")
    expect(form).to_be_visible()
    form.locator('select[name="mineral"]').select_option("__new")
    form.locator('input[name="kind_name"]').fill("Dragonglass")
    form.locator('select[name="kind_group"]').select_option("gems")
    form.locator('select[name="kind_shape"]').select_option("star")
    form.locator('select[name="kind_good"]').select_option("obsidian")
    form.locator('input[name="name"]').fill("Glasswatch Pits")
    form.get_by_role("button", name="Save").click()
    expect(page.locator("#deposit-card-name")).to_contain_text("Glasswatch Pits", timeout=20_000)
    expect(page.locator('#deposit-map-overlay [data-mineral="custom_dragonglass"]')).to_have_count(1)

    deposits._MEMORY.clear()
    result = deposits.world_deposits(str(world), write_cache=False)
    assert [row["edit_id"] for row in result["removed"]] == [saved["edits"][0]["id"]]
    own = next(row for row in result["deposits"] if row["mineral"] == "custom_dragonglass")
    assert own["name"] == "Glasswatch Pits" and own["good"] == "obsidian" and own["shape"] == "star"

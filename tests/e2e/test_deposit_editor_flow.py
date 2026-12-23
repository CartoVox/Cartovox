"""The author's own deposits: edit one from its card, move it, remove it,
restore it, undo, add one of a kind of the author's own and a market good of
their own that a market then carries; and add and move deposits on a
continent map, on one of its projection sheets and on a region map."""
import json

import numpy as np
import pytest
from playwright.sync_api import expect

from tests.e2e.clipped_text import SCAN
from world import deposits
from tests.e2e.map_shell import choose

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
    # Tools › Inspect, beside Landmarks, since the UI audit (2.3).
    atlas_page.open_world_tool("#btn-deposits")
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

    # A market good of the author's own, from the dragonglass kind: the
    # nearest market carries it and prices it by its unit.
    goods = page.locator("[data-deposits-goods]")
    if goods.get_attribute("open") is None:
        goods.locator("summary").click()
    goods.get_by_role("button", name="Add a good of your own").click()
    good_form = card.locator("[data-deposit-good-form]")
    good_form.locator('input[name="good_name"]').fill("Dragonglass blades")
    good_form.locator('select[name="good_group"]').select_option("luxuries")
    good_form.locator('input[name="good_unit"]').fill("blade")
    good_form.locator('input[name="good_price"]').fill("14")
    good_form.locator('select[name="good_deposits"]').select_option(["custom_dragonglass"])
    good_form.get_by_role("button", name="Save").click()
    expect(page.locator("#deposits-edit-status")).to_have_text("Dragonglass blades is one of your market goods now.", timeout=60_000)
    expect(page.locator("[data-deposits-goods]")).to_contain_text("Your market goods (1)")
    lore = page.evaluate("""async () => (await (await fetch(
      '/api/worlds/world_professionalization/lore-detail')).json()).lore""")
    market = next(row for row in lore["markets"] if "own_dragonglass_blades" in row["supply"])
    sheet = page.evaluate("""async id => (await (await fetch(
      `/api/worlds/world_professionalization/price-list?market=${id}`)).json())""", market["id"])
    row = next(item for item in sheet["goods"] if item["id"] == "own_dragonglass_blades")
    assert row["label"] == "Dragonglass blades" and row["unit"] == "blade"
    # The kind's own form offers it to sell as.
    page.locator(f'#deposit-map-overlay [data-mineral="custom_dragonglass"]').dispatch_event("click")
    card.get_by_role("button", name="Edit", exact=True).click()
    card.locator('select[name="mineral"]').select_option("__new")
    assert "Dragonglass blades (yours)" in card.locator('select[name="kind_good"]').inner_text()
    card.locator('[data-deposit-edit="cancel"]').last.click()


def _own_map_settled(page, projection="laea"):
    page.wait_for_function(
        """projection => {
          const stage = document.getElementById('continent-stage');
          return stage && !stage.hidden && stage.dataset.projection === projection
            && stage.getAttribute('aria-busy') === 'false';
        }""", arg=projection, timeout=120_000)


def _land_on(page, route, sheet=None):
    """A point of the open map where the world's own grid is land too (the
    deposit editor's land rule): (lat, lon), and on a sheet its fractions."""
    return page.evaluate("""async ([route, sheet]) => {
      for (const a of [0.5, 0.42, 0.58, 0.34, 0.66]) {
        for (const b of [0.5, 0.42, 0.58, 0.34, 0.66]) {
          const at = sheet ? `&projection=${sheet}&sx=${a}&sy=${b}` : `&fx=${a}&fy=${b}`;
          const response = await fetch(route + at);
          if (!response.ok) continue;
          const cell = await response.json();
          if (cell.land && (cell.world_cell?.elevation_m ?? -1) > 0) return [cell.latitude, cell.longitude, a, b];
        }
      }
      return null;
    }""", [route, sheet])


def _deposits_shown(page):
    """The Deposits panel, brought back as an author does when another
    panel (a map of its own opening) took its place: Deposits again."""
    add = page.locator('[data-deposit-edit="add"]')
    if add.is_visible():
        return
    # Tools › Inspect, beside Landmarks, since the UI audit (2.3).
    button = page.locator("#btn-deposits")
    if not button.is_visible():
        page.locator("#map-tools-menu > summary").click()
    button.click()
    expect(add).to_be_visible()


def _add_here(page, x, y, name):
    """Add a silver deposit at a point of the screen, named."""
    _deposits_shown(page)
    page.locator('[data-deposit-edit="add"]').click()
    expect(page.locator('[data-deposit-edit="add"]')).to_have_attribute("aria-pressed", "true")
    page.mouse.click(x, y)
    form = page.locator("#deposit-card [data-deposit-form]")
    expect(form).to_be_visible(timeout=20_000)
    form.locator('select[name="mineral"]').select_option("silver")
    form.locator('input[name="name"]').fill(name)
    form.get_by_role("button", name="Save").click()
    expect(page.locator("#deposits-edit-status")).to_have_text("Deposit added.", timeout=60_000)


@pytest.mark.viewports("desktop", reason="a real continent and region build is the point; one viewport is enough")
def test_add_and_move_on_a_continent_its_sheet_and_a_region(atlas_page):
    from tests.e2e.test_continent_map_flow import WORLD_ID, WORLD_NAME, _build_world
    from world import continent_generation as gen
    from world import continents as cn
    from world import region_generation as rg
    from world import region_maps as rm
    page = atlas_page.page
    world_dir = _build_world()
    analysis = cn.analyse(str(world_dir))
    smallest = min(analysis["continents"],
                   key=lambda c: c["frames"]["standard"].frame.w * c["frames"]["standard"].frame.h)
    number = smallest["number"]
    if cn.continent_record(str(world_dir), number).get("status") != "generated":
        gen.generate(str(world_dir), number, workers=1)
    # The region sits on the mainland: since eea953498 a continent's frame
    # also takes in its nearby islands, so the frame's centre can be at sea.
    lat, lon = cn.frame_centre(analysis["grid"], analysis["labels"] == smallest["label"])
    rid = rm.create_region(str(world_dir), {"kind": "centre", "lat": round(lat, 6), "lon": round(lon, 6),
                                            "width": 50, "height": 50, "unit": "mi"}, "Deposit region")["id"]
    rg.generate(str(world_dir), rid, "standard")
    edits = world_dir / "deposit_edits.json"
    edits.unlink(missing_ok=True)
    try:
        atlas_page.reload()
        page.get_by_role("button", name=f"Open {WORLD_NAME}", exact=True).click()
        page.locator("#tab-studio.active").wait_for(state="visible", timeout=240_000)
        atlas_page.wait_for_map_ready()
        # Tools › Inspect, beside Landmarks, since the UI audit (2.3).
        atlas_page.open_world_tool("#btn-deposits")
        expect(page.locator("#deposits-summary")).to_contain_text("Showing", timeout=60_000)

        # On the continent's own (equal-area) frame: the spot clicked.
        assert page.evaluate("n => AtlasContinentMaps.instance.openContinent(n)", number)
        _own_map_settled(page)
        route = f"/api/worlds/{WORLD_ID}/continent-cell?number={number}"
        lat, lon, _a, _b = _land_on(page, route)
        assert page.evaluate("([lat, lon]) => AtlasContinentMaps.instance.focusPlace(lat, lon)", [lat, lon])
        _own_map_settled(page)
        box = page.locator("#continent-canvas").bounding_box()
        middle = (box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
        _add_here(page, *middle, "Continental Seam")
        added = json.loads(edits.read_text())["edits"][-1]
        assert added["added"] and added["name"] == "Continental Seam"
        cell_deg = 180 / 90
        assert abs(added["lat"] - lat) < cell_deg and abs(((added["lon"] - lon + 540) % 360) - 180) < cell_deg
        # Move it: the next click on the continent is its spot.
        page.locator("#deposit-card").get_by_role("button", name="Move", exact=True).click()
        page.mouse.click(middle[0] + 12, middle[1])
        expect(page.locator("#deposits-edit-status")).to_have_text("Deposit moved.", timeout=60_000)
        moved = next(row for row in json.loads(edits.read_text())["edits"] if row["id"] == added["id"])
        assert moved["lon"] != added["lon"]

        # On a projection sheet: the server reads the frame's spot under it.
        choose(page, "#continent-projection-select", "albers")
        _own_map_settled(page, "albers")
        land = _land_on(page, route, "albers")
        assert land, "the sheet shows land"
        sheet = page.evaluate("() => { const s = document.getElementById('continent-canvas').getBoundingClientRect();"
                              " return [s.x, s.y]; }")
        spot = page.evaluate("""([a, b]) => {
          const box = AtlasContinentMaps.instance.sheetBox?.();
          return box ? [box.x + a * box.width, box.y + b * box.height] : null;
        }""", land[2:])
        assert spot, "the sheet's box on screen"
        _add_here(page, sheet[0] + spot[0], sheet[1] + spot[1], "Sheet Seam")
        on_sheet = json.loads(edits.read_text())["edits"][-1]
        assert on_sheet["name"] == "Sheet Seam"
        assert abs(on_sheet["lat"] - land[0]) < 0.5 and abs(((on_sheet["lon"] - land[1] + 540) % 360) - 180) < 0.5
        choose(page, "#continent-projection-select", "laea")
        _own_map_settled(page)

        # On a region map of the world.
        assert page.evaluate("r => AtlasContinentMaps.instance.openRegion(r, 'standard')", rid)
        _own_map_settled(page)
        region = _land_on(page, f"/api/worlds/{WORLD_ID}/region-cell?region={rid}&level=standard")
        assert region, "the region shows land"
        assert page.evaluate("([lat, lon]) => AtlasContinentMaps.instance.focusPlace(lat, lon)", region[:2])
        _own_map_settled(page)
        _add_here(page, *middle, "Region Seam")
        assert json.loads(edits.read_text())["edits"][-1]["name"] == "Region Seam"
    finally:
        edits.unlink(missing_ok=True)
        import shutil
        shutil.rmtree(world_dir / "regions" / rid, ignore_errors=True)


@pytest.mark.viewports("desktop")
def test_rename_kind_and_bulk_edit_filtered_deposits(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_world_tool("#btn-deposits")
    expect(page.locator("#deposits-summary")).to_contain_text("Showing", timeout=20_000)
    panel = page.locator("#deposits-editing")
    panel.get_by_role("button", name="Rename deposit kind").click()
    form = page.locator("[data-deposit-batch-form]")
    # Use a kind present in this fixture, with at least two sites.
    kind = page.locator("#deposit-map-overlay [data-mineral]").evaluate_all("""pins => {
      const counts = {};
      for (const pin of pins) counts[pin.dataset.mineral] = (counts[pin.dataset.mineral] || 0) + 1;
      return Object.keys(counts).find(key => counts[key] > 1);
    }""")
    form.locator('select[name="mineral"]').select_option(kind)
    form.locator('input[name="name"]').fill("Jsask")
    form.get_by_role("button", name="Save", exact=True).click()
    expect(page.locator("#deposits-edit-status")).to_have_text("Deposit kind name saved.", timeout=45_000)
    expect(page.locator("#deposits-minerals")).to_contain_text("Jsask")
    page.locator("#deposits-search").fill("Jsask")
    panel.get_by_role("button", name="Bulk edit deposits").click()
    assert not page.evaluate(SCAN, {"candidates": "[data-deposit-batch-form] button, [data-deposit-batch-form] select",
                                    "userText": []})
    form.locator('select[name="grade"]').select_option("legendary")
    form.locator('select[name="secret"]').select_option("hide")
    form.get_by_role("button", name="Save", exact=True).click()
    expect(page.locator("#deposits-edit-status")).to_have_text("Deposits updated.", timeout=45_000)
    world = atlas_page.server.data_root / "worlds/world_professionalization"
    saved = json.loads((world / "deposit_edits.json").read_text())
    assert len(saved["edits"]) > 1
    assert all(row["target"]["mineral"] == kind and row["secret"] and row["grade"] == "legendary"
               for row in saved["edits"])
    panel.get_by_role("button", name="Undo", exact=True).click()
    expect(page.locator("#deposits-edit-status")).to_have_text("Undone.", timeout=45_000)
    assert json.loads((world / "deposit_edits.json").read_text())["edits"] == []


def test_a_deposit_being_written_is_asked_about_and_a_pin_never_takes_the_new_spot(atlas_page):
    """Escape in the form closed the whole Deposits panel and dropped the
    notes; a new deposit could not go where another pin stood."""
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_world_tool("#btn-deposits")
    pin = page.locator("#deposit-map-overlay .deposit-pin").first
    expect(pin).to_be_attached()
    pin.dispatch_event("click")
    page.locator("#deposit-card").get_by_role("button", name="Edit", exact=True).click()
    form = page.locator("[data-deposit-form]")
    form.locator("textarea").fill("Dug by the old kings.")
    ask = page.get_by_role("dialog", name="Discard changes?")
    page.keyboard.press("Escape")
    ask.locator(".btn", has_text="Cancel").click()
    expect(form.locator("textarea")).to_have_value("Dug by the old kings.")
    page.locator("#btn-close-deposits").click()
    ask.locator(".btn", has_text="Cancel").click()
    form.locator("textarea").focus()
    page.keyboard.press("Escape")
    ask.get_by_role("button", name="Discard changes").click()
    expect(form).to_be_hidden()
    expect(page.locator("#deposits-panel")).to_be_visible()
    expect(pin).to_be_focused()

    page.locator('[data-deposit-edit="add"]').click()
    assert pin.evaluate("node => getComputedStyle(node).pointerEvents") == "none"
    page.keyboard.press("Escape")
    assert pin.evaluate("node => getComputedStyle(node).pointerEvents") == "auto"

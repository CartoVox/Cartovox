"""The continent map's locator card on a ring and on a globe
(web/continent-maps.js locatorGeometry; tester bug 2026-12-12: a ring's
locator was a 2:1 globe window, its belt squashed into the card's bottom)."""
import base64
import os
from pathlib import Path

import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e

RING_ID = "world_locator_ring"
GLOBE_ID = "world_locator_globe"
RING_KM = (12000.0, 2000.0)


def _build(world_id):
    import dataclasses
    from world import continent_generation, continents
    from world.manager import rebuild_index
    from world.manifest import ensure_manifest, read_json, record_revision
    from world.paths import worlds_root

    world_dir = Path(worlds_root()) / world_id
    if not (world_dir / "world_data.npz").exists():
        if world_id == RING_ID:
            from world.config import PlanetConfig
            from world.flat_world import build
            build(PlanetConfig(width=360, height=90, world_shape="flat", flat_edge="ring", seed=11, ring_landform="many",
                               out_dir=str(world_dir), flat_width_km=RING_KM[0], flat_height_km=RING_KM[1]))
        else:
            from e2e.prebuilt import build_world
            from world.generation_quality import enforce_studio_quality
            from world.presets import get_preset_config
            cfg, _ = enforce_studio_quality(get_preset_config("balanced"), tier="sketch")
            build_world(dataclasses.replace(cfg, seed=11, out_dir=str(world_dir)),
                        atlas_enabled=False, prepare_deferred_atlas=False)
        ensure_manifest(str(world_dir), world_id=world_id, seed=11, name=world_id,
                        project_status="completed")
        record_revision(str(world_dir), kind="generate", label="Sketch",
                        resolved_config=read_json(str(world_dir / "world_config.json"), {}))
    # The narrowest frame: a window on the belt, not a strip all round it.
    row = min(continents.list_continents(str(world_dir))["continents"], key=lambda item: item["frame"]["width_km"])
    number = row["number"]
    if row.get("status") != "generated":
        continent_generation.generate(str(world_dir), number, workers=2)
    rebuild_index()
    return number


def _open_locator(atlas_page, world_id, number):
    page = atlas_page.page
    atlas_page.reload()
    page.get_by_role("button", name=f"Open {world_id}", exact=True).click()
    page.locator("#tab-studio.active").wait_for(state="visible")
    atlas_page.wait_for_map_ready()
    page.evaluate("n => AtlasContinentMaps.instance.openContinent(n)", number)
    page.wait_for_function("() => { const c = AtlasContinentMaps.instance.camera(); return c && !c.pending; }")
    node = page.locator("#continent-locator")
    try:
        node.wait_for(state="visible", timeout=3000)
    except Exception:
        # Shown by Map aids' Minimap where the Planet is out.
        page.evaluate("document.getElementById('btn-map-minimap').click()")
    expect(node).to_be_visible()
    # Drawn once the world's picture has arrived.
    page.wait_for_function("""() => {
      const n = document.getElementById('continent-locator'), l = AtlasContinentMaps.instance.locator();
      if (!l || !n.width) return false;
      const px = n.getContext('2d').getImageData(n.width / 2, n.height / 2, 1, 1).data;
      return !(px[0] === 12 && px[1] === 35 && px[2] === 64) && !(px[0] === 8 && px[1] === 12 && px[2] === 18);
    }""")
    return node


def _clear_of(page, node, selector):
    other = page.locator(selector).first
    if other.count() and other.is_visible():
        a, b = node.bounding_box(), other.bounding_box()
        assert (a["y"] + a["height"] <= b["y"] + 1 or b["y"] + b["height"] <= a["y"] + 1
                or a["x"] + a["width"] <= b["x"] + 1 or b["x"] + b["width"] <= a["x"] + 1), (selector, a, b)


@pytest.mark.viewports("desktop", "minimum", reason="the card's height follows the ring; it must fit the smallest window")
def test_a_ring_locator_draws_the_belt_at_its_length_and_width(atlas_page):
    page = atlas_page.page
    number = _build(RING_ID)
    node = _open_locator(atlas_page, RING_ID, number)
    card = page.evaluate("AtlasContinentMaps.instance.locator()")
    assert card["sheet"] and card["width"] == 200 and 48 <= card["height"] <= 150, card
    box = node.bounding_box()
    assert box["height"] == pytest.approx(card["height"], abs=1), (box, card)
    belt = [rect for rect in card["pictures"] if rect["x"] <= 100 <= rect["x"] + rect["width"]][0]
    assert belt["width"] / belt["height"] == pytest.approx(RING_KM[0] / RING_KM[1], rel=0.03), belt
    # The belt fills the card's height, or a belt thinner than the card
    # stands in its middle; never parked at its bottom.
    fills = belt["y"] <= 0.5 and belt["y"] + belt["height"] >= card["height"] - 0.5
    middle = belt["y"] - (card["height"] - belt["y"] - belt["height"])
    assert fills or abs(middle) < 0.5, belt
    if os.environ.get("ATLAS_LOCATOR_PROOF"):
        data = page.evaluate("() => document.getElementById('continent-locator').toDataURL('image/png')")
        Path(os.environ["ATLAS_LOCATOR_PROOF"] + f"-ring-card-{page.viewport_size['width']}.png").write_bytes(
            base64.b64decode(data.split(",")[1]))
    # The gold view (over the continent's frame while the map fits) lies
    # inside the card, away from its ends.
    gold = page.evaluate("""() => {
      const n = document.getElementById('continent-locator'), r = n.width / 200;
      const d = n.getContext('2d').getImageData(0, 0, n.width, n.height).data;
      let x0 = 1e9, y0 = 1e9, x1 = -1, y1 = -1;
      for (let y = 0; y < n.height; y++) for (let x = 0; x < n.width; x++) {
        const i = (y * n.width + x) * 4;
        if (d[i] > 230 && d[i + 1] > 180 && d[i + 1] < 235 && d[i + 2] < 150) {
          x0 = Math.min(x0, x); x1 = Math.max(x1, x); y0 = Math.min(y0, y); y1 = Math.max(y1, y); }
      }
      return [x0 / r, y0 / r, x1 / r, y1 / r];
    }""")
    assert 10 <= gold[0] < 100 < gold[2] <= 190 and 0 <= gold[1] < gold[3] <= card["height"], gold
    assert 0 < box["y"] and box["y"] + box["height"] <= page.viewport_size["height"]
    if os.environ.get("ATLAS_LOCATOR_PROOF"):
        page.screenshot(path=os.environ["ATLAS_LOCATOR_PROOF"] + f"-ring-{page.viewport_size['width']}.png")
    _clear_of(page, node, "#map-viewport .zoom-controls")
    # A click on the card moves the map there.
    before = page.evaluate("AtlasContinentMaps.instance.camera()")
    node.click(position={"x": box["width"] * 0.62, "y": box["height"] * 0.4})
    page.wait_for_function("""before => {
      const c = AtlasContinentMaps.instance.camera();
      return Math.hypot(c.cx - before.cx, c.cy - before.cy) > 2;
    }""", arg=before)


@pytest.mark.viewports("desktop", reason="the globe's card is unchanged; one layout proves it")
def test_a_globe_locator_is_the_two_to_one_card_it_was(atlas_page):
    page = atlas_page.page
    number = _build(GLOBE_ID)
    node = _open_locator(atlas_page, GLOBE_ID, number)
    card = page.evaluate("AtlasContinentMaps.instance.locator()")
    assert (card["width"], card["height"], card["sheet"]) == (200, 100, False), card
    assert node.bounding_box()["height"] == pytest.approx(100, abs=1)
    proof = os.environ.get("ATLAS_LOCATOR_PROOF")
    if proof:
        data = page.evaluate("() => document.getElementById('continent-locator').toDataURL('image/png')")
        Path(proof).write_bytes(base64.b64decode(data.split(",")[1]))

"""A measured landform placed, undone, and a real island outline placed.

The Landform and Island outline tools (world/landform_stamps.py) set a
measured place down at its true size. The click is one pending edit the live
ground paints at once, and Undo takes it away. Like the stamp journey this
one starts from a fresh Sketch world.
"""
import numpy as np
import pytest

from test_crater_flow import WORLD_NAME, _fresh_world, _on_map, _screen
from test_sculpt_protection_flow import raise_sculptor

pytestmark = pytest.mark.e2e


def _sea(world_dir):
    """A deep cell between 15 and 45 degrees, where an outline can raise the sea."""
    with np.load(world_dir / "world_data.npz") as saved:
        land = saved["land"].astype(bool)
        z = saved["elevation"].astype(float)
    h, w = land.shape
    lat = (90.0 - (np.arange(h) + 0.5) * 180.0 / h)[:, None] + 0.0 * z
    rows, cols = np.nonzero(~land & (np.abs(lat) > 15) & (np.abs(lat) < 45) & (z < -200))
    row, col = int(rows[len(rows) // 2]), int(cols[len(cols) // 2])
    return {"lat": 90.0 - (row + 0.5) * 180.0 / h, "lon": -180.0 + (col + 0.5) * 360.0 / w}


def _inland(world_dir):
    with np.load(world_dir / "world_data.npz") as saved:
        land = saved["land"].astype(bool)
        z = saved["elevation"].astype(float)
    h, w = land.shape
    lat = (90.0 - (np.arange(h) + 0.5) * 180.0 / h)[:, None] + 0.0 * z
    rows, cols = np.nonzero(land & (np.abs(lat) > 15) & (np.abs(lat) < 45))
    row, col = int(rows[len(rows) // 3]), int(cols[len(cols) // 3])
    return {"lat": 90.0 - (row + 0.5) * 180.0 / h, "lon": -180.0 + (col + 0.5) * 360.0 / w}


def _rise(page, place):
    return page.evaluate(
        "([lat, lon]) => window.mapEditor.live.heightAt(lat, lon)"
        " - window.mapEditor.live.savedHeightAt(lat, lon)",
        [place["lat"], place["lon"]])


@pytest.mark.viewports("desktop", reason="the landform's records do not depend on the layout")
def test_a_measured_landform_and_an_island_outline_are_placed_and_the_landform_is_undone(atlas_page):
    page = atlas_page.page
    world_dir = _fresh_world()
    inland, sea = _inland(world_dir), _sea(world_dir)
    atlas_page.reload()
    page.get_by_role("button", name=f"Open {WORLD_NAME}", exact=True).click()
    page.locator("#tab-studio.active").wait_for(state="visible", timeout=240_000)
    atlas_page.wait_for_map_ready()

    raise_sculptor(page)
    page.wait_for_function(
        "window.AtlasLandformLibrary && window.AtlasLandformLibrary.grids"
        " && window.AtlasLandformLibrary.grids.hawaii", timeout=60_000)
    assert page.locator('.sculpt-palette [data-tool="measured"]').count() == 1
    assert page.locator('.sculpt-palette [data-tool="island-outline"]').count() == 1
    page.get_by_label("Sculpt tool", exact=True).select_option("measured")
    page.wait_for_function("window.mapEditor.live?.ready === true", timeout=120_000)
    page.locator("#editor-landform").select_option("hawaii")
    page.locator("#editor-landform-blend").select_option("replace")
    page.locator("#editor-landform-jitter").evaluate("node => { node.value = '0'; node.dispatchEvent(new Event('input', {bubbles: true})); }")
    assert page.locator("#sculpt-tool-name").inner_text() == "Landform"
    page.locator("#btn-minimize-sculptor").click()

    near = _screen(page, inland["lat"], inland["lon"])
    _on_map(page, near)
    page.mouse.move(near[0] - 30, near[1])
    page.mouse.move(*near)
    page.wait_for_function("Boolean(window.mapEditor.live.draft)")
    assert page.evaluate("window.mapEditor.pendingEdits.elevation_nudges.length") == 0

    page.mouse.click(*near)
    page.wait_for_function("window.mapEditor.pendingEdits.elevation_nudges.length === 1")
    record = page.evaluate("window.mapEditor.pendingEdits.elevation_nudges[0]")
    assert record["mode"] == "stroke" and record["tool"] == "landform"
    assert record["landform"] == "hawaii" and record["stamp_blend"] == "replace"
    assert record["jitter"] == 0
    assert record["path"] == [{"lat": record["lat"], "lon": record["lon"]}]
    assert record["width_km"] > 100
    centre = {"lat": record["lat"], "lon": record["lon"]}
    assert abs(_rise(page, centre)) > 1.0

    page.locator("#btn-minimize-sculptor").click()
    page.locator("#btn-undo-edit").click()
    page.wait_for_function("window.mapEditor.pendingEdits.elevation_nudges.length === 0")
    assert abs(_rise(page, centre)) < 1e-6

    page.get_by_label("Sculpt tool", exact=True).select_option("island-outline")
    page.locator("#editor-island-outline").select_option("iceland")
    page.locator("#editor-island-scale").evaluate("node => { node.value = '1'; node.dispatchEvent(new Event('input', {bubbles: true})); }")
    page.locator("#editor-landform-jitter").evaluate("node => { node.value = '0'; node.dispatchEvent(new Event('input', {bubbles: true})); }")
    assert page.locator("#sculpt-tool-name").inner_text() == "Island outline"
    page.locator("#btn-minimize-sculptor").click()
    there = _screen(page, sea["lat"], sea["lon"])
    _on_map(page, there)
    page.mouse.move(*there)
    page.mouse.click(*there)
    page.wait_for_function("window.mapEditor.pendingEdits.elevation_nudges.length === 1")
    record = page.evaluate("window.mapEditor.pendingEdits.elevation_nudges[0]")
    assert record["tool"] == "island_outline" and record["island"] == "iceland"
    assert record["scale"] == 1
    assert abs(_rise(page, {"lat": record["lat"], "lon": record["lon"]})) > 1.0

"""A crisp rectangular island, drawn in the sea, applied, and straight in HD.

A tester asked for an island with "perfectly straight lines" where every map
drew its coast with natural bays and headlands (world/crisp_coasts.py). This
journey picks Add island, a four-sided polygon stretched to a rectangle and
Exact shape, drags it out in open sea, applies it, and reads the HD region's
coast back: every point of it on the drawn rectangle.

The browser fixture's world is drawn rather than simulated, so it cannot be
rebuilt; as the built-island journey does, this one builds a small Sketch
world once and starts every viewport from a fresh copy of it.
"""
import json
import math
import shutil
from pathlib import Path

import numpy as np
import pytest

from test_built_island_flow import _hide_controls, _on_map, _open_sea, _screen, _show_controls
from test_sculpt_protection_flow import raise_sculptor

pytestmark = pytest.mark.e2e

WORLD_ID = "world_crisp_island_journey"
WORLD_NAME = "Crisp Island Journey"


def _fresh_world():
    """A pristine copy of a Sketch world, registered in the library."""
    import dataclasses
    from e2e.prebuilt import build_world
    from world.generation_quality import enforce_studio_quality
    from world.manager import rebuild_index
    from world.manifest import ensure_manifest, read_json, record_revision
    from world.paths import worlds_root
    from world.presets import get_preset_config
    from world.world_collection import ensure

    base = Path(worlds_root()).parent / "crisp-island-journey-base"
    if not (base / "world_data.npz").exists():
        cfg, _ = enforce_studio_quality(get_preset_config("balanced"), tier="sketch")
        build_world(dataclasses.replace(cfg, seed=11, out_dir=str(base)),
                    atlas_enabled=False, prepare_deferred_atlas=False)
    world_dir = Path(worlds_root()) / WORLD_ID
    if world_dir.exists():
        shutil.rmtree(world_dir)
    shutil.copytree(base, world_dir)
    config = read_json(str(world_dir / "world_config.json"), {})
    ensure_manifest(str(world_dir), world_id=WORLD_ID, seed=int(config["seed"]),
                    name=WORLD_NAME, project_status="completed")
    record_revision(str(world_dir), kind="generate", label="Sketch", resolved_config=config)
    rebuild_index()
    ensure(str(world_dir))
    return world_dir


def _hd_coast(page, world_dir, record):
    """The HD region's coast lines round the island, as (lat, lon) arrays."""
    from world.downscale import MARGIN_CELLS
    corners = np.array([[p["lat"], p["lon"]] for p in record["polygon"]])
    pad = 3.0
    north, south = corners[:, 0].max() + pad, corners[:, 0].min() - pad
    west, east = corners[:, 1].min() - pad, corners[:, 1].max() + pad
    body = page.evaluate("""async ([id, n, s, w, e]) => {
      const query = new URLSearchParams({ kind: 'geography', north: n, south: s, west: w,
        east: e, scale: 8, px: 2048 });
      const response = await fetch(`/api/worlds/${id}/downscale/image?${query}`);
      return { ok: response.ok, body: await response.json() };
    }""", [WORLD_ID, north, south, west, east])
    assert body["ok"], body
    geography = body["body"]
    with np.load(world_dir / "world_data.npz") as saved:
        h, w = saved["land"].shape
    lat_step, lon_step = 180.0 / h, 360.0 / w
    row0 = int(math.floor((90.0 - north) / lat_step)) - MARGIN_CELLS
    col0 = int(math.floor((west + 180.0) / lon_step)) - MARGIN_CELLS
    top = 90.0 - (row0 + MARGIN_CELLS) * lat_step
    left = -180.0 + (col0 + MARGIN_CELLS) * lon_step
    coarse = (math.ceil((east + 180.0) / lon_step) - math.floor((west + 180.0) / lon_step))
    scale = round(geography["width"] / geography["factor"] / coarse)
    lines = []
    for path in geography["paths"]:
        if path["kind"] != "coastline":
            continue
        points = np.array([[float(v) for v in token[1:].split(",")]
                           for token in path["d"].split() if token[0] in "ML"])
        cell = points / geography["factor"]
        lines.append((top - cell[:, 1] * lat_step / scale, left + cell[:, 0] * lon_step / scale))
    return corners, lines


@pytest.mark.viewports('desktop', reason='one real rebuild is the point; the Sculptor layout is covered elsewhere')
def test_a_crisp_rectangle_island_keeps_straight_sides_in_hd(atlas_page):
    page = atlas_page.page
    world_dir = _fresh_world()
    sea = _open_sea(world_dir)
    atlas_page.reload()
    page.get_by_role("button", name=f"Open {WORLD_NAME}", exact=True).click()
    page.locator("#tab-studio.active").wait_for(state="visible", timeout=240_000)
    page.wait_for_function(
        f"document.getElementById('active-world-title')?.textContent?.includes('{WORLD_NAME}')")
    atlas_page.wait_for_map_ready()

    # Add island, a four-sided polygon stretched to its box, with a crisp edge.
    raise_sculptor(page)
    page.get_by_label("Sculpt tool", exact=True).select_option("land")
    page.wait_for_function("window.mapEditor.live?.ready === true", timeout=120_000)
    shape = page.locator("#editor-island-shape")
    shape.wait_for(state="visible")
    shape.select_option("sided")
    page.locator("#editor-polygon-sides").fill("4")
    page.locator("#editor-polygon-sides").dispatch_event("change")
    page.locator("#editor-polygon-equilateral").uncheck()
    page.locator("#editor-island-crisp").check()
    # A drawn outline has no stretch or coast detail of its own.
    assert page.locator('[data-sculpt-control="irregularity"]').is_hidden()
    assert page.locator('[data-sculpt-control="polygon-sides"]').is_visible()

    _hide_controls(page)
    centre = _screen(page, sea["lat"], sea["lon"])
    frame_width = page.evaluate("""() => AtlasMapGeometry.geoRectForImage(
        document.getElementById('active-map-img'), AtlasEditorBridge.currentGeoFrame()).width""")
    reach = max(14.0, frame_width * 0.035)
    _on_map(page, centre)
    page.mouse.move(*centre)
    page.mouse.down()
    page.mouse.move(centre[0] + reach * 0.6, centre[1] + reach * 0.3, steps=4)
    page.mouse.move(centre[0] + reach * 1.4, centre[1] + reach * 0.8, steps=4)
    page.mouse.up()
    page.wait_for_function("window.mapEditor.pendingEdits.elevation_nudges.length === 1")
    record = page.evaluate("window.mapEditor.pendingEdits.elevation_nudges[0]")
    assert record["mode"] == "island" and record["shape"] == "polygon"
    assert record["crisp"] is True and len(record["polygon"]) == 4
    # Stretched to the box dragged on the sheet: its top and bottom run
    # along parallels (the sheet's projection may lean its sides).
    lats = sorted({round(p["lat"], 3) for p in record["polygon"]})
    assert len(lats) == 2, record["polygon"]
    # The live terrain raises it at once.
    page.wait_for_function(
        "([lat, lon]) => window.mapEditor.live.heightAt(lat, lon) > 0",
        arg=[record["lat"], record["lon"]])
    _show_controls(page)
    page.locator("#sculpt-open-edits").click()
    row = page.locator("#sculpt-pending-list li").first
    assert "exact shape" in row.inner_text()

    # Apply: reviewed, then rebuilt.
    page.locator("#btn-apply-resimulate").click()
    page.locator("#text-input-modal:not(.hidden)").wait_for(state="visible", timeout=180_000)
    page.wait_for_function("!document.getElementById('text-input-submit').disabled",
                           timeout=180_000)
    page.locator("#text-input-submit").click()
    page.wait_for_function(
        "() => typeof state !== 'undefined' && state.isGenerating", timeout=60_000)
    page.wait_for_function(
        "() => typeof state !== 'undefined' && !state.isGenerating", timeout=600_000)
    saved = json.loads((world_dir / "overrides.json").read_text())
    assert any(op.get("crisp") is True for op in saved["elevation_nudges"])

    # The HD region's coast is the rectangle drawn: straight to a pixel.
    from world.crisp_coasts import signed_distance_km
    corners, lines = _hd_coast(page, world_dir, record)
    radius = float(json.loads((world_dir / "world_config.json").read_text()).get("radius_km")
                   or 6100.0)
    shape_spec = {"corners": corners, "land": True}
    own = []
    for lat, lon in lines:
        distance = np.abs(signed_distance_km(lat, lon, shape_spec, radius, 1.0e5))
        if np.nanmin(distance) < 5.0:
            own.append(distance)
    assert own, "the HD region drew no coast round the island"
    found = np.concatenate(own)
    km_per_degree = math.pi * radius / 180.0
    # Well under a pixel of the 2048-pixel plate.
    pixel_km = (float(np.ptp(corners[:, 1])) + 6.0) * km_per_degree / 2048.0
    assert float(found.max()) < pixel_km, (float(found.max()), pixel_km)
    artifact = Path("out/test-artifacts/crisp-island")
    artifact.mkdir(parents=True, exist_ok=True)
    page.screenshot(path=str(artifact / f"crisp-island-{atlas_page.viewport['name']}.png"))

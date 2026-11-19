"""A built island, drawn in the sea, applied, rebuilt and used.

A tester asked how to "sculpt a manmade stone island instead of land". The
Sculptor's Built island tool draws its outline and Apply turns it into one
record (world/built_islands.py): a paved platform at its height behind a sea
wall, sealed, treeless, held against the waves and named. This journey draws
one in open sea on a Sketch world, rebuilds, and checks every place an author
meets it: the map's own colour class and its key, the cell inspector, the
Compendium's gazetteer, and a settlement placed on it.

The browser fixture's world is drawn rather than simulated, so it cannot be
rebuilt; like the local-rebuild journey this one builds a small Sketch world
once and starts every viewport from a fresh copy of it.
"""
import base64
import io
import json
import shutil
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from compendium_helpers import open_compendium_section
from test_sculpt_protection_flow import raise_sculptor

pytestmark = pytest.mark.e2e

WORLD_ID = "world_built_island_journey"
WORLD_NAME = "Built Island Journey"
ISLAND_NAME = "Harbour Mole"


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

    base = Path(worlds_root()).parent / "built-island-journey-base"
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


def _open_sea(world_dir):
    """The open-sea cell farthest from any land, away from the poles."""
    with np.load(world_dir / "world_data.npz") as saved:
        land = saved["land"].astype(bool)
    h, w = land.shape
    far = np.zeros(land.shape)
    grow = land.copy()
    for step in range(1, 40):
        wider = grow | np.roll(grow, 1, 1) | np.roll(grow, -1, 1)
        wider[1:] |= grow[:-1]
        wider[:-1] |= grow[1:]
        far[~wider] = step
        grow = wider
    lat = 90.0 - (np.arange(h) + 0.5) * 180.0 / h
    score = np.where((np.abs(lat)[:, None] < 45) & ~land, far, -1)
    row, col = np.unravel_index(int(np.argmax(score)), score.shape)
    return {"lat": float(lat[row]), "lon": -180.0 + (col + 0.5) * 360.0 / w}


def _screen(page, lat, lon):
    point = page.evaluate("""([lat, lon]) => {
      const img = document.getElementById('active-map-img');
      const rect = AtlasMapGeometry.geoRectForImage(img, AtlasEditorBridge.currentGeoFrame());
      return AtlasMapGeometry.latLonToPoint(rect, lat, lon);
    }""", [lat, lon])
    return point["x"], point["y"]


def _on_map(page, point):
    hit = page.evaluate("""([x, y]) => {
      const el = document.elementFromPoint(x, y);
      return el?.closest('#map-container') ? '' : `${el?.tagName}#${el?.id}.${el?.className}`;
    }""", list(point))
    assert not hit, f"{hit} covers the map at {point}"


def _hide_controls(page):
    if not page.locator('#editor-toolbar.is-minimized').count():
        page.locator('#btn-minimize-sculptor').click()


def _show_controls(page):
    if page.locator('#editor-toolbar.is-minimized').count():
        page.locator('#btn-minimize-sculptor').click()


def test_a_built_island_is_drawn_applied_and_used(atlas_page, tmp_path):
    page = atlas_page.page
    world_dir = _fresh_world()
    sea = _open_sea(world_dir)
    atlas_page.reload()
    page.get_by_role("button", name=f"Open {WORLD_NAME}", exact=True).click()
    page.locator("#tab-studio.active").wait_for(state="visible", timeout=240_000)
    page.wait_for_function(
        f"document.getElementById('active-world-title')?.textContent?.includes('{WORLD_NAME}')")
    atlas_page.wait_for_map_ready()

    # The tool: in the Sculpt grid beside Island, with its height and name.
    raise_sculptor(page)
    tool = page.locator('.sculpt-palette [data-tool="built-island"]')
    assert tool.count() == 1
    page.get_by_label("Sculpt tool", exact=True).select_option("built-island")
    page.wait_for_function("window.mapEditor.live?.ready === true", timeout=120_000)
    assert page.locator("#sculpt-tool-name").inner_text() == "Built island"
    assert page.locator("#editor-built-height").input_value() == "4"
    assert page.evaluate(
        "document.querySelector('#editor-stroke-shape option[value=line]').disabled")
    page.locator("#editor-built-name").fill(ISLAND_NAME)
    page.locator("#editor-stroke-shape").select_option("sided")

    # Drag a hexagon out from its middle, in open sea.
    _hide_controls(page)
    centre = _screen(page, sea["lat"], sea["lon"])
    frame_width = page.evaluate("""() => AtlasMapGeometry.geoRectForImage(
        document.getElementById('active-map-img'), AtlasEditorBridge.currentGeoFrame()).width""")
    reach = max(10.0, frame_width * 0.025)
    _on_map(page, centre)
    page.mouse.move(*centre)
    page.mouse.down()
    page.mouse.move(centre[0] + reach * 0.5, centre[1] + reach * 0.3, steps=4)
    page.mouse.move(centre[0] + reach, centre[1], steps=4)
    page.mouse.up()
    page.wait_for_function("window.mapEditor.pendingEdits.elevation_nudges.length === 1")
    record = page.evaluate("window.mapEditor.pendingEdits.elevation_nudges[0]")
    assert record["mode"] == "built_island" and record["name"] == ISLAND_NAME
    assert record["height_m"] == 4 and len(record["polygon"]) >= 3
    # The live terrain stands the platform at its height at once.
    page.wait_for_function(
        "([lat, lon]) => Math.abs(window.mapEditor.live.heightAt(lat, lon) - 4) < 0.01",
        arg=[record["lat"], record["lon"]])
    _show_controls(page)
    page.locator("#sculpt-open-edits").click()
    row = page.locator("#sculpt-pending-list li").first
    assert "Built island" in row.inner_text() and ISLAND_NAME in row.inner_text()
    assert row.locator('[data-built-action="move"]').count() == 1

    # Apply: reviewed, then rebuilt.
    revision = page.evaluate("state.activeWorldData.active_revision")
    page.locator("#btn-apply-resimulate").click()
    page.locator("#text-input-modal:not(.hidden)").wait_for(state="visible", timeout=180_000)
    page.wait_for_function("!document.getElementById('text-input-submit').disabled",
                           timeout=180_000)
    page.locator("#text-input-submit").click()
    page.wait_for_function(
        "() => typeof state !== 'undefined' && state.isGenerating", timeout=60_000)
    page.wait_for_function(
        "() => typeof state !== 'undefined' && !state.isGenerating", timeout=600_000)
    summary = json.loads((world_dir / "world_summary.json").read_text())
    rows = summary.get("built_islands") or []
    assert [row["name"] for row in rows] == [ISLAND_NAME]
    with np.load(world_dir / "world_data.npz") as saved:
        h, w = saved["biome_id"].shape
        r = int((90.0 - record["lat"]) / 180.0 * h)
        c = int((record["lon"] + 180.0) / 360.0 * w) % w
        assert float(saved["elevation"][r, c]) == 4.0
        from world.biomes import BIOME_INDEX
        paved = saved["biome_id"] == BIOME_INDEX["built_ground"]
        assert paved[r, c]
    page.locator("#btn-view-generated-world").wait_for(state="visible", timeout=120_000)
    page.locator("#btn-view-generated-world").click()
    page.locator("#tab-studio.active").wait_for(state="visible", timeout=120_000)
    page.wait_for_function("rev => state.activeWorldData?.active_revision !== rev",
                           arg=revision, timeout=120_000)
    atlas_page.wait_for_map_ready()

    # The map's colour class and its key: Built ground on the Biomes map.
    page.evaluate("selectMapView('biomes')")
    atlas_page.wait_for_map_ready()
    page.wait_for_function(
        "() => (document.getElementById('map-layer-legend')?.textContent || '').includes('Built ground')",
        timeout=60_000)

    # The cell inspector names the ground and the place.
    page.evaluate("([lat, lon]) => inspectMapCell(lat, lon)", [record["lat"], record["lon"]])
    page.locator("#cell-section-summary").wait_for(state="visible")
    summary_text = page.locator("#cell-section-summary").inner_text()
    assert "Built ground" in summary_text and ISLAND_NAME in summary_text

    # A settlement can stand on it.
    raise_sculptor(page)
    page.get_by_label("Sculpt tool", exact=True).select_option("settlement")
    page.wait_for_function("() => window.mapEditor.settlementFit?.overlay")
    overlay = page.evaluate("window.mapEditor.settlementFit.overlay")
    with Image.open(io.BytesIO(base64.b64decode(overlay.split(",", 1)[1]))) as image:
        pixels = np.asarray(image.convert("RGBA"))
    from world.built_islands import island_mask
    from world.sphere import Grid
    config = json.loads((world_dir / "world_config.json").read_text())
    platform = island_mask(Grid(w, h, config["radius_km"]), record)
    sites = np.argwhere(platform & paved & (pixels[..., 1] > pixels[..., 0]) & (pixels[..., 3] > 0))
    assert len(sites), "The settlement tool marked no cell of the built island as habitable"
    row, col = min(sites, key=lambda cell: (cell[0] - r)**2 + (cell[1] - c)**2)
    _hide_controls(page)
    lat, lon = 90 - (row + 0.5) * 180 / h, (col + 0.5) * 360 / w - 180
    # On a narrow map one screen pixel can span several saved cells.
    for _ in range(2):
        spot = _screen(page, lat, lon)
        zoom = page.evaluate("state.mapZoom")
        page.mouse.move(*spot)
        page.mouse.wheel(0, -500)
        page.wait_for_function("before => state.mapZoom > before", arg=zoom)
    spot = tuple(round(v) for v in _screen(page, lat, lon))
    _on_map(page, spot)
    with page.expect_response('**/feature-civilization-operation') as placement:
        page.mouse.click(*spot)
    assert placement.value.ok, (placement.value.request.post_data_json, placement.value.json())
    placed = placement.value.json()["operation"]
    assert (placed["target_row"], placed["target_col"]) == (row, col)
    page.wait_for_function("""() => (window.mapEditor.pendingEdits.feature_removals || [])
      .some(row => row.domain === 'civilization')""", timeout=60_000)
    _show_controls(page)

    # And the Compendium's gazetteer lists it.
    atlas_page.open_workspace("write", "dossier")
    open_compendium_section(page, "gazetteer")
    page.locator("#gazetteer-search").fill(ISLAND_NAME)
    entry = page.locator("#gazetteer-results [data-gazetteer-id]", has_text=ISLAND_NAME)
    entry.first.wait_for(timeout=60_000)
    assert "built island" in entry.first.inner_text().lower()
    entry.first.click()
    page.locator(".gazetteer-article header h3", has_text=ISLAND_NAME).wait_for()
    page.screenshot(path=str(tmp_path / f"built-island-{atlas_page.viewport['name']}.png"))

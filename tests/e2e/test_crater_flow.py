"""A caldera placed on a wet summit, applied, and filled by the rain.

A tester asked for "the ability to put craters in. Crater lakes, calderas
for mountaintops." The Sculptor's Crater tool places one record
(world/craters.py): a caldera moves onto the highest ground within its rim
and sinks the summit into a closed bowl, and the rebuild's lakes fill it
from the rain. This journey places one on the wettest high summit of a
Sketch world, checks the pending edit, the live ground and the Edits row,
applies it, and finds the lake in the rebuilt world.

The browser fixture's world is drawn rather than simulated, so it cannot be
rebuilt; like the built-island journey this one builds a small Sketch world
once and starts from a fresh copy of it.
"""
import shutil
from pathlib import Path

import numpy as np
import pytest

from test_sculpt_protection_flow import raise_sculptor

pytestmark = pytest.mark.e2e

WORLD_ID = "world_crater_journey"
WORLD_NAME = "Crater Journey"
RIM_KM = 300.0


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

    base = Path(worlds_root()).parent / "crater-journey-base"
    if not (base / "world_data.npz").exists():
        cfg, _ = enforce_studio_quality(get_preset_config("balanced"), tier="sketch")
        build_world(dataclasses.replace(cfg, seed=4242, out_dir=str(base)),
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


def _wet_summit(world_dir):
    """The wettest high summit in mild country: a local maximum over
    1,200 m, three cells clear of any higher ground, six from the sea, and
    not frozen (an icy summit's lake would be ice)."""
    with np.load(world_dir / "world_data.npz") as saved:
        z = saved["elevation"].astype(float)
        rain = saved["precip_annual"].astype(float)
        warm = saved["temp_annual"].astype(float) > 4.0
    h, w = z.shape
    best = None
    for r in range(h * 2 // 9, h - h * 2 // 9):
        for c in range(w):
            if z[r, c] < 1200.0 or not warm[r, c]:
                continue
            window = z[r - 3:r + 4][:, [(c + k) % w for k in range(-3, 4)]]
            inland = z[r - 6:r + 7][:, [(c + k) % w for k in range(-6, 7)]]
            if (z[r, c] >= window.max() and inland.min() > 0.0
                    and (best is None or rain[r, c] > best[0])):
                best = (rain[r, c], r, c)
    _rain, row, col = best
    return {"lat": 90.0 - (row + 0.5) * 180.0 / h, "lon": -180.0 + (col + 0.5) * 360.0 / w}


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


@pytest.mark.viewports("desktop", reason="the crater and its lake do not depend on the layout")
def test_a_caldera_on_a_wet_summit_fills_with_a_crater_lake(atlas_page):
    page = atlas_page.page
    world_dir = _fresh_world()
    summit = _wet_summit(world_dir)
    atlas_page.reload()
    page.get_by_role("button", name=f"Open {WORLD_NAME}", exact=True).click()
    page.locator("#tab-studio.active").wait_for(state="visible", timeout=240_000)
    page.wait_for_function(
        f"document.getElementById('active-world-title')?.textContent?.includes('{WORLD_NAME}')")
    atlas_page.wait_for_map_ready()

    # The tool: in the Shape group, a caldera that keeps its lake by default.
    raise_sculptor(page)
    assert page.locator('.sculpt-palette [data-tool="crater"]').count() == 1
    page.get_by_label("Sculpt tool", exact=True).select_option("crater")
    page.wait_for_function("window.mapEditor.live?.ready === true", timeout=120_000)
    assert page.locator("#sculpt-tool-name").inner_text() == "Crater"
    assert page.locator("#editor-crater-kind").input_value() == "caldera"
    assert page.locator("#editor-crater-keep-lake").is_checked()
    assert page.locator("#editor-crater-depth-row").is_visible()
    page.locator("#editor-crater-kind").select_option("impact")
    assert not page.locator("#editor-crater-depth-row").is_visible()
    page.locator("#editor-crater-kind").select_option("caldera")
    page.evaluate(f"window.mapEditor.setBrushRadiusKm({RIM_KM})")

    # Click beside the summit: the caldera moves onto it.
    if not page.locator('#editor-toolbar.is-minimized').count():
        page.locator('#btn-minimize-sculptor').click()
    near = _screen(page, summit["lat"] + 1.0, summit["lon"] + 1.0)
    _on_map(page, near)
    page.mouse.click(*near)
    page.wait_for_function("window.mapEditor.pendingEdits.elevation_nudges.length === 1")
    record = page.evaluate("window.mapEditor.pendingEdits.elevation_nudges[0]")
    assert record["mode"] == "stroke" and record["tool"] == "crater"
    assert record["crater_kind"] == "caldera" and record["keep_lake"] is True
    assert abs(record["lat"] - summit["lat"]) < 1e-3 and abs(record["lon"] - summit["lon"]) < 1e-3
    assert record["path"] == [{"lat": record["lat"], "lon": record["lon"]}]
    # The live ground sinks at once.
    sunk = page.evaluate("([lat, lon]) => window.mapEditor.live.heightAt(lat, lon)"
                         " - window.mapEditor.live.savedHeightAt(lat, lon)",
                         [record["lat"], record["lon"]])
    assert sunk < -100.0
    page.locator('#btn-minimize-sculptor').click()
    page.locator("#sculpt-open-edits").click()
    row = page.locator("#sculpt-pending-list li").first
    assert "Caldera" in row.inner_text() and "keeps a lake" in row.inner_text()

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

    # The rain filled the bowl: a lake stands on the caldera floor.
    with np.load(world_dir / "world_data.npz") as saved:
        h, w = saved["lake_id"].shape
        r = int((90.0 - record["lat"]) / 180.0 * h)
        c = int((record["lon"] + 180.0) / 360.0 * w) % w
        assert int(saved["lake_id"][r, c]) >= 0, "the caldera holds a crater lake"
    shutil.rmtree(world_dir, ignore_errors=True)


@pytest.mark.viewports("desktop", reason="the basin survey and rebuild do not depend on the layout")
def test_suggested_basin_fills_at_the_staged_level_and_edit_can_be_removed(atlas_page):
    from world.manifest import read_json

    page = atlas_page.page
    world_dir = _fresh_world()
    with np.load(world_dir / "world_data.npz") as saved:
        original_ground = saved["elevation"]
    atlas_page.reload()
    page.get_by_role("button", name=f"Open {WORLD_NAME}", exact=True).click()
    page.wait_for_function(
        f"document.getElementById('active-world-title')?.textContent?.includes('{WORLD_NAME}')")
    atlas_page.wait_for_map_ready()
    raise_sculptor(page)
    page.get_by_label("Sculpt tool", exact=True).select_option("lake-suggestions")
    fill = page.get_by_role("button", name="Fill lake", exact=True)
    page.wait_for_function("!document.getElementById('editor-lake-fill').disabled", timeout=90_000)
    page.locator("#feature-selection-overlay").wait_for()

    basin = page.evaluate("window.mapEditor.lakeSurvey.selected")
    assert basin["max_m"] > basin["floor_m"]
    page.evaluate("() => atlasAppSettings.set({appearance: {units: 'imperial'}})")
    level = page.get_by_label("Lake level (ft)", exact=True)
    level.wait_for()
    wanted_m = (basin["max_m"] + basin["floor_m"]) / 2
    level.fill(str(wanted_m / 0.3048))
    fill.click()
    page.wait_for_function("window.mapEditor.pendingEdits.feature_removals.length === 1")
    operation = page.evaluate("window.mapEditor.pendingEdits.feature_removals[0]")
    assert operation["action"] == "fill" and operation["feature_type"] == "lake"
    assert operation["level_m"] == pytest.approx(wanted_m)
    page.locator("#btn-undo-edit").click()
    assert page.evaluate("window.mapEditor.pendingEdits.feature_removals.length") == 0
    page.locator("#btn-redo-edit").click()
    assert page.evaluate("window.mapEditor.pendingEdits.feature_removals[0]") == operation
    page.locator("#sculpt-open-edits").click()
    assert "Fill lake to" in page.locator("#sculpt-pending-list").inner_text()

    def rebuild():
        page.locator("#btn-apply-resimulate").click()
        page.locator("#text-input-modal:not(.hidden)").wait_for(state="visible", timeout=180_000)
        submit = page.locator("#text-input-submit")
        page.wait_for_function("!document.getElementById('text-input-submit').disabled", timeout=180_000)
        submit.click()
        page.wait_for_function("state.isGenerating", timeout=60_000)
        page.wait_for_function("!state.isGenerating", timeout=600_000)
        completed = page.locator('#generation-modal[data-interaction-state="completed"]')
        completed.locator("#btn-close-modal").click()
        page.locator("#generation-modal").wait_for(state="hidden")

    rebuild()
    graph_path = world_dir / "hydrology_graph.json"
    graph = read_json(str(graph_path), {})
    (lake,) = [row for row in graph["lakes"] if row["routing"].get("authored_level")]
    assert lake["level_m"] == pytest.approx(wanted_m, abs=1e-4)
    with np.load(world_dir / "world_data.npz") as saved:
        np.testing.assert_array_equal(saved["elevation"], original_ground)
    path = world_dir / "overrides.json"
    (applied,) = read_json(str(path), {})["feature_removals"]
    assert applied["id"] == operation["id"]
    raise_sculptor(page)
    page.locator("#sculpt-open-edits").click()
    page.locator("#applied-edits-panel > summary").click()
    page.locator(f'[data-applied-action="remove"][data-applied-id="{operation["id"]}"]').click()
    rebuild()
    assert not read_json(str(path), {}).get("feature_removals")
    assert all(not row["routing"].get("authored_level")
               for row in read_json(str(graph_path), {})["lakes"])
    atlas_page.wait_for_map_ready()
    shutil.rmtree(world_dir, ignore_errors=True)


@pytest.mark.viewports("desktop", reason="the stamped record does not depend on the layout")
def test_a_crater_of_the_impact_history_is_stamped_where_it_struck(atlas_page):
    """The Crater tool lists the world's impact history (world/impact_history.py);
    Stamp it places an impact crater of the chosen one's size at its place."""
    from world.impact_history import impact_history
    page = atlas_page.page
    world_dir = _fresh_world()
    first = impact_history(str(world_dir))["craters"][0]
    atlas_page.reload()
    page.get_by_role("button", name=f"Open {WORLD_NAME}", exact=True).click()
    page.locator("#tab-studio.active").wait_for(state="visible", timeout=240_000)
    atlas_page.wait_for_map_ready()
    raise_sculptor(page)
    page.get_by_label("Sculpt tool", exact=True).select_option("crater")
    history = page.locator("#editor-crater-history")
    history.wait_for(state="visible")
    page.wait_for_function(
        "document.querySelectorAll('#editor-crater-history option').length > 1", timeout=60_000)
    assert page.locator("#editor-crater-history-stamp").is_disabled()
    history.select_option("0")
    selected = page.locator("#editor-crater-history-description")
    description = selected.inner_text()
    assert "million years" in description and first["state"] in description
    assert ("under the sea" in description) == first["sea"]
    # The list's words, the chosen crater's and the button's, all show.
    from clipped_text import format_rows, scan
    cut = [row for row in scan(page) if "crater-history" in row["selector"]]
    assert not cut, format_rows(cut)
    page.locator("#editor-crater-history-stamp").click()
    page.wait_for_function("window.mapEditor.pendingEdits.elevation_nudges.length === 1")
    record = page.evaluate("window.mapEditor.pendingEdits.elevation_nudges[0]")
    assert record["tool"] == "crater" and record["crater_kind"] == "impact"
    assert abs(record["lat"] - first["lat"]) < 0.01 and abs(record["lon"] - first["lon"]) < 0.01
    rim = page.evaluate("window.AtlasSculptPreview.craterRimKm(window.mapEditor.pendingEdits.elevation_nudges[0])")
    assert abs(rim - first["diameter_km"] / 2) <= max(1.0, 0.05 * first["diameter_km"])
    assert page.locator("#editor-crater-kind").input_value() == "impact"
    shutil.rmtree(world_dir, ignore_errors=True)

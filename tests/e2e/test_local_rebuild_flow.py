"""A small sculpt rebuilds only the area around it (world/local_rebuild.py).

Owner request (16 October): sculpting should not re-simulate the whole planet
for one hill. On a Sketch world, a peak raised on a continent's interior is
reviewed as a local rebuild ("Rebuilds the area around your edit: about N% of
the world"), with "Rebuild the whole world instead" beside Apply. Applied, the
rebuild solves only that area again: the log says so, no tectonics run, the
peak stands in the saved world and the world records what was solved locally.
"""
from e2e.browser_helpers import wait_for_saved as _wait_for
import json
import time
from pathlib import Path

import numpy as np
import pytest

from test_sculpt_protection_flow import raise_sculptor

pytestmark = pytest.mark.e2e

WORLD_ID = "world_local_rebuild_journey"


def _build_world():
    import dataclasses
    from e2e.prebuilt import build_world
    from world.generation_quality import enforce_studio_quality
    from world.manager import rebuild_index
    from world.manifest import ensure_manifest, read_json, record_revision
    from world.paths import worlds_root
    from world.presets import get_preset_config

    world_dir = Path(worlds_root()) / WORLD_ID
    if not (world_dir / "world_data.npz").exists():
        cfg, _ = enforce_studio_quality(get_preset_config("balanced"), tier="sketch")
        cfg = dataclasses.replace(cfg, seed=11, out_dir=str(world_dir))
        build_world(cfg, atlas_enabled=False, prepare_deferred_atlas=False)
        ensure_manifest(str(world_dir), world_id=WORLD_ID, seed=11,
                        name="Local Rebuild Journey", project_status="completed")
        record_revision(str(world_dir), kind="generate", label="Sketch",
                        resolved_config=read_json(str(world_dir / "world_config.json"), {}))
    rebuild_index()
    return world_dir


def _site(world_dir):
    """A lowland cell deep in the land, away from the poles and from ice."""
    with np.load(world_dir / "world_data.npz") as saved:
        land = saved["land"].astype(bool)
        elevation = saved["elevation"].astype(float)
        ice = saved["ice_fraction"] > 0
        # Keep clear of the built barriers and the drowned valleys, so the
        # area this journey reviews stays the peak's own. (Lake outlets are
        # cut again, deltas built again, drowned valleys drowned again and
        # the sea's deposits laid out again where the edit reaches them,
        # world/local_rebuild.py, and each can widen the area.)
        held = np.zeros(land.shape, dtype=bool)
        for key in ("coastal_form_m", "coastal_deposit_m"):
            if key in saved.files:
                held |= np.asarray(saved[key]) != 0
    h, w = land.shape
    depth = np.zeros(land.shape)
    inner = land.copy()
    for step in range(1, 16):
        depth[inner] = step
        shrunk = inner.copy()
        for axis, shift in ((0, 1), (0, -1), (1, 1), (1, -1)):
            shrunk &= np.roll(inner, shift, axis=axis)
        inner = shrunk
    # The erosion an edit sets off wears ground well beyond its footprint,
    # so prefer the interior cell farthest from that held ground.
    far = np.zeros(land.shape)
    reached = held.copy()
    for step in range(1, 41):
        grown = reached.copy()
        for axis, shift in ((0, 1), (0, -1), (1, 1), (1, -1)):
            grown |= np.roll(reached, shift, axis=axis)
        far[~grown] = step
        reached = grown
    lat = (90.0 - (np.arange(h) + 0.5) * 180.0 / h)[:, None]
    # West of 60°E: the map's east is under the docked panels at desktop.
    lon = (-180.0 + (np.arange(w) + 0.5) * 360.0 / w)[None, :]
    score = np.where((np.abs(lat) > 15) & (np.abs(lat) < 45) & (lon > -150) & (lon < 60)
                     & land & ~ice & (elevation < 800) & (depth >= 5), far * 16 + depth, -1)
    row, col = np.unravel_index(int(np.argmax(score)), score.shape)
    return {"row": int(row), "col": int(col),
            "lat": 90.0 - (row + 0.5) * 180.0 / h, "lon": -180.0 + (col + 0.5) * 360.0 / w}


def _screen(page, lat, lon):
    point = page.evaluate("""([lat, lon]) => {
      const img = document.getElementById('active-map-img');
      const rect = AtlasMapGeometry.geoRectForImage(img, AtlasEditorBridge.currentGeoFrame());
      return AtlasMapGeometry.latLonToPoint(rect, lat, lon);
    }""", [lat, lon])
    return point["x"], point["y"]




@pytest.mark.viewports('desktop', reason='a real rebuild is the point; the review dialog is covered elsewhere')
def test_a_small_peak_is_reviewed_and_rebuilt_locally(atlas_page):
    page = atlas_page.page
    world_dir = _build_world()
    site = _site(world_dir)
    with np.load(world_dir / "world_data.npz") as saved:
        height_before = float(saved["elevation"][site["row"], site["col"]])
    atlas_page.reload()
    page.get_by_role("button", name="Open Local Rebuild Journey", exact=True).click()
    page.locator("#tab-studio.active").wait_for(state="visible", timeout=240_000)
    page.wait_for_function(
        "document.getElementById('active-world-title')?.textContent?.includes('Local Rebuild Journey')")
    atlas_page.wait_for_map_ready()

    # Sculpt: one peak, a few hundred kilometres across, on the interior.
    raise_sculptor(page)
    page.get_by_label("Sculpt tool", exact=True).select_option("mountain")
    page.locator("#btn-minimize-sculptor").click()
    page.mouse.click(*_screen(page, site["lat"], site["lon"]))
    page.wait_for_function("window.mapEditor.pendingEdits.elevation_nudges.length === 1")
    page.locator("#btn-minimize-sculptor").click()

    # The review says the rebuild is local, and offers the whole world instead.
    page.locator("#btn-apply-resimulate").click()
    dialog = page.locator("#text-input-modal:not(.hidden)")
    dialog.wait_for(state="visible", timeout=180_000)
    assert page.locator("#text-input-eyebrow").inner_text() == "Rebuild review"
    review = page.locator("#text-input-description").inner_text()
    assert "Rebuilds the area around your edit:" in review
    assert "of the world." in review
    alternative = page.locator("#text-input-alternative")
    assert alternative.is_visible()
    # Where this machine's whole rebuild takes no longer, the choice says so
    # (fd80e74ca); either way it is the whole world, one press away.
    assert alternative.inner_text() in ("Rebuild the whole world instead",
                                        "Rebuild the whole world, just as fast here")
    assert alternative.evaluate("el => el.scrollWidth <= el.clientWidth + 1")
    # The first job poll replaces the initial step. Hold the real request
    # until we have seen the local progress card, then let the rebuild run.
    submissions = []

    def check_start(route):
        try:
            page.locator("#generation-step-text").filter(
                has_text="Rebuilding the area around your edit").wait_for(timeout=60_000)
            submissions.append(route.request.post_data_json)
        finally:
            route.continue_()

    page.route("**/resimulate", check_start, times=1)
    # The brush appears before erosion, then the repaired terrain replaces it.
    with page.expect_response("**/previews/rebuild-relief.png*", timeout=600_000) as relief:
        with page.expect_response("**/previews/rebuild-brush.png*", timeout=120_000) as brush:
            with page.expect_response("**/resimulate", timeout=120_000):
                page.locator("#text-input-submit").click()
        assert brush.value.ok and brush.value.body().startswith(b"\x89PNG")
    assert relief.value.ok and relief.value.body().startswith(b"\x89PNG")
    assert submissions and submissions[0]["rebuild_scope"] == "local"

    def solved_locally():
        summary = json.loads((world_dir / "world_summary.json").read_text())
        return bool((summary.get("local_rebuild") or {}).get("solves"))

    _wait_for(solved_locally, "the local rebuild's record")
    page.wait_for_function(
        "() => typeof state !== 'undefined' && !state.isGenerating", timeout=600_000)
    log = page.locator("#generation-log-terminal").inner_text()
    assert "solves that area again" in log
    assert "climate solved again in a window" in log
    assert "tectonics:" not in log
    # The finish says what the rebuild did, not that every layer was rebuilt,
    # and how much of the world it solved: the review's figure, as no river
    # turned (a turned one widens it, tests/test_local_rebuild.py).
    share = review.split("Rebuilds the area around your edit: ", 1)[1].split(" of the world.", 1)[0]
    assert page.locator("#generation-step-text").inner_text() == (
        f"Re-simulation complete — the area around your edit was rebuilt ({share} of the world); "
        "the rest of the world is as it was.")

    # The result: the peak stands in the saved world, and the world records
    # what was solved locally; the Sculptor has nothing left to apply.
    with np.load(world_dir / "world_data.npz") as saved:
        assert float(saved["elevation"][site["row"], site["col"]]) > height_before + 100.0
    solve = json.loads((world_dir / "world_summary.json").read_text())["local_rebuild"]["solves"][-1]
    assert solve["decision"] == "local" and solve["climate"]["window"]["cells"] > 0
    assert page.evaluate("window.mapEditor.pendingEdits.elevation_nudges.length") == 0
    artifact = Path("out/test-artifacts/local-rebuild")
    artifact.mkdir(parents=True, exist_ok=True)
    page.screenshot(path=str(artifact / "local-rebuild-finished.png"))
    # The saved result must survive leaving the worker and reopening the app.
    kept = {name:(world_dir / name).read_bytes() for name in
            ('world_data.npz','world_lore.json','overrides.json')}
    atlas_page.reload()
    page.locator('.workspace-btn[data-workspace="home"]').click()
    page.get_by_role('button', name='Open Local Rebuild Journey', exact=True).click()
    page.locator('#tab-studio.active').wait_for(state='visible', timeout=120_000)
    atlas_page.wait_for_map_ready()
    assert all((world_dir / name).read_bytes() == body for name,body in kept.items())
    assert page.evaluate('window.mapEditor.pendingEdits.elevation_nudges.length') == 0

"""Explore in 3D on a ringworld, the Arch, and the hand-off back to the map
(web/flat-world-3d.js, web/flythrough.js, web/flythrough-ring.js).

A Sketch ringworld opens on the map. The map is framed on a spot; Tools ›
Explore in 3D opens the floor bent into its cylinder over that spot, cut
into arcs and culled to the ones in view. Flying a long way spinward and
leaving the 3D view centres the map where the camera was. Tools › View the
Arch stands on the floor looking up along the ring, and its picture is
saved as a PNG.
"""
import dataclasses
import shutil
from pathlib import Path

import pytest

pytestmark = pytest.mark.e2e

WORLD_ID = "e2e-ring-arch"
WORLD_NAME = "E2E Ring Arch"


def _build_ring():
    from e2e.prebuilt import build_world
    from world.generation_quality import enforce_studio_quality
    from world.manager import rebuild_index
    from world.manifest import ensure_manifest, read_json, record_revision
    from world.paths import worlds_root
    from world.presets import get_preset_config
    from world.ringworld import settings

    world_dir = Path(worlds_root()) / WORLD_ID
    if not (world_dir / "world_data.npz").exists():
        cfg, _ = enforce_studio_quality(get_preset_config("balanced"), tier="sketch")
        ring = settings({"ring_screens": 4, "ring_daylight": 0.6, "ring_landform": "archipelago"})
        cfg = dataclasses.replace(cfg, **ring, seed=4242, out_dir=str(world_dir))
        build_world(cfg, atlas_enabled=False, prepare_deferred_atlas=False)
        ensure_manifest(str(world_dir), world_id=WORLD_ID, seed=4242,
                        name=WORLD_NAME, project_status="completed")
        record_revision(str(world_dir), kind="generate", label="Sketch",
                        resolved_config=read_json(str(world_dir / "world_config.json"), {}))
    rebuild_index()
    return world_dir


def _state(page):
    return page.evaluate("() => AtlasFlythrough.current()?.state() || null")


def _ready(page):
    page.locator("#flythrough-dialog").wait_for(state="visible", timeout=60_000)
    page.wait_for_function("() => document.getElementById('flythrough-dialog').dataset.ready === 'true'",
                           timeout=180_000)


def _tool(page, button):
    page.locator('#map-tools-menu > summary').click()
    page.locator(button).click()


@pytest.mark.viewports('desktop', reason='one ring build and a WebGL view; the layout is not the point')
def test_a_ringworld_is_explored_in_3d_and_hands_back_to_the_map(atlas_page, tmp_path):
    world_dir = _build_ring()
    try:
        _journey(atlas_page, tmp_path)
    finally:
        atlas_page.leave()
        shutil.rmtree(world_dir, ignore_errors=True)


def _journey(atlas_page, tmp_path):
    page = atlas_page.page
    atlas_page.reload()
    page.get_by_role("button", name=f"Open {WORLD_NAME}", exact=True).click()
    page.wait_for_function("() => document.body.classList.contains('flat-world-open')"
                           " && AtlasFlatWorld3d.instance.state().ring", timeout=240_000)
    atlas_page.wait_for_map_ready()

    # Frame a spot west of the middle; 3D opens over it.
    spot = page.evaluate("""() => {
      const rect = AtlasMapGeometry.geoRectInLayout(document.getElementById('active-map-img'), null);
      const turn = AtlasMapProjection?.centreLongitude?.() || 0;
      AtlasEditorBridge.frameMapPoint(AtlasFlatWorld3d.layoutFromShare({fx: 0.3, fy: 0.6}, rect, turn, true), 3);
      return AtlasFlatWorld3d.instance.viewCentre();
    }""")
    assert spot["fx"] == pytest.approx(0.3, abs=0.01) and spot["fy"] == pytest.approx(0.6, abs=0.01)
    _tool(page, '#btn-flat-explore3d')
    _ready(page)
    state = _state(page)
    assert state["ring"] and state["mode"] == "free" and not state["contextLost"]
    # The floor is cut into 12 to 24 arcs round the ring, and only some are in view.
    assert 12 <= state["chunks"] <= 24 * 4 and 0 < state["drawn"] <= state["chunks"]
    assert state["where"]["fx"] == pytest.approx(0.3, abs=0.01)
    assert state["where"]["fy"] == pytest.approx(0.6, abs=0.01)

    # A tenth of the way round, spinward, then back to the map.
    page.evaluate("""() => {
      const fly = AtlasFlythrough.current();
      fly.look({x: fly.state().camera.x + 1200000});
    }""")
    moved = _state(page)["where"]
    assert moved["fx"] == pytest.approx(0.4, abs=0.01)
    page.locator('#flythrough-dialog [data-fly="close"]').click()
    page.locator("#flythrough-dialog").wait_for(state="hidden")
    back = page.evaluate("() => AtlasFlatWorld3d.instance.viewCentre()")
    assert back["fx"] == pytest.approx(moved["fx"], abs=0.01)
    assert back["fy"] == pytest.approx(moved["fy"], abs=0.01)

    # The Arch: on the floor, looking up along the ring, saved as a PNG.
    _tool(page, '#btn-ringworld-arch')
    _ready(page)
    state = _state(page)
    assert state["mode"] == "arch" and state["camera"]["pitch"] > 0.5
    assert page.locator('#flythrough-dialog [data-fly="fov"]').input_value() == "100"
    with page.expect_download(timeout=120_000) as download:
        page.locator('#flythrough-dialog [data-fly="still"]').click()
    assert download.value.suggested_filename.endswith("-arch.png")
    saved = tmp_path / download.value.suggested_filename
    download.value.save_as(saved)
    assert saved.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"
    page.locator('#flythrough-dialog [data-fly="close"]').click()
    page.locator("#flythrough-dialog").wait_for(state="hidden")

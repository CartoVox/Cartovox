"""Explore in 3D on a region map (web/flythrough.js).

On a Sketch world, a 50-mile region built at Standard opens in the map
viewer. Tools › Explore in 3D opens the region as ground to fly over: its
chunks drawn, its picture laid on, its places pinned. Two views are kept
from two places, and a 2-second 720p WebM of the flight between them is
exported: every frame drawn in the page reaches the encoder, and the video
arrives as a download whose frames are the flight's, not a blank sky.
"""
import shutil

import pytest

from tests.e2e.test_continent_map_flow import WORLD_NAME, _build_world
from tests.e2e.test_region_finer_detail_flow import _region, _settled

pytestmark = pytest.mark.e2e


@pytest.mark.viewports('desktop', reason='one region build and one video; the layout is not the point')
def test_a_region_is_flown_over_and_its_flight_exported_as_video(atlas_page, tmp_path):
    world_dir = _build_world()
    rid = _region(world_dir)
    try:
        _journey(atlas_page, rid, tmp_path)
    finally:
        shutil.rmtree(world_dir / "regions" / rid, ignore_errors=True)


def _state(page):
    return page.evaluate("() => AtlasFlythrough.current()?.state() || null")


def _journey(atlas_page, rid, tmp_path):
    page = atlas_page.page
    atlas_page.reload()
    page.get_by_role("button", name=f"Open {WORLD_NAME}", exact=True).click()
    page.locator("#tab-studio.active").wait_for(state="visible", timeout=240_000)
    atlas_page.wait_for_map_ready()
    assert page.evaluate("r => AtlasContinentMaps.instance.openRegion(r, 'standard')", rid)
    _settled(page)

    # A viewer, so in Tools › Viewing beside 3D terrain (UI audit 2.2).
    page.locator('#map-tools-menu > summary').click()
    page.locator('#continent-explore-3d').click()
    dialog = page.locator("#flythrough-dialog")
    dialog.wait_for(state="visible", timeout=60_000)
    page.wait_for_function("() => document.getElementById('flythrough-dialog').dataset.ready === 'true'",
                           timeout=180_000)
    state = _state(page)
    assert state["chunks"] > 0 and all(step > 0 for step in state["steps"]) and not state["contextLost"]
    assert state["pins"] > 0
    # The region's own picture replaces the first one drawn from its heights.
    page.wait_for_function("() => document.querySelector('#flythrough-dialog [data-fly=\"loading\"]').hidden",
                           timeout=180_000)
    assert page.locator('#flythrough-dialog [data-fly="close"]').get_attribute("aria-label") == "Close Explore in 3D"

    # Two views from two places: the flight needs both.
    export = page.locator('#flythrough-dialog [data-fly="export"]')
    assert export.is_disabled()
    page.locator('#flythrough-dialog [data-fly="keep"]').click()
    page.evaluate("() => AtlasFlythrough.current().look({x: 9000, y: 1500, z: 6000, yaw: -0.7, pitch: -0.3})")
    # Owner 9 Dec: a touchpad's two-finger scroll moves the camera in free flight;
    # Shift+scroll only sets the speed.
    canvas = page.locator('#flythrough-dialog canvas').first
    box = canvas.bounding_box()
    page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    before = _state(page)["camera"]
    page.keyboard.down("Shift")
    page.mouse.wheel(0, -120)
    page.keyboard.up("Shift")
    page.wait_for_timeout(100)
    still = _state(page)["camera"]
    assert (still["x"], still["z"]) == pytest.approx((before["x"], before["z"]), abs=1e-6)
    for _ in range(4):
        page.mouse.wheel(0, -60)
    page.wait_for_function("([x, z]) => { const c = AtlasFlythrough.current().state().camera;"
                           " return Math.hypot(c.x - x, c.z - z) > 1; }", arg=[before["x"], before["z"]])
    page.evaluate("() => AtlasFlythrough.current().look({x: 9000, y: 1500, z: 6000, yaw: -0.7, pitch: -0.3})")
    page.locator('#flythrough-dialog [data-fly="keep"]').click()
    assert _state(page)["views"] == 2
    assert page.locator('#flythrough-dialog [data-fly="views"] li').count() == 2

    page.locator('#flythrough-dialog [data-fly="size"]').select_option("720p")
    page.locator('#flythrough-dialog [data-fly="format"]').select_option("webm")
    page.locator('#flythrough-dialog [data-fly="seconds"]').fill("2")
    frames = []
    page.on("request", lambda request: frames.append(request) if request.url.endswith("/api/animations/frame") else None)
    export.click()
    link = page.locator('#flythrough-dialog [data-fly="download"]')
    link.wait_for(state="visible", timeout=300_000)
    assert len(frames) == 60
    assert "60" in page.locator('#flythrough-dialog [data-fly="export-status"]').inner_text()
    with page.expect_download(timeout=60_000) as download:
        link.click()
    saved = tmp_path / download.value.suggested_filename
    download.value.save_as(saved)
    assert saved.suffix == ".webm" and download.value.failure() is None

    import cv2
    video = cv2.VideoCapture(str(saved))
    pictures = []
    while True:
        ok, picture = video.read()
        if not ok:
            break
        pictures.append(picture)
    video.release()
    assert len(pictures) == 60 and pictures[0].shape[:2] == (720, 1280)
    # Ground fills the lower half of the first frame, and the flight moves.
    lower = pictures[0][400:, :, :]
    assert lower.std() > 6
    assert abs(float(pictures[0].mean()) - float(pictures[-1].mean())) > 0.5 or \
        float(abs(pictures[0].astype(int) - pictures[-1].astype(int)).mean()) > 3

    # Close puts the view away and gives the map back.
    page.locator('#flythrough-dialog [data-fly="close"]').click()
    assert page.locator("#flythrough-dialog").count() == 0
    assert not page.locator("#continent-stage").is_hidden()

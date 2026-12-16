"""A map over 80 megapixels builds, not only uploads and inspects.

IM-1 build cap: /api/generate used to open the picture with Pillow's
whole-image check and refuse anything over 80 MP, so a map the importer
had read and reviewed failed at the last button. This journey uploads a
12800 x 6400 map (82 MP), reviews it and builds a real world from it, with
nothing mocked.
"""
from __future__ import annotations

import hashlib
import json

import numpy as np
import pytest
from playwright.sync_api import expect

from tests.e2e.test_v082_flow import open_create
from tests.test_import_picture import _write_big_png

pytestmark = pytest.mark.e2e

WIDTH, HEIGHT = 12800, 6400


def test_a_map_over_80_megapixels_builds_a_world(atlas_page, atlas_server, tmp_path):
    from world.manifest import load_manifest

    source = tmp_path / "big-continent.png"
    _write_big_png(str(source), WIDTH, HEIGHT)
    assert WIDTH * HEIGHT > 80_000_000
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    worlds = atlas_server.data_root / "worlds"
    before = {path.name for path in worlds.iterdir()}
    page = open_create(atlas_page)
    page.locator('.create-route-segment[data-create-segment="own"]').click()
    with page.expect_response("**/api/import-workshop/inspect", timeout=180_000) as inspected:
        page.locator("#terrain-heightfield-file").set_input_files(str(source))
    assert inspected.value.ok, inspected.value.text()
    page.locator("[data-confirm-import]").wait_for(timeout=120_000)
    page.locator("[data-confirm-import]").click()
    atlas_page.open_create_step("own-build")
    page.locator("label:has(#create-make-sketch)").click()
    expect(page.locator("#create-make-sketch")).to_be_checked()
    page.get_by_label("Name this world").fill("Eighty-Two Megapixels")
    try:
        with page.expect_response("**/api/generate", timeout=180_000) as response:
            page.locator("#btn-generate-full").click()
        # The refusal this journey guards against came back here as a 400,
        # "map image has too many pixels".
        assert response.value.ok, response.value.text()
        terrain = response.value.request.post_data_json["terrain_import"]
        assert terrain.get("upload_id") and not terrain.get("data_url")
        job_id = response.value.json()["world_id"]
        modal = page.locator('#generation-modal:is([data-interaction-state="completed"], '
                             '[data-interaction-state="failed"])')
        modal.wait_for(state="attached", timeout=420_000)
        assert modal.get_attribute("data-interaction-state") == "completed", modal.inner_text()
        world_dir = worlds / job_id
        if not world_dir.is_dir():
            created = [path for path in worlds.iterdir() if path.is_dir() and path.name not in before]
            assert len(created) == 1, created
            world_dir = created[0]
        assert load_manifest(str(world_dir))["project_status"] == "completed"
        # The author's picture is kept whole beside the world, byte for byte.
        original = world_dir / "source_map_original.png"
        assert hashlib.sha256(original.read_bytes()).hexdigest() == digest
        recipe = json.loads((world_dir / "terrain_import_recipe.json").read_text())
        assert recipe["source_sha256"] == digest
        # The map's land reached the world (the picture is a land/sea pattern).
        with np.load(world_dir / "world_data.npz", allow_pickle=False) as data:
            share = float(np.asarray(data["land"]).mean())
        assert 0.1 < share < 0.9, share
        view = page.locator("#btn-view-generated-world")
        expect(view).to_be_visible(timeout=90_000)
        view.click()
        expect(page.locator("#active-world-title")).to_have_text("Eighty-Two Megapixels", timeout=90_000)
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    finally:
        # The app removes the world itself (DELETE /api/worlds/<id>, which
        # waits for no handler): after a long upload the browser can hold a
        # spare connection open with no request on it, and the fixture's
        # quiesce would wait on that idle handler for ever.
        token = page.evaluate(
            "document.querySelector('meta[name=\"atlas-session-token\"]')?.content || ''")
        atlas_page.leave()
        for path in worlds.iterdir():
            if path.is_dir() and path.name not in before:
                removed = page.request.delete(f"{atlas_server.url}api/worlds/{path.name}",
                                              headers={"X-Atlas-Session": token})
                assert removed.ok and removed.json().get("success"), removed.text()

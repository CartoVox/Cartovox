"""A confirmed coastline builds on each of the alternate world shapes."""

import json
import re
import shutil

import numpy as np
import pytest
from playwright.sync_api import expect

from test_shape_import import coastline, on_grid
from tests.e2e.test_v082_flow import open_create

pytestmark = pytest.mark.e2e


@pytest.mark.viewports('desktop', reason='a real import build on each alternate surface')
@pytest.mark.parametrize("shape, label, hint", [
    ("flat", "Flat world", "The surface opens out"),
    ("ringworld", "Ringworld", "Left and right edges meet"),
    ("torus", "Doughnut planet", "Top meets bottom"),
    ("disc", "Disc world", "Seawater fills the space"),
    ("disc-two", "Two-sided disc", "the right half goes on the back"),
])
def test_import_keeps_the_coastline_when_the_shape_changes(atlas_page, atlas_server, shape, label, hint):
    from world.manifest import load_manifest
    from world.shape_import import map_point, plan

    worlds = atlas_server.data_root / "worlds"
    before = {path.name for path in worlds.iterdir()}
    page = open_create(atlas_page)
    page.locator('.create-route-segment[data-create-segment="own"]').click()
    with page.expect_response("**/api/import-workshop/inspect", timeout=60_000):
        page.locator("#terrain-heightfield-file").set_input_files({
            "name": "original.png", "mimeType": "image/png", "buffer": coastline(shape),
        })
    page.locator("[data-confirm-import]").click()
    selector = page.get_by_role("combobox", name="World shape", exact=True)
    expect(selector).to_have_value("")
    with page.expect_response("**/api/import-workshop/inspect", timeout=60_000) as inspected:
        selector.select_option(shape)
    assert inspected.value.ok, inspected.value.text()
    expect(page.locator("[data-import-shape-fit]")).to_contain_text(hint)
    expect(page.locator("#create-step-own-build")).to_have_attribute("aria-disabled", "false")
    page.locator('[data-create-step="details"] .create-step').click()
    expect(page.locator("[data-import-next]")).to_have_text("Next: Build →")
    page.locator("[data-import-next]").click()
    expect(page.locator("#create-import-summary")).to_contain_text(label)
    page.locator("label:has(#create-make-sketch)").click()
    expect(page.locator("#create-make-sketch")).to_be_checked()
    page.get_by_label("Name this world").fill(f"Imported {label}")
    try:
        with page.expect_response("**/api/generate", timeout=90_000) as response:
            page.locator("#btn-generate-full").click()
        assert response.value.ok, response.value.text()
        job_id = response.value.json()["world_id"]
        modal = page.locator('#generation-modal:is([data-interaction-state="completed"], [data-interaction-state="failed"])')
        modal.wait_for(state="attached", timeout=270_000)
        assert modal.get_attribute("data-interaction-state") == "completed", modal.inner_text()
        world_dir = worlds / job_id
        if not world_dir.is_dir():
            created = [path for path in worlds.iterdir() if path.is_dir() and path.name not in before]
            assert len(created) == 1, created
            world_dir = created[0]
        manifest = load_manifest(str(world_dir))
        config = json.loads((world_dir / "world_config.json").read_text())
        assert manifest["project_status"] == "completed"
        recipe = json.loads((world_dir / "terrain_import_recipe.json").read_text())
        placement = plan(shape, *recipe["working_shape"])
        assert recipe["shape_placement"] == placement.public()
        with np.load(world_dir / "world_data.npz", allow_pickle=False) as data:
            land = data["land"]
        for x, y, expected in ((55, 60, True), (184, 34, True), (162, 97, False)):
            lon, lat = map_point(placement, x / 256 * 360 - 180, 90 - y / 128 * 180)
            assert on_grid(land, lon, lat) == expected
        if shape in ("ringworld", "torus"):
            assert land[land.shape[0] * 3 // 5, 0] and land[land.shape[0] * 3 // 5, -1]
        if shape == "torus":
            assert land[0, land.shape[1] // 2] and land[-1, land.shape[1] // 2]
        if shape.startswith("disc"):
            assert config["world_shape"] == "disc"
            region = manifest["region_world"]
            assert region["stage"] == "region"
            assert bool(region.get("back_region")) == (shape == "disc-two")
        else:
            assert config["flat_edge"] == {"flat": "sea", "ringworld": "ring", "torus": "torus"}[shape]
        view = page.locator("#btn-view-generated-world")
        expect(view).to_be_visible(timeout=90_000)
        view.click()
        expect(page.locator("#active-world-title")).to_have_text(re.compile(f"Imported {label}"), timeout=90_000)
        if shape.startswith("disc"):
            expect(page.locator("#continent-stage")).to_have_attribute("data-subject", "region", timeout=90_000)
    finally:
        atlas_page.leave()
        with atlas_server.request_lifecycle.quiesce():
            for path in worlds.iterdir():
                if path.is_dir() and path.name not in before:
                    shutil.rmtree(path)
            from world.manager import rebuild_index
            rebuild_index()

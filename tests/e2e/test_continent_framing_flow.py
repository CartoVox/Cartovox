"""The fitted continent map holds a peninsula and the whole island past it."""

import dataclasses
import shutil

import numpy as np
import pytest
from playwright.sync_api import expect

from tests.e2e.test_continent_map_flow import _drawn

pytestmark = pytest.mark.e2e

WORLD_ID = "world_offshore_ends_journey"
WORLD_NAME = "Offshore Ends Journey"


@pytest.fixture
def world_with_offshore_island(atlas_server, tmp_path):
    from e2e.prebuilt import build_world
    from world.generation_quality import enforce_studio_quality
    from world.manager import rebuild_index
    from world.manifest import ensure_manifest, read_json, record_revision
    from world.presets import get_preset_config

    root = atlas_server.data_root / "worlds"
    world = root / WORLD_ID
    land = np.zeros((180, 360), dtype=bool)
    land[80:100, 350:] = land[80:100, :10] = True
    land[94:97, 10:14] = True   # a peninsula over the old date line
    land[94:98, 18:22] = True   # the whole island should extend the frame
    source = tmp_path / "coast.npz"
    rows, cols = np.indices(land.shape)
    heights = np.where(land, 300 + 80 * np.sin(cols) * np.sin(rows), -2000)
    np.savez_compressed(source, elevation=heights, authored_land=land)
    cfg, _ = enforce_studio_quality(get_preset_config("balanced"), tier="sketch")
    cfg = dataclasses.replace(cfg, seed=11, out_dir=str(world),
                              terrain_heightmap_path=str(source), terrain_ground="as_supplied")
    try:
        build_world(cfg, atlas_enabled=False, prepare_deferred_atlas=False)
        ensure_manifest(str(world), world_id=WORLD_ID, seed=11, name=WORLD_NAME, project_status="completed")
        record_revision(str(world), kind="generate", label="Sketch",
                        resolved_config=read_json(str(world / "world_config.json"), {}))
        rebuild_index()
        yield world
    finally:
        with atlas_server.request_lifecycle.quiesce():
            shutil.rmtree(world, ignore_errors=True)
            rebuild_index()


@pytest.mark.viewports("desktop", reason="one real continent build covers the shared map frame")
def test_fitted_continent_map_includes_the_outlying_coast(world_with_offshore_island, atlas_page):
    from world import continents

    world = world_with_offshore_island
    analysis = continents.analyse(str(world))
    continent = analysis["continents"][0]
    island = int(analysis["labels"][96, 20])
    assert island and island != continent["label"]
    # The old mainland-only frame excluded the island.
    old = continents.frame_landmass(analysis["grid"], analysis["labels"], continent["label"])
    assert continents.in_frame(analysis["grid"], old, analysis["labels"]).get(island, {}).get("inside", 0) == 0

    page = atlas_page.page
    atlas_page.reload()
    page.get_by_role("button", name=f"Open {WORLD_NAME}", exact=True).click()
    atlas_page.wait_for_map_ready()
    atlas_page.open_world_tool("#btn-continents")
    number = continent["number"]
    card = page.locator(f'#continents-panel .continent-card[data-continent="{number}"]')
    card.locator('[data-continent-action="generate"]').click()
    expect(card.locator('.continent-card-status')).to_have_attribute("data-status", "generated", timeout=240_000)
    card.locator('[data-continent-action="open"]').click()
    _drawn(page, "relief")

    # The tip and opposite island corners fit the canvas at its opening zoom.
    spots = [(-5.5, -166.5), (-4.5, -161.5), (-7.5, -158.5)]
    assert page.evaluate("""spots => {
      const viewer = AtlasContinentMaps.instance;
      const box = document.getElementById('continent-canvas').getBoundingClientRect();
      return spots.every(([lat, lon]) => {
        const point = viewer.screenAt(lat, lon);
        return viewer.keyboardPlaceOnMap(lat, lon) && point
          && point.x > box.left + 4 && point.x < box.right - 4
          && point.y > box.top + 4 && point.y < box.bottom - 4;
      });
    }""", spots)
    record = continents.continent_record(str(world), number)
    assert next(row for row in record["landmasses_in_frame"] if row["label"] == island)["whole"]

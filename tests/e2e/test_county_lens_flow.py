"""The county lens in the browser: a 100 km lens opened from the world, kept
as a child map that is refined sixteen times finer straight away, and a town
on it planned in Settlement Studio on its refined ground (world/regions.py,
world/regional_refinement.py, world/settlement_context.py)."""
import json

import numpy as np
import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e

#: The fixture's 48 x 24 grid enlarged thirty times: the Full grid's 1440 x
#: 720, whose 27 km cells are small enough for a 100 km lens.
SCALE = 30


def _full_grid(world):
    """The fixture world on the Full grid, with rolling hills on its land.

    The fixture's own cells are 800 km across, which no county lens can
    honestly read; every field is enlarged cell for cell, and the land gains
    relief (the fixture's plain is dead flat) so the refinement has ground
    to work with.
    """
    path = world / "world_data.npz"
    with np.load(path, allow_pickle=False) as saved:
        fields = {name: np.asarray(saved[name]) for name in saved.files}
    height, width = fields["land"].shape
    for name, value in list(fields.items()):
        if value.ndim == 2:
            fields[name] = np.repeat(np.repeat(value, SCALE, axis=0), SCALE, axis=1)
    rows, cols = fields["land"].shape
    lat = 90.0 - (np.arange(rows) + 0.5) * 180.0 / rows
    lon = -180.0 + (np.arange(cols) + 0.5) * 360.0 / cols
    lat2, lon2 = np.meshgrid(lat, lon, indexing="ij")
    hills = (260.0 * np.sin(np.radians(lat2) * 150.0) * np.cos(np.radians(lon2) * 110.0)
             + 90.0 * np.sin(np.radians(lat2 + lon2) * 420.0))
    land = fields["land"]
    fields["elevation"] = np.where(land, fields["elevation"] + 420.0 + hills,
                                   fields["elevation"]).astype(np.float32)
    np.savez_compressed(path, **fields)
    config = json.loads((world / "world_config.json").read_text())
    config.update({"width": width * SCALE, "height": height * SCALE})
    (world / "world_config.json").write_text(json.dumps(config))


def _lens_drawn(page, size):
    """The lens's picture at this size has loaded (a changed size or place
    cancels a picture still on its way)."""
    page.wait_for_function("""size => {
      const img = document.getElementById('region-map-image');
      return !img.hidden && img.src.includes(size) && img.complete && img.naturalWidth > 0
        && !document.querySelector('#btn-promote-region-project').disabled;
    }""", arg=size)


def test_a_county_lens_opens_from_the_world_and_a_town_from_it(atlas_page, tmp_path):
    page = atlas_page.page
    world = atlas_page.server.world_dir
    _full_grid(world)
    from tests.test_settlement_context import add_features
    from tests.test_transport_inheritance import feature
    add_features(world, [feature(world, 'mainline', [(-200000, 200), (200000, 200)], 'county-rail', type='Railway'),
                         feature(world, 'causeway', [(0, 0), (200000, 1000)], 'county-causeway', endpoints=['C1', 's1'])])
    atlas_page.open_fixture_world()

    # The regional lens, opened on the map and moved to Westhaven (the
    # world's named hearth), then set to its smallest size.
    page.get_by_text("Tools", exact=True).click()
    atlas_page.open_world_tool("#btn-region-lens")
    relief = page.get_by_role("img", name="Physical relief map for the active world", exact=True)
    # The enlarged grid takes a moment longer to draw than the fixture's own.
    page.wait_for_function("""() => {
      const img = document.querySelector('img[alt="Physical relief map for the active world"]');
      return img && img.complete && img.naturalWidth > 0 && img.getBoundingClientRect().width > 100;
    }""", timeout=60_000)
    box = relief.bounding_box()
    with page.expect_response(lambda response: "/region?" in response.url):
        relief.click(position={"x": box["width"] * (140 / 360), "y": box["height"] * 0.5})
    _lens_drawn(page, "radius_km=1400")
    with page.expect_response(lambda response: "/region?" in response.url):
        page.locator("#region-preset").select_option(label="Westhaven")
    _lens_drawn(page, "radius_km=900")
    radius = page.locator("#region-radius")
    options = radius.locator("option").evaluate_all("rows => rows.map(row => row.value)")
    assert options[:2] == ["100", "250"], options
    with page.expect_response(lambda response: "/region?" in response.url
                              and "radius_km=100" in response.url) as lens:
        radius.select_option("100")
    brief = lens.value.json()
    assert brief["radius_km"] == 100 and brief["resolution"]["cells_across_lens"] <= 8
    assert any(row["id"] == "C1" for row in brief["nearby_features"])
    expect(page.locator("#region-summary")).to_contain_text("world cells across")
    _lens_drawn(page, "radius_km=100")
    page.locator("#region-explorer").screenshot(path=str(tmp_path / "lens-100km.png"))

    # Kept as a child map, it is refined at once, as finely as it fits.
    page.locator("#btn-promote-region-project").click()
    dialog = page.get_by_role("dialog", name="Create regional child map")
    dialog.get_by_role("textbox").fill("Westhaven county")
    dialog.get_by_role("button", name="Create child map", exact=True).click()
    page.locator("#region-project-heading").get_by_text("Westhaven county", exact=True).wait_for()
    expect(page.locator("#region-project-refine-note")).to_contain_text("16× finer", timeout=90_000)
    project = json.loads((world / "regional_projects.json").read_text())["projects"][-1]
    assert project["radius_km"] == 100
    assert project["refinement"]["factor"] == 16
    assert project["refinement"]["fine_cell_km"] < 2.0
    rail = next(road for road in project['refinement']['roads'] if road['id'] == 'county-rail')
    assert rail['kind'] == 'mainline' and rail['category'] == 'railways' and rail['world_line_kept']
    assert rail['max_offset_km'] == 0
    assert any(road['id'] == 'county-causeway' and road['kind'] == 'causeway' for road in project['refinement']['roads'])
    expect(page.locator('#region-project-overlay [data-route-id="county-rail"] .regional-railway')).to_have_count(1)
    expect(page.locator("#region-project-refine-factor")).to_have_value("16")
    page.wait_for_function("""id => {
      const img = document.getElementById('region-project-image');
      return img.src.includes('project_id=' + id) && img.complete && img.naturalWidth > 0;
    }""", arg=project["id"])
    # Already county scale: no county lens inside it.
    expect(page.locator('[data-region-project-tool="county"]')).to_be_disabled()
    page.locator("#region-project-map").screenshot(path=str(tmp_path / "county-map.png"))

    # The town, planned in Settlement Studio on its refined site and ground.
    plan = page.locator('#region-project-inherited [data-regional-town-plan="C1"]')
    expect(plan).to_have_attribute("href", f"/settlement-import.html?world_id={world.name}"
                                   f"&site=C1&place=Westhaven&region={project['id']}")
    with page.expect_response(lambda response: "/settlement-context?" in response.url
                              and f"region={project['id']}" in response.url) as context:
        plan.click()
    evidence = context.value.json()["context"]["evidence"]
    assert any(road['route_id'] == 'county-causeway' and road['kind'] == 'causeway' for road in evidence['regional_approaches'])
    assert evidence["refined_ground"]["factor"] == 16
    site = project["refinement"]["settlements"]["C1"]
    assert context.value.json()["context"]["source"]["lat"] == site["lat"]
    frame = page.frame_locator("#settlement-frame")
    expect(frame.locator("#world-context-evidence")).to_contain_text("Westhaven county · 1.7 km cells",
                                                                     timeout=60_000)
    page.screenshot(path=str(tmp_path / "town.png"))

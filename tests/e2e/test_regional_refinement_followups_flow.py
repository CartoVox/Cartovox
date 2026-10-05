"""Regional refinement follow-ups in the browser: a refined child map draws
the world's road routed again on its ground and its realm territories from
the refinement, and the Sculpt tool shapes the refined ground without
touching the world (world/regional_refinement_places.py,
world/regional_sculpt.py)."""
import json

import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e


def _child_map(atlas_page, title):
    """Open the regional lens on the fixture's ridge and keep it as a child map."""
    page = atlas_page.page
    atlas_page.open_fixture_world()
    page.get_by_text("Tools", exact=True).click()
    atlas_page.open_world_tool("#btn-region-lens")
    relief = page.get_by_role("img", name="Physical relief map for the active world", exact=True)
    box = relief.bounding_box()
    with page.expect_response(lambda response: "/region?" in response.url):
        relief.click(position={"x": box["width"] * (140 / 360), "y": box["height"] * 0.5})
    page.wait_for_function('!document.querySelector("#btn-promote-region-project").disabled')
    page.locator("#btn-promote-region-project").click()
    dialog = page.get_by_role("dialog", name="Create regional child map")
    dialog.get_by_role("textbox").fill(title)
    dialog.get_by_role("button", name="Create child map", exact=True).click()
    page.locator("#region-project-heading").get_by_text(title, exact=True).wait_for()


def _parent_bytes(world):
    return {path.name: path.read_bytes() for path in world.iterdir()
            if path.is_file() and path.name not in {
                "regional_projects.json", ".cartovox-edit-session.json",
                ".cartovox-documents.lock"}}


def test_a_refined_child_map_routes_roads_draws_realms_and_is_sculpted(atlas_page, tmp_path):
    page = atlas_page.page
    world = atlas_page.server.world_dir
    _child_map(atlas_page, "Ridge reach")
    before = _parent_bytes(world)

    # Before refining: the world's road is drawn dashed over the child map,
    # and the Sculpt tool waits for a refinement.
    overlay = page.locator("#region-project-overlay")
    expect(overlay.locator("polyline.regional-world-road")).not_to_have_count(0)
    expect(overlay.locator("polyline.regional-world-road.is-refined")).to_have_count(0)
    sculpt = page.locator('[data-region-project-tool="sculpt"]')
    expect(sculpt).to_be_disabled()

    page.locator("#region-project-refine-factor").select_option("4")
    page.locator("#region-project-refine").click()
    note = page.locator("#region-project-refine-note")
    expect(note).to_contain_text("Realm borders, roads and city plans follow the refined ground",
                                 timeout=60_000)

    page.wait_for_function("""() => {
      const img = document.getElementById('region-project-image');
      return img.src.includes('project_id=') && img.complete && img.naturalWidth > 0;
    }""")

    # The road, routed again on the refined ground, is drawn solid.
    expect(overlay.locator("polyline.regional-world-road.is-refined")).not_to_have_count(0)
    project = json.loads((world / "regional_projects.json").read_text())["projects"][-1]
    assert project["refinement"]["roads"]

    # Realm territories are drawn from the refinement too.
    page.locator("#region-project-view").select_option("realms")
    page.wait_for_function("""() => {
      const img = document.getElementById('region-project-image');
      return img.src.includes('view=realms') && img.src.includes('project_id=')
        && img.complete && img.naturalWidth > 0;
    }""")
    page.locator("#region-project-map").screenshot(path=str(tmp_path / "refined-realms.png"))
    page.locator("#region-project-view").select_option("relief")
    page.wait_for_function("""() => {
      const img = document.getElementById('region-project-image');
      return img.src.includes('view=relief') && img.complete && img.naturalWidth > 0;
    }""")

    # Sculpt: raise a ridge across the map with one stroke.
    expect(sculpt).to_be_enabled()
    sculpt.click()
    expect(page.locator("#region-sculpt-actions")).to_be_visible()
    page.locator("#region-sculpt-brush").select_option("raise")
    # Wider than the fixture's fine cells (a quarter of its 7.5-degree cells).
    page.locator("#region-sculpt-size").fill("300")
    page.locator("#region-sculpt-height").fill("800")
    overlay.scroll_into_view_if_needed()
    box = overlay.bounding_box()
    # The stroke runs across the middle of what is on screen of the map.
    viewport = page.viewport_size
    top = max(box["y"], 0)
    bottom = min(box["y"] + box["height"], viewport["height"])
    row = (top + bottom) / 2
    hit = page.evaluate("([x, y]) => document.elementFromPoint(x, y)?.closest('#region-project-overlay') !== null",
                        [box["x"] + box["width"] * 0.5, row])
    assert hit, "the stroke must land on the child map"
    first_src = page.locator("#region-project-image").get_attribute("src")
    with page.expect_response(lambda response: "/regional-projects" in response.url
                              and response.request.method == "PATCH") as answer:
        page.mouse.move(box["x"] + box["width"] * 0.3, row)
        page.mouse.down()
        for step in range(1, 9):
            page.mouse.move(box["x"] + box["width"] * (0.3 + step * 0.05),
                            row, steps=3)
        page.mouse.up()
    assert answer.value.ok
    expect(page.locator("#region-sculpt-note")).to_contain_text("1 sculpted stroke")
    expect(page.locator("#region-sculpt-undo")).to_be_enabled()
    expect(page.locator("#region-project-status")).to_contain_text("Refined ground sculpted")
    page.wait_for_function("""src => {
      const img = document.getElementById('region-project-image');
      return img.src !== src && img.complete && img.naturalWidth > 0;
    }""", arg=first_src)
    project = json.loads((world / "regional_projects.json").read_text())["projects"][-1]
    assert len(project["refined_edits"]) == 1
    edit = project["refined_edits"][0]
    assert edit["tool"] == "raise" and edit["radius_km"] == 300 and len(edit["path"]) > 2
    assert project["refinement"]["edit_count"] == 1
    page.locator("#region-project-map").screenshot(path=str(tmp_path / "sculpted-relief.png"))

    # Undo takes the stroke back; the world is the same bytes throughout.
    undone_from = page.locator("#region-project-image").get_attribute("src")
    page.locator("#region-sculpt-undo").click()
    expect(page.locator("#region-sculpt-undo")).to_be_disabled()
    page.wait_for_function("""src => {
      const img = document.getElementById('region-project-image');
      return img.src !== src && img.complete && img.naturalWidth > 0;
    }""", arg=undone_from)
    project = json.loads((world / "regional_projects.json").read_text())["projects"][-1]
    assert "refined_edits" not in project
    assert _parent_bytes(world) == before

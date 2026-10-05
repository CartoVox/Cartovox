"""Regional refinement: choose a region, keep it as a child map, refine it,
and see the child map drawn from its own finer relief and rivers
(world/regional_refinement.py)."""
import json

import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e

#: Share of the child map's pixels drawn in the refined rivers' blue, read
#: from the image the page is showing.
RIVER_PIXELS = """() => {
  const img = document.getElementById('region-project-image');
  const canvas = document.createElement('canvas');
  canvas.width = img.naturalWidth; canvas.height = img.naturalHeight;
  const context = canvas.getContext('2d');
  context.drawImage(img, 0, 0);
  const data = context.getImageData(0, 0, canvas.width, canvas.height).data;
  let blue = 0;
  for (let i = 0; i < data.length; i += 4) {
    if (Math.abs(data[i] - 58) < 14 && Math.abs(data[i + 1] - 112) < 14 && Math.abs(data[i + 2] - 172) < 14) blue += 1;
  }
  return {width: canvas.width, blue, share: blue / (data.length / 4)};
}"""


def test_a_region_is_refined_into_its_child_map(atlas_page, tmp_path):
    page = atlas_page.page
    world = atlas_page.server.world_dir
    atlas_page.open_fixture_world()

    # Choose a region with the regional lens, and keep it as a child map.
    page.get_by_text("Tools", exact=True).click()
    atlas_page.open_world_tool("#btn-region-lens")
    # The fixture's ridge (40 degrees west, on the equator): the one stretch
    # of it with relief for a refinement to say anything about.
    relief = page.get_by_role("img", name="Physical relief map for the active world", exact=True)
    box = relief.bounding_box()
    with page.expect_response(lambda response: "/region?" in response.url) as lens:
        relief.click(position={"x": box["width"] * (140 / 360), "y": box["height"] * 0.5})
    centre = lens.value.json()["center"]
    assert abs(centre["lon"] + 40) < 8 and abs(centre["lat"]) < 8, centre
    page.wait_for_function('!document.querySelector("#btn-promote-region-project").disabled')
    page.locator("#btn-promote-region-project").click()
    dialog = page.get_by_role("dialog", name="Create regional child map")
    dialog.get_by_role("textbox").fill("Refined reach")
    dialog.get_by_role("button", name="Create child map", exact=True).click()
    page.locator("#region-project-heading").get_by_text("Refined reach", exact=True).wait_for()
    image = page.locator("#region-project-image")
    expect(page.locator("#region-project-refine-note")).to_contain_text("world’s own cells")
    assert "project_id" not in (image.get_attribute("src") or "")
    before = {path.name: path.read_bytes() for path in world.iterdir()
              if path.is_file() and path.name not in {
                  "regional_projects.json", ".cartovox-edit-session.json",
                  ".cartovox-documents.lock"}}

    # Refine it eight times finer.
    page.locator("#region-project-refine-factor").select_option("8")
    page.locator("#region-project-refine").click()
    note = page.locator("#region-project-refine-note")
    expect(note).to_contain_text("8× finer", timeout=60_000)
    expect(page.locator("#region-project-refine")).to_have_text("Refine again")
    expect(page.locator("#region-project-refine-clear")).to_be_visible()
    expect(page.locator("#region-project-status")).to_contain_text("Refined in")

    # The child map is drawn from the refinement: its relief, with rivers.
    project = json.loads((world / "regional_projects.json").read_text())["projects"][-1]
    assert project["refinement"]["factor"] == 8
    page.wait_for_function("""id => {
      const img = document.getElementById('region-project-image');
      return img.src.includes('project_id=' + id) && img.complete && img.naturalWidth > 0;
    }""", arg=project["id"])
    pixels = page.evaluate(RIVER_PIXELS)
    assert pixels["width"] == 1800 and pixels["blue"] > 200, pixels
    page.locator("#region-project-map").screenshot(path=str(tmp_path / "refined-relief.png"))

    # Biomes are refined too, and realm territories (their borders set on
    # the refined ground: world/regional_refinement_places.py).
    page.locator("#region-project-view").select_option("biomes")
    page.wait_for_function("""() => {
      const img = document.getElementById('region-project-image');
      return img.src.includes('view=biomes') && img.src.includes('project_id=') && img.complete;
    }""")
    page.locator("#region-project-view").select_option("realms")
    page.wait_for_function("""() => {
      const img = document.getElementById('region-project-image');
      return img.src.includes('view=realms') && img.src.includes('project_id=') && img.complete;
    }""")
    page.locator("#region-project-view").select_option("relief")

    # The parent world is the same bytes it was.
    after = {path.name: path.read_bytes() for path in world.iterdir()
             if path.is_file() and path.name not in {
                 "regional_projects.json", ".cartovox-edit-session.json",
                 ".cartovox-documents.lock"}}
    assert after == before

    # Back to the world's own cells.
    page.locator("#region-project-refine-clear").click()
    expect(note).to_contain_text("world’s own cells")
    page.wait_for_function("""() => !document.getElementById('region-project-image').src.includes('project_id=')""")

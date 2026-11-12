"""Hot springs, geysers, active volcanoes and sea-floor vents, found where an
author looks first.

A tester: "We forgot to add hot springs and geysers. And active volcanoes I
think, underwater vents in the ocean too." The fixture world gets a spreading
ridge in its ocean and a rift through its continent; then the author finds
the view from the command palette by typing "hot spring", turns on "Active
only", sees the vents marked as a marine habitat, finds the active
volcanoes and hot springs already ticked in Landmarks, and opens a hot
spring's dossier from the gazetteer.
"""
import numpy as np
from compendium_helpers import open_compendium_section
import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e

RIDGE, RIFT = 5, 4


def _give_the_fixture_a_ridge_and_a_rift(world_dir):
    archive = world_dir / "world_data.npz"
    with np.load(archive) as data:
        fields = {name: np.asarray(data[name]) for name in data.files}
    land = fields["land"]
    boundary = np.zeros(land.shape, dtype=np.int8)
    intensity = np.zeros(land.shape, dtype=np.float32)
    boundary[2:22, 42] = RIDGE           # open ocean east of the continent
    intensity[2:22, 42] = np.linspace(0.3, 0.9, 20)
    boundary[8:16, 10] = RIFT            # through the western realm
    intensity[8:16, 10] = 0.8
    fields["boundary_type"] = boundary
    fields["boundary_intensity"] = intensity
    np.savez_compressed(archive, **fields)
    return archive.read_bytes()


def _shows(page, view, **params):
    page.wait_for_function("""([view, params]) => {
      const img = document.querySelector('#active-map-img');
      if (!img || !img.src.includes('view=' + view) || !img.complete || !img.naturalWidth) return false;
      const url = new URL(img.src);
      return Object.entries(params).every(([key, value]) => url.searchParams.get(key) === value);
    }""", arg=[view, params])


def test_hot_ground_is_found_from_the_palette_landmarks_and_gazetteer(atlas_page, tmp_path):
    page = atlas_page.page
    before = _give_the_fixture_a_ridge_and_a_rift(atlas_page.server.world_dir)
    atlas_page.open_fixture_world()
    world_id = page.evaluate("state.activeWorldId")
    sites = page.evaluate("""async (id) => {
      const response = await fetch(`/api/worlds/${encodeURIComponent(id)}/geosites`);
      return (await response.json()).sites;
    }""", world_id)
    springs = [row for row in sites if row["kind"] == "hot_spring" and row.get("name")]
    vents = [row for row in sites if row["kind"] == "vent_field"]
    assert springs and vents
    assert all(row["temperature_class"] in ("warm", "hot", "boiling") for row in springs)

    # 1. The palette finds the view by the words an author types.
    page.locator("body").click(position={"x": 5, "y": 5})
    page.keyboard.press("ControlOrMeta+k")
    page.locator(".cmdk-input").fill("hot spring")
    row = page.locator(".cmdk-row").filter(has_text="Volcanoes & hot springs").first
    row.wait_for()
    row.click()
    _shows(page, "volcanoes")

    # 2. Active only leaves out the dormant and the extinct.
    legend = page.locator("#map-layer-legend")
    active = legend.locator('[data-map-overlay="active_only"]')
    if not active.is_visible():
        page.get_by_role("button", name="Show classes", exact=True).click()
    assert not active.is_checked()
    expect(legend.locator('[data-map-class="hot_spring"]')).to_be_attached()
    expect(legend.locator('[data-map-class="vent_field"]')).to_be_attached()
    active.check()
    _shows(page, "volcanoes", active_only="1")
    page.locator("#map-viewport").screenshot(path=str(tmp_path / "hot-ground.png"))

    # 3. The vents are a habitat on the marine zones map.
    atlas_page.open_map_library()
    atlas_page.select_map_group("water_air")
    page.locator('[data-layer="marine_zones"]').click()
    _shows(page, "marine_zones")
    expect(legend.locator('[data-map-class="vents"]')).to_be_attached()
    page.locator("#map-viewport").screenshot(path=str(tmp_path / "marine-vents.png"))

    # 4. Landmarks: active volcanoes and the hot ground are on from the start.
    atlas_page.open_workspace("world", "studio")
    atlas_page.open_world_tool("#btn-lore-overlay")
    choice = page.locator('input[data-lore-category="hot_springs"]')
    choice.wait_for(state="visible")
    assert choice.is_checked()
    assert not page.locator('input[data-lore-category="volcanoes"]').is_checked()
    assert not page.locator('input[data-lore-category="sea_vents"]').is_checked()
    page.locator(f'.lore-marker[aria-label="{springs[0]["name"]}"]').wait_for(state="attached")
    page.locator("#map-viewport").screenshot(path=str(tmp_path / "landmarks.png"))

    # 5. The gazetteer opens a hot spring by what it is.
    atlas_page.open_workspace("write", "dossier")
    open_compendium_section(page, "gazetteer")
    page.locator("#gazetteer-search").fill("hot spring")
    page.locator("#gazetteer-results [data-gazetteer-id]", has_text=springs[0]["name"]).first.click()
    expect(page.locator(".gazetteer-article header h3")).to_have_text(springs[0]["name"])
    article = page.locator(".gazetteer-article")
    expect(article).to_contain_text("Water at the spring")
    expect(article).to_contain_text(springs[0]["temperature_class"])
    # Nothing here writes the saved world.
    assert (atlas_page.server.world_dir / "world_data.npz").read_bytes() == before

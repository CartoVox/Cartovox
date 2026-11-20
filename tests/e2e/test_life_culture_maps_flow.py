"""Vegetation, biodiversity, UV, language and faith maps (tester round 2026-10-02).

Opens each new view from the map library on the browser fixture, reads its
key, and lays the language areas over the relief from Map appearance >
Borders and places. The fixture saves no tongue families, faiths, canopy or
soil, so the journey gives it them first and puts every file back after.
"""
import json
from urllib.parse import urljoin

import numpy as np
import pytest
from playwright.sync_api import expect
from e2e.browser_helpers import open_map_classes

pytestmark = pytest.mark.e2e


def _give_the_fixture_peoples_and_ground(world_dir):
    saved = {name: (world_dir / name).read_bytes()
             for name in ("world_data.npz", "world_summary.json", "world_lore.json")}
    archive = world_dir / "world_data.npz"
    with np.load(archive) as data:
        fields = {name: np.asarray(data[name]) for name in data.files}
    shape = fields["elevation"].shape
    fields.setdefault("canopy", np.full(shape, 0.4, np.float32))
    fields.setdefault("soil_fertility", np.full(shape, 0.6, np.float32))
    fields.setdefault("soil_drainage", np.full(shape, 0.6, np.float32))
    np.savez_compressed(archive, **fields)
    summary = json.loads((world_dir / "world_summary.json").read_text())
    summary.setdefault("names", {})["languages"] = {"C1": "vahlen", "C2": "motu"}
    (world_dir / "world_summary.json").write_text(json.dumps(summary))
    lore = json.loads((world_dir / "world_lore.json").read_text())
    lore["religions"] = [{"id": "religion_1", "name": "Faith question for Westreach",
                          "author_question": "Does Westreach recognise any public faith?"}]
    (world_dir / "world_lore.json").write_text(json.dumps(lore))
    return saved


def _open_view(atlas_page, group, view):
    page = atlas_page.page
    button = page.locator(f'[data-layer="{view}"]')
    if not button.is_visible():
        atlas_page.open_map_library()
        atlas_page.select_map_group(group)
    button.click()
    page.wait_for_function("""(view) => {
      const img = document.querySelector('#active-map-img');
      return img.src.includes('view=' + view) && img.complete && img.naturalWidth > 0;
    }""", arg=view)
    legend = page.locator("#map-layer-legend")
    legend.wait_for(state="visible")
    open_map_classes(legend)
    return legend


@pytest.mark.viewports('desktop', reason='the keys and layers are the point; the shell is covered elsewhere')
def test_life_culture_and_uv_maps_open_with_their_keys(atlas_page):
    page = atlas_page.page
    world_dir = atlas_page.server.world_dir
    saved = _give_the_fixture_peoples_and_ground(world_dir)
    try:
        atlas_page.open_fixture_world()

        legend = _open_view(atlas_page, "life_society", "vegetation_types")
        legend.get_by_text("Tall-grass prairie", exact=True).or_(
            legend.get_by_text("Humid grassland (pampas)", exact=True)).first.wait_for()

        legend = _open_view(atlas_page, "life_society", "biodiversity")
        for words in ("Habitat richness", "Island endemism"):
            legend.get_by_text(words).first.wait_for()

        legend = _open_view(atlas_page, "life_society", "languages")
        for words in ("Vahlen · northern", "Motu · island south"):
            legend.get_by_text(words, exact=True).wait_for()

        legend = _open_view(atlas_page, "life_society", "faiths")
        for words in ("Westreach · unwritten", "No faith in the lore yet"):
            legend.get_by_text(words, exact=True).wait_for()

        legend = _open_view(atlas_page, "climate", "uv_exposure")
        for words in ("Open sky", "Under the canopy"):
            legend.get_by_text(words).first.wait_for()

        # The tongue families as a layer over another map.
        page.evaluate("selectMapView('relief')")
        page.wait_for_function("state.activeLayer === 'relief'")
        page.locator("#map-view-menu > summary").click()
        fold = page.locator("#map-political-layers")
        fold.locator("summary").click()
        box = fold.locator('[data-political-layer="languages"]')
        box.wait_for(state="visible")
        box.check()
        page.locator("path.lore-area.is-languages").first.wait_for(state="attached")
        assert page.locator("path.lore-area.is-languages").count() == 2
        assert "Religions" in fold.inner_text()
    finally:
        for name, content in saved.items():
            (world_dir / name).write_bytes(content)


@pytest.mark.viewports('desktop', reason='saved-data availability is independent of the shell width')
def test_missing_culture_layers_stay_disabled_then_open_when_data_is_available(atlas_page, tmp_path):
    """Legacy worlds with numeric realms must not offer a broken image."""
    page = atlas_page.page
    world = atlas_page.server.world_dir
    saved = {name: (world / name).read_bytes() for name in
             ("world_data.npz", "world_summary.json", "world_lore.json")}
    try:
        summary = json.loads(saved["world_summary.json"])
        summary.setdefault("names", {})["languages"] = {}
        (world / "world_summary.json").write_text(json.dumps(summary))
        lore = json.loads(saved["world_lore.json"])
        lore["religions"] = []
        (world / "world_lore.json").write_text(json.dumps(lore))
        atlas_page.open_fixture_world()
        atlas_page.open_map_library()
        atlas_page.select_map_group("life_society")
        for view, message in (
                ("languages", "No realm language assignments"),
                ("faiths", "No faiths in the saved lore")):
            button = page.locator(f'[data-layer="{view}"]')
            expect(button).to_be_disabled()
            assert message in (button.get_attribute("data-tip") or button.get_attribute("title"))

        # Reopen with existing saved assignments, without a terrain rebuild.
        _give_the_fixture_peoples_and_ground(world)
        terrain = (world / "world_data.npz").read_bytes()
        lore = json.loads((world / "world_lore.json").read_text())
        lore["religions"][0].update(name="The Tidekeepers", realm_id="realm_1",
                                    primary_doctrine="Keep the author's edited doctrine.")
        (world / "world_lore.json").write_text(json.dumps(lore))
        atlas_page.reload()
        atlas_page.open_fixture_world()
        for view in ("languages", "faiths"):
            legend = _open_view(atlas_page, "life_society", view)
            if view == "faiths":
                expect(legend).to_contain_text("The Tidekeepers")
            # The actual displayed URL also remains a valid downloadable PNG.
            source = page.locator('#active-map-img').get_attribute('src')
            response = page.request.get(urljoin(page.url, source))
            assert response.ok and response.body().startswith(b"\x89PNG")
            page.locator('#map-key-toggle').click()
            page.wait_for_function("""() => {
              const img = document.getElementById('active-map-img');
              return new URL(img.src).searchParams.get('key') === '1'
                && img.complete && img.naturalWidth > 0 && !state.mapDetailPending;
            }""")
            page.locator('#map-container').screenshot(path=str(tmp_path / f'{view}-key.png'))
            page.locator('#map-key-toggle').click()
            page.wait_for_function("""() => {
              const img = document.getElementById('active-map-img');
              return new URL(img.src).searchParams.get('key') !== '1'
                && img.complete && img.naturalWidth > 0 && !state.mapDetailPending;
            }""")
        assert (world / "world_data.npz").read_bytes() == terrain
        assert json.loads((world / "world_lore.json").read_text())["religions"][0][
            "primary_doctrine"] == "Keep the author's edited doctrine."
    finally:
        for name, content in saved.items():
            (world / name).write_bytes(content)

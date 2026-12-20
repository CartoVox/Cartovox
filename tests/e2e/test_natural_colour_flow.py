"""Choose natural colour, inspect saved seasons, and export both projections."""
from tests.e2e.map_shell import open_world_export_formats
from io import BytesIO

import numpy as np
from PIL import Image
import pytest

from e2e.environment_atlas_helpers import _open, _shows

pytestmark = pytest.mark.e2e


def test_natural_colour_seasons_and_picture_exports(atlas_page, tmp_path):
    page = atlas_page.page
    archive = atlas_page.server.world_dir / "world_data.npz"
    before = archive.read_bytes()
    with np.load(archive, allow_pickle=False) as data:
        fields = {name: np.asarray(data[name]) for name in data.files}
    shape = fields["elevation"].shape
    land = fields["land"].astype(bool)
    fields["canopy"] = np.where(land, .65, 0.)
    fields["temp_annual"] = np.full(shape, 10.)
    fields["snow_reflection_model_version"] = np.asarray(1, np.int16)
    fields.pop("snow_reflection_annual_fraction", None)
    for season, temperature, snow in (("midwinter", -15., .8), ("spring", 8., .2),
                                      ("midsummer", 24., 0.), ("autumn", 10., .1)):
        fields[f"season_{season}_temperature"] = np.full((shape[0] // 2, shape[1] // 2), temperature)
        fields[f"snow_reflection_{season}_fraction"] = np.where(land, snow, 0.)
    np.savez_compressed(archive, **fields)
    evidence = archive.read_bytes()
    try:
        atlas_page.open_fixture_world()
        _open(atlas_page, "natural_colour", "terrain")
        # The pixel comparison below reads each complete seasonal sheet.
        menu = page.locator("#map-view-menu")
        if menu.get_attribute("open") is None:
            menu.locator("summary").first.click()
        page.locator("#map-detail-select").select_option("original")
        atlas_page.wait_for_map_ready()
        if menu.get_attribute("open") is not None:
            menu.locator("summary").first.click()
        legend = page.locator("#map-layer-legend")
        picker = legend.locator('[data-map-parameter="season"]')
        assert picker.is_visible()
        assert picker.locator("option").count() == 5
        assert "not satellite observations" in legend.inner_text()
        assert "Dense vegetation" in legend.inner_text()
        picker.select_option("midwinter")
        _shows(page, "natural_colour", season="midwinter")
        atlas_page.wait_for_map_ready()
        winter_src = page.locator("#active-map-img").evaluate("image => image.src")
        response = page.request.get(winter_src)
        assert response.ok
        winter = np.asarray(Image.open(BytesIO(response.body())).convert("RGB"))
        picker.select_option("midsummer")
        _shows(page, "natural_colour", season="midsummer")
        atlas_page.wait_for_map_ready()
        summer_src = page.locator("#active-map-img").evaluate("image => image.src")
        response = page.request.get(summer_src)
        assert response.ok
        summer = np.asarray(Image.open(BytesIO(response.body())).convert("RGB"))
        assert winter.shape == summer.shape
        assert winter.mean() > summer.mean() + 30
        # The preference follows compatible views and survives an unsupported
        # annual map, which says nothing about seasons. Its existing legend
        # picker remains the only season control.
        _open(atlas_page, "annual_insolation", "climate")
        assert "Midsummer" not in legend.inner_text()
        assert legend.locator('[data-map-parameter="season"]').count() == 0
        _open(atlas_page, "natural_colour", "terrain")
        _shows(page, "natural_colour", season="midsummer")
        assert picker.input_value() == "midsummer"
        assert legend.locator('select[aria-label="Season"]').count() == 1
        # Use the actual projection export controls and inspect the returned
        # images, including the season choice encoded in their URLs.
        for selector, projection in (("#btn-dl-stretched", "equirectangular"),
                                     ("#btn-dl-equal-earth", "equal-earth")):
            open_world_export_formats(page)
            page.select_option('#export-projection', selector[1:])
            link = page.locator('.export-projection').get_by_role('button', name='Download', exact=True)
            link.wait_for(state="visible")
            requested = []
            record = lambda request: requested.append(request.url)
            page.on("request", record)
            atlas_page.failures.ignore_navigation_aborts = True
            with page.expect_download(timeout=90_000) as pending:
                link.click()
            target = tmp_path / f"natural-{projection}.png"
            pending.value.save_as(target)
            atlas_page.failures.ignore_navigation_aborts = False
            page.remove_listener("request", record)
            assert any("natural_colour" in address and "season=midsummer" in address
                       for address in requested), requested
            with Image.open(target) as exported:
                assert exported.format == "PNG"
                assert exported.width > 1 and exported.height > 1
        # The same view also works in the viewer's map projection.
        projection_picker = page.locator("#map-projection-select")
        if not projection_picker.is_visible():
            page.locator("#map-view-menu > summary").click()
        projection_picker.select_option("robinson")
        _shows(page, "natural_colour", season="midsummer", projection="robinson")
        atlas_page.wait_for_map_ready()
        if page.locator("#map-view-menu").get_attribute("open") is not None:
            page.locator("#map-view-menu > summary").click()
        picker.select_option("spring")
        _shows(page, "natural_colour", season="spring", projection="robinson")
        atlas_page.wait_for_map_ready()
        screenshot = tmp_path / f"cartovox-natural-colour-{atlas_page.viewport['name']}.png"
        page.screenshot(path=str(screenshot))
        assert archive.read_bytes() == evidence
    finally:
        archive.write_bytes(before)

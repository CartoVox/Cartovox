"""Real saved-cell API and inspector applicability across all viewport sizes."""

import numpy as np
import pytest

from world.biomes import BIOME_INDEX


pytestmark = pytest.mark.e2e


@pytest.mark.parametrize("lake_model, wording", [
    (1, "both downstream flow branches"),
    (2, "fills until evaporation and seepage use its inflow"),
])
def test_lake_inspection_and_return_to_land_keep_readings_in_their_domain(atlas_page, lake_model, wording):
    # Add a lake to the disposable server fixture, with the underlying ground
    # readings that originally leaked into the water-surface inspector.
    archive = atlas_page.server.world_dir / "world_data.npz"
    with np.load(archive, allow_pickle=False) as saved:
        fields = {key: saved[key] for key in saved.files}
    shape = fields["land"].shape
    fields["current_u"] = np.full(shape, .3)
    fields["current_v"] = np.full(shape, .4)
    fields["lake"] = np.zeros(shape, dtype=bool)
    fields["lake"][10, 10] = True
    fields["lake_routing_schema"] = np.asarray(lake_model, dtype=np.int16)
    fields["lake_regime_id"] = np.zeros(shape, dtype=np.int8)
    fields["lake_regime_id"][10, 10] = 4
    fields['drainage_terrain_schema'] = np.asarray(1, dtype=np.int16)
    fields['drainage_terrain_delta_m'] = np.zeros(shape)
    fields['drainage_terrain_delta_m'][10, 11] = -12.345
    fields['drainage_terrain_protected'] = np.zeros(shape, dtype=bool)
    fields['drainage_terrain_protected'][10, 10] = True
    fields["biome_id"][10, 10] = BIOME_INDEX["lake"]
    for key, value in (("canopy", 1.0), ("soil_depth_m", 1.71),
                       ("soil_rockiness", 0.39), ("tidal_range_m", 4.11),
                       ("coastal_tidal_range_m", 0.0)):
        fields[key] = np.full(shape, value)
    np.savez_compressed(archive, **fields)
    page = atlas_page.page
    atlas_page.open_fixture_world()

    def inspect(row, col):
        latitude = 90 - (row + 0.5) * 180 / shape[0]
        longitude = -180 + (col + 0.5) * 360 / shape[1]
        page.evaluate("([lat,lon]) => inspectMapCell(lat,lon)", [latitude, longitude])
        page.locator("#cell-inspector").wait_for(state="visible")

    inspect(10, 10)
    assert page.locator("#cell-inspector-title").inner_text() == "Freshwater lake · lake"
    climate = page.locator("#cell-section-climate")
    # Canopy is read under Life, beside the biome.
    life = page.locator("#cell-section-life")
    assert life.get_by_text("Canopy", exact=True).count() == 0
    assert climate.get_by_text("Köppen climate", exact=True).count() == 0
    geology = page.locator("#cell-section-soil")
    assert geology.locator("h4").text_content() == "Underlying geology"
    assert "Profile depth" not in geology.inner_text()
    water = page.locator("#cell-section-water")
    water.scroll_into_view_if_needed()
    assert water.get_by_text("Not modelled for lakes", exact=True).is_visible()
    assert "4.11" not in water.inner_text()
    assert 'small freshwater lake' in water.inner_text()
    assert water.get_by_text('Protected ground', exact=True).count() == 1
    assert water.get_by_text('Unchanged', exact=True).count() == 1
    note = water.locator('[data-cell-lake-model]')
    note.scroll_into_view_if_needed()
    assert note.is_visible() and wording in note.inner_text()
    import os
    from pathlib import Path
    packet = Path(os.environ.get('ATLAS_E2E_ARTIFACTS', '/private/tmp/cartovox-lake-inspector'))
    packet.mkdir(parents=True, exist_ok=True)
    page.screenshot(path=str(packet / f'lake-accounting-model{lake_model}-{page.viewport_size["width"]}.png'))
    # The note and final action remain reachable when the inspector is scrolled.
    page.locator("#cell-why-run").scroll_into_view_if_needed()
    assert page.locator("#cell-why-run").is_visible()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")

    inspect(10, 11)
    assert life.get_by_text("Canopy", exact=True).count() == 1
    assert "Profile depth" in geology.inner_text()
    assert "1.71" in geology.inner_text()
    assert "Not applicable inland" in water.inner_text()
    assert 'Lowered' in water.inner_text()
    assert '12.35' in water.inner_text()
    water.scroll_into_view_if_needed()
    page.screenshot(path=str(packet / f'drainage-terrain-{page.viewport_size["width"]}.png'))

    inspect(10, 40)  # Open ocean: zero coastal raster must not hide its tide.
    assert "Ocean tidal estimate" in water.inner_text()
    assert "4.11" in water.inner_text()
    assert "not a local tide table" in water.inner_text()
    assert geology.locator("h4").text_content() == "Underlying geology"
    assert life.get_by_text("Canopy", exact=True).count() == 0

    assert climate.get_by_text("Current strength", exact=True).count() == 1
    assert climate.get_by_text("0.50 relative", exact=True).count() == 1
    climate.scroll_into_view_if_needed()
    page.screenshot(path=str(packet / f'ocean-strength-{page.viewport_size["width"]}.png'))


def test_the_soil_water_year_reads_in_runoff_and_storage(atlas_page):
    # The soil-water balance (world/soil_water.py) as the archive saves it:
    # whole millimetres for the year, the seasons at half resolution.
    from world.grid_sampling import compact_shape
    from world.soil_water import MODEL_VERSION as SOIL_WATER_VERSION
    archive = atlas_page.server.world_dir / "world_data.npz"
    with np.load(archive, allow_pickle=False) as saved:
        fields = {key: saved[key] for key in saved.files}
    shape = fields["land"].shape
    frame = compact_shape(shape)
    fields["soil_water_model_version"] = np.asarray(SOIL_WATER_VERSION, dtype=np.int16)
    fields["soil_water_capacity_mm"] = np.array([150.0], dtype=np.float32)
    for key, value in (("pet", 1100), ("aet", 640), ("deficit", 460), ("surplus", 180)):
        fields[f"soil_water_{key}_mm"] = np.full(shape, value, dtype=np.uint16)
    for season, store, deficit in (("midwinter", 250, 0), ("spring", 200, 20),
                                   ("midsummer", 25, 400), ("autumn", 75, 40)):
        fields[f"soil_water_{season}_storage"] = np.full(frame, store, dtype=np.uint8)
        fields[f"soil_water_{season}_deficit_mm"] = np.full(frame, deficit, dtype=np.uint16)
        fields[f"soil_water_{season}_aet_mm"] = np.full(frame, 160, dtype=np.uint16)
        fields[f"soil_water_{season}_surplus_mm"] = np.zeros(frame, dtype=np.uint16)
    fields["lake"] = np.zeros(shape, dtype=bool)
    np.savez_compressed(archive, **fields)
    page = atlas_page.page
    atlas_page.open_fixture_world()
    row, col = 10, 11
    page.evaluate("([lat,lon]) => inspectMapCell(lat,lon)",
                  [90 - (row + 0.5) * 180 / shape[0], -180 + (col + 0.5) * 360 / shape[1]])
    page.locator("#cell-inspector").wait_for(state="visible")
    runoff = page.locator("#cell-section-runoff")
    runoff.scroll_into_view_if_needed()
    text = runoff.inner_text()
    assert "Soil water by season" in text
    assert "100% / 80% / 10% / 30%" in text
    assert "Evaporation, actual / possible" in text and "Water deficit / surplus" in text
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")

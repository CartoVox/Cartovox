"""Real saved-cell API and inspector applicability across all viewport sizes."""

import numpy as np
import pytest

from world.biomes import BIOME_INDEX


pytestmark = pytest.mark.e2e


def test_lake_inspection_and_return_to_land_keep_readings_in_their_domain(atlas_page):
    # Add a lake to the disposable server fixture, with the underlying ground
    # readings that originally leaked into the water-surface inspector.
    archive = atlas_page.server.world_dir / "world_data.npz"
    with np.load(archive, allow_pickle=False) as saved:
        fields = {key: saved[key] for key in saved.files}
    shape = fields["land"].shape
    fields["lake"] = np.zeros(shape, dtype=bool)
    fields["lake"][10, 10] = True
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
    assert climate.get_by_text("Canopy", exact=True).count() == 0
    assert climate.get_by_text("Köppen climate", exact=True).count() == 0
    geology = page.locator("#cell-section-soil")
    assert geology.locator("h4").text_content() == "Underlying geology"
    assert "Profile depth" not in geology.inner_text()
    water = page.locator("#cell-section-water")
    water.scroll_into_view_if_needed()
    assert water.get_by_text("Not modelled for lakes", exact=True).is_visible()
    assert "4.11" not in water.inner_text()
    # The note and final action remain reachable when the inspector is scrolled.
    page.locator("#cell-why-run").scroll_into_view_if_needed()
    assert page.locator("#cell-why-run").is_visible()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")

    inspect(10, 11)
    assert climate.get_by_text("Canopy", exact=True).count() == 1
    assert "Profile depth" in geology.inner_text()
    assert "1.71" in geology.inner_text()
    assert "Not applicable inland" in water.inner_text()

    inspect(10, 40)  # Open ocean: zero coastal raster must not hide its tide.
    assert "Ocean tidal estimate" in water.inner_text()
    assert "4.11" in water.inner_text()
    assert "not a local tide table" in water.inner_text()
    assert geology.locator("h4").text_content() == "Underlying geology"
    assert climate.get_by_text("Canopy", exact=True).count() == 0

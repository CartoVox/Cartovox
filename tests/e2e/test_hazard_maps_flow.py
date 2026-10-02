"""Hazard and weather-climate maps: seismic hazard, snow, storms.

Tester round 2026-10-02 asked for earthquake and tsunami maps, snow, cyclones
and monsoons, and storm climates. Each is an on-request view over the saved
fields. This opens three of them on the browser fixture, reads their keys
and the hover line, switches the storm hazard, and proves nothing is saved.
"""

import numpy as np
import pytest


pytestmark = pytest.mark.e2e

SEASONS = ("midwinter", "spring", "midsummer", "autumn")


def _give_the_fixture_its_plates_and_winds(world_dir):
    """The browser fixture saves no plates, seasonal winds or cover; a
    generated world always has them."""
    archive = world_dir / "world_data.npz"
    with np.load(archive) as data:
        fields = {name: np.asarray(data[name]) for name in data.files}
    shape = fields["elevation"].shape
    columns = np.indices(shape)[1]
    fields.setdefault("plate_id", (columns >= shape[1] // 2).astype(np.int16))
    fields.setdefault("canopy", np.full(shape, 0.3, np.float32))
    fields.setdefault("aridity", np.full(shape, 1.2, np.float32))
    seasonal = fields["season_midwinter_temperature"].shape
    for index, season in enumerate(SEASONS):
        turn = np.cos(np.pi * (index - 2) / 2.0)
        fields.setdefault(f"season_{season}_wind_u",
                          np.full(seasonal, -5.0 * turn, np.float16))
        fields.setdefault(f"season_{season}_wind_v",
                          np.zeros(seasonal, np.float16))
        fields.setdefault(f"season_{season}_pressure",
                          np.zeros(seasonal, np.float16))
    np.savez_compressed(archive, **fields)
    return archive.read_bytes()


def _show(atlas_page, view, group):
    page = atlas_page.page
    button = page.locator(f'[data-layer="{view}"]')
    if not button.is_visible():
        atlas_page.open_map_library()
        page.locator(f'[data-map-group="{group}"]').click()
    button.click()
    page.wait_for_function("""(view) => {
      const img = document.querySelector('#active-map-img');
      return img.src.includes('view=' + view) && img.complete && img.naturalWidth > 0;
    }""", arg=view)


def test_hazard_maps_open_with_a_key_and_a_hover_line(atlas_page):
    page = atlas_page.page
    before = _give_the_fixture_its_plates_and_winds(atlas_page.server.world_dir)
    atlas_page.open_fixture_world()

    _show(atlas_page, "seismic_hazard", "terrain")
    legend = page.locator("#map-layer-legend")
    chips = legend.locator(".map-filter-chip")
    chips.first.wait_for(state="visible")
    labels = chips.all_inner_texts()
    assert any(label.strip() in {"Very high", "High", "Moderate", "Low"}
               for label in labels), labels

    # The pointer gets the class under it and the cause.
    # A point of the map no panel covers, on any layout.
    point = page.evaluate("""() => {
      const img = document.querySelector('#active-map-img');
      const box = img.getBoundingClientRect();
      for (const fy of [0.5, 0.4, 0.6, 0.3, 0.7]) {
        for (const fx of [0.5, 0.7, 0.85, 0.3, 0.6]) {
          const x = box.left + box.width * fx, y = box.top + box.height * fy;
          if (document.elementFromPoint(x, y) === img) return [x, y];
        }
      }
      return null;
    }""")
    if point:
        page.mouse.move(point[0] - 3, point[1])
        page.mouse.move(*point)
        page.wait_for_function("""() => {
          const node = document.getElementById('map-hover-reading');
          return node && !node.hidden && /seismic hazard|Stable ground/.test(node.textContent);
        }""")
    else:
        # A phone layout covers the map with the drawer and has no hover;
        # the reading behind the hover line still answers.
        line = page.evaluate("""async () => {
          const id = window.AtlasHelpers.appState().activeWorldId;
          const response = await fetch(`/api/worlds/${id}/reading?lat=0&lon=0&layer=seismic_hazard`);
          return (await response.json()).hazard.line;
        }""")
        assert "seismic hazard" in line or "Stable ground" in line, line

    _show(atlas_page, "snow_depth", "climate")
    snow_labels = legend.locator(".map-filter-chip").all_inner_texts()
    for label in ("Under 3 cm", "3–5 cm", "Over 200 cm", "Snow all year"):
        assert any(label in text for text in snow_labels), (label, snow_labels)

    _show(atlas_page, "storm_climate", "water_air")
    fog = legend.locator('[data-map-variant="fog"]')
    fog.check()
    page.wait_for_function("""() => new URL(document.querySelector('#active-map-img').src)
      .searchParams.get('variant') === 'fog'""")
    assert "Fog" in legend.inner_text()
    assert "relative likelihood" in legend.inner_text()

    # Nothing about reading a hazard map writes to the saved world.
    assert (atlas_page.server.world_dir / "world_data.npz").read_bytes() == before

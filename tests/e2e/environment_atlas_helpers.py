"""Tester atlas additions in the existing responsive map and weather tools."""
import json

import numpy as np
import pytest
from e2e.browser_helpers import open_map_classes, select_tiled_variant

pytestmark = pytest.mark.e2e


def _environment_fields(world_dir):
    path = world_dir / "world_data.npz"
    with np.load(path) as data:
        fields = {key: np.asarray(data[key]) for key in data.files}
    elevation = fields["elevation"]
    shape = elevation.shape
    land = fields["land"].astype(bool)
    for key, value in {
        "continental_crust": land, "geologic_crust_age_myr": np.where(land, 1000., 50.),
        "canopy": .4, "soil_fertility": .6, "soil_drainage": .6,
        "boundary_type": 0, "boundary_intensity": 0., "resource_geothermal": 0.,
        "salt_pan": False, "aridity": .5, "wind_u": 1., "wind_v": 0.,
        "depth_to_water_m": 50., "drainage_basin_id": np.where(land, 1, 0),
        "ice_fraction": 0., "temp_annual": 20., "temp_warmest": 28.,
        "temp_coldest": 10., "precip_annual": 1200., "is_river": False,
        "lake": False, "drainage_km2": 1., "biome_id": np.where(land, 12, 0),
        "flow_receiver_a": -1, "channel_receiver": -1,
        "evaporation_annual_mm": np.where(land, 700., 1300.),
        "ocean_evaporation_mm": np.where(land, 0., 1300.),
        "land_evapotranspiration_mm": np.where(land, 700., 0.),
        "realm": np.where(land, 0, -1),
        "bio_realm": np.where(land, 0, -1).astype(np.int16),
    }.items():
        fields.setdefault(key, np.broadcast_to(value, shape).copy())
    half = (shape[0] // 2, shape[1] // 2)
    for season, delta in (("midwinter", -8), ("spring", 0), ("midsummer", 8), ("autumn", 0)):
        for field, value in {"temperature": 20 + delta, "pressure": 0.,
                             "wind_u": 3., "wind_v": 0., "precip_raw": 2.}.items():
            fields.setdefault(f"season_{season}_{field}", np.full(half, value, np.float32))
    np.savez_compressed(path, **fields)
    (world_dir / "hydrology_graph.json").write_text(json.dumps({"drainage_basins": [
        {"id": 1, "terminal_kind": "closed_sink"}]}))
    (world_dir / "biogeographic_realms.json").write_text(json.dumps({"realms": [
        {"id": 0, "name": "Tropical realm", "text": "Part of the Tropical realm, the world's only realm."}]}))
    return path.read_bytes()


def _shows(page, view, **params):
    page.wait_for_function("""([view, params]) => {
      const img = document.querySelector('#active-map-img');
      if (!img?.complete || !img.naturalWidth) return false;
      const url = new URL(img.src);
      return url.searchParams.get('view') === view && Object.entries(params)
        .every(([key, value]) => url.searchParams.get(key) === value);
    }""", arg=[view, params])


def _open(atlas_page, view, group):
    page = atlas_page.page
    button = page.locator(f'[data-layer="{view}"]')
    if not button.is_visible():
        atlas_page.open_map_library()
        atlas_page.select_map_group(group)
    button.click()
    _shows(page, view)


def _drowned_town(world_dir):
    """Add a town in open sea, as far from land as the world allows: no
    history map can start there, so its picker says it left it out."""
    path = world_dir / "world_summary.json"
    saved = path.read_text()
    with np.load(world_dir / "world_data.npz") as data:
        land = np.asarray(data["land"], bool)
    # Grow the land a cell at a time; the sea it reaches last is farthest out.
    reached = last = land
    while not reached.all():
        last = reached
        grown = reached.copy()
        grown[1:] |= reached[:-1]
        grown[:-1] |= reached[1:]
        grown |= np.roll(reached, 1, axis=1) | np.roll(reached, -1, axis=1)
        reached = grown
    row, col = np.argwhere(~last)[0]
    summary = json.loads(saved)
    summary.setdefault("towns", []).append({
        "lat": 90 - (row + .5) * 180 / land.shape[0], "lon": -180 + (col + .5) * 360 / land.shape[1]})
    key = f"t{len(summary['towns'])}"
    summary.setdefault("names", {}).setdefault("cities", {})[key] = "Drowned Rock"
    path.write_text(json.dumps(summary))
    return path, saved


def _environment_maps_filters_variants_and_legends(atlas_page, before):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    groups = {
        "bathymetry": "water_air", "seafloor": "water_air", "ocean_crust_age": "terrain",
        "rugosity": "terrain", "annual_insolation": "climate", "doldrums": "water_air",
        "dryland_landforms": "terrain", "endorheic_basins": "water_air", "isotherms": "climate",
        "mantle_activity": "terrain", "ocean_biodiversity": "life_society", "landmark_sites": "terrain",
        "annual_evaporation": "climate", "bioluminescence": "water_air",
        "biogeographic_regions": "life_society", "human_migration": "life_society",
        "stone_age": "life_society", "bronze_age": "life_society", "iron_age": "life_society",
        "spheres_of_influence": "life_society", "bird_migration": "life_society", "whale_migration": "life_society",
    }
    for view, group in groups.items():
        _open(atlas_page, view, group)
        legend = page.locator("#map-layer-legend")
        assert legend.is_visible()
        assert legend.inner_text().strip()
        open_map_classes(legend)
        assert legend.locator(".map-reading-note").is_visible()
        box = legend.bounding_box()
        viewport = page.locator("#map-viewport").bounding_box()
        assert box["x"] >= viewport["x"] - 1
        assert box["x"] + box["width"] <= viewport["x"] + viewport["width"] + 1
        if view == "rugosity":
            select_tiled_variant(page, view, "slope")
            assert "m / m" in legend.inner_text()
        if view in {"human_migration", "stone_age", "bronze_age", "iron_age", "spheres_of_influence"}:
            select = legend.locator('[data-map-parameter="origin"]')
            assert select.is_visible()
            options = select.locator("option").evaluate_all("options => options.map(option => option.value)")
            if view != "spheres_of_influence":
                # Beside the picker: what it left out, and why.
                note = legend.locator('[data-map-parameter-note="origin"]')
                assert note.is_visible()
                assert note.inner_text().startswith("Not offered as a start: Drowned Rock. It lies on an island")
                assert "Drowned Rock" not in select.inner_text()
            select.select_option(options[-1])
            _shows(page, view, origin=options[-1])
        if view in {"bird_migration", "whale_migration"}:
            legend.locator('[data-map-parameter="season"]').select_option("autumn")
            _shows(page, view, season="autumn")
        if view == "annual_evaporation":
            select_tiled_variant(page, view, "land")
            assert "equivalent" in legend.inner_text()
        if view == "landmark_sites":
            toggle = legend.locator('[data-map-class="waterfall"]')
            if not toggle.is_visible():
                page.get_by_role("button", name="Show classes", exact=True).click()
            toggle.uncheck()
            page.wait_for_function("""() => {
              const img = document.querySelector('#active-map-img');
              return img.complete && img.naturalWidth && !new URL(img.src)
                .searchParams.get('include')?.split(',').includes('waterfall');
            }""")
    assert (atlas_page.server.world_dir / "world_data.npz").read_bytes() == before



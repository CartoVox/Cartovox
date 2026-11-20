"""Volcanoes, karst and coastal landforms: three map views and their dossiers.

Tester round 2026-10-02 asked for volcanoes by kind and state with hotspot
tracks, karst and caves, and named fjords, atolls and lagoons. The fixture
world has no plume or limestone of its own, so this gives it a plume chain
running off its eastern coast and a limestone west; then it opens each view,
filters a class, turns the tracks off, switches the karst map to sinkholes,
and opens a volcano's dossier from the gazetteer. It also gives the south
coast what the sea did there (a river mouth drowned under a big tide, a run of
cliffs the swell raised, a fringing reef), filters the cliffs off the coastal view, and finds
the estuary in the gazetteer by the word "firth".
"""
import json

import numpy as np
from compendium_helpers import open_compendium_section
import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e


def _rowcol_latlon(row, col, height, width):
    return 90.0 - (row + 0.5) * 180.0 / height, -180.0 + (col + 0.5) * 360.0 / width


def _give_the_fixture_a_plume_and_limestone(world_dir):
    archive = world_dir / "world_data.npz"
    with np.load(archive) as data:
        fields = {name: np.asarray(data[name]) for name in data.files}
    land = fields["land"]
    height, width = land.shape
    xx = np.indices(land.shape)[1]
    bedrock = np.where(land, 3, 0).astype(np.int16)
    bedrock[land & (xx < 10)] = 7     # carbonate platform
    fields["bedrock_id"] = bedrock
    fields["substrate_permeability"] = np.where(land, 0.4, 0.0).astype(np.float32)
    elevation = fields["elevation"].astype(np.float32)
    # A volcano on the east coast and its chain sinking out to sea.
    chain = [(12, 33, 1400.0), (12, 36, -60.0), (12, 39, -1200.0)]
    for row, col, z in chain:
        elevation[row, col] = z
    # The sea's work on the south coast: the river's mouth drowned under a
    # big tide, and a run of cliffs the swell raised east of it.
    elevation[18, 14] = -30.0
    form = np.zeros(land.shape)
    form[18, 14] = -290.0
    tide = np.full(land.shape, 1.5, dtype=np.float32)
    tide[17:20, 13:16] = 6.0
    wear = np.zeros(land.shape, dtype=np.float32)
    wear[18, 21:28] = 40.0
    # And what it built: a fringing reef along the south-west coast.
    reef = np.zeros(land.shape, dtype=np.int8)
    reef[19, 5:12] = 1
    fields.update(coastal_form_m=form, coastal_tidal_range_m=tide, coastal_wear_m=wear,
                  reef_kind=reef, reef_density=np.where(reef > 0, 0.9, 0.0).astype(np.float32),
                  barrier_density=np.zeros(land.shape, dtype=np.float32))
    fields["elevation"] = elevation
    fields["land"] = elevation > 0.0
    np.savez_compressed(archive, **fields)
    summary_path = world_dir / "world_summary.json"
    summary = json.loads(summary_path.read_text())
    links = []
    for k, (row, col, _z) in enumerate(chain):
        lat, lon = _rowcol_latlon(row, col, height, width)
        links.append({"lat": lat, "lon": lon, "age_fraction": k / 2, "age_myr": [0.0, 6.0, 12.0][k]})
    summary["mantle_plumes"] = [{"id": "P1", "lat": links[0]["lat"], "lon": links[0]["lon"],
                                 "plate": 0, "chain": links}]
    summary_path.write_text(json.dumps(summary))
    return archive.read_bytes()


def _shows(page, view, **params):
    page.wait_for_function("""([view, params]) => {
      const img = document.querySelector('#active-map-img');
      if (!img || !img.src.includes('view=' + view) || !img.complete || !img.naturalWidth) return false;
      const url = new URL(img.src);
      return Object.entries(params).every(([key, value]) => {
        const got = url.searchParams.get(key) || '';
        return value.startsWith('!') ? !got.split(',').includes(value.slice(1)) : got === value;
      });
    }""", arg=[view, params])


def _open_view(atlas_page, view):
    page = atlas_page.page
    button = page.locator(f'[data-layer="{view}"]')
    if not button.is_visible():
        atlas_page.open_map_library()
        atlas_page.select_map_group("terrain")
    button.click()
    _shows(page, view)


def test_volcano_karst_and_coast_views_and_a_volcano_dossier(atlas_page, tmp_path):
    page = atlas_page.page
    before = _give_the_fixture_a_plume_and_limestone(atlas_page.server.world_dir)
    atlas_page.open_fixture_world()

    _open_view(atlas_page, "volcanoes")
    legend = page.locator("#map-layer-legend")
    assert "outline: extinct" in legend.locator(".map-reading-note").inner_text()
    shield = legend.locator('[data-map-class="shield"]')
    if not shield.is_visible():
        page.get_by_role("button", name="Show classes", exact=True).click()
    shield.uncheck()
    _shows(page, "volcanoes", include="!shield")
    tracks = legend.locator('[data-map-overlay="tracks"]')
    assert tracks.is_checked()
    tracks.uncheck()
    _shows(page, "volcanoes", tracks="0")
    page.locator("#map-viewport").screenshot(path=str(tmp_path / "volcanoes.png"))

    _open_view(atlas_page, "karst")
    # Karst changes the visible tiles while keeping the first base picture.
    old_group = page.evaluate_handle("document.querySelector('.map-sharp-group')")
    with page.expect_response(lambda response: response.ok and '/map-tile?' in response.url
                              and 'variant=sinkholes' in response.url and 'view=karst' in response.url
                              and 'kind=geography' not in response.url):
        legend.locator('[data-map-variant="sinkholes"]').check()
    page.wait_for_function("""oldGroup => {
      const group = document.querySelector('.map-sharp-layer .map-sharp-group');
      return group && group !== oldGroup && group.querySelector('[data-map-tile-picture]')
        && state.mapViewportDrawing?.view === 'karst' && !state.mapDetailPending;
    }""", arg=old_group)
    old_group.dispose()
    page.locator("#map-viewport").screenshot(path=str(tmp_path / "karst.png"))

    _open_view(atlas_page, "coastal_landforms")
    cliffs = legend.locator('[data-map-class="sea_cliffs"]')
    if not cliffs.is_visible():
        page.get_by_role("button", name="Show classes", exact=True).click()
    expect(legend.locator('[data-map-class="estuary"]')).to_be_checked()
    cliffs.uncheck()
    _shows(page, "coastal_landforms", include="!sea_cliffs")
    page.locator("#map-viewport").screenshot(path=str(tmp_path / "coasts.png"))

    world_id = page.evaluate("state.activeWorldId")
    coasts = page.evaluate("""async (id) => {
      const response = await fetch(`/api/worlds/${encodeURIComponent(id)}/geosites?family=coast`);
      return response.json();
    }""", world_id)
    estuary = next(site for site in coasts["sites"] if site["kind"] == "estuary")
    assert estuary["tidal_range_m"] == 6.0 and estuary["name"]
    assert any(site["kind"] == "sea_cliffs" for site in coasts["sites"])
    assert any(site["kind"] == "fringing_reef" for site in coasts["sites"])
    body = page.evaluate("""async (id) => {
      const response = await fetch(`/api/worlds/${encodeURIComponent(id)}/geosites?family=volcano`);
      return response.json();
    }""", world_id)
    root = next(site for site in body["sites"] if site.get("plume") == "P1" and site["chain_index"] == 0)
    # Without a saved crust map the fixture reads as continent, so the live
    # plume is a caldera here; on ocean crust it would be a shield.
    assert root["kind"] in ("shield", "caldera") and root["status"] == "active" and root["name"]

    atlas_page.open_workspace("write", "dossier")
    open_compendium_section(page, "gazetteer")
    page.locator("#gazetteer-search").fill(root["name"])
    page.locator("#gazetteer-results [data-gazetteer-id]", has_text=root["name"]).first.click()
    expect(page.locator(".gazetteer-article header h3")).to_have_text(root["name"])
    article = page.locator(".gazetteer-article")
    expect(article).to_contain_text(root["kind_label"])
    expect(article).to_contain_text(root["reason"])

    # An estuary is found by the word an author would use for it.
    page.locator("#gazetteer-search").fill("firth")
    page.locator("#gazetteer-results [data-gazetteer-id]", has_text=estuary["name"]).first.click()
    expect(page.locator(".gazetteer-article header h3")).to_have_text(estuary["name"])
    expect(article).to_contain_text("Tidal range")
    expect(article).to_contain_text("about 6.0 m")
    # Nothing here writes the saved world.
    assert (atlas_page.server.world_dir / "world_data.npz").read_bytes() == before

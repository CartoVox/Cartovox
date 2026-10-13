"""Read and download the combined chart through the author's map controls."""
import hashlib
import json

import numpy as np
import pytest
from PIL import Image

from e2e.test_sheet_density_flow import _close_view, _detail, _open

pytestmark = pytest.mark.e2e


def _hash(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _prepare(world):
    """Augment the disposable fixture without replacing its other evidence."""
    archive = world / "world_data.npz"
    with np.load(archive, allow_pickle=False) as data:
        fields = {name: np.asarray(data[name]) for name in data.files}
    shape = fields["land"].shape
    seasonal_shape = fields["season_midwinter_temperature"].shape
    for index, season in enumerate(("midwinter", "spring", "midsummer", "autumn")):
        fields[f"season_{season}_wind_u"] = np.full(
            seasonal_shape, (8., -8., 4., -4.)[index], dtype=np.float32)
        fields[f"season_{season}_wind_v"] = np.full(
            seasonal_shape, (2., -2., -3., 3.)[index], dtype=np.float32)
    fields["current_u"] = np.where(fields["land"], 0., .35).astype(np.float32)
    fields["current_v"] = np.where(fields["land"], 0., .12).astype(np.float32)
    staged = world / "world_data.staged.npz"
    np.savez_compressed(staged, **fields)
    staged.replace(archive)
    summary_path = world / "world_summary.json"
    summary = json.loads(summary_path.read_text())
    names = summary.setdefault("names", {})
    sites = names.setdefault("water_sites", [])
    sites.append({"kind": "strait", "name": "Former Narrows", "row": 3, "col": 15})
    names.setdefault("waters", {})[f"W{len(sites)}"] = "Author's Meridian Narrows"
    summary_path.write_text(json.dumps(summary))
    transport_path = world / "transport_source.json"
    if transport_path.exists():
        transport = json.loads(transport_path.read_text())
    else:
        transport = {"schema_version": 1,
                     "grid": {"width": shape[1], "height": shape[0], "radius_km": 6100.},
                     "names": {"cities": names.get("cities", {})}, "settlement": {}}
    settlement = transport.setdefault("settlement", {})
    settlement.setdefault("sea_lanes", []).append([[3, col] for col in range(8, 20)])
    # An author's open lane retains its own identity and name; no guessed ports.
    settlement.setdefault("sea_lane_roles", []).append([])
    settlement.setdefault("sea_lane_drawn", []).append("sailing-browser-authored-lane")
    settlement.setdefault("sea_lane_names", []).append("Author's saved passage")
    transport_path.write_text(json.dumps(transport))
    sources = [archive, summary_path, transport_path, world / "atlas_source.json"]
    return {path: _hash(path) for path in sources}


def _wait_chart(page, scale, width, height):
    page.wait_for_function("""wanted => {
      const image = document.querySelector('#active-map-img');
      if (!image?.complete || !image.naturalWidth || state.mapDetailPending) return false;
      const url = new URL(image.src);
      return url.pathname.endsWith('/scaled-map')
        && url.searchParams.get('view') === 'sailing_chart'
        && url.searchParams.get('scale') === String(wanted.scale)
        && !url.searchParams.has('projection')
        && image.naturalWidth === wanted.width && image.naturalHeight === wanted.height;
    }""", arg={"scale": scale, "width": width, "height": height})


def test_sailing_chart_original_density_download_and_saved_evidence(atlas_page, tmp_path):
    page = atlas_page.page
    before = _prepare(atlas_page.server.world_dir)
    atlas_page.open_fixture_world()
    assert page.evaluate("AtlasMapProjection.activeId()") == "equal-earth"
    atlas_page.open_map_library()
    more = page.locator('[data-depth-more="maps"]')
    if more.is_visible() and more.get_attribute("aria-expanded") != "true":
        more.click()
    _open(atlas_page, "sailing_chart", "water_air")
    _wait_chart(page, 1, 1760, 1320)
    select = _detail(page)
    assert select.input_value() == "original" and select.is_enabled()
    assert page.evaluate("state.mapCatalog.find(v => v.id === 'sailing_chart').layout") == "seasonal-panel"
    select.select_option("2")
    _wait_chart(page, 2, 3520, 2640)
    _close_view(page)
    page.locator("#btn-close-map-library").click()
    if page.locator("#btn-close-planet").is_visible():
        page.locator("#btn-close-planet").click()
    page.locator("#map-viewport").screenshot(path=str(tmp_path / "sailing-chart-2x.png"))
    atlas_page.open_map_library()
    page.locator("#map-download-menu > summary").click()
    with page.expect_download() as pending:
        page.locator("#btn-download-current-map").click()
    output = tmp_path / "sailing-chart-2x-download.png"
    pending.value.save_as(output)
    assert pending.value.suggested_filename == "sailing_directions@2x.png"
    assert output.read_bytes().startswith(b"\x89PNG\r\n\x1a\n")
    with Image.open(output) as image:
        assert image.size == (3520, 2640)
        assert json.loads(image.text["Comment"])["simulation_resolution_unchanged"]
    # Close the download popover before reaching View again on a narrow screen.
    page.locator("#map-download-menu > summary").click()
    _detail(page).select_option("original")
    _wait_chart(page, 1, 1760, 1320)
    _close_view(page)
    page.locator("#btn-close-map-library").click()
    page.locator("#map-viewport").screenshot(path=str(tmp_path / "sailing-chart-original.png"))
    assert page.evaluate("""() => document.documentElement.scrollWidth <= innerWidth + 1
      && document.querySelector('#map-viewport').getBoundingClientRect().right <= innerWidth + 1""")
    assert {path: _hash(path) for path in before} == before
    assert not atlas_page.failures.messages()
